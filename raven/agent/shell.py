"""Bounded, authorized, cancellable command execution with process-group cleanup."""
from __future__ import annotations

import os
import hashlib
from pathlib import Path
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time

from raven.engine.process import _attach_windows_job, _close_windows_job
from raven import observations as obs
from raven.errors import RavenError
from raven.paths import local_path
from .registry import ActionClass, ToolResult
from .workspace import Workspace, WorkspaceError, _is_secret_path

MAX_SHELL_OUTPUT_BYTES = 16_384
DEFAULT_SHELL_TIMEOUT = 30
MAX_SHELL_TIMEOUT = 120

_SHELL_META_RE = re.compile(r"[|&;<>`$*?\[\]~\n\r]")
_SAFE_ENV_KEYS = frozenset({
    "PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE",
    "TERM", "TMPDIR", "PYTHONPATH", "VIRTUAL_ENV", "PYTHONDONTWRITEBYTECODE",
})
_READ_ONLY_GIT = frozenset({"status", "diff", "log", "show", "branch", "rev-parse"})
_READ_ONLY_CMDS = frozenset({"ls", "pwd", "wc", "head", "tail", "which"})
_DESTRUCTIVE_BINARIES = frozenset({
    "rm", "rmdir", "sudo", "su", "chmod", "chown", "dd", "mkfs", "kill", "killall",
    "pkill", "curl", "wget", "nc", "ncat", "ssh", "scp", "sftp", "rsync",
})
_DESTRUCTIVE_GIT = frozenset({"push", "reset", "clean", "rebase", "force-with-lease"})
_SANDBOX_EXEC = "/usr/bin/sandbox-exec"
_DARWIN_TEMP, _DARWIN_CACHE = 65537, 65538  # confstr names for this user's system temporary and cache folders
# The last matching rule wins. Opened apps, Apple events and preferences act through services outside this sandbox.
_SEATBELT_PROFILE = """(version 1)
(allow default)
(deny network*)
(deny lsopen)
(deny appleevent-send)
(deny user-preference-write)
(deny file-write*)
(allow file-write* (subpath (param "WORKSPACE")) (subpath "/dev")
  (subpath (param "TEMP")) (subpath (param "CACHE")) (subpath "/private/tmp"))
(deny file-read-data file-write* (subpath (param "SSH")) (subpath (param "AWS")) (subpath (param "OWNER")))"""
_SANDBOX_NOTE = ("sandbox blocks network access, opening apps, private folders and changes outside the workspace, "
                 "temporary and cache folders")


def _has_macos_sandbox() -> bool:
    return sys.platform == "darwin"


def _sandbox_argv(root: Path) -> list[str]:
    # Ask macOS for the folders, because TMPDIR can name any folder, even the home folder.
    home = Path.home()
    folders = {"WORKSPACE": root, "TEMP": os.confstr(_DARWIN_TEMP), "CACHE": os.confstr(_DARWIN_CACHE),
               "SSH": home / ".ssh", "AWS": home / ".aws", "OWNER": local_path(Path(".raven/.raven-owner"))}
    argv = [_SANDBOX_EXEC, "-p", _SEATBELT_PROFILE]
    for name, folder in folders.items():
        argv += ["-D", f"{name}={os.path.realpath(folder)}"]
    return argv


def sanitized_env() -> dict[str, str]:
    """Return a minimal environment stripped of ambient secrets and credentials."""
    env = {k: v for k, v in os.environ.items() if k in _SAFE_ENV_KEYS}
    env.setdefault("PATH", "/usr/bin:/bin:/usr/local/bin")
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def command_identity(command: str) -> str | None:
    """Fingerprint the authorized command's launch conditions; decline shell expansions."""
    if os.name != "posix" or _SHELL_META_RE.search(command):
        return None
    try:
        argv = shlex.split(command)
        env = sanitized_env()
        if not argv or any(not Path(entry).is_absolute() for entry in env["PATH"].split(os.pathsep)):
            return None
        executable = shutil.which(argv[0], path=env["PATH"])
        if executable is None or not Path(executable).is_absolute():
            return None
        sandbox = _SANDBOX_EXEC if _has_macos_sandbox() else None
        files = [executable, "/bin/sh", *(arg for arg in argv[1:] if Path(arg).is_absolute())]
        if sandbox:
            files.append(sandbox)
        identities = []
        for name in files:
            path = Path(name).resolve(strict=True)
            info = path.stat()
            # A directory argument may be a scratch location. Its input files belong in cache_inputs.
            version = () if stat.S_ISDIR(info.st_mode) else (info.st_mtime_ns, info.st_ctime_ns, info.st_size)
            identities.append((str(path), info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid, version))
        state = (sorted(env.items()), os.geteuid(), os.getegid(), os.getgroups(), identities,
                 _SEATBELT_PROFILE if sandbox else "")
        return hashlib.sha256(repr(state).encode()).hexdigest()
    except (OSError, ValueError, RuntimeError):
        return None


_UNSAFE_GIT_FLAGS = ("--output", "--ext-diff", "--exec", "--git-dir", "--work-tree", "-c")


def _has_unsafe_readonly_path(tokens: list[str], workspace: Workspace | None = None) -> bool:
    for tok in tokens:
        if not tok or tok.startswith("-"):
            continue
        p = Path(tok)
        if tok.startswith(("/", "~")) or ".." in p.parts or _is_secret_path(p):
            return True
        if workspace is not None:
            try:
                workspace.resolve_path(tok, allow_missing=True, for_write=False)
            except WorkspaceError:
                return True
    return False


def classify_command(command: str, workspace: Workspace | None = None) -> tuple[ActionClass, str]:
    """Classify a shell command conservatively into READ_ONLY, PROCESS_EXEC, or DESTRUCTIVE."""
    text = command.strip()
    if not text:
        return ActionClass.DESTRUCTIVE, "Empty command"

    try:
        tokens = shlex.split(text)
    except ValueError:
        return ActionClass.DESTRUCTIVE, "Unparseable shell syntax"
    if not tokens:
        return ActionClass.DESTRUCTIVE, "Empty command"

    head = Path(tokens[0]).name
    # A workspace executable with a familiar basename has no implicit grant.
    simple = tokens[0] == head and not _SHELL_META_RE.search(text)
    lower_tokens = [t.lower() for t in tokens]

    if head in _DESTRUCTIVE_BINARIES:
        return ActionClass.DESTRUCTIVE, f"Potentially destructive or network command: {head}"
    if head == "git" and len(tokens) >= 2:
        sub = tokens[1]
        if sub in _DESTRUCTIVE_GIT or "--force" in lower_tokens or ("-f" in lower_tokens and sub in ("clean", "checkout", "branch")):
            return ActionClass.DESTRUCTIVE, f"Potentially destructive git operation: git {sub}"
        if sub == "checkout" and "--" in tokens:
            return ActionClass.DESTRUCTIVE, "Destructive git checkout -- overwrites working tree"
        git_rest = tokens[2:]
        has_unsafe_git = any(
            a == flag or a.startswith(flag + "=")
            for a in git_rest
            for flag in _UNSAFE_GIT_FLAGS
        ) or _has_unsafe_readonly_path(git_rest, workspace)
        if sub == "branch":
            if simple and not has_unsafe_git and all(a in ("-a", "-r", "-v", "--list", "--show-current") for a in git_rest):
                return ActionClass.READ_ONLY, "Read-only git branch listing"
            return ActionClass.PROCESS_EXEC, "Git branch modification"
        if simple and not has_unsafe_git and sub in _READ_ONLY_GIT:
            return ActionClass.READ_ONLY, f"Read-only git inspection: git {sub}"

    if simple and head in _READ_ONLY_CMDS and not _has_unsafe_readonly_path(tokens[1:], workspace):
        return ActionClass.READ_ONLY, f"Read-only command: {head}"

    if simple and head in ("python", "python3") and tokens[1:] == ["--version"]:
        return ActionClass.READ_ONLY, "Version check"

    if any(tok in _DESTRUCTIVE_BINARIES for tok in tokens):
        return ActionClass.DESTRUCTIVE, "Contains potentially destructive or network command"

    return ActionClass.PROCESS_EXEC, "Process execution in workspace"


def _kill_process_group(proc: subprocess.Popen) -> None:
    if os.name == "posix":
        # Always signal the process group even if the leader exited, so spawned
        # background descendants cannot survive after the command finishes.
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
        # Escalate to SIGKILL if any member of the process group is still alive.
        try:
            os.killpg(proc.pid, 0)
        except (ProcessLookupError, PermissionError, OSError):
            return
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        try:
            proc.wait(timeout=2.0)
        except (ProcessLookupError, subprocess.TimeoutExpired, OSError):
            pass
        return

    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=1.0)
    except (ProcessLookupError, subprocess.TimeoutExpired, OSError):
        try:
            proc.kill()
            proc.wait(timeout=2.0)
        except (ProcessLookupError, subprocess.TimeoutExpired, OSError):
            pass


class _Output:
    """Drain one pipe to EOF while retaining a bounded prefix or diagnostic tail."""

    def __init__(self, limit, *, tail=False):
        self.limit = limit
        self.tail = tail
        self.data = bytearray()
        self.truncated = False

    def read(self, stream):
        try:
            with stream:
                while chunk := stream.read(4096):
                    remaining = self.limit - len(self.data)
                    if len(chunk) > remaining:
                        self.truncated = True
                    if self.tail:
                        self.data.extend(chunk)
                        del self.data[:max(0, len(self.data) - self.limit)]
                    elif remaining:
                        self.data.extend(chunk[:remaining])
        except OSError:
            pass

    def text(self):
        return self.data.decode("utf-8", errors="replace").strip()


def _capture(proc, out, err, timeout, cancel_event) -> bool:
    """Return whether the deadline elapsed. Reap even on partial reader startup."""
    readers = []
    job = None
    try:
        job = _attach_windows_job(proc)
        for output, pipe in ((out, proc.stdout), (err, proc.stderr)):
            reader = threading.Thread(target=output.read, args=(pipe,), daemon=True)
            readers.append(reader)
            reader.start()
        deadline = time.monotonic() + timeout
        while proc.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
            if time.monotonic() >= deadline:
                return True
            time.sleep(0.05)
        return False
    finally:
        _kill_process_group(proc)
        _close_windows_job(job)
        for index, pipe in enumerate((proc.stdout, proc.stderr)):
            if index < len(readers) and readers[index].ident is not None:
                readers[index].join(timeout=1.0)
            else:
                pipe.close()


@obs.shell
def run_shell_command(
    workspace: Workspace,
    command: str,
    *,
    timeout_seconds: float = DEFAULT_SHELL_TIMEOUT,
    cancel_event: threading.Event | None = None,
    output_bytes: int = MAX_SHELL_OUTPUT_BYTES,
    diagnostic_tail: bool = False,
) -> ToolResult:
    """Execute a bounded command inside workspace.root with cleanup and optional macOS network sandbox."""
    try:
        workspace.verify_root()
    except WorkspaceError as exc:
        return ToolResult(ok=False, output="", error=str(exc),
                          action_class=ActionClass.PROCESS_EXEC, effect_status="error")

    action_class, _ = classify_command(command, workspace)
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    timeout = min(max(0.01, timeout_seconds), MAX_SHELL_TIMEOUT)
    use_sandbox = _has_macos_sandbox()

    if os.name == "posix":
        argv = ["/bin/sh", "-c", command]
    else:
        # cmd /s strips the outer quotes. Passing a list would backslash-escape
        # quotes inside the approved command using C runtime rules.
        shell = Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"
        argv = f'"{shell}" /d /s /c "{command}"'

    popen_kwargs: dict[str, object] = {
        "cwd": str(workspace.root),
        "env": sanitized_env(),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if os.name == "posix":
        popen_kwargs["start_new_session"] = True
    else:
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

    limit = min(output_bytes, MAX_SHELL_OUTPUT_BYTES) // 2
    out, err = _Output(limit), _Output(limit, tail=diagnostic_tail)
    try:
        if use_sandbox:
            argv = [*_sandbox_argv(workspace.root), *argv]
            popen_kwargs["env"]["TMPDIR"] = os.confstr(_DARWIN_TEMP)
        proc = subprocess.Popen(argv, **popen_kwargs)
    except (OSError, RavenError) as exc:
        return ToolResult(ok=False, output="", error=f"Failed to start command: {exc}",
                          action_class=action_class, effect_status="error", summary=f"run {command}",
                          code="START_FAILED")

    obs.emit("process_started", "shell", pid=proc.pid, sandbox=use_sandbox, timeout_seconds=timeout,
             private={"command": command, "cwd": str(workspace.root)})
    timed_out = _capture(proc, out, err, timeout, cancel_event)
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    exit_code = proc.returncode
    stdout, stderr = out.text(), err.text()
    truncated = out.truncated or err.truncated

    parts = [f"exit_code: {exit_code}", f"network_sandbox: {'macos_seatbelt' if use_sandbox else 'none'}"]
    if timed_out:
        parts.append(f"status: timed out after {timeout}s")
    if stdout:
        parts.append(f"stdout:\n{stdout}")
    if stderr:
        parts.append(f"stderr:\n{stderr}")
    if use_sandbox and exit_code and "not permitted" in stderr.casefold():
        parts.append(_SANDBOX_NOTE)
    if truncated:
        parts.append("[output truncated]")

    ok = (not timed_out) and exit_code == 0
    error = f"Command timed out after {timeout}s" if timed_out else (f"Command exited with code {exit_code}" if not ok else "")
    if timed_out:
        eff_status = "uncertain" if action_class != ActionClass.READ_ONLY else "error"
    else:
        eff_status = "ok" if ok else "error"
    return ToolResult(
        ok=ok,
        output="\n".join(parts),
        error=error,
        action_class=action_class,
        effect_status=eff_status,
        truncated=truncated,
        exit_code=exit_code,
        summary=f"run `{command}` (exit {exit_code})",
        code="TIMEOUT" if timed_out else "EXITED",
        stdout=out.data.decode("utf-8", errors="replace"),
        stderr=stderr,
        stdout_truncated=out.truncated,
    )
