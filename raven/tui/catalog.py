"""Offline browsing of estimated model recommendations."""
from dataclasses import dataclass
import platform
import shutil
import sys

from raven.errors import RavenError
from raven.paths import local_path
from raven.models import advisor_cache, advisor_provider, recommendation
from raven.models.registry import _PREFERRED_MODEL, list_models
from pathlib import Path

CATEGORIES = ("Default", "Fast", "Best Quality", "Custom")
DESCRIPTIONS = ("Pinned Qwen3.5-4B Q4_K_M", "Estimated 30+ tok/s",
                "Quality-ranked, estimated 8+ tok/s", "Installed GGUF files")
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
        return tuple(p for p in models if p.name == _PREFERRED_MODEL)
    if category == "Custom":
        return models
    raise ValueError("Not a local category")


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
