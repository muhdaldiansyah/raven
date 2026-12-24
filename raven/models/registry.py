"""Local GGUF discovery and persistent model selection."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sys

from raven.errors import RavenError
from raven.paths import _MODELS_DIR, local_path, write_local_state
from raven.setup.assets import KAPITSA_FILES, MODEL_FILE as DEFAULT_MODEL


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


ADVANCED_MODEL = "Qwen4-35B-A3B-Ora-2.6bpw-00001-of-00002.gguf"  # optional, never automatic
# Chat templates a maintainer has read in full, by SHA-256 without a final newline.
# They test message roles and types, never message text, except for the </think> tag.
CHECKED_TEMPLATES = frozenset({
    KAPITSA_FILES["chat_template.jinja"][0],                             # Qwen3.5-4B, same text in its GGUF
    "32f281fe8dda4d01939d4e09d77804c507b5217f341525ec1b1e495638e9c64b",  # Qwen4-35B-A3B Ora
})
_PREFERENCE = (DEFAULT_MODEL, ADVANCED_MODEL)  # listing order
_SPLIT = re.compile(r"^(?P<stem>.+)-(?P<index>\d{5})-of-(?P<count>\d{5})\.gguf$", re.IGNORECASE)
_REASONING_MODES = ("off", "auto", "on")
_SPECULATIVE_MODES = ("off", "dflash")  # dflash: opt-in, see raven/engine/speculative.py
# auto: Kapitsa where it applies, else llama.cpp; an explicit runtime never falls back (raven/engine/server.py)
RUNTIMES = ("auto", "kapitsa", "llama.cpp")
_MODEL_CONFIG = Path(".raven/config.json")


def default_reasoning(model: str) -> str:
    return "on" if model == ADVANCED_MODEL else "off"


@dataclass(frozen=True)
class ModelSettings:
    model: str
    reasoning: str | None = None
    speculative: str = "off"
    runtime: str = "auto"

    def __post_init__(self):
        if (not isinstance(self.model, str) or not self.model
                or Path(self.model).name != self.model or self.model in (".", "..")
                or "/" in self.model or "\\" in self.model
                or not self.model.lower().endswith(".gguf")):
            raise RavenError("Invalid GGUF model filename.")
        if self.reasoning is None:
            object.__setattr__(self, "reasoning", default_reasoning(self.model))
        if self.reasoning not in _REASONING_MODES:
            raise RavenError("Invalid reasoning mode; use off, auto or on.")
        if self.speculative not in _SPECULATIVE_MODES:
            raise RavenError("Invalid speculative mode; use off or dflash.")
        if self.speculative != "off" and self.reasoning != "off":
            raise RavenError("DFlash speculative decoding requires reasoning off.")
        if self.runtime not in RUNTIMES:
            raise RavenError("Invalid runtime; use auto, kapitsa or llama.cpp.")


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
        name = f"{stem}-00001-of-{count:05d}.gguf"
        artifacts.append(ModelArtifact(name, tuple(shards[i] for i in sorted(shards)), count))
    return tuple(sorted(artifacts, key=lambda a: (
        _PREFERENCE.index(a.name) if a.name in _PREFERENCE else len(_PREFERENCE),
        a.name.casefold(), a.name)))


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
    raise RavenError(f"Model {model_name} is not available in models/.")


def automatic_choice(candidates: tuple[Path, ...]) -> Path | None:
    """The model used when there is no valid saved selection: Default when it is complete,
    else the first other model. Advanced is only ever selected explicitly."""
    for path in candidates:
        if path.name == DEFAULT_MODEL:
            return path
    return next((p for p in candidates if p.name != ADVANCED_MODEL), None)


def inspect_models(root: Path | None = None, *, model_name: str | None = None) -> Path | None:
    if model_name is None:
        return automatic_choice(list_models(root))
    return find_artifact(model_name, root).files[0]


def validate_artifact(artifact: ModelArtifact) -> None:
    for path in artifact.files:
        validate_gguf(path)


def _saved_settings(root: Path | None = None) -> ModelSettings | None:
    """The selection in .raven/config.json, None when nothing is saved; raises when it is invalid."""
    try:
        with local_path(_MODEL_CONFIG, root).open("rb") as handle:
            raw = handle.read(4097)
    except FileNotFoundError:
        return None
    if len(raw) > 4096:
        raise ValueError("configuration exceeds size limit")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("invalid configuration")
    model = data.get("model")
    if "reasoning" in data and data["reasoning"] is None:
        raise ValueError("invalid reasoning mode")
    return ModelSettings(model, data.get("reasoning"), data.get("speculative", "off"),
                         data.get("runtime", "auto"))


def _load_model_settings(root: Path | None = None) -> ModelSettings | None:
    """The saved selection when its model is complete, else the automatic choice for this session.
    The saved file is never rewritten here."""
    candidates = list_models(root)
    fallback = automatic_choice(candidates)
    try:
        settings = _saved_settings(root)
    except (OSError, ValueError, RavenError, TypeError):
        if fallback is not None:
            print(f"Model configuration unavailable; using {fallback.name}.", file=sys.stderr)
        settings = None
    else:
        if settings is not None and any(p.name == settings.model for p in candidates):
            return settings
        if settings is not None and fallback is not None:
            print(f"Saved model unavailable: {saved_model_problem(settings.model, root)} "
                  f"Using {fallback.name} for this session; the saved selection is kept.", file=sys.stderr)
    return ModelSettings(fallback.name) if fallback is not None else None


def saved_model_problem(model_name: str, root: Path | None = None) -> str:
    """Why a saved model cannot be selected: missing, incomplete or a secondary shard."""
    try:
        find_artifact(model_name, root)
    except RavenError as error:
        return str(error)
    return f"Model {model_name} is available."


def _save_model_settings(settings: ModelSettings, root: Path | None = None) -> None:
    data = {"model": settings.model, "reasoning": settings.reasoning}
    if settings.speculative != "off":
        data["speculative"] = settings.speculative
    if settings.runtime != "auto":  # older Raven ignores it and uses auto
        data["runtime"] = settings.runtime
    write_local_state(_MODEL_CONFIG, (json.dumps(data, indent=2) + "\n").encode(), root)
