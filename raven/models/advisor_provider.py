"""Run the pinned advisor in its own environment, never model commands."""
from contextlib import suppress
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import threading
import time

from raven.chat.session import CONTEXT_SIZE
from raven.engine.process import _attach_windows_job, _close_windows_job
from raven.paths import local_path
from .advisor import AdvisorError, FLOORS, MAX_BYTES, TOP, VERSION, normalize, strict_json, _hardware

TIMEOUT_SECONDS = 45
ADVISOR_DIR = Path(".raven") / f"whichllm-{VERSION}"
_BOOTSTRAP = (
    "from importlib.metadata import version; import runpy; "
    f"assert version('whichllm') == {VERSION!r}, 'Wrong WhichLLM version'; "
    "runpy.run_module('whichllm', run_name='__main__')"
)


def provider_python(root=None):
    # Resolve the environment directory, not the interpreter symlink (venv uses one on Unix).
    folder = local_path(ADVISOR_DIR, root)
    return folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def command(profile, root=None):
    if profile not in FLOORS:
        raise AdvisorError("Invalid advisor profile")
    args = [str(provider_python(root)), "-I", "-B", "-c", _BOOTSTRAP,
            "--json", "--context-length", str(CONTEXT_SIZE), "--top", str(TOP),
            "--ram-budget", "available", "--speed", profile]
    # Current Raven Windows/Linux release assets are conservatively treated as CPU-only.
    if not (sys.platform == "darwin" and platform.machine().lower() == "arm64"):
        args.append("--cpu-only")
    return args


def _capture(args, env, timeout, limit=MAX_BYTES):
    options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
               else {"start_new_session": True})
    try:
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=env, close_fds=True,
                                bufsize=0, **options)
    except OSError as exc:
        raise AdvisorError("WhichLLM environment unavailable") from exc
    done, failed = threading.Event(), threading.Event()
    chunks = []
    job = None

    def read():
        count = 0
        try:
            while data := proc.stdout.read(8192):
                count += len(data)
                if count > limit:
                    failed.set()
                    return
                chunks.append(data)
        except OSError:
            failed.set()
        finally:
            done.set()

    reader = threading.Thread(target=read, daemon=True)
    deadline = time.monotonic() + timeout
    try:
        job = _attach_windows_job(proc)
        reader.start()
        while not (done.is_set() and proc.poll() is not None):
            if failed.is_set():
                raise AdvisorError("Advisor output exceeded limit or failed")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AdvisorError("Advisor timed out")
            time.sleep(min(0.02, remaining))
        if failed.is_set() or proc.returncode != 0:
            raise AdvisorError("WhichLLM process failed")
        return b"".join(chunks)
    finally:
        # Kill the isolated process group even if its leader exited while a child owns stdout.
        if os.name != "nt" and (proc.poll() is None or not done.is_set()):
            with suppress(OSError):
                os.killpg(proc.pid, signal.SIGKILL)
        _close_windows_job(job)
        if proc.poll() is None:
            with suppress(OSError):
                proc.kill()
        with suppress(OSError, subprocess.TimeoutExpired):
            proc.wait(timeout=2)
        if reader.ident is not None:
            reader.join(timeout=1)
        if proc.stdout is not None:
            with suppress(OSError):
                proc.stdout.close()


def _run_provider(args, root, timeout):
    if not Path(args[0]).is_file():
        raise AdvisorError("WhichLLM environment unavailable")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("HF_", "HUGGING_FACE_", "WHICHLLM_", "PYTHON"))}
    env["NO_COLOR"] = "1"
    env["XDG_CACHE_HOME"] = str(local_path(Path(".raven/whichllm-cache"), root))
    return _capture(args, env, timeout)


def discover(profile, root=None, *, timeout=TIMEOUT_SECONDS):
    return normalize(_run_provider(command(profile, root), root, timeout), profile)


def observe_hardware(root=None, *, timeout=20):
    base = command('any', root)
    args = base[:5] + ['hardware', '--json']
    if '--cpu-only' in base:
        args.append('--cpu-only')
    return _hardware(strict_json(_run_provider(args, root, timeout)).get('hardware'))
