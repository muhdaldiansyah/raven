"""Managed local llama-server lifecycle."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import os
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryFile
import threading

from raven.errors import RavenError
from raven.paths import _executable_path, _setup_hint, local_path, workspace_lock
from raven.models.registry import (ModelSettings, find_artifact, inspect_models, validate_artifact,
                                   _load_model_settings, _SPLIT)
from raven.text import _sanitize
from raven.glyphs import _select_glyphs
from .control import _HOST, _KAPITSA, _wait_ready, _runtime_capabilities
from .process import _attach_windows_job, _close_windows_job, _stop
from .profiles import RuntimeProfile, preflight, resolve, require_default_capacity
from raven.engine import DEFAULT_CONTEXT_SIZE
from . import kapitsa, speculative


@dataclass(frozen=True)
class RunningServer:
    """Connection and profile from the same successful launch."""
    connection: tuple[int, str, subprocess.Popen, str]
    profile: RuntimeProfile
    notice: str | None = None  # why Kapitsa did not start, when it applied


def automatic_settings() -> ModelSettings:
    selected = inspect_models()
    if selected is None:
        raise RavenError(f"Missing GGUF model in models/ (the Default model is Qwen3.5-4B). {_setup_hint()}")
    return ModelSettings(selected.name)


def _require_base() -> None:
    base = local_path(_executable_path())  # the base runtime is always required, also as Kapitsa's fallback
    if not base.is_file() or not os.access(base, os.X_OK):
        raise RavenError(f"The llama-server executable is unavailable ({base}). {_setup_hint()}")


def _server_command(port: int, alias: str, *, settings: ModelSettings | None = None
                    ) -> tuple[list[str], dict[str, str], str, RuntimeProfile]:
    _require_base()
    settings = settings or automatic_settings()
    artifact = find_artifact(settings.model)
    weights = artifact.files[0]
    validate_artifact(artifact)
    profile = resolve(artifact)  # also selects the runtime directory for this model
    executable = local_path(profile.runtime_dir / _executable_path().name)
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RavenError(f"The llama-server executable is unavailable ({executable}). {_setup_hint()}")
    preflight(profile)
    command = [
        str(executable), "-m", str(weights),
        "--host", _HOST, "--port", str(port), "--alias", alias,
        "--parallel", "1", "--ctx-size", str(profile.context),
        "--jinja", "--offline", "--no-context-shift",
        "--reasoning", settings.reasoning, "--cache-ram", "0", "--no-cache-prompt", "--no-webui",
        *profile.args,
    ]
    if settings.speculative == speculative.CHOICE:
        # Callers decide eligibility once (ModelManager.start, managed_server) and pass dflash only then,
        # so the reported mode always matches these arguments.
        command.extend(speculative.args())
    # DYLD_* could load another build's libraries; each runtime resolves its own via @loader_path.
    env = {key: value for key, value in os.environ.items() if not key.startswith(("LLAMA_", "GGML_", "DYLD_"))}
    env.update(profile.env)
    if sys.platform.startswith("linux"):
        lib_dir = str(executable.parent)
        existing = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{lib_dir}:{existing}" if existing else lib_dir
    split = _SPLIT.match(weights.name)
    return command, env, split["stem"] if split else weights.stem, profile


def _read_tail(log, limit: int = 4096) -> str:
    log.seek(0, os.SEEK_END)
    log.seek(max(0, log.tell() - limit))
    return log.read(limit).decode("utf-8", errors="replace").strip()


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind((_HOST, 0))
        return probe.getsockname()[1]


def _stop_server(child: subprocess.Popen, job: list) -> None:
    try:
        _stop(child)
    finally:
        _close_windows_job(job[0])


def _start(stack: ExitStack, lock, port: int, alias: str, command: list[str], env: dict[str, str], label: str,
           profile: RuntimeProfile, server: str, *, spinner: bool, quiet: bool,
           cancel_event: threading.Event | None) -> subprocess.Popen:
    """Spawn one server and wait until it serves this alias; the stack stops it."""
    log = stack.enter_context(TemporaryFile())
    use_spinner = spinner and sys.stderr.isatty() and os.getenv("TERM") != "dumb"
    clean_label = _sanitize(label).replace("\n", " ").replace("\t", " ")
    last_spinner_len = 0
    if not use_spinner and not quiet:
        print(f"Loading {server}...", file=sys.stderr, flush=True)
    elif use_spinner:
        glyphs = _select_glyphs(getattr(sys.stderr, "encoding", None))
        use_ansi = "NO_COLOR" not in os.environ and os.name != "nt"

        def _draw_spinner(tick: int) -> None:
            nonlocal last_spinner_len
            frame = glyphs.spinner[tick % len(glyphs.spinner)]
            msg = f"{frame} Starting Raven {glyphs.dot} {clean_label}{glyphs.ellipsis}"
            pad = max(0, last_spinner_len - len(msg))
            last_spinner_len = max(last_spinner_len, len(msg))
            if use_ansi:
                sys.stderr.write(f"\r\x1b[36m{frame}\x1b[0m Starting Raven \x1b[90m{glyphs.dot} {clean_label}{glyphs.ellipsis}\x1b[0m{' ' * pad}")
            else:
                sys.stderr.write(f"\r{msg}{' ' * pad}")
            sys.stderr.flush()

        def _clear_spinner() -> None:
            if last_spinner_len:
                if use_ansi:
                    sys.stderr.write("\r\x1b[2K")
                else:
                    sys.stderr.write("\r" + (" " * last_spinner_len) + "\r")
                sys.stderr.flush()

    popen_kwargs = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True, "pass_fds": (lock.fileno(),)}
    )
    child = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        env=env, **popen_kwargs,
    )
    job: list = [None]
    stack.callback(_stop_server, child, job)
    job[0] = _attach_windows_job(child)
    try:
        limit = profile.startup_seconds
        if use_spinner:
            _wait_ready(child, port, alias, on_tick=_draw_spinner, timeout=limit)
        else:
            def check_cancel(_tick):
                if cancel_event is not None and cancel_event.is_set():
                    raise KeyboardInterrupt
            if cancel_event is None:
                _wait_ready(child, port, alias, timeout=limit)
            else:
                _wait_ready(child, port, alias, on_tick=check_cancel, timeout=limit)
    except RavenError as error:
        detail = _read_tail(log)
        raise RavenError(f"{error}\n{detail}" if detail else str(error)) from error
    finally:
        if use_spinner:
            _clear_spinner()
    if profile.context == DEFAULT_CONTEXT_SIZE:
        require_default_capacity(profile, _runtime_capabilities(port).context)
    return child


@contextmanager
def _managed_server_locked(lock, *, spinner: bool = False, settings: ModelSettings | None = None,
                           quiet: bool = False, cancel_event: threading.Event | None = None):
    """Kapitsa first where it applies (raven/engine/kapitsa.py). If it fails before it is ready, Raven
    stops it and starts llama.cpp on a new port; a failure after that is the caller's."""
    _require_base()
    settings = settings or automatic_settings()
    alias = "raven-" + secrets.token_hex(12)
    builders = [_server_command]
    if kapitsa.unavailable(settings) is None:
        builders.insert(0, kapitsa.server_command)
    notice = None
    for build in builders:
        port = _free_port()
        command, env, label, profile = build(port, alias, settings=settings)
        with ExitStack() as stack:
            server = "llama-server"
            if build is kapitsa.server_command:
                server = "Kapitsa"
                _KAPITSA[port] = (alias, kapitsa.request_fields(settings))
                stack.callback(_KAPITSA.pop, port, None)
            try:
                child = _start(stack, lock, port, alias, command, env, label, profile, server,
                               spinner=spinner, quiet=quiet, cancel_event=cancel_event)
            except RavenError as error:
                if build is builders[-1]:
                    raise
                first = (str(error).strip().splitlines() or ["startup failed"])[0]
                notice = f"Kapitsa failed to start ({first}). Using llama.cpp."
                continue
            yield RunningServer((port, alias, child, label), profile, notice)
            return


@contextmanager
def managed_server(*, spinner: bool = False):
    with workspace_lock() as lock, ExitStack() as stack:
        def launch(settings):
            return stack.enter_context(_managed_server_locked(lock, spinner=spinner, settings=settings))

        server, notice = speculative.start_with_fallback(_load_model_settings(), launch, stack.close)
        for text in (server.notice, notice):
            if text:
                print(_sanitize(text), file=sys.stderr, flush=True)
        yield server
