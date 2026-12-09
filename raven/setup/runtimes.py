"""Verify and acquire runtime binaries and runtime-specific model artifacts.

Everything is pinned (setup/assets.py), fetched over HTTPS, checked against SHA-256,
staged beside its destination and published only after verification. Existing files
are reused when their digests match and are never deleted: a mismatched Kapitsa
installation is kept as bin/kapitsa.previous-<time>. Interrupted downloads resume
from their .part files. Callers hold the workspace lock.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

from raven.engine.host import free_disk_bytes
from raven.errors import RavenError
from raven.paths import _LLAMA_DIR, _MODELS_DIR, _executable_path, local_path
from raven.models.registry import FAST_MODEL, find_artifact
from . import assets
from .archive import _extract_llama, _safe_extract_tar
from .download import _download, _format_bytes, _sha256_file

KAPITSA_DIR = Path("bin/kapitsa")
KAPITSA_HOME = _MODELS_DIR / "kapitsa"          # Kapitsa's own state (logs, plans), as before
_MANIFESTS = Path(".raven/runtime-manifests")
_HEADROOM = 512 * 2**20                           # free space kept beyond the download itself
_binary_cache: dict[tuple, bool] = {}


@dataclass(frozen=True)
class Need:
    """What activating a runtime for a model still requires."""
    runtime_bytes: int = 0      # runtime download (0: installed)
    artifact_bytes: int = 0     # model files still to download
    verify: bool = False        # present files must be hashed once before use
    unavailable: str = ""       # why the artifact cannot be acquired automatically

    @property
    def download_bytes(self) -> int:
        return self.runtime_bytes + self.artifact_bytes

    @property
    def ready(self) -> bool:
        return not (self.download_bytes or self.verify or self.unavailable)


def kapitsa_binary(root: Path | None = None) -> Path:
    return local_path(KAPITSA_DIR / "kapitsa", root)


def kapitsa_home(root: Path | None = None) -> Path:
    return local_path(KAPITSA_HOME, root)


def kapitsa_model_dir(root: Path | None = None) -> Path:
    return local_path(KAPITSA_HOME / "models" / assets.KAPITSA_MODEL_DIR, root)


def kapitsa_runtime_installed(root: Path | None = None) -> bool:
    """The pinned release binary, by digest (cached per size and modification time)."""
    path = kapitsa_binary(root)
    try:
        if path.is_symlink() or not path.is_file() or not os.access(path, os.X_OK):
            return False
        info = path.stat()
    except OSError:
        return False
    key = (str(path), info.st_size, info.st_mtime_ns)
    if key not in _binary_cache:
        _binary_cache[key] = (info.st_size == assets.KAPITSA_BINARY_SIZE
                              and _sha256_file(path) == assets.KAPITSA_BINARY_SHA256)
    return _binary_cache[key]


def _stamp_path(root: Path | None) -> Path:
    return local_path(_MANIFESTS / f"kapitsa-{assets.KAPITSA_MODEL_DIR}.json", root)


def _file_state(directory: Path) -> dict[str, list[int]] | None:
    state = {}
    for name, size, _ in assets.KAPITSA_MODEL_FILES:
        path = directory / name
        if path.is_symlink() or not path.is_file():
            return None
        info = path.stat()
        if info.st_size != size:
            return None
        state[name] = [info.st_size, info.st_mtime_ns]
    return state


def kapitsa_artifact_verified(root: Path | None = None) -> bool:
    """Every pinned file is unchanged since Raven last verified its SHA-256 (no rehashing)."""
    try:
        stamp = json.loads(_stamp_path(root).read_text(encoding="utf-8"))
        return (isinstance(stamp, dict) and stamp.get("repo") == assets.KAPITSA_MODEL_REPO
                and stamp.get("revision") == assets.KAPITSA_MODEL_REVISION
                and stamp.get("files") == _file_state(kapitsa_model_dir(root)))
    except (OSError, ValueError, RavenError):
        return False


def kapitsa_need(root: Path | None = None) -> Need:
    runtime = 0 if kapitsa_runtime_installed(root) else assets.KAPITSA_ASSET_SIZE
    if kapitsa_artifact_verified(root):
        return Need(runtime)
    directory = kapitsa_model_dir(root)
    missing = sum(size for name, size, _ in assets.KAPITSA_MODEL_FILES
                  if not ((directory / name).is_file() and (directory / name).stat().st_size == size))
    return Need(runtime, missing, verify=True)


def _check_disk(target: Path, needed: int) -> None:
    free = free_disk_bytes(target)
    if needed and free < needed + _HEADROOM:
        raise RavenError(f"Not enough disk space: {_format_bytes(needed)} to download, "
                         f"{_format_bytes(free)} free (keeping {_format_bytes(_HEADROOM)} spare).")


def _progress_bytes(progress, label: str, done: int, total: int):
    last = [0.0]

    def report(written: int) -> None:
        now = time.monotonic()
        if progress is not None and now - last[0] >= 0.25:
            last[0] = now
            got = done + written
            progress(f"Downloading {label}... {_format_bytes(got)} / {_format_bytes(total)}"
                     f" ({100 * got // max(1, total)}%)")
    return report


def _install_kapitsa_runtime(root, cancel_event, progress) -> None:
    bin_dir = local_path(Path("bin"), root)
    bin_dir.mkdir(parents=True, exist_ok=True)
    archive = bin_dir / assets.KAPITSA_ASSET
    try:
        _download(assets.KAPITSA_URL, archive, assets.KAPITSA_ASSET_SHA256, assets.KAPITSA_ASSET_SIZE,
                  label=assets.KAPITSA_ASSET, cancel_event=cancel_event, quiet=True,
                  on_bytes=_progress_bytes(progress, f"Kapitsa {assets.KAPITSA_VERSION}", 0,
                                           assets.KAPITSA_ASSET_SIZE))
        with tempfile.TemporaryDirectory(dir=bin_dir, prefix=".kapitsa-extract-") as tmp:
            _safe_extract_tar(archive, Path(tmp))
            found = [p for p in Path(tmp).rglob("kapitsa") if p.is_file() and not p.is_symlink()]
            if len(found) != 1 or _sha256_file(found[0]) != assets.KAPITSA_BINARY_SHA256:
                raise RavenError("The Kapitsa release did not contain the pinned kapitsa binary.")
            found[0].chmod(0o755)
            target = local_path(KAPITSA_DIR, root)
            kept = None
            if target.exists() or target.is_symlink():
                kept = bin_dir / f"kapitsa.previous-{time.strftime('%Y%m%d%H%M%S')}"
                target.rename(kept)
            try:
                shutil.move(str(found[0].parent), str(target))
            except BaseException:
                if kept is not None and not target.exists():
                    kept.rename(target)
                raise
            if kept is not None and progress is not None:
                progress(f"Kept the previous Kapitsa installation in bin/{kept.name}")
    finally:
        archive.unlink(missing_ok=True)


def _write_stamp(root, directory: Path) -> None:
    target = _stamp_path(root)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    doc = {"repo": assets.KAPITSA_MODEL_REPO, "revision": assets.KAPITSA_MODEL_REVISION,
           "files": _file_state(directory)}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, prefix=".stamp-",
                                         delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(doc, handle, indent=1)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _install_kapitsa_artifact(root, cancel_event, progress) -> None:
    final = kapitsa_model_dir(root)
    staging = final.parent / f".{final.name}.partial"
    fetch = []
    for name, size, digest in assets.KAPITSA_MODEL_FILES:
        path = final / name
        if path.is_file() and not path.is_symlink() and path.stat().st_size == size:
            if progress is not None:
                progress(f"Verifying {assets.KAPITSA_MODEL_DIR}/{name} (SHA-256)...")
            if _sha256_file(path, cancel_event=cancel_event) == digest:
                continue
        fetch.append((name, size, digest))
    total = sum(size for _, size, _ in fetch)
    partial = sum((staging / (n + ".part")).stat().st_size for n, _, _ in fetch
                  if (staging / (n + ".part")).is_file())
    _check_disk(final.parent, max(0, total - partial))
    done = 0
    for name, size, digest in fetch:
        staging.mkdir(parents=True, exist_ok=True)
        _download(assets.kapitsa_model_url(name), staging / name, digest, size, label=name,
                  cancel_event=cancel_event, quiet=True,
                  on_bytes=_progress_bytes(progress, "Qwen3.5-4B MLX 4-bit", done, total))
        done += size
    if fetch:
        final.mkdir(parents=True, exist_ok=True)
        for name, _, _ in fetch:
            os.replace(staging / name, final / name)
        shutil.rmtree(staging, ignore_errors=True)
    _write_stamp(root, final)


def install_kapitsa(root: Path | None = None, *, cancel_event=None, progress=None) -> None:
    """Make the pinned Kapitsa runtime and its Qwen3.5-4B artifact ready; reuse what is verified."""
    need = kapitsa_need(root)
    _check_disk(local_path(Path("."), root), need.download_bytes)
    if need.runtime_bytes:
        _install_kapitsa_runtime(root, cancel_event, progress)
    if need.artifact_bytes or need.verify:
        _install_kapitsa_artifact(root, cancel_event, progress)
    if not kapitsa_runtime_installed(root) or not kapitsa_artifact_verified(root):
        raise RavenError("Kapitsa installation could not be verified.")


def llama_need(model: str, root: Path | None = None) -> Need:
    executable = local_path(_executable_path(), root)
    runtime = 0
    if not (executable.is_file() and os.access(executable, os.X_OK)):
        runtime = assets.platform_asset()[2]
    try:
        find_artifact(model, root)
        return Need(runtime)
    except RavenError as error:
        if model == FAST_MODEL:
            return Need(runtime, assets.MODEL_SIZE)
        return Need(runtime, unavailable=str(error))


def install_llama(model: str, root: Path | None = None, *, cancel_event=None, progress=None) -> None:
    """The pinned llama.cpp build and, for Fast, its pinned GGUF; other GGUFs are never fetched."""
    need = llama_need(model, root)
    if need.unavailable:
        raise RavenError(need.unavailable)
    _check_disk(local_path(Path("."), root), need.download_bytes)
    if need.runtime_bytes:
        asset_name, sha, size, exe_name = assets.platform_asset()
        archive = local_path(Path("bin") / asset_name, root)
        try:
            _download(f"{assets.LLAMA_BASE_URL}/{asset_name}", archive, sha, size, label=asset_name,
                      cancel_event=cancel_event, quiet=True,
                      on_bytes=_progress_bytes(progress, f"llama.cpp {assets.LLAMA_TAG}", 0, size))
            _extract_llama(archive, local_path(_LLAMA_DIR, root), exe_name,
                           {"tag": assets.LLAMA_TAG, "asset": asset_name, "sha256": sha})
        finally:
            archive.unlink(missing_ok=True)
    if need.artifact_bytes:
        _download(assets.MODEL_URL, local_path(_MODELS_DIR / assets.MODEL_FILE, root), assets.MODEL_SHA256,
                  assets.MODEL_SIZE, label=assets.MODEL_FILE, cancel_event=cancel_event, quiet=True,
                  on_bytes=_progress_bytes(progress, assets.MODEL_FILE, 0, assets.MODEL_SIZE))
