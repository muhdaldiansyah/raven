"""Normalize pinned WhichLLM output. Estimates are not runtime qualification."""
from datetime import datetime
import json
import math
import re
import time
from unicodedata import category

from raven.chat.session import CONTEXT_SIZE

VERSION = "0.6.10"
SCHEMA_VERSION = 1
MAX_BYTES = 2 * 1024 * 1024
TOP = 30
FLOORS = {"any": 0, "usable": 8, "fast": 30}


class AdvisorError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise AdvisorError(message)


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, "Duplicate JSON key")
        obj[key] = value
    return obj


def _bad_constant(value):
    raise AdvisorError("Non-finite JSON number")


def strict_json(raw: bytes) -> dict:
    require(len(raw) <= MAX_BYTES, "Advisor JSON exceeds byte limit")
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                         parse_constant=_bad_constant)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise AdvisorError("Invalid advisor JSON") from exc
    require(isinstance(doc, dict), "Expected advisor JSON object")
    return doc


def _text(value, *, optional=False, limit=256):
    if optional and value is None:
        return None
    require(isinstance(value, str) and 0 < len(value) <= limit
            and not any(category(c).startswith("C") for c in value), "Invalid text field")
    return value


def _number(value, *, optional=False, low=0, high=None):
    if optional and value is None:
        return None
    require(type(value) in (float, int) and low <= value
            and (high is None or value <= high), "Invalid numeric field")
    try:
        require(math.isfinite(value), "Non-finite number")
    except OverflowError as exc:
        raise AdvisorError("Numeric field too large") from exc
    return value


def _integer(value, *, optional=False, low=0):
    if optional and value is None:
        return None
    require(type(value) is int and low <= value <= 2**63 - 1, "Invalid integer field")
    return value


def _boolean(value):
    require(type(value) is bool, "Invalid boolean field")
    return value


def _repo(value, *, optional=False):
    value = _text(value, optional=optional, limit=200)
    if value is not None:
        require(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value)
                and all(p not in (".", "..") for p in value.split("/"))
                and ".." not in value, "Invalid repository ID")
    return value


def _filename(value):
    value = _text(value, optional=True, limit=512)
    if value is not None:
        require(not any(c in value for c in ("\\", ":", "?", "#", "%"))
                and all(p not in ("", ".", "..") for p in value.split("/")),
                "Invalid artifact path")
    return value


def _timestamp(value):
    value = _text(value, limit=64)
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        require(stamp.tzinfo is not None, "Timestamp requires timezone")
    except ValueError as exc:
        raise AdvisorError("Invalid index timestamp") from exc
    return value


def _hardware(hw):
    require(isinstance(hw, dict), "Missing hardware")
    gpus = hw.get("gpus")
    require(isinstance(gpus, list) and len(gpus) <= 16, "Invalid GPU list")
    result = []
    for g in gpus:
        require(isinstance(g, dict), "Invalid GPU")
        result.append({
            "name": _text(g.get("name")),
            "vendor": _text(g.get("vendor")),
            "vram_bytes": _integer(g.get("vram_bytes"), optional=True),
            "usable_vram_bytes": _integer(g.get("usable_vram_bytes"), optional=True),
            "shared_memory": _boolean(g.get("shared_memory")),
        })
    return {
        "os": _text(hw.get("os")),
        "cpu": _text(hw.get("cpu")),
        "ram_bytes": _integer(hw.get("ram_bytes"), low=1),
        "ram_available_bytes": _integer(hw.get("ram_available_bytes"), optional=True),
        "ram_budget_bytes": _integer(hw.get("ram_budget_bytes"), optional=True),
        "disk_free_bytes": _integer(hw.get("disk_free_bytes"), optional=True),
        "gpus": result,
    }


def _index(data):
    require(isinstance(data, dict) and data.get("source") == "index",
            "Expected prebuilt index provenance")
    sources = data.get("benchmark_sources")
    require(isinstance(sources, list) and 0 < len(sources) <= 32,
            "Missing benchmark provenance")
    normalized = []
    for s in sources:
        require(isinstance(s, dict), "Invalid benchmark source")
        normalized.append({"name": _text(s.get("name")),
                           "version": _text(s.get("version"), optional=True),
                           "scores": _text(s.get("scores"), optional=True)})
    return {"source": "index", "built_at": _timestamp(data.get("built_at")),
            "benchmark_sources": normalized}


def _candidate(row, profile):
    require(isinstance(row, dict), "Invalid candidate")
    status = _text(row.get("benchmark_status"))
    source = _text(row.get("benchmark_source"))
    score = _number(row.get("quality_score"), optional=True, high=100)
    if status == "none" or source == "none":
        score = None
    speed = _number(row.get("estimated_tok_per_sec"), optional=True)
    require(not FLOORS[profile] or (speed is not None and speed >= FLOORS[profile]),
            "Candidate violates speed floor")
    span = row.get("speed_range_tok_per_sec")
    if span is not None:
        require(isinstance(span, list) and len(span) == 2, "Invalid speed range")
        span = [_number(x) for x in span]
        require(span[0] <= span[1], "Reversed speed range")
    filename = _filename(row.get("artifact_filename"))
    return {
        "model_id": _repo(row.get("model_id")),
        "artifact_repo_id": _repo(row.get("artifact_repo_id"), optional=True),
        "artifact_filename": filename,
        "quant_type": _text(row.get("quant_type"), optional=True, limit=40),
        "file_size_bytes": _integer(row.get("file_size_bytes"), optional=True, low=1),
        "vram_required_bytes": _integer(row.get("vram_required_bytes"), optional=True),
        "vram_available_bytes": _integer(row.get("vram_available_bytes"), optional=True),
        "estimated_tok_per_sec": speed,
        "speed_confidence": _text(row.get("speed_confidence"), optional=True),
        "speed_range_tok_per_sec": span,
        "quality_score": score,
        "benchmark_status": status,
        "benchmark_source": source,
        "benchmark_confidence": _number(row.get("benchmark_confidence"), high=1),
        "benchmark_basis": _text(row.get("benchmark_basis")),
        "fit_type": _text(row.get("fit_type")),
        "engine": _text(row.get("engine"), optional=True),
        "placement_kind": _text(row.get("placement_kind"), optional=True),
        "context_length": _integer(row.get("context_length"), optional=True, low=1),
        "max_context_tokens": _integer(row.get("max_context_tokens"), optional=True),
        "can_run": _boolean(row.get("can_run")),
        "uses_multi_gpu": _boolean(row.get("uses_multi_gpu")),
        "has_engine_pack": _boolean(row.get("has_engine_pack")),
        "needs_lookup": _boolean(row.get("needs_lookup")),
        "split_gguf": bool(filename and re.search(r"-\d{5}-of-\d{5}\.gguf$", filename, re.I)),
        "license": _text(row.get("license"), optional=True),
    }


def _provider_candidate(row, profile):
    require(isinstance(row, dict), "Invalid provider row")
    recipe = row.get("recipe")
    require(recipe is None or isinstance(recipe, dict), "Invalid recipe metadata")
    placement = row.get("placement")
    require(placement is None or isinstance(placement, dict), "Invalid placement")
    notes = (recipe or {}).get("notes", [])
    require(isinstance(notes, list) and all(isinstance(n, str) for n in notes),
            "Invalid recipe notes")
    # Never retain commands, local paths, or untrusted free-form notes.
    selected = dict(row)
    selected.update(
        placement_kind=(placement or {}).get("kind"),
        has_engine_pack=row.get("pack") is not None,
        needs_lookup=bool((recipe or {}).get("lookup_file"))
        or any("lookup table" in n.casefold() for n in notes),
    )
    return _candidate(selected, profile)


def normalize(raw: bytes, profile: str, *, now: float | None = None) -> dict:
    require(isinstance(profile, str) and profile in FLOORS, "Invalid profile")
    doc = strict_json(raw)
    rows = doc.get("models")
    require(isinstance(rows, list) and len(rows) <= TOP, "Invalid models list")
    hardware, data = _hardware(doc.get("hardware")), _index(doc.get("data"))
    candidates = []
    rejected = 0
    for row in rows:
        try:
            candidates.append(_provider_candidate(row, profile))
        except AdvisorError:
            rejected += 1
    require(not rows or bool(candidates), "All provider rows failed validation")
    return {
        "schema_version": SCHEMA_VERSION, "provider_version": VERSION,
        "context_length": CONTEXT_SIZE, "profile": profile,
        "retrieved_at": _number(time.time() if now is None else now),
        "hardware": hardware, "data": data, "models": candidates,
        "rejected_rows": rejected,
    }


def validate_snapshot(doc: dict, profile: str) -> dict:
    require(isinstance(profile, str) and profile in FLOORS and isinstance(doc, dict), "Invalid snapshot")
    require(type(doc.get("schema_version")) is int and doc["schema_version"] == SCHEMA_VERSION
            and doc.get("provider_version") == VERSION
            and doc.get("context_length") == CONTEXT_SIZE
            and doc.get("profile") == profile, "Incompatible advisor cache")
    rows = doc.get("models")
    require(isinstance(rows, list) and len(rows) <= TOP, "Invalid cached rows")
    rejected = _integer(doc.get("rejected_rows"))
    require(len(rows) + rejected <= TOP and (rows or not rejected), "Invalid cached counts")
    return {
        "schema_version": SCHEMA_VERSION, "provider_version": VERSION,
        "context_length": CONTEXT_SIZE, "profile": profile,
        "retrieved_at": _number(doc.get("retrieved_at")),
        "hardware": _hardware(doc.get("hardware")), "data": _index(doc.get("data")),
        "models": [_candidate(row, profile) for row in rows], "rejected_rows": rejected,
    }
