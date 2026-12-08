"""Consent-gated Hugging Face model acquisition; caller owns workspace lock."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import shutil
from urllib.parse import quote, urlsplit
from urllib.request import Request

from raven.errors import RavenError
from raven.paths import local_path
from raven.setup.download import _OPENER, _download
from . import advisor, advisor_cache, advisor_provider, recommendation
from .gguf import screen

HF = "https://huggingface.co"


@dataclass(frozen=True)
class Artifact:
    repo: str
    filename: str
    revision: str
    sha256: str
    size: int

    def __post_init__(self):
        advisor._repo(self.repo)
        advisor._filename(self.filename)
        advisor._integer(self.size, low=1)
        if (not re.fullmatch(r"[a-f0-9]{40}", self.revision)
                or not re.fullmatch(r"[a-f0-9]{64}", self.sha256)
                or not self.filename.lower().endswith(".gguf")
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}\.gguf",
                                    self.filename.rsplit("/", 1)[-1], re.I)
                or re.search(r"-\d+-of-\d+\.gguf$", self.filename, re.I)):
            raise RavenError("Invalid artifact identity")

    @property
    def url(self):
        return f"{HF}/{self.repo}/resolve/{self.revision}/{quote(self.filename, safe='/')}"

    @property
    def local_name(self):
        stem = self.filename.rsplit("/", 1)[-1][:-5][:120]
        return f"{stem}-{self.sha256[:16]}.gguf"


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise KeyboardInterrupt


def _metadata(repo):
    url = f"{HF}/api/models/{repo}/revision/main?blobs=true"
    with _OPENER.open(Request(url, headers={"User-Agent": "raven-acquisition/1.0"}), timeout=20) as response:
        if urlsplit(response.geturl()).scheme != "https" or urlsplit(response.geturl()).hostname != "huggingface.co":
            raise RavenError("Unexpected model metadata endpoint")
        return advisor.strict_json(response.read(advisor.MAX_BYTES + 1))


def resolve_artifact(row, *, fetch=_metadata):
    repo = advisor._repo(row.get("artifact_repo_id"))
    filename = advisor._filename(row.get("artifact_filename"))
    size = advisor._integer(row.get("file_size_bytes"), low=1)
    if (not filename or not filename.lower().endswith(".gguf")
            or re.search(r"-\d+-of-\d+\.gguf$", filename, re.I)):
        raise RavenError("Expected a standalone GGUF artifact")
    doc = fetch(repo)
    if doc.get("private") is not False or doc.get("gated") is not False:
        raise RavenError("Only public ungated models are supported")
    if doc.get("id", doc.get("modelId")) != repo:
        raise RavenError("Repository identity mismatch")
    revision = doc.get("sha")
    if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise RavenError("Missing immutable repository revision")
    siblings = doc.get("siblings")
    if not isinstance(siblings, list):
        raise RavenError("Missing artifact metadata")
    matches = [f for f in siblings if isinstance(f, dict) and f.get("rfilename") == filename]
    if len(matches) != 1:
        raise RavenError("Artifact missing or ambiguous")
    entry = matches[0]
    lfs = entry.get("lfs")
    if not isinstance(lfs, dict):
        raise RavenError("Missing LFS integrity metadata")
    digest = lfs.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise RavenError("Missing artifact SHA-256")
    if type(entry.get("size")) is not int or type(lfs.get("size")) is not int or entry["size"] != size or lfs["size"] != size:
        raise RavenError("Artifact size changed; refresh recommendations before downloading")
    return Artifact(repo, filename, revision, digest, size)


def _hash(path, cancel):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while data := handle.read(1024**2):
            _check_cancel(cancel)
            digest.update(data)
    return digest.hexdigest()


def _safe_path(path, root):
    base = local_path(Path("."), root)
    # Reject symlinks even when they point within the workspace.
    cursor = base
    for part in path.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise RavenError("Acquisition paths must not be symlinks")
    return local_path(path, root)


def _verify(path, artifact, cancel):
    if not path.is_file() or path.stat().st_size != artifact.size or _hash(path, cancel) != artifact.sha256:
        raise RavenError("Existing artifact failed integrity check; no file was overwritten")
    _check_cancel(cancel)
    screen(path)


def acquire_file(artifact, root=None, *, cancel=None, progress=None, before_publish=None):
    """Stage verified bytes privately and publish with no overwrite."""
    destination = _safe_path(Path("models") / artifact.local_name, root)
    if destination.exists():
        _verify(destination, artifact, cancel)
        if before_publish:
            before_publish()
        _check_cancel(cancel)
        return destination
    staging = _safe_path(Path(".raven/acquisitions") / (artifact.sha256 + ".gguf"), root)
    part = _safe_path(Path(".raven/acquisitions") / (artifact.sha256 + ".gguf.part"), root)
    if staging.exists() and not staging.is_file():
        raise RavenError("Invalid staged artifact path")
    if staging.exists() and staging.stat().st_size != artifact.size:
        staging.unlink()
    if not staging.exists():
        remaining = artifact.size - min(artifact.size, part.stat().st_size if part.is_file() else 0)
        if shutil.disk_usage(local_path(Path("."), root)).free < remaining + recommendation.DISK_HEADROOM_BYTES:
            raise RavenError("Insufficient workspace disk space")
        _check_cancel(cancel)
        _download(artifact.url, staging, artifact.sha256, artifact.size,
                  label=artifact.local_name, cancel_event=cancel, progress=progress, quiet=True)
    if progress:
        progress("Verifying model...")
    try:
        _verify(staging, artifact, cancel)
    except RavenError:
        # A complete but invalid staged artifact must not poison future retries.
        # Never remove existing published models.
        staging.unlink(missing_ok=True)
        raise
    if before_publish:
        before_publish()
    _check_cancel(cancel)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Atomic no-overwrite publication on the same filesystem.
    try:
        os.link(staging, destination)
    except FileExistsError:
        _verify(destination, artifact, cancel)
    staging.unlink()
    return destination


def acquire_recommendation(rec, root=None, *, confirmed=False, cancel=None, progress=None):
    if confirmed is not True:
        raise RavenError("Explicit download confirmation required")
    if rec.category not in recommendation.PROFILE:
        raise RavenError("Unknown recommendation category")
    _check_cancel(cancel)
    profile = recommendation.PROFILE[rec.category]
    snapshot = advisor_cache.load(profile, root)
    if snapshot is None:
        raise RavenError("Recommendation expired; run install.py to refresh")
    mode = "cpu" if "--cpu-only" in advisor_provider.command(profile, root) else "metal"
    initial_disk = shutil.disk_usage(local_path(Path("."), root)).free

    def recheck():
        _check_cancel(cancel)
        current = advisor_provider.observe_hardware(root)
        # The hardware-only command lacks a RAM-budget flag. Current available
        # RAM is a conservative upper bound, tightened by the discovery snapshot.
        current["ram_budget_bytes"] = current["ram_available_bytes"]
        result = recommendation.select(snapshot, rec.category, runtime_mode=mode,
                                       current_hardware=current, disk_free_bytes=initial_disk)
        if not any(r.candidate == rec.candidate for r in result.recommendations):
            raise RavenError("Recommendation no longer passes current hardware checks")
        _check_cancel(cancel)

    if progress:
        progress("Checking model compatibility...")
    recheck()
    artifact = resolve_artifact(rec.candidate)
    _check_cancel(cancel)
    if progress:
        progress("Downloading model...")
    # Recheck after transfer, while the current server is still active. The
    # original disk budget is used here because the staging bytes already exist.
    return acquire_file(artifact, root, cancel=cancel, progress=progress, before_publish=recheck)
