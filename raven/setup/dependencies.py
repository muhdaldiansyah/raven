"""Workspace-local dependency installation."""
from contextlib import suppress
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from raven.paths import _ROOT, local_path, workspace_lock
from raven.tui.dependencies import _TUI_VERSION, _TUI_DIR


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


def _install_tui(root: Path = _ROOT) -> None:
    with workspace_lock(root):
        target = local_path(_TUI_DIR, root)
        if all((target / package / "__init__.py").is_file() for package in ("prompt_toolkit", "wcwidth")):
            return
        with tempfile.TemporaryDirectory(dir=target.parent, prefix="tui-") as staging:
            stage = Path(staging) / "pkg"
            stage.mkdir()
            print("Installing Raven terminal UI...", file=sys.stderr, flush=True)
            try:
                subprocess.run([
                    sys.executable, "-m", "pip", "--isolated", "install", "--no-input",
                    "--disable-pip-version-check", "--only-binary=:all:",
                    "--index-url", "https://pypi.org/simple", "--target", str(stage),
                    f"prompt_toolkit=={_TUI_VERSION}",
                ], check=True, timeout=120)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                raise RuntimeError("Could not install terminal UI. Ensure Python pip is available and retry install.py.") from error
            if not all((stage / package / "__init__.py").is_file() for package in ("prompt_toolkit", "wcwidth")):
                raise RuntimeError("Terminal UI installation is incomplete")
            _replace_directory(stage, target)
