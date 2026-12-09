"""Managed local llama-server lifecycle."""
from contextlib import contextmanager
import os
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryFile
import threading

from raven.errors import RavenError
from raven.paths import _executable_path, _install_hint, local_path, workspace_lock
from raven.models.registry import (ModelSettings, find_artifact, inspect_models, validate_artifact,
                                   _load_model_settings, _SPLIT)
from raven.text import _sanitize
from raven.glyphs import _select_glyphs
from .control import _HOST, _wait_ready
from .process import _attach_windows_job, _close_windows_job, _stop
from .profiles import RuntimeProfile, preflight, resolve


def _server_command(port: int, alias: str, *, settings: ModelSettings | None = None
                    ) -> tuple[list[str], dict[str, str], str, RuntimeProfile]:
    executable = local_path(_executable_path())
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RavenError(f"The llama-server executable is unavailable ({executable}). Run `{_install_hint()}` first.")
    weights = inspect_models(model_name=settings.model if settings is not None else None)
    if weights is None:
        raise RavenError(f"Missing GGUF model in models/ (the Default model is Qwen3.5-4B). Run `{_install_hint()}` first.")
    artifact = find_artifact(weights.name)
    validate_artifact(artifact)
    profile = resolve(artifact)
    preflight(profile)
    command = [
        str(executable), "-m", str(weights),
        "--host", _HOST, "--port", str(port), "--alias", alias,
        "--parallel", "1", "--ctx-size", str(profile.context),
        "--jinja", "--offline", "--no-context-shift",
        "--reasoning", settings.reasoning if settings else "off", "--cache-ram", "0", "--no-cache-prompt", "--no-webui",
        *profile.args,
    ]
    env = {key: value for key, value in os.environ.items() if not key.startswith(("LLAMA_", "GGML_"))}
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


@contextmanager
def _managed_server_locked(lock, *, spinner: bool = False, settings: ModelSettings | None = None,
                           quiet: bool = False, cancel_event: threading.Event | None = None):
    with socket.socket() as probe:
        probe.bind((_HOST, 0))
        port = probe.getsockname()[1]
    alias = "raven-" + secrets.token_hex(12)
    command, env, label, profile = _server_command(port, alias, settings=settings)
    job: int | None = None
    child: subprocess.Popen | None = None
    with TemporaryFile() as log:
        use_spinner = spinner and sys.stderr.isatty() and os.getenv("TERM") != "dumb"
        clean_label = _sanitize(label).replace("\n", " ").replace("\t", " ")
        last_spinner_len = 0
        if not use_spinner and not quiet:
            print("Loading llama-server...", file=sys.stderr, flush=True)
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
        try:
            job = _attach_windows_job(child)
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
            yield port, alias, child, label
        finally:
            try:
                _stop(child)
            finally:
                _close_windows_job(job)


@contextmanager
def managed_server(*, spinner: bool = False):
    with workspace_lock() as lock:
        settings = _load_model_settings()
        with _managed_server_locked(lock, spinner=spinner, settings=settings) as runtime:
            yield runtime
