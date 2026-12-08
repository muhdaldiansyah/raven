"""Terminal UI dependency and interactive terminal detection."""
import os
from pathlib import Path
import sys

from raven.errors import RavenError
from raven.paths import local_path, _install_hint

_TUI_VERSION = "3.0.52"
_TUI_DIR = Path(".raven") / f"tui-{_TUI_VERSION}"


def _interactive_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty() and os.getenv("TERM") != "dumb"


def _load_tui() -> None:
    target = local_path(_TUI_DIR)
    if target.is_dir() and str(target) not in sys.path:
        sys.path.insert(0, str(target))
    try:
        import prompt_toolkit
        if prompt_toolkit.__version__ != _TUI_VERSION:
            raise ImportError("Unexpected prompt_toolkit version")
    except ImportError as error:
        raise RavenError(f"Terminal UI dependency is missing. Run {_install_hint()} first.") from error
