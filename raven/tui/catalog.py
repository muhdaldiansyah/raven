"""Model categories: Default, Advanced and Custom; offline recommendation browsing is paused."""
from dataclasses import dataclass
import platform
import shutil
import sys

from raven.errors import RavenError
from raven.paths import _install_hint, local_path
from raven.models import advisor_cache, advisor_provider, recommendation
from raven.models.registry import ADVANCED_MODEL, DEFAULT_MODEL, list_artifacts, list_models
from pathlib import Path

CATEGORIES = ("Default", "Advanced", "Custom")
DESCRIPTIONS = ("Everyday intelligence", "More demanding tasks", "Your own GGUF models")
# Recommendation categories browsed from the WhichLLM cache. Empty while paused;
# browse() and the confirmation/acquisition flow remain intact.
RECOMMENDATIONS: tuple[str, ...] = ()
PENDING = "Estimated candidate; confirmation and verification required."
EMPTY = "No eligible cached recommendations. Run install.py to refresh."


@dataclass
class Browse:
    category: str
    rows: tuple = ()
    index: int = 0
    expanded: bool = False

    @property
    def visible(self):
        return self.rows if self.expanded else self.rows[:3]

    @property
    def has_more(self):
        return not self.expanded and len(self.rows) > 3

    @property
    def count(self):
        return len(self.visible) + int(self.has_more)

    def move(self, delta):
        if self.count:
            self.index = (self.index + delta) % self.count

    @property
    def selected(self):
        return self.visible[self.index] if self.index < len(self.visible) else None

    def enter(self):
        if not self.count:
            return EMPTY
        if self.has_more and self.index == len(self.visible):
            self.expanded = True
            return None
        return PENDING


def local_choices(category, root=None):
    models = list_models(root)
    if category == "Default":
        return tuple(p for p in models if p.name == DEFAULT_MODEL)
    if category == "Advanced":
        return tuple(p for p in models if p.name == ADVANCED_MODEL)
    if category == "Custom":
        return models
    raise ValueError("Not a local category")


def unavailable(category, root=None) -> str:
    """Why a local category is empty: missing, incomplete or no models."""
    name = {"Default": DEFAULT_MODEL, "Advanced": ADVANCED_MODEL}.get(category)
    if name is None:
        return "No complete GGUF models in models/."
    for artifact in list_artifacts(root):
        if artifact.name == name and not artifact.complete:
            return (f"{name} is incomplete: {len(artifact.files)} of {artifact.expected} "
                    "shards present.")
    if category == "Advanced":
        return (f"{name} is not installed. Advanced is optional and never downloaded by Raven; "
                "place all its GGUF shards in models/ to use it.")
    return f"{name} is not installed in models/. Run `{_install_hint()}` to install it."


def incomplete(root=None) -> tuple[str, ...]:
    """Split models that cannot be loaded because shards are missing."""
    return tuple(f"{a.name} ({len(a.files)}/{a.expected} shards)"
                 for a in list_artifacts(root) if not a.complete)


def browse(category, root=None):
    key = {"Fast": recommendation.FAST, "Best Quality": recommendation.BEST_QUALITY}[category]
    try:
        snapshot = advisor_cache.load(recommendation.PROFILE[key], root)
        if snapshot is not None:
            mode = "metal" if sys.platform == "darwin" and platform.machine().lower() == "arm64" else "cpu"
            expected_os = {"win32": "windows", "darwin": "darwin", "linux": "linux"}.get(sys.platform)
            if snapshot["hardware"]["os"] == expected_os:
                try:
                    # Fresh observation on every open: the list must match
                    # what the acquisition recheck will accept.
                    current = advisor_provider.observe_hardware(root)
                    # The hardware-only command lacks a RAM-budget flag. Current
                    # available RAM is a conservative upper bound.
                    current["ram_budget_bytes"] = current["ram_available_bytes"]
                except (OSError, ValueError, RavenError):
                    # Provider unavailable (offline): fall back to the snapshot
                    # budget. The acquisition recheck still guards downloads.
                    current = None
                result = recommendation.select(snapshot, key, runtime_mode=mode,
                    current_hardware=current,
                    disk_free_bytes=shutil.disk_usage(local_path(Path("."), root)).free)
                return Browse(category, result.recommendations)
    except (OSError, ValueError, RavenError):
        pass
    return Browse(category)


def candidate_label(rec):
    row = rec.candidate
    quality = "?" if row["quality_score"] is None else f'{row["quality_score"]:.1f}'
    return (f'{row["model_id"]} {row["quant_type"]} | ~{row["estimated_tok_per_sec"]:.1f} tok/s'
            f' | Q {quality} | {row["file_size_bytes"]/1e9:.2f} GB')
