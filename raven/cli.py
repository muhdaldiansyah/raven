"""Validate CLI arguments before importing model, workspace or terminal code."""
import argparse
from pathlib import Path
import sys

from raven.chat import DEFAULT_MAX_TOKENS, MAX_OUTPUT


LAB = ("debug", "evaluate", "research")
OBSERVE = ("monitor", "sessions", "inspect", "diagnose", "replay", "report")


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print("Error: Raven requires Python 3.12 or later.", file=sys.stderr)
        return 1
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "voice":
        from raven.voice import launch
        return launch(argv[1:])
    if argv and argv[0] in OBSERVE:
        from raven.observability.__main__ import run
        return run(argv)
    if argv and argv[0] in LAB:
        from raven.lab import launch
        return launch(argv)
    parser = argparse.ArgumentParser(
        prog="run.py", description="Minimal local terminal AI chat",
        epilog="Commands (use COMMAND --help): " + ", ".join(OBSERVE + LAB + ("voice",))
               + ". Use -- before a literal command word as a prompt, e.g. run.py -- monitor.",
    )
    parser.add_argument("prompt", nargs="?", help="send one prompt or omit it for interactive chat")
    parser.add_argument(
        "--max-tokens", type=int, default=DEFAULT_MAX_TOKENS, metavar="N",
        help=f"maximum output tokens (1-{MAX_OUTPUT}, default {DEFAULT_MAX_TOKENS})",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--workspace", type=Path, default=None, metavar="DIR",
        help="grant standing reads and set the working directory to DIR",
    )
    mode.add_argument("--setup", action="store_true", help="offer full local AI and terminal setup before chat")
    mode.add_argument("--messaging-only", action="store_true", help="open chat without preparing local AI at startup")
    mode.add_argument("--csv", action="store_true",
                      help="answer a question about UTF-8 CSV from stdin and print JSON")
    mode.add_argument("--csv-calc", action="store_true",
                      help="require a calculation between columns, two grouping keys or a group filter on piped CSV")
    mode.add_argument("--edit", action="store_true",
                      help="revise UTF-8 text from stdin and print the complete result")
    args = parser.parse_args(argv)
    if args.setup and args.prompt is not None:
        parser.error("--setup does not accept a prompt")
    if args.messaging_only and args.prompt is not None:
        parser.error("--messaging-only does not accept a prompt")
    if not 1 <= args.max_tokens <= MAX_OUTPUT:
        parser.error(f"--max-tokens must be between 1 and {MAX_OUTPUT}")
    csv_input = args.csv or args.csv_calc
    if (csv_input or args.edit) and (not args.prompt or sys.stdin.isatty()):
        parser.error("--csv, --csv-calc and --edit require a prompt and piped input")

    from raven.app import run
    from raven import telemetry
    import os
    if os.environ.get("RAVEN_MONITOR", "").lower() != "off" and not args.setup and not args.messaging_only:
        telemetry.start()
    try:
        return run(args)
    finally:
        telemetry.stop()
