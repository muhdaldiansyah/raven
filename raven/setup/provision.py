"""Install pinned runtimes and model files for first launch and manual setup."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from raven.engine import kapitsa
from raven.paths import _LLAMA_DIR, _MODELS_DIR, _OPTIMIZED_DIR, _ROOT, _install_hint, local_path, workspace_lock
from raven.models.registry import inspect_models, validate_gguf
from raven.tui.dependencies import _TUI_VERSION, _TUI_DIR
from .archive import _extract_llama, _llama_installed
from .assets import (DRAFT_FILE, DRAFT_PATH, DRAFT_SHA256, DRAFT_SIZE, DRAFT_URL, KAPITSA_ASSET, KAPITSA_DIR,
                     KAPITSA_DOWNLOAD_SIZE, KAPITSA_DRAFT_DIR, KAPITSA_MODEL, KAPITSA_MODEL_DIR, KAPITSA_STORE,
                     KAPITSA_URL, KAPITSA_VERSION,
                     LLAMA_TAG, MODEL_FILE, MODEL_URL, MODEL_SHA256, MODEL_SIZE, OPTIMIZED_TAG,
                     optimized_asset, platform_asset, release_url, _normalize_platform)
from .dependencies import DOCUMENT_WHEELS
from .download import _download, _sha256_file, _format_bytes


def install(root: Path = _ROOT, *, dry_run: bool = False, force: bool = False,
            system: str | None = None, machine: str | None = None, dflash: bool = False,
            use_kapitsa: bool = True) -> tuple[Path, Path]:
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
        if use_kapitsa and kapitsa.supported_host(system, machine):
            print(f"Kapitsa (Default model on Apple Silicon): {KAPITSA_URL}\n"
                  f"  sha256:     {KAPITSA_ASSET[1]} ({_format_bytes(KAPITSA_ASSET[2])})\n"
                  f"  model:      `kapitsa pull {KAPITSA_MODEL}` ({_format_bytes(KAPITSA_DOWNLOAD_SIZE)}), "
                  f"then Raven's SHA-256 pins\n"
                  f"  target:     {local_path(KAPITSA_MODEL_DIR, root)}")
            if dflash:
                print(f"  keep DFlash draft (1.27 GB): {local_path(KAPITSA_DRAFT_DIR, root)}")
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
        if use_kapitsa and model_path.name == MODEL_FILE:
            install_kapitsa(root, force=force, system=system, machine=machine, dflash=dflash)

    return exe_path, model_path


def _install_archive(root: Path, directory: Path, tag: str, asset: tuple[str, str, int],
                     exe_name: str, force: bool, *, cancel_event=None, progress=None, url: str | None = None) -> Path:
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
            _download(url or release_url(tag, name), archive, digest, size, label=name, force=force,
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
    label = {_OPTIMIZED_DIR: "optimized llama-server", KAPITSA_DIR: "Kapitsa"}.get(directory, "llama-server")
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


def _pull_kapitsa(command: list[str], env: dict, store: Path, cancel_event, progress) -> None:
    """`kapitsa pull`, stopped by a cancel. The TUI cannot show Kapitsa's own progress, so it is told
    how much has reached the disk instead."""
    quiet = subprocess.DEVNULL if progress else None
    with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=quiet, stderr=quiet) as child:
        try:
            while child.poll() is None:
                if cancel_event is not None and cancel_event.wait(1.0):
                    raise KeyboardInterrupt
                if cancel_event is None:
                    time.sleep(1.0)
                if progress:
                    done = 0
                    try:
                        for path in store.rglob("*"):
                            done += path.lstat().st_size if path.is_file() and not path.is_symlink() else 0
                    except OSError:
                        pass  # renamed or removed while Kapitsa writes: this report is short
                    progress(f"Downloading the Kapitsa model... {_format_bytes(done)} / "
                             f"about {_format_bytes(KAPITSA_DOWNLOAD_SIZE)}")
        except BaseException:
            child.terminate()
            raise
    if child.returncode:
        raise subprocess.CalledProcessError(child.returncode, command[:2])


def install_kapitsa(root: Path, *, force: bool = False, system: str | None = None, machine: str | None = None,
                    dflash: bool = False, cancel_event=None, progress=None) -> None:
    """Optional: Kapitsa and its pinned model for the Default on Apple Silicon. `kapitsa pull` downloads
    and checks the model, Raven checks it again, and a failure never fails setup."""
    if not kapitsa.supported_host(system, machine):
        return
    say = progress or (lambda message: print(message, file=sys.stderr, flush=True))
    try:
        exe = _install_archive(root, KAPITSA_DIR, kapitsa.STAMP["tag"], KAPITSA_ASSET, kapitsa.EXECUTABLE, force,
                               url=KAPITSA_URL, cancel_event=cancel_event, progress=progress)
        draft = local_path(KAPITSA_MODEL_DIR, root) / KAPITSA_DRAFT_DIR.name
        if draft.is_symlink():
            raise RuntimeError("Refusing linked Kapitsa draft directory")
        keep_draft = dflash or draft.exists()
        if force or not kapitsa.model_verified(root) or (dflash and not kapitsa.draft_verified(root)):
            say(f"Downloading the Kapitsa Qwen3.5-4B model ({_format_bytes(KAPITSA_DOWNLOAD_SIZE)}); "
                "an interrupted download resumes...")
            store = local_path(KAPITSA_STORE, root)
            store.mkdir(parents=True, exist_ok=True)
            env = {"HOME": os.environ.get("HOME", ""), "PATH": "/usr/bin:/bin",
                   "TMPDIR": os.environ.get("TMPDIR", "/tmp"), "KAPITSA_HOME": str(store),
                   "KAPITSA_NO_AUTO_UPDATE": "1", "KAPITSA_NO_PROMPT": "1"}
            _pull_kapitsa([str(exe), "pull", KAPITSA_MODEL, *(["--force"] if force else [])], env, store,
                          cancel_event, progress)
            if not kapitsa.model_verified(root):
                raise RuntimeError("the downloaded model does not match Raven's SHA-256 pins")
            # pull bundles the drafter. A regular setup must not remove a prior opt-in.
            if not keep_draft:
                shutil.rmtree(draft, ignore_errors=True)
        say(f"Installed Kapitsa {KAPITSA_VERSION} and its model; the Default model runs on it.")
        if dflash:
            say("Verified Kapitsa DFlash draft." if kapitsa.draft_verified(root)
                else "Kapitsa DFlash draft failed SHA-256 verification. MTP remains available.")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        say(f"Kapitsa not installed ({error}). The Default model runs on llama.cpp.")
