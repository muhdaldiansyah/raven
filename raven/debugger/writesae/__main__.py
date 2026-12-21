"""CLI for the fixed V13 protocol."""

import argparse
import runpy
import sys


def main():
    commands = {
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
    parser = argparse.ArgumentParser(
        description="V13 L12 H8. Use the isolated CPU environment only for convert. Intervene runs reconstruction, erase, amplification, controls and persistence."
    )
    parser.add_argument("operation", choices=commands)
    parser.add_argument("run")
    args = parser.parse_args()
    sys.argv = [sys.argv[0], args.run]
    runpy.run_module(
        "raven.debugger.writesae." + commands[args.operation], run_name="__main__"
    )


if __name__ == "__main__":
    main()
