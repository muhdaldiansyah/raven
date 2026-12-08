"""Versioned, bounded local recommendation cache; failures retain old data."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time

from raven.errors import RavenError
from raven.paths import local_path
from .advisor import AdvisorError, FLOORS, MAX_BYTES, strict_json, validate_snapshot

CACHE_TTL_SECONDS = 7 * 24 * 3600


def _path(profile, root):
    if not isinstance(profile, str) or profile not in FLOORS:
        raise AdvisorError("Invalid advisor profile")
    return local_path(Path(".raven") / f"advisor-{profile}.json", root)


def save(snapshot: dict, root: Path | None = None) -> None:
    profile = snapshot.get("profile")
    clean = validate_snapshot(snapshot, profile)
    raw = (json.dumps(clean, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + "\n").encode()
    if len(raw) > MAX_BYTES:
        raise AdvisorError("Cache exceeds byte limit")
    target = _path(profile, root)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="wb", dir=target.parent, prefix=".advisor-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load(profile: str, root: Path | None = None, *, now: float | None = None,
         max_age: float = CACHE_TTL_SECONDS) -> dict | None:
    try:
        target = _path(profile, root)
        with target.open("rb") as handle:
            clean = validate_snapshot(strict_json(handle.read(MAX_BYTES + 1)), profile)
        age = (time.time() if now is None else now) - clean["retrieved_at"]
        if not -300 <= age <= max_age:
            return None
        return clean
    except (OSError, ValueError, RavenError):
        return None
