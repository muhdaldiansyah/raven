"""Workspace-local dependency installation."""
from contextlib import suppress
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from raven.paths import _ROOT, local_path, workspace_lock
from raven.tui.dependencies import _TUI_VERSION, _TUI_DIR
from raven.tools.config import _SEARCH_VERSION, _SEARCH_DIR


def _dist_version(target: Path, package_name: str) -> str | None:
    if not target.is_dir():
        return None
    wanted = package_name.lower().replace("-", "_")
    for dist in importlib.metadata.distributions(path=[str(target)]):
        name = (dist.metadata.get("Name") or "").lower().replace("-", "_")
        if name == wanted:
            return dist.version
    return None


def _search_stamp() -> dict[str, str]:
    return {
        "ddgs": _SEARCH_VERSION,
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
    }


def _search_installed(target: Path) -> bool:
    if not all((target / pkg / "__init__.py").is_file() for pkg in ("ddgs", "click", "lxml", "primp")):
        return False
    if _dist_version(target, "ddgs") != _SEARCH_VERSION:
        return False
    stamp_path = target / ".installed.json"
    if not stamp_path.is_file():
        return False
    try:
        return json.loads(stamp_path.read_text(encoding="utf-8")) == _search_stamp()
    except (OSError, ValueError):
        return False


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


def _install_search(root: Path = _ROOT, *, force: bool = False) -> None:
    with workspace_lock(root):
        target = local_path(_SEARCH_DIR, root)
        if not force and _search_installed(target):
            return
        with tempfile.TemporaryDirectory(dir=target.parent, prefix="search-") as staging:
            stage = Path(staging) / "pkg"
            stage.mkdir()
            print(f"Installing Raven web search (ddgs {_SEARCH_VERSION})...", file=sys.stderr, flush=True)
            try:
                subprocess.run([
                    sys.executable, "-m", "pip", "--isolated", "install", "--no-input",
                    "--disable-pip-version-check", "--only-binary=:all:",
                    "--index-url", "https://pypi.org/simple", "--target", str(stage),
                    f"ddgs=={_SEARCH_VERSION}",
                ], check=True, timeout=180)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                raise RuntimeError(
                    "Could not install web search dependency (ddgs). "
                    "Ensure Python pip is available and retry install.py."
                ) from error
            if not all((stage / pkg / "__init__.py").is_file() for pkg in ("ddgs", "click", "lxml", "primp")):
                raise RuntimeError("Web search installation is incomplete")
            installed_ver = _dist_version(stage, "ddgs")
            if installed_ver != _SEARCH_VERSION:
                raise RuntimeError(
                    f"Web search version mismatch: expected {_SEARCH_VERSION}, got {installed_ver or 'unknown'}"
                )
            (stage / ".installed.json").write_text(json.dumps(_search_stamp(), indent=2) + "\n", encoding="utf-8")
            _replace_directory(stage, target)
