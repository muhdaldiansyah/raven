"""Install verified runtime and model assets and prepare local dependencies."""
import argparse
import os
from pathlib import Path
import sys

from raven.paths import _ROOT, local_path, workspace_lock
from raven.models.registry import inspect_models, validate_gguf
from raven.tui.dependencies import _TUI_VERSION, _TUI_DIR
from raven.tools.config import _SEARCH_VERSION, _SEARCH_DIR
from .assets import KAPITSA_MIN_MACOS, KAPITSA_VERSION, LLAMA_TAG, LLAMA_BASE_URL, MODEL_FILE, MODEL_URL, MODEL_SHA256, MODEL_SIZE, platform_asset, _normalize_platform
from .download import _download, _sha256_file, _format_bytes
from .archive import _extract_llama, _llama_installed
from .dependencies import _install_tui, _install_search
from .advisor_setup import prepare_advisor
from raven.models.advisor import VERSION as ADVISOR_VERSION


def install(root: Path = _ROOT, *, dry_run: bool = False, force: bool = False,
            system: str | None = None, machine: str | None = None) -> tuple[Path, Path]:
    asset_name, asset_sha, asset_size, exe_name = platform_asset(system, machine)
    asset_url = f"{LLAMA_BASE_URL}/{asset_name}"
    llama_dir = local_path(Path("bin/llama"), root)
    exe_path = llama_dir / exe_name
    model_path = local_path(Path("models") / MODEL_FILE, root)
    stamp = {"tag": LLAMA_TAG, "asset": asset_name, "sha256": asset_sha}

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
            f"Web search:   ddgs=={_SEARCH_VERSION}\n"
            f"  target:     {local_path(_SEARCH_DIR, root)}"
        )
        return exe_path, model_path

    busy = "Raven is currently running or installing in this workspace. Stop it before running install.py."
    with workspace_lock(root, busy_message=busy):
        if not force and _llama_installed(llama_dir, exe_name, stamp):
            print(f"Already installed: {exe_path} ({LLAMA_TAG})", file=sys.stderr, flush=True)
        else:
            archive_path = local_path(Path("bin") / asset_name, root)
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                _download(asset_url, archive_path, asset_sha, asset_size, label=asset_name, force=force)
                _extract_llama(archive_path, llama_dir, exe_name, stamp)
            finally:
                archive_path.unlink(missing_ok=True)
            print(f"Installed llama-server: {exe_path}", file=sys.stderr, flush=True)

        existing = inspect_models(root)
        if existing is None:
            _download(MODEL_URL, model_path, MODEL_SHA256, MODEL_SIZE, label=MODEL_FILE, force=force)
            print(f"Installed model: {model_path}", file=sys.stderr, flush=True)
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
                    hint = "python install.py" if os.name == "nt" else "python3 install.py"
                    raise RuntimeError(
                        f"Existing default model failed integrity check ({existing}). "
                        f"Run `{hint} --force` to re-download it."
                    )
                model_path = existing
                print(f"Already installed and verified: {model_path}", file=sys.stderr, flush=True)
        else:
            validate_gguf(existing)
            model_path = existing
            print(f"Using existing custom model: {model_path}", file=sys.stderr, flush=True)

    return exe_path, model_path


def _install_kapitsa() -> None:
    """Same pinned, verified acquisition as /runtime; it does not change the saved runtime."""
    from raven.engine.host import detect
    from raven.setup import runtimes
    host = detect()
    if host.os != "macos" or not host.apple_silicon or (host.os_version and host.os_version < KAPITSA_MIN_MACOS):
        raise RuntimeError("Kapitsa is released for Apple Silicon macOS 14 or later only.")
    busy = "Raven is currently running or installing in this workspace. Stop it before running install.py."
    with workspace_lock(busy_message=busy):
        runtimes.install_kapitsa(progress=lambda message: print(message, file=sys.stderr, flush=True))
    print(f"Kapitsa {KAPITSA_VERSION} and its Qwen3.5-4B MLX model are installed and verified. "
          "Select it with /runtime.", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print("install error: Raven requires Python 3.12 or later.", file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(
        prog="install.py",
        description="Download and verify llama-server and Qwen3.5-4B GGUF for Raven.",
    )
    parser.add_argument("--dry-run", action="store_true", help="show resolved downloads without writing files")
    parser.add_argument("--force", action="store_true", help="re-download and reinstall verified default assets")
    parser.add_argument("--run", action="store_true", help="start Raven immediately after installation")
    # Recommendation discovery is paused while the selector offers only Default, Fast and Custom.
    parser.add_argument("--advisor", action="store_true", help="also run optional WhichLLM model discovery")
    parser.add_argument("--skip-advisor", action="store_true", help=argparse.SUPPRESS)  # now the default
    parser.add_argument("--kapitsa", action="store_true",
                        help="also install the pinned Kapitsa runtime and its Qwen3.5-4B MLX model (Apple Silicon)")
    args = parser.parse_args(argv)
    try:
        install(dry_run=args.dry_run, force=args.force)
        if not args.dry_run:
            _install_tui()
            _install_search(force=args.force)
            if args.advisor and not args.skip_advisor:
                prepare_advisor(force=args.force)
            if args.kapitsa:
                _install_kapitsa()
    except (RuntimeError, OSError) as error:
        print(f"install error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInstallation cancelled.", file=sys.stderr)
        return 130
    if args.dry_run:
        enabled = args.advisor and not args.skip_advisor
        print(f"Model advisor: whichllm=={ADVISOR_VERSION} (optional; {'discovery at installation' if enabled else 'skipped'})")
        return 0
    if args.run:
        from raven.app import main as run_main
        return run_main([])
    print(f"Setup complete. Start Raven with: {'python run.py' if os.name == 'nt' else 'python3 run.py'}")
    return 0
