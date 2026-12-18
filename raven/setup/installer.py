"""Manual setup command and optional handoff to interactive Raven."""
import argparse
import os
import sys

from .dependencies import _install_dependencies
from .provision import install


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print("install error: Raven requires Python 3.12 or later.", file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(
        prog="python3 -m raven.setup.installer",
        description="Download and verify llama-server and Qwen3.5-4B GGUF for Raven.",
    )
    parser.add_argument("--dry-run", action="store_true", help="show resolved downloads without writing files")
    parser.add_argument("--force", action="store_true", help="re-download and reinstall verified default assets")
    parser.add_argument("--dflash", action="store_true",
                        help="install DFlash on Apple Silicon (381 MB for llama.cpp, plus 1.27 GB with Kapitsa)")
    parser.add_argument("--no-kapitsa", action="store_true",
                        help="skip Kapitsa and its model (Apple Silicon, macOS 14+, ~4.6 GB), which run the Default model")
    parser.add_argument("--run", action="store_true", help="start Raven immediately after installation")
    args = parser.parse_args(argv)
    try:
        install(dry_run=args.dry_run, force=args.force, dflash=args.dflash, use_kapitsa=not args.no_kapitsa)
        if not args.dry_run:
            _install_dependencies()
    except (RuntimeError, OSError) as error:
        print(f"install error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInstallation cancelled.", file=sys.stderr)
        return 130
    if args.dry_run:
        return 0
    if args.run:
        from raven.cli import main as run_main
        return run_main([])
    print(f"Setup complete. Start Raven with: {'python run.py' if os.name == 'nt' else 'python3 run.py'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
