"""Terminal glyphs, style definitions and width-aware layout."""
from dataclasses import dataclass
import re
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
    assistant: str
    tool_ok: str
    tool_warn: str
    bullet: str
    dot: str
    ellipsis: str
    spinner: tuple[str, ...]
    logo: tuple[str, ...]


_UNICODE_GLYPHS = _Glyphs(
    unicode=True,
    tl="╭", tr="╮", bl="╰", br="╯",
    h_rule="─", v_rule="│", tee="├", cross="┼",
    prompt="❯", assistant="◆", tool_ok="●", tool_warn="▲",
    bullet="•", dot="·", ellipsis="…",
    spinner=("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"),
    logo=("  ▄██▄", " ▄▄██████▀", "████████▀", " ▀█▀█"),
)

_ASCII_GLYPHS = _Glyphs(
    unicode=False,
    tl="+", tr="+", bl="+", br="+",
    h_rule="-", v_rule="|", tee="+", cross="+",
    prompt=">", assistant="*", tool_ok="+", tool_warn="!",
    bullet="-", dot="|", ellipsis="...",
    spinner=("-", "\\", "|", "/"),
    logo=("  ####", " ########>", "#########", " ## ##"),
)


def _select_glyphs(encoding: str | None = None) -> _Glyphs:
    enc = encoding or getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        "╭╮╰╯─│├┼❯◆●▲•·…⠋▄█▀".encode(enc)
        return _UNICODE_GLYPHS
    except (UnicodeEncodeError, LookupError):
        return _ASCII_GLYPHS


def _display_width(text: str) -> int:
    try:
        from prompt_toolkit.utils import get_cwidth
        return get_cwidth(text)
    except ImportError:
        return len(text)


def _tui_style_dict(no_color: bool) -> dict[str, str]:
    if no_color:
        return {}
    return {
        "brand": "ansicyan bold",
        "brand.dim": "ansibrightblack",
        "border": "ansibrightblack",
        "prompt.glyph": "ansicyan bold",
        "prompt.busy": "ansiyellow bold",
        "placeholder": "ansibrightblack italic",
        "user.glyph": "ansicyan bold",
        "user.bar": "ansibrightblack",
        "user.text": "bold",
        "assistant.glyph": "ansicyan bold",
        "muted": "ansibrightblack",
        "muted.bold": "ansibrightblack bold",
        "status.ready": "ansigreen",
        "status.spinner": "ansicyan bold",
        "status.text": "ansibrightblack",
        "status.notice": "ansicyan",
        "tool.ok": "ansigreen",
        "tool.warn": "ansiyellow",
        "tool.label": "bold",
        "tool.query": "ansicyan",
        "md.h1": "ansicyan bold",
        "md.h2": "ansicyan bold",
        "md.h3": "bold",
        "md.bold": "bold",
        "md.italic": "italic",
        "md.code": "ansiyellow",
        "md.code.border": "ansibrightblack",
        "md.code.lang": "ansibrightblack bold",
        "md.bullet": "ansicyan",
        "md.quote.bar": "ansibrightblack",
        "md.quote.text": "italic",
        "md.cite": "ansicyan bold",
        "md.link": "ansicyan underline",
        "md.rule": "ansibrightblack",
        "md.table.head": "bold",
        "source.id": "ansicyan bold",
        "source.domain": "bold",
        "source.url": "ansibrightblack underline",
        "warn": "ansiyellow",
        "error": "ansired bold",
        "menu.cmd": "ansicyan bold",
        "menu.desc": "ansibrightblack",
        "menu.selected": "reverse",
        "menu.selected.cmd": "reverse bold",
        "menu.selected.desc": "reverse",
    }


def _merge_fragments(fragments: list[tuple[str, str]]) -> list[tuple[str, str]]:
    merged: list[tuple[str, str]] = []
    for style, text in fragments:
        if not text:
            continue
        if merged and merged[-1][0] == style:
            merged[-1] = (style, merged[-1][1] + text)
        else:
            merged.append((style, text))
    return merged


def _join_visual_lines(lines: list[list[tuple[str, str]]], *, trailing_newline: bool = False) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for idx, line in enumerate(lines):
        if idx > 0:
            out.append(("", "\n"))
        out.extend(line)
    if trailing_newline and lines:
        out.append(("", "\n"))
    return _merge_fragments(out)


def _truncate_width(text: str, max_width: int, ellipsis: str = "...") -> str:
    if max_width <= 0:
        return ""
    if _display_width(text) <= max_width:
        return text
    ell_w = _display_width(ellipsis)
    if max_width <= ell_w:
        return ellipsis[:max_width]
    limit = max_width - ell_w
    acc: list[str] = []
    used = 0
    for ch in text:
        w = _display_width(ch)
        if used + w > limit:
            break
        acc.append(ch)
        used += w
    return "".join(acc).rstrip() + ellipsis


def _wrap_styled_line(
    fragments: list[tuple[str, str]],
    width: int,
    first_prefix: list[tuple[str, str]],
    cont_prefix: list[tuple[str, str]],
) -> list[list[tuple[str, str]]]:
    """Word-wrap styled fragments cleanly with distinct first/continuation prefixes."""
    if not fragments:
        return [list(first_prefix)]
    first_w = sum(_display_width(t) for _, t in first_prefix)
    cont_w = sum(_display_width(t) for _, t in cont_prefix)
    eff_width = max(12, width)

    # Split fragments into alternating whitespace / word tokens preserving styles.
    tokens: list[tuple[str, str, bool]] = []
    for style, text in fragments:
        for piece in re.findall(r"\s+|\S+", text):
            tokens.append((style, piece, piece[0].isspace()))

    lines: list[list[tuple[str, str]]] = []
    cur: list[tuple[str, str]] = list(first_prefix)
    cur_w = first_w
    line_limit = max(8, eff_width)

    def start_new_line() -> None:
        nonlocal cur, cur_w
        lines.append(_merge_fragments(cur))
        cur = list(cont_prefix)
        cur_w = cont_w

    for style, piece, is_space in tokens:
        piece_w = _display_width(piece)
        at_line_start = (len(cur) == len(first_prefix) and not lines) or (len(cur) == len(cont_prefix) and bool(lines))
        if is_space:
            if at_line_start:
                continue
            if cur_w + piece_w <= line_limit:
                cur.append((style, piece))
                cur_w += piece_w
            else:
                start_new_line()
            continue

        if cur_w + piece_w <= line_limit:
            cur.append((style, piece))
            cur_w += piece_w
            continue

        if not at_line_start:
            start_new_line()

        # If word fits on fresh line, place it; otherwise hard-wrap by display width.
        if cur_w + piece_w <= line_limit:
            cur.append((style, piece))
            cur_w += piece_w
        else:
            chunk: list[str] = []
            for ch in piece:
                ch_w = _display_width(ch)
                if cur_w + ch_w > line_limit and chunk:
                    cur.append((style, "".join(chunk)))
                    chunk.clear()
                    start_new_line()
                chunk.append(ch)
                cur_w += ch_w
            if chunk:
                cur.append((style, "".join(chunk)))

    lines.append(_merge_fragments(cur))
    return lines
