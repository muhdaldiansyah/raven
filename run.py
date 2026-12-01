"""Compatibility entry point for the original GGUF launcher."""

from raven.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main(default_engine="llama"))
