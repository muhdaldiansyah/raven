"""Local GGUF discovery and persistent model selection."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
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


DEFAULT_MODEL = "Qwen4-35B-A3B-AD-IQ2-PLE4-Mixed-v1-00001-of-00002.gguf"
FAST_MODEL = "Qwen3.5-4B-Q4_K_M.gguf"
_PREFERRED_MODEL = FAST_MODEL  # pinned installer model
_PREFERENCE = (DEFAULT_MODEL, FAST_MODEL)
_SPLIT = re.compile(r"^(?P<stem>.+)-(?P<index>\d{5})-of-(?P<count>\d{5})\.gguf$", re.IGNORECASE)
_REASONING_MODES = ("off", "auto", "on")
RUNTIME_IDS = ("llama.cpp", "kapitsa")
_MAX_RUNTIME_PREFERENCES = 16  # keeps config.json well under its 4 KiB read limit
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


@dataclass(frozen=True)
class ModelArtifact:
    """One logical model: a single GGUF or every shard of a -NNNNN-of-NNNNN split set."""
    name: str                 # selection name: the file or the first shard
    files: tuple[Path, ...]   # shards present, in order
    expected: int             # shard count implied by the file names

    @property
    def complete(self) -> bool:
        return len(self.files) == self.expected and self.files[0].name == self.name

    @property
    def size(self) -> int:
        return sum(p.stat().st_size for p in self.files)


def list_artifacts(root: Path | None = None) -> tuple[ModelArtifact, ...]:
    """All local models, incomplete split sets included so they can be reported."""
    directory = local_path(_MODELS_DIR, root)
    if not directory.is_dir():
        return ()
    paths = [p for p in directory.iterdir() if p.suffix.lower() == ".gguf"]
    for path in paths:
        local_path(path, root)
        if path.is_symlink():
            raise RavenError("GGUF symlinks are not supported; use a regular model file.")
    groups: dict[tuple[str, int], dict[int, Path]] = {}
    artifacts = []
    for path in paths:
        if not path.is_file():
            continue
        match = _SPLIT.match(path.name)
        if match is None:
            artifacts.append(ModelArtifact(path.name, (path,), 1))
            continue
        count, index = int(match["count"]), int(match["index"])
        if 1 <= index <= count:
            groups.setdefault((match["stem"], count), {})[index] = path
    for (stem, count), shards in groups.items():
        first = next(iter(shards.values())).name
        prefix = first[:len(stem)]
        name = f"{prefix}-{1:05d}-of-{count:05d}.gguf"
        present = tuple(shards[i] for i in range(1, count + 1) if i in shards)
        complete = len(present) == count and 1 in shards
        artifacts.append(ModelArtifact(name, present if complete else tuple(shards[i] for i in sorted(shards)),
                                       count))
    return tuple(sorted(artifacts, key=lambda a: (
        _PREFERENCE.index(a.name) if a.name in _PREFERENCE else len(_PREFERENCE),
        a.name.casefold(), a.name)))


def display_name(model: str) -> str:
    """The logical model's name, independent of any runtime artifact or quantization."""
    names = {DEFAULT_MODEL: "Qwen4-35B-A3B (Default)", FAST_MODEL: "Qwen3.5-4B (Fast)"}
    split = _SPLIT.match(model)
    return names.get(model, split["stem"] if split else Path(model).stem)


def list_models(root: Path | None = None) -> tuple[Path, ...]:
    """Selectable models: the primary file of every complete artifact."""
    return tuple(a.files[0] for a in list_artifacts(root) if a.complete)


def find_artifact(model_name: str, root: Path | None = None) -> ModelArtifact:
    for artifact in list_artifacts(root):
        if artifact.name == model_name:
            if not artifact.complete:
                raise RavenError(f"Model {model_name} is incomplete: {len(artifact.files)} of "
                                 f"{artifact.expected} GGUF shards are present in models/.")
            return artifact
        if any(p.name == model_name for p in artifact.files):
            raise RavenError(f"{model_name} is a secondary shard; select {artifact.name}.")
    raise RavenError("Selected GGUF model is not available in models/.")


def inspect_models(root: Path | None = None, *, model_name: str | None = None) -> Path | None:
    if model_name is None:
        candidates = list_models(root)
        return candidates[0] if candidates else None
    return find_artifact(model_name, root).files[0]


def validate_artifact(artifact: ModelArtifact) -> None:
    for path in artifact.files:
        validate_gguf(path)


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


def _load_runtime_preferences(root: Path | None = None) -> dict[str, str]:
    """Explicit per-model runtime choices; invalid entries are ignored, not fatal.

    Configurations written before runtimes existed have none, so every model follows the
    runtime policy until the user picks a runtime in /runtime.
    """
    try:
        with local_path(_MODEL_CONFIG, root).open("rb") as handle:
            raw = handle.read(4097)
        data = json.loads(raw) if len(raw) <= 4096 else None
    except (OSError, ValueError, RavenError):
        return {}
    prefs = data.get("runtimes") if isinstance(data, dict) else None
    if not isinstance(prefs, dict):
        return {}
    valid = {}
    for model, runtime in list(prefs.items())[:_MAX_RUNTIME_PREFERENCES]:
        try:
            ModelSettings(model)
        except (RavenError, TypeError):
            continue
        if runtime in RUNTIME_IDS:
            valid[model] = runtime
    return valid


def _save_model_settings(settings: ModelSettings, root: Path | None = None, *,
                         runtime: str | None = None) -> None:
    """Atomically save the selection; runtime records an explicit choice for this model.
    Other models' runtime choices are kept."""
    if runtime is not None and runtime not in RUNTIME_IDS:
        raise RavenError("Unknown inference runtime.")
    prefs = _load_runtime_preferences(root)
    if runtime is not None:
        prefs.pop(settings.model, None)
        prefs[settings.model] = runtime
        prefs = dict(list(prefs.items())[-_MAX_RUNTIME_PREFERENCES:])
    document = {"model": settings.model, "reasoning": settings.reasoning}
    if prefs:
        document["runtimes"] = prefs
    destination = local_path(_MODEL_CONFIG, root)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                                prefix=".model-config-", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(document, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
