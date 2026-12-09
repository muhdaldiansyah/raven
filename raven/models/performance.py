"""Bounded local decode observations, separate from model estimates."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import platform
import statistics
import sys
from tempfile import NamedTemporaryFile
import time

from raven.errors import RavenError
from raven.paths import local_path
from raven.engine.profiles import resolve
from raven.setup.assets import LLAMA_TAG
from .registry import ModelSettings, find_artifact, inspect_models

SCHEMA = 1
STORE = Path(".raven/performance.json")
MAX_BYTES = 256 * 1024
MAX_KEYS = 64
MAX_SAMPLES = 20
IDENTITY_FIELDS = {"model", "size", "mtime_ns", "reasoning", "runtime", "context", "platform", "machine", "cpu"}
MIN_OUTPUT_TOKENS = 32
MIN_SAMPLES = 3
TTL = 30 * 24 * 3600


def _identity(settings, root=None, runtime=None):
    """Observations belong to one model artifact on one runtime build; switching either
    starts a separate series (a different runtime measures different weights)."""
    if runtime == "kapitsa":
        from raven.engine.kapitsa import PROFILE
        from raven.setup import assets, runtimes
        weights = runtimes.kapitsa_model_dir(root) / "model.safetensors"
        return {"model": settings.model, "size": sum(size for _, size, _ in assets.KAPITSA_MODEL_FILES),
                "mtime_ns": weights.stat().st_mtime_ns, "reasoning": settings.reasoning,
                "runtime": PROFILE.name, "context": PROFILE.context,
                "platform": sys.platform, "machine": platform.machine(), "cpu": platform.processor()}
    path = inspect_models(root, model_name=settings.model)
    artifact = find_artifact(path.name, root)
    profile = resolve(artifact)
    stat = path.stat()
    return {"model": settings.model, "size": artifact.size, "mtime_ns": stat.st_mtime_ns,
            "reasoning": settings.reasoning, "runtime": f"{LLAMA_TAG} {profile.name}",
            "context": profile.context,
            "platform": sys.platform, "machine": platform.machine(), "cpu": platform.processor()}


def _valid_identity(identity):
    if not isinstance(identity, dict) or set(identity) != IDENTITY_FIELDS:
        return False
    if any(type(identity[k]) is not int or identity[k] < 0 for k in ("size", "mtime_ns", "context")):
        return False
    if any(not isinstance(identity[k], str) or len(identity[k]) > 512
           for k in IDENTITY_FIELDS - {"size", "mtime_ns", "context"}):
        return False
    try:
        ModelSettings(identity["model"], identity["reasoning"])
    except RavenError:
        return False
    return True


def _valid_sample(sample, now):
    if not isinstance(sample, dict) or set(sample) != {"at", "tps", "tokens"}:
        return False
    at, tps, tokens = sample["at"], sample["tps"], sample["tokens"]
    return (type(at) in (int, float) and -300 <= now - at <= TTL
            and type(tps) in (int, float) and 0 < tps <= 100000
            and type(tokens) is int and MIN_OUTPUT_TOKENS <= tokens <= 4096)


def _load(root, now):
    try:
        path = local_path(STORE, root)
        with path.open("rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return []
        doc = json.loads(raw)
        if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
            return []
        rows = doc.get("rows")
        if not isinstance(rows, list) or len(rows) > MAX_KEYS:
            return []
        cleaned = []
        for row in rows:
            if not isinstance(row, dict) or not _valid_identity(row.get("identity")):
                continue
            samples = row.get("samples")
            if not isinstance(samples, list) or len(samples) > MAX_SAMPLES:
                continue
            samples = [s for s in samples if _valid_sample(s, now)]
            if samples:
                cleaned.append({"identity": row["identity"], "samples": samples})
        return cleaned
    except (OSError, ValueError, RavenError, RecursionError):
        return []


def _save(rows, root):
    target = local_path(STORE, root)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    raw = (json.dumps({"schema": SCHEMA, "rows": rows}, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")) + "\n").encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("Performance store exceeds byte limit")
    temporary = None
    try:
        with NamedTemporaryFile("wb", dir=target.parent, prefix=".performance-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class Observed:
    samples: int
    median_tps: float
    min_tps: float
    max_tps: float


def record(settings, reply, root=None, *, now=None, runtime=None):
    """Best effort, caller holds Raven workspace lock; never changes chat outcome."""
    if settings is None or reply.finish != "stop" or reply.searched or reply.inference_calls != 1:
        return False
    now = time.time() if now is None else now
    sample = {"at": now, "tps": reply.decode_tps, "tokens": reply.output_tokens}
    if not _valid_sample(sample, now):
        return False
    try:
        identity = _identity(settings, root, runtime)
        if not _valid_identity(identity):
            return False
        rows = _load(root, now)
        matching = [r for r in rows if r["identity"] == identity]
        samples = matching[-1]["samples"] if matching else []
        rows = [r for r in rows if r["identity"] != identity]
        rows.append({"identity": identity, "samples": (samples + [sample])[-MAX_SAMPLES:]})
        _save(rows[-MAX_KEYS:], root)
        return True
    except (OSError, ValueError, RavenError, RecursionError):
        return False


def observed(settings, root=None, *, now=None, runtime=None):
    try:
        identity = _identity(settings, root, runtime)
        rows = _load(root, time.time() if now is None else now)
        matching = [r for r in rows if r["identity"] == identity]
        if not matching or len(matching[-1]["samples"]) < MIN_SAMPLES:
            return None
        rates = [s["tps"] for s in matching[-1]["samples"]]
        return Observed(len(rates), statistics.median(rates), min(rates), max(rates))
    except (OSError, ValueError, RavenError, RecursionError):
        return None


def summary(settings, root=None, *, runtime=None):
    stats = observed(settings, root, runtime=runtime) if settings is not None else None
    if stats is None:
        return "Observed decode: insufficient samples"
    return f"Observed decode: {stats.median_tps:.1f} tok/s median (n={stats.samples})"
