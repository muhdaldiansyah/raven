"""Managed local inference server lifecycle, independent of the runtime adapter."""
from contextlib import contextmanager
import os
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryFile
import threading

from raven.errors import RavenError
from raven.paths import workspace_lock
from raven.models.registry import ModelSettings, _load_model_settings
from raven.text import _sanitize
from raven.glyphs import _select_glyphs
from .control import _HOST
from .llama import LLAMA, _server_command  # noqa: F401  (_server_command: llama.cpp command, tests)
from .process import _attach_windows_job, _close_windows_job, _stop
from .runtime import Runtime


def _read_tail(log, limit: int = 4096) -> str:
    log.seek(0, os.SEEK_END)
    log.seek(max(0, log.tell() - limit))
    return log.read(limit).decode("utf-8", errors="replace").strip()


@contextmanager
def _managed_server_locked(lock, *, spinner: bool = False, settings: ModelSettings | None = None,
                           quiet: bool = False, cancel_event: threading.Event | None = None,
                           runtime: Runtime | None = None):
    runtime = runtime or LLAMA
    with socket.socket() as probe:
        probe.bind((_HOST, 0))
        port = probe.getsockname()[1]
    alias = "raven-" + secrets.token_hex(12)
    launch = runtime.launch(port, alias, settings)
    command, env, label, profile = launch.argv, launch.env, launch.label, launch.profile
    job: int | None = None
    child: subprocess.Popen | None = None
    with TemporaryFile() as log:
        use_spinner = spinner and sys.stderr.isatty() and os.getenv("TERM") != "dumb"
        clean_label = _sanitize(label).replace("\n", " ").replace("\t", " ")
        last_spinner_len = 0
        if not use_spinner and not quiet:
            print(f"Loading {runtime.process_name}...", file=sys.stderr, flush=True)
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
                    runtime.wait_ready(child, port, alias, on_tick=_draw_spinner, timeout=limit)
                else:
                    def check_cancel(_tick):
                        if cancel_event is not None and cancel_event.is_set():
                            raise KeyboardInterrupt
                    if cancel_event is None:
                        runtime.wait_ready(child, port, alias, timeout=limit)
                    else:
                        runtime.wait_ready(child, port, alias, on_tick=check_cancel, timeout=limit)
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
def managed_server(*, spinner: bool = False, runtime: Runtime | None = None):
    with workspace_lock() as lock:
        settings = _load_model_settings()
        with _managed_server_locked(lock, spinner=spinner, settings=settings, runtime=runtime) as server:
            yield server
