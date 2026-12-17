"""Encoding-aware terminal glyphs shared by startup and interactive display."""
from dataclasses import dataclass
import sys


@dataclass(frozen=True)
class _Glyphs:
    unicode: bool
    tl: str
    tr: str
    bl: str
    br: str
    h_rule: str
    v_rule: str
    tee: str
    cross: str
    prompt: str
    message_sep: str
    assistant: str
    tool_ok: str
    tool_warn: str
    op_ok: str
    op_failed: str
    bullet: str
    dot: str
    ellipsis: str
    spinner: tuple[str, ...]
    logo: tuple[str, ...]


_UNICODE_GLYPHS = _Glyphs(
    unicode=True,
    tl="╭", tr="╮", bl="╰", br="╯",
    h_rule="─", v_rule="│", tee="├", cross="┼",
    prompt="❯", message_sep="›", assistant="◆", tool_ok="●", tool_warn="▲", op_ok="✓", op_failed="✗",
    bullet="•", dot="·", ellipsis="…",
    spinner=("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"),
    logo=("  ▄██▄", " ▄▄██████▀", "████████▀", " ▀█▀█"),
)

_ASCII_GLYPHS = _Glyphs(
    unicode=False,
    tl="+", tr="+", bl="+", br="+",
    h_rule="-", v_rule="|", tee="+", cross="+",
    prompt=">", message_sep=">", assistant="*", tool_ok="+", tool_warn="!", op_ok="+", op_failed="x",
    bullet="-", dot="|", ellipsis="...",
    spinner=("-", "\\", "|", "/"),
    logo=("  ####", " ########>", "#########", " ## ##"),
)


def _select_glyphs(encoding: str | None = None) -> _Glyphs:
    enc = encoding or getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        "╭╮╰╯─│├┼❯›◆●▲✓✗•·…⠋▄█▀".encode(enc)
        return _UNICODE_GLYPHS
    except (UnicodeEncodeError, LookupError):
        return _ASCII_GLYPHS
