"""Manage one local llama-server process across macOS, Linux, and Windows."""

from contextlib import contextmanager, suppress
import errno
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryFile
import time

if os.name == "nt":
    import msvcrt
else:
    import fcntl

from .contracts import RavenError
from .model import LocalModel

_ROOT = Path(__file__).resolve().parent.parent
_HOST = "127.0.0.1"
_STARTUP_SECONDS = 60
_STOP_SECONDS = 4
_LLAMA_DIR = Path("bin/llama")
_MODELS_DIR = Path("models")
_RUNTIME_LOCK = "runtime.lock"


def _executable_path() -> Path:
    return _LLAMA_DIR / ("llama-server.exe" if os.name == "nt" else "llama-server")


def _local(path: Path) -> Path:
    root = _ROOT.resolve()
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        raise RavenError("runtime", f"Workspace asset points outside Raven ({path})")
    return resolved


def _install_hint() -> str:
    return "python install.py" if os.name == "nt" else "python3 install.py"


def _find_model() -> Path:
    models_dir = _local(_MODELS_DIR)
    if not models_dir.is_dir():
        raise RavenError("runtime", f"Missing GGUF model in models/. Run `{_install_hint()}` first.")
    candidates = sorted(
        path for path in models_dir.iterdir()
        if path.suffix.lower() == ".gguf" and path.is_file()
    )
    if not candidates:
        raise RavenError("runtime", f"Missing GGUF model in models/. Run `{_install_hint()}` first.")
    if len(candidates) > 1:
        raise RavenError("runtime", "Multiple GGUF files found in models/; keep only one.")
    weights = _local(candidates[0])
    if not weights.is_file() or not os.access(weights, os.R_OK):
        raise RavenError("runtime", f"The GGUF model is unreadable ({weights})")
    return weights


def _configuration(port: int, alias: str) -> tuple[list[str], dict[str, str], str]:
    executable = _local(_executable_path())
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RavenError(
            "runtime",
            f"The llama-server executable is unavailable ({executable}). Run `{_install_hint()}` first.",
        )
    weights = _find_model()
    command = [
        str(executable),
        "-m", str(weights),
        "--host", _HOST,
        "--port", str(port),
        "--alias", alias,
        "--parallel", "1",
        "--ctx-size", "8192",
        "--jinja",
        "--offline",
        "--no-context-shift",
        "--reasoning", "off",
        "--cache-ram", "0",
        "--no-cache-prompt",
        "--no-webui",
    ]
    env = {key: value for key, value in os.environ.items() if not key.startswith("LLAMA_")}
    if sys.platform.startswith("linux"):
        lib_dir = str(executable.parent)
        existing = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{lib_dir}:{existing}" if existing else lib_dir
    return command, env, weights.stem


def _try_lock(lock) -> bool:
    if os.name == "nt":
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EDEADLK):
                return False
            raise
    try:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _unlock(lock) -> None:
    if os.name == "nt":
        with suppress(OSError):
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def _read_tail(log, limit: int = 4096) -> str:
    log.seek(0, os.SEEK_END)
    log.seek(max(0, log.tell() - limit))
    return log.read(limit).decode("utf-8", errors="replace").strip()


def _wait_ready(child: subprocess.Popen, model: LocalModel) -> None:
    deadline = time.monotonic() + _STARTUP_SECONDS
    while (left := deadline - time.monotonic()) > 0:
        if (code := child.poll()) is not None:
            raise RavenError("runtime", f"The model server exited with code {code} before it was ready")
        try:
            model.verify(min(0.5, left), require_health=True)
        except RavenError as error:
            if error.code not in ("unavailable", "timeout"):
                raise
        else:
            if child.poll() is None:
                return
        time.sleep(0.1)
    raise RavenError("timeout", f"The model did not become ready within {_STARTUP_SECONDS} seconds")


def _stop(child: subprocess.Popen) -> None:
    if child.poll() is not None:
        return
    try:
        child.terminate()
        child.wait(timeout=_STOP_SECONDS)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
    except BaseException:
        child.kill()
        child.wait()
        raise


@contextmanager
def managed():
    with socket.socket() as probe:
        probe.bind((_HOST, 0))
        port = probe.getsockname()[1]
    alias = "raven-" + secrets.token_hex(12)
    command, env, label = _configuration(port, alias)
    private = _local(Path(".raven"))
    private.mkdir(mode=0o700, exist_ok=True)
    with open(private / _RUNTIME_LOCK, "a+b") as lock, TemporaryFile() as log:
        if not _try_lock(lock):
            hint = "Stop llama-server.exe" if os.name == "nt" else "Stop it (pkill -f llama-server)"
            raise RavenError("conflict", f"A Raven model server is already running in this workspace. "
                             f"{hint} and try again.")
        try:
            print("Loading llama-server...", file=sys.stderr, flush=True)
            # On POSIX, the child inherits the flock so an orphaned server still blocks a second model load.
            popen_kwargs = (
                {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                if os.name == "nt"
                else {"start_new_session": True, "pass_fds": (lock.fileno(),)}
            )
            child = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=env,
                **popen_kwargs,
            )
            try:
                model = LocalModel(f"http://{_HOST}:{port}/v1/chat/completions", alias, exited=child.poll)
                try:
                    _wait_ready(child, model)
                except RavenError as error:
                    detail = _read_tail(log)
                    if detail:
                        raise RavenError(error.code, f"{error}\n{detail}") from error
                    raise
                yield model, label, "llama.cpp"
            finally:
                _stop(child)
        finally:
            _unlock(lock)
