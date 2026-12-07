#!/usr/bin/env python3
"""Run Raven directly from a source checkout."""

from raven import __main__ as raven_main


def main(argv: list[str] | None = None) -> int:
    return raven_main.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
