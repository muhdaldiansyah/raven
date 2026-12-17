"""Owner-triggered peer networking setup. Never resolve or install a model here."""
import importlib.util
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from raven.errors import RavenError
from raven.paths import local_path
from .dependencies import _replace_directory

_TRANSPORT = Path(".raven/iroh-1.2.0")


def transport_available():
    # The previous setup scripts put a platform-specific py3-none wheel here.
    site = "Lib/site-packages" if os.name == "nt" else f"lib/python3.{sys.version_info.minor}/site-packages"
    for folder in (None, _TRANSPORT, Path(".raven/peers-env") / site):
        if folder:
            path = local_path(folder)
            if not (path / "iroh-1.2.0.dist-info").is_dir():
                continue
            sys.path.insert(0, str(path))
        try:
            if version("iroh") == "1.2.0" and importlib.util.find_spec("iroh"):
                return True
        except PackageNotFoundError:
            pass
        if folder:
            sys.path.pop(0)
    return False


def install_transport(cancel, progress):
    target = local_path(_TRANSPORT)
    requirements = Path(__file__).resolve().parents[1] / "peers/requirements.txt"
    progress("Installing verified networking components (Iroh 1.2.0)…")
    if cancel and cancel.is_set():
        raise KeyboardInterrupt
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="iroh-") as tmp:
        stage = Path(tmp) / "pkg"
        command = [sys.executable, "-I", "-m", "pip", "--isolated", "install", "--no-input",
                   "--disable-pip-version-check", "--only-binary=:all:", "--require-hashes", "--no-deps",
                   "--timeout", "12", "--retries", "2", "--index-url", "https://pypi.org/simple",
                   "--target", str(stage), "-r", str(requirements)]
        deadline = time.monotonic() + 120
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as proc:
            try:
                while proc.poll() is None:
                    if time.monotonic() > deadline:
                        raise RavenError("Networking installation timed out. Check connectivity and retry /online.")
                    try:
                        proc.wait(.2)
                    except subprocess.TimeoutExpired:
                        if cancel and cancel.is_set():
                            raise KeyboardInterrupt
            finally:
                if proc.poll() is None:
                    proc.kill()
        if proc.returncode or not (stage / "iroh/__init__.py").is_file():
            raise RavenError("Could not install verified Iroh 1.2.0. Check pip, internet access and platform "
                             "support (Apple Silicon, Windows x64 or Linux x64/ARM64). Retry /online.")
        if cancel and cancel.is_set():
            raise KeyboardInterrupt
        _replace_directory(stage, target)
    importlib.invalidate_caches()
    if not transport_available():
        raise RavenError("Iroh installation incomplete. Check Python and retry /online.")
