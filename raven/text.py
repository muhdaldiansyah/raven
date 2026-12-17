"""Sanitize untrusted text before terminal display."""
from unicodedata import category


def _sanitize(value: str) -> str:
    return "".join(
        ch if ch in ("\n", "\t") or not category(ch).startswith("C")
        else f"\\u{{{ord(ch):x}}}"
        for ch in value
    )
