"""Local GGUF discovery and persistent model selection."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from raven.errors import RavenError
from raven.paths import _MODELS_DIR, local_path


def validate_gguf(path: Path) -> None:
    if not path.is_file() or not os.access(path, os.R_OK):
        raise RavenError(f"Invalid or unreadable GGUF model ({path})")
    try:
        with path.open("rb") as handle:
            header = handle.read(24)
    except OSError as error:
        raise RavenError(f"Failed to read GGUF model ({path}): {error}") from error
    if len(header) < 24 or header[:4] != b"GGUF" or int.from_bytes(header[4:8], "little") not in (1, 2, 3):
        raise RavenError(f"Invalid or corrupted GGUF model ({path})")


_PREFERRED_MODEL = "Qwen3.5-4B-Q4_K_M.gguf"
_REASONING_MODES = ("off", "auto", "on")
_MODEL_CONFIG = Path(".raven/config.json")


@dataclass(frozen=True)
class ModelSettings:
    model: str
    reasoning: str = "off"

    def __post_init__(self):
        if (not isinstance(self.model, str) or not self.model
                or Path(self.model).name != self.model or self.model in (".", "..")
                or "/" in self.model or "\\" in self.model
                or not self.model.lower().endswith(".gguf")):
            raise RavenError("Invalid GGUF model filename.")
        if self.reasoning not in _REASONING_MODES:
            raise RavenError("Invalid reasoning mode; use off, auto or on.")


def list_models(root: Path | None = None) -> tuple[Path, ...]:
    directory = local_path(_MODELS_DIR, root)
    if not directory.is_dir():
        return ()
    candidates = sorted(
        (p for p in directory.iterdir() if p.suffix.lower() == ".gguf"),
        key=lambda p: (p.name != _PREFERRED_MODEL, p.name.casefold(), p.name),
    )
    for path in candidates:
        local_path(path, root)
        if path.is_symlink():
            raise RavenError("GGUF symlinks are not supported; use a regular model file.")
    return tuple(path for path in candidates if path.is_file())


def inspect_models(root: Path | None = None, *, model_name: str | None = None) -> Path | None:
    candidates = list_models(root)
    if model_name is None:
        return candidates[0] if candidates else None
    for path in candidates:
        if path.name == model_name:
            return path
    raise RavenError("Selected GGUF model is not available in models/.")


def _load_model_settings(root: Path | None = None) -> ModelSettings | None:
    candidates = list_models(root)
    if not candidates:
        return None
    path = local_path(_MODEL_CONFIG, root)
    try:
        with path.open("rb") as handle:
            raw = handle.read(4097)
        if len(raw) > 4096:
            raise ValueError("configuration exceeds size limit")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("invalid configuration")
        settings = ModelSettings(data.get("model"), data.get("reasoning", "off"))
        if any(p.name == settings.model for p in candidates):
            return settings
        raise ValueError("saved model is missing")
    except FileNotFoundError:
        pass
    except (OSError, ValueError, RavenError, TypeError):
        print("Model configuration unavailable; using the default local model.", file=sys.stderr)
    return ModelSettings(candidates[0].name)


def _save_model_settings(settings: ModelSettings, root: Path | None = None) -> None:
    destination = local_path(_MODEL_CONFIG, root)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                                prefix=".model-config-", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump({"model": settings.model, "reasoning": settings.reasoning}, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
