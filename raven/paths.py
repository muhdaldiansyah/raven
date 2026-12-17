"""Workspace containment, asset paths and exclusive workspace locking."""
from contextlib import contextmanager, suppress
import errno
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from .errors import RavenError

if os.name == "nt":
    import msvcrt
else:
    import fcntl

_ROOT = Path(__file__).resolve().parent.parent
_LLAMA_DIR = Path("bin/llama")
_OPTIMIZED_DIR = Path("bin/llama-b13368")  # see raven/engine/runtime.py
_MODELS_DIR = Path("models")
_RUNTIME_LOCK = "runtime.lock"
_PYFLAKES_VERSION = "3.4.0"  # optional name checks, see raven/agent/python_checks.py
_PYFLAKES_DIR = Path(".raven") / f"pyflakes-{_PYFLAKES_VERSION}"
# The document wheels include native extensions specific to the Python ABI.
_DOCUMENTS_DIR = Path(".raven") / f"documents-1-{sys.implementation.cache_tag}"


def _install_hint() -> str:
    return "python -m raven.setup.installer" if os.name == "nt" else "python3 -m raven.setup.installer"


def _setup_hint() -> str:
    """Setup and repair happen in an interactive `run.py`; raven.setup.installer stays the manual path."""
    return f"Run `{'python' if os.name == 'nt' else 'python3'} run.py` from an interactive terminal to set up Raven."


def _executable_path() -> Path:
    return _LLAMA_DIR / ("llama-server.exe" if os.name == "nt" else "llama-server")


def local_path(path: Path, root: Path | None = None) -> Path:
    base = (_ROOT if root is None else root).resolve()
    resolved = (base / path).resolve()
    if not resolved.is_relative_to(base):
        raise RavenError(f"Workspace asset points outside Raven ({path})")
    return resolved


@contextmanager
def workspace_lock(root: Path | None = None, *, busy_message: str | None = None):
    private = local_path(Path(".raven"), root)
    private.mkdir(mode=0o700, exist_ok=True)
    with open(private / _RUNTIME_LOCK, "a+b") as lock:
        locked = False
        if os.name == "nt":
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                locked = True
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EDEADLK):
                    raise
        else:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except BlockingIOError:
                pass
        if not locked:
            raise RavenError(busy_message or (
                "Another Raven session or installation is already running in this workspace. "
                "Close it and try again."
            ))
        try:
            yield lock
        finally:
            if os.name == "nt":
                with suppress(OSError):
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def write_local_state(path: Path, data: bytes, root: Path | None = None) -> None:
    """Publish installation state atomically while the caller holds the runtime lock."""
    target = local_path(path, root)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=target.parent, prefix=f".{target.stem}-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
