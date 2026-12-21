"""CLI for the fixed V13 protocol."""

import argparse
import runpy
import sys


COMMANDS = {
    "probe": "probe",
    "convert": "checkpoint",
    "validate": "validate",
    "capture": "capture",
    "intervene": "intervene",
    "compare-s0": "compare_s0",
    "substitute": "native_write",
    "train-smoke": "train",
    "mediation": "mediation",
    "report": "report",
}


def parser():
    parser = argparse.ArgumentParser(
        prog="run.py debug writesae", description="V13 L12 H8. Use the isolated CPU environment only for convert. Intervene runs reconstruction, erase, amplification, controls and persistence."
    )
    parser.add_argument("operation", choices=COMMANDS)
    parser.add_argument("run")
    return parser


def main():
    args = parser().parse_args()
    from pathlib import Path
    run = Path(args.run).resolve()
    if not run.is_relative_to(Path.cwd() / "runs") or run == Path.cwd() / "runs":
        raise ValueError("Choose a fresh experiment under runs/")
    sys.argv = [sys.argv[0], args.run]
    runpy.run_module(
        "raven.debugger.writesae." + COMMANDS[args.operation], run_name="__main__"
    )


if __name__ == "__main__":
    main()
