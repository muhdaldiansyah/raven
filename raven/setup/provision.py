"""Install pinned runtimes and model files for first launch and manual setup."""
from pathlib import Path
import sys

from raven.paths import _LLAMA_DIR, _MODELS_DIR, _OPTIMIZED_DIR, _ROOT, _install_hint, local_path, workspace_lock
from raven.models.registry import inspect_models, validate_gguf
from raven.tui.dependencies import _TUI_VERSION, _TUI_DIR
from .archive import _extract_llama, _llama_installed
from .assets import (DRAFT_FILE, DRAFT_PATH, DRAFT_SHA256, DRAFT_SIZE, DRAFT_URL,
                     LLAMA_TAG, MODEL_FILE, MODEL_URL, MODEL_SHA256, MODEL_SIZE, OPTIMIZED_TAG,
                     optimized_asset, platform_asset, release_url, _normalize_platform)
from .dependencies import DOCUMENT_WHEELS
from .download import _download, _sha256_file, _format_bytes


def install(root: Path = _ROOT, *, dry_run: bool = False, force: bool = False,
            system: str | None = None, machine: str | None = None, dflash: bool = False) -> tuple[Path, Path]:
    asset_name, asset_sha, asset_size, exe_name = platform_asset(system, machine)
    asset_url = release_url(LLAMA_TAG, asset_name)
    llama_dir = local_path(_LLAMA_DIR, root)
    exe_path = llama_dir / exe_name
    model_path = local_path(_MODELS_DIR / MODEL_FILE, root)

    if dry_run:
        os_name, arch = _normalize_platform(system, machine)
        print(
            f"Platform:     {os_name}/{arch}\n"
            f"llama-server: {asset_url}\n"
            f"  sha256:     {asset_sha} ({_format_bytes(asset_size)})\n"
            f"  target:     {exe_path}\n"
            f"Model:        {MODEL_URL}\n"
            f"  sha256:     {MODEL_SHA256} ({_format_bytes(MODEL_SIZE)})\n"
            f"  target:     {model_path}\n"
            f"Terminal UI:  prompt_toolkit=={_TUI_VERSION}\n"
            f"  target:     {local_path(_TUI_DIR, root)}\n"
            f"Office/PDF:   {', '.join(DOCUMENT_WHEELS)} (optional)"
        )
        optimized = optimized_asset(system, machine)
        if optimized is not None:
            print(f"Optimized runtime (Default model only): {release_url(OPTIMIZED_TAG, optimized[0])}\n"
                  f"  sha256:     {optimized[1]} ({_format_bytes(optimized[2])})\n"
                  f"  target:     {local_path(_OPTIMIZED_DIR, root) / exe_name}")
        if dflash:
            print(f"DFlash draft (optional): {DRAFT_URL}\n"
                  f"  sha256:     {DRAFT_SHA256} ({_format_bytes(DRAFT_SIZE)})\n"
                  f"  target:     {local_path(DRAFT_PATH, root)}")
        return exe_path, model_path

    busy = "Raven is currently running or installing in this workspace. Stop it before running the installer."
    with workspace_lock(root, busy_message=busy):
        _install_archive(root, _LLAMA_DIR, LLAMA_TAG, (asset_name, asset_sha, asset_size), exe_name, force)
        install_optimized(root, exe_name, force=force, system=system, machine=machine)  # optional

        existing = inspect_models(root)
        if existing is None:
            install_default_model(root, force=force)
        elif existing.name == MODEL_FILE:
            if force:
                _download(MODEL_URL, model_path, MODEL_SHA256, MODEL_SIZE, label=MODEL_FILE, force=True)
                print(f"Reinstalled model: {model_path}", file=sys.stderr, flush=True)
            else:
                print(f"Verifying existing model: {existing}...", file=sys.stderr, flush=True)
                try:
                    validate_gguf(existing)
                    verified = existing.stat().st_size == MODEL_SIZE and _sha256_file(existing) == MODEL_SHA256
                except (RuntimeError, OSError):
                    verified = False
                if not verified:
                    raise RuntimeError(
                        f"Existing default model failed integrity check ({existing}). "
                        f"Run `{_install_hint()} --force` to re-download it."
                    )
                model_path = existing
                print(f"Already installed and verified: {model_path}", file=sys.stderr, flush=True)
        else:
            validate_gguf(existing)
            model_path = existing
            print(f"Using existing custom model: {model_path}", file=sys.stderr, flush=True)
        if dflash:
            _install_draft(root, force=force, system=system, machine=machine)

    return exe_path, model_path


def _install_archive(root: Path, directory: Path, tag: str, asset: tuple[str, str, int],
                     exe_name: str, force: bool, *, cancel_event=None, progress=None) -> Path:
    """Install one pinned runtime under the caller's workspace lock."""
    name, digest, size = asset
    target = local_path(directory, root)
    stamp = {"tag": tag, "asset": name, "sha256": digest}
    if not force and _llama_installed(target, exe_name, stamp):
        if not progress:
            print(f"Already installed: {target / exe_name} ({tag})", file=sys.stderr, flush=True)
        return target / exe_name
    archive = local_path(Path("bin") / name, root)
    archive.parent.mkdir(parents=True, exist_ok=True)
    try:
        if force or not archive.is_file() or archive.stat().st_size != size or (
                _sha256_file(archive, cancel_event=cancel_event) != digest):
            _download(release_url(tag, name), archive, digest, size, label=name, force=force,
                      cancel_event=cancel_event, progress=progress, quiet=bool(progress))
        if cancel_event and cancel_event.is_set():
            raise KeyboardInterrupt
        _extract_llama(archive, target, exe_name, stamp)
    finally:
        try:
            archive.unlink(missing_ok=True)
        except OSError as error:
            if directory != _OPTIMIZED_DIR:
                raise
            print(f"Could not remove {archive.name}: {error}", file=sys.stderr, flush=True)
    label = "optimized llama-server" if directory == _OPTIMIZED_DIR else "llama-server"
    if not progress:
        print(f"Installed {label}: {target / exe_name}", file=sys.stderr, flush=True)
    return target / exe_name


def install_runtime(root: Path, *, force=False, system=None, machine=None, **options) -> Path:
    name, digest, size, exe_name = platform_asset(system, machine)
    return _install_archive(root, _LLAMA_DIR, LLAMA_TAG, (name, digest, size), exe_name, force, **options)


def install_optimized(root: Path, exe_name: str, *, force=False, system=None, machine=None, **options) -> None:
    """Optional for Default. All models can still launch on the base runtime."""
    asset = optimized_asset(system, machine)
    if asset is None:
        return
    try:
        _install_archive(root, _OPTIMIZED_DIR, OPTIMIZED_TAG, asset, exe_name, force, **options)
    except (RuntimeError, OSError) as error:
        message = f"Optimized runtime not installed ({error}). Raven still runs on {LLAMA_TAG}."
        if progress := options.get("progress"):
            progress(message)
        else:
            print(message, file=sys.stderr, flush=True)


def install_default_model(root: Path, *, force: bool = False, cancel_event=None, progress=None) -> Path:
    """Download the pinned Default to a .part file, verify it and replace models/ atomically. An
    interrupted download resumes on the next attempt. The caller holds the workspace lock."""
    model_path = local_path(_MODELS_DIR / MODEL_FILE, root)
    _download(MODEL_URL, model_path, MODEL_SHA256, MODEL_SIZE, label=MODEL_FILE, force=force,
              cancel_event=cancel_event, progress=progress, quiet=bool(progress))
    if not progress:
        print(f"Installed model: {model_path}", file=sys.stderr, flush=True)
    return model_path


def _install_draft(root: Path, *, force: bool, system: str | None, machine: str | None) -> None:
    """Optional DFlash draft: pinned and verified; a failure never fails the installation."""
    if _normalize_platform(system, machine) != ("darwin", "arm64"):
        print("DFlash draft skipped: it is qualified only on Apple Silicon macOS.", file=sys.stderr, flush=True)
        return
    try:
        draft = local_path(DRAFT_PATH, root)  # containment is still enforced; a violation is reported
        if not force and draft.is_file() and draft.stat().st_size == DRAFT_SIZE and _sha256_file(draft) == DRAFT_SHA256:
            print(f"Already installed and verified: {draft}", file=sys.stderr, flush=True)
            return
        draft.unlink(missing_ok=True)  # absent, corrupt or forced: fetch the pinned file
        _download(DRAFT_URL, draft, DRAFT_SHA256, DRAFT_SIZE, label=DRAFT_FILE, force=force)
        print(f"Installed DFlash draft: {draft}", file=sys.stderr, flush=True)
    except (RuntimeError, OSError) as error:
        print(f"DFlash draft not installed ({error}); Raven still runs with conventional inference.",
              file=sys.stderr, flush=True)
