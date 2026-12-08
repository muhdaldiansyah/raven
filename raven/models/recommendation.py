"""Conservative recommendation policy; no artifact or runtime is qualified here."""
from dataclasses import dataclass
import re

from raven.chat.session import CONTEXT_SIZE
from .advisor import AdvisorError, validate_snapshot, _hardware

FAST = "fast"
BEST_QUALITY = "best_quality"
MAX_RECOMMENDATIONS = 10
VISIBLE_RECOMMENDATIONS = 3
DISK_HEADROOM_BYTES = 512 * 1024**2
MIN_SPEED = {FAST: 30, BEST_QUALITY: 8}
PROFILE = {FAST: "fast", BEST_QUALITY: "usable"}


@dataclass(frozen=True)
class Recommendation:
    candidate: dict
    category: str
    status: str = "estimated"
    verification_required: bool = True


@dataclass(frozen=True)
class Selection:
    recommendations: tuple[Recommendation, ...]
    rejected: tuple[tuple[str, str], ...]
    hardware_status: str

    @property
    def visible(self):
        return self.recommendations[:VISIBLE_RECOMMENDATIONS]


def hardware_identity(hw: dict) -> tuple:
    """Compare stable reported hardware, not transient availability or host names."""
    hw = _hardware(hw)
    gpus = tuple(sorted((g["vendor"].casefold(), g["name"].casefold(),
                         g["vram_bytes"] or 0, g["shared_memory"]) for g in hw["gpus"]))
    return hw["os"].casefold(), hw["cpu"].casefold(), hw["ram_bytes"], gpus


def _memory_budget(hw, row):
    """WhichLLM's vram_required_bytes is total estimated memory, even on CPU."""
    amounts = [hw["ram_bytes"], hw["ram_available_bytes"], hw["ram_budget_bytes"]]
    if any(n is None or n <= 0 for n in amounts):
        return None
    if row["fit_type"] == "full_gpu":
        # Only the currently supported Apple Silicon Metal recommendation path.
        # Unified memory is shared; never add RAM and VRAM.
        gpus = hw["gpus"]
        if len(gpus) != 1 or gpus[0]["vendor"].casefold() != "apple" or not gpus[0]["shared_memory"]:
            return None
        amounts += [gpus[0]["usable_vram_bytes"], row["vram_available_bytes"]]
        if any(n is None or n <= 0 for n in amounts):
            return None
    return min(amounts)


def _reject(row, hw, category, runtime_mode, disk_free_bytes):
    if not row["can_run"]:
        return "provider_not_runnable"
    if row["engine"] != "llama.cpp":
        return "unsupported_engine"
    if row["uses_multi_gpu"] or row["has_engine_pack"] or row["needs_lookup"]:
        return "unsupported_runtime_requirements"
    name = row["artifact_filename"]
    if not row["artifact_repo_id"] or not name or not name.lower().endswith(".gguf") or not row["quant_type"]:
        return "missing_gguf_artifact"
    if row["split_gguf"] or re.search(r"-\d+-of-\d+\.gguf$", name, re.I):
        return "split_gguf"
    # The remote artifact may be nested, but the local basename must be portable.
    basename = name.rsplit("/", 1)[-1]
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}\.gguf", basename, re.I)
            or basename.split(".")[0].upper() in
            {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}):
        return "unsafe_local_filename"
    if runtime_mode == "cpu":
        if row["fit_type"] != "cpu_only" or row["placement_kind"] != "cpu":
            return "unsupported_placement"
    elif runtime_mode == "metal":
        if hw["os"] != "darwin" or row["fit_type"] != "full_gpu" or row["placement_kind"] != "gpu":
            return "unsupported_placement"
    else:
        return "unsupported_runtime"
    # No inferred context support: both provider limits must be known and sufficient.
    if any(row[key] is None or row[key] < CONTEXT_SIZE
           for key in ("context_length", "max_context_tokens")):
        return "insufficient_or_unknown_context"
    required, size = row["vram_required_bytes"], row["file_size_bytes"]
    budget = _memory_budget(hw, row)
    if (required is None or size is None or required < size
            or budget is None or required > budget):
        return "insufficient_or_unknown_memory"
    if disk_free_bytes is None or size + DISK_HEADROOM_BYTES > disk_free_bytes:
        return "insufficient_or_unknown_disk"
    speed = row["estimated_tok_per_sec"]
    if speed is None or speed < MIN_SPEED[category]:
        return "below_speed_floor"
    if category == BEST_QUALITY and (
        row["quality_score"] is None
        or row["benchmark_status"] not in ("direct", "estimated")
        or row["benchmark_source"] not in ("direct", "variant", "base_model", "line_interp")
        or row["benchmark_confidence"] <= 0
        or row["benchmark_basis"] != "general"
    ):
        return "insufficient_quality_evidence"
    return None


def _ranking_key(row, category):
    speed = row["estimated_tok_per_sec"]
    quality = row["quality_score"] if row["quality_score"] is not None else -1
    confidence = row["benchmark_confidence"]
    speed_conf = {"high": 2, "medium": 1, "low": 0}.get(row["speed_confidence"], -1)
    primary = (-speed, -speed_conf, -quality, -confidence) if category == FAST else (
        -quality, -confidence, -speed, -speed_conf)
    return (*primary, row["file_size_bytes"], row["model_id"].casefold(),
            row["artifact_repo_id"], row["artifact_filename"])


def select(snapshot: dict, category: str, *, runtime_mode: str,
           current_hardware: dict | None = None, disk_free_bytes: int | None = None) -> Selection:
    """Screen a single profile. Snapshot-only lists are explicitly provisional.

    A live hardware observation can tighten but never loosen the snapshot budget.
    Disk free must be measured at the Raven workspace by the caller.
    """
    if not isinstance(category, str) or category not in PROFILE:
        raise AdvisorError("Invalid recommendation category")
    doc = validate_snapshot(snapshot, PROFILE[category])
    hw = doc["hardware"]
    status = "snapshot_only"
    if current_hardware is not None:
        current = _hardware(current_hardware)
        if hardware_identity(hw) != hardware_identity(current):
            return Selection((), (), "hardware_changed")
        status = "identity_matched"
        # Take lower values from both observations. Unknown availability fails closed.
        for field in ("ram_available_bytes", "ram_budget_bytes"):
            a, b = hw[field], current[field]
            hw[field] = min(a, b) if a is not None and b is not None else None
        if len(hw["gpus"]) == len(current["gpus"]) == 1:
            a, b = hw["gpus"][0]["usable_vram_bytes"], current["gpus"][0]["usable_vram_bytes"]
            hw["gpus"][0]["usable_vram_bytes"] = min(a, b) if a is not None and b is not None else None
    if type(disk_free_bytes) is not int or disk_free_bytes < 0:
        disk_free_bytes = None
    eligible, rejected = [], []
    for row in doc["models"]:
        reason = _reject(row, hw, category, runtime_mode, disk_free_bytes)
        if reason:
            rejected.append((row["model_id"], reason))
        else:
            eligible.append(row)
    ranked = sorted(eligible, key=lambda row: _ranking_key(row, category))
    selected, models, artifacts = [], set(), set()
    for row in ranked:
        model = row["model_id"].casefold()
        artifact = (row["artifact_repo_id"].casefold(), row["artifact_filename"])
        if model in models or artifact in artifacts:
            rejected.append((row["model_id"], "duplicate_candidate"))
            continue
        models.add(model)
        artifacts.add(artifact)
        if len(selected) < MAX_RECOMMENDATIONS:
            selected.append(Recommendation(row, category))
    return Selection(tuple(selected), tuple(rejected), status)
