"""Workspace-local dependency installation."""
from contextlib import suppress
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from raven.paths import _DOCUMENTS_DIR, _PYFLAKES_DIR, _PYFLAKES_VERSION, _ROOT, local_path, workspace_lock
from raven.tui.dependencies import _TUI_VERSION, _TUI_DIR

DOCUMENT_WHEELS = ("python-docx==1.2.0", "python-pptx==1.0.2", "XlsxWriter==3.3.6",
                   "lxml==6.2.1", "Pillow==13.0.0", "typing_extensions==4.16.0", "pypdf==7.4.0")
_DOCUMENT_PACKAGES = ("docx", "pptx", "xlsxwriter", "lxml", "PIL", "pypdf")


def _replace_directory(source: Path, target: Path) -> None:
    backup = target.parent / f".{target.name}.old-{os.getpid()}"
    if backup.exists():
        shutil.rmtree(backup)
    moved_old = False
    try:
        if target.exists():
            target.rename(backup)
            moved_old = True
        shutil.move(str(source), str(target))
    except BaseException:
        if moved_old and backup.exists() and not target.exists():
            with suppress(OSError):
                backup.rename(target)
        raise
    if moved_old and backup.exists():
        shutil.rmtree(backup, ignore_errors=True)


def _install_dependencies(root: Path = _ROOT) -> None:
    """Local wheels for the manual installer and CI."""
    with workspace_lock(root):
        _install_tui_locked(root)
        _install_pyflakes_optional(root)
        _install_documents_optional(root)


def documents_available() -> bool:
    target = local_path(_DOCUMENTS_DIR)
    return all((target / package / "__init__.py").is_file() for package in _DOCUMENT_PACKAGES)


def _install_documents_optional(root: Path) -> None:
    try:
        _install_local(root, DOCUMENT_WHEELS, _DOCUMENTS_DIR, _DOCUMENT_PACKAGES, "Office and PDF support")
    except (RuntimeError, OSError) as error:
        print(f"Office and PDF support not installed ({error}); text tools remain available.", file=sys.stderr)


def _install_tui_locked(root: Path) -> None:
    """Install the terminal UI into .raven/; the caller holds the workspace lock."""
    _install_local(root, (f"prompt_toolkit=={_TUI_VERSION}",), _TUI_DIR, ("prompt_toolkit", "wcwidth"), "terminal UI")


def _install_pyflakes_optional(root: Path) -> None:
    """Install the pinned Pyflakes into .raven/; a failure never fails setup (name checks report NOT_RUN).
    The caller holds the workspace lock."""
    try:
        _install_local(root, (f"pyflakes=={_PYFLAKES_VERSION}",), _PYFLAKES_DIR, ("pyflakes",), "Python name checks")
    except (RuntimeError, OSError) as error:
        print(f"Python name checks not installed ({error}); Raven runs without them.", file=sys.stderr, flush=True)


def _install_local(root: Path, requirements: tuple[str, ...], directory: Path, packages: tuple[str, ...], label: str) -> None:
    """One pinned wheel set from PyPI into its own .raven/ directory, replaced atomically."""
    target = local_path(directory, root)
    if all((target / package / "__init__.py").is_file() for package in packages):
        return
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="deps-") as staging:
        stage = Path(staging) / "pkg"
        stage.mkdir()
        print(f"Installing Raven {label}...", file=sys.stderr, flush=True)
        try:
            subprocess.run([
                sys.executable, "-m", "pip", "--isolated", "install", "--no-input",
                "--disable-pip-version-check", "--only-binary=:all:",
                "--index-url", "https://pypi.org/simple", "--target", str(stage), *requirements,
            ], check=True, timeout=120)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"Could not install {label}. Ensure Python pip is available and try again.") from error
        if not all((stage / package / "__init__.py").is_file() for package in packages):
            raise RuntimeError(f"{label[0].upper()}{label[1:]} installation is incomplete")
        _replace_directory(stage, target)
