"""Terminal styles, theme background detection, and width-aware layout."""
import os
import re
import select
import time

_OSC11_RGB_RE = re.compile(rb"\x1b\]11;rgb:([0-9a-fA-F]+)/([0-9a-fA-F]+)/([0-9a-fA-F]+)")
_DA1_REPLY_RE = re.compile(rb"\x1b\[\?[\d;]*c")


def _parse_colorfgbg(value: str) -> bool | None:
    parts = [p for p in value.split(";") if p.isdigit()]
    if not parts:
        return None
    bg = int(parts[-1])
    return (bg in (7, 15)) if 0 <= bg <= 15 else None


def _parse_osc11_light(data: bytes) -> bool | None:
    match = _OSC11_RGB_RE.search(data)
    if not match:
        return None
    channels = []
    for hex_part in match.groups():
        scale = (1 << (4 * len(hex_part))) - 1
        channels.append(int(hex_part, 16) / max(1, scale))
    luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    return luminance >= 0.5


def _detect_light_background(inp=None, output=None, *, timeout: float = 0.06) -> bool:
    """Detect light vs dark terminal background without slowing or polluting non-TTY sessions."""
    from_env = _parse_colorfgbg(os.environ.get("COLORFGBG", ""))
    if from_env is not None:
        return from_env
    if os.name != "posix" or os.environ.get("TERM") == "dumb" or "NO_COLOR" in os.environ:
        return False
    if inp is None or output is None:
        return False
    try:
        in_fd = inp.fileno()
        out_fd = output.fileno()
    except (AttributeError, NotImplementedError, OSError, ValueError):
        return False
    if not (os.isatty(in_fd) and os.isatty(out_fd)):
        return False
    try:
        if select.select([in_fd], [], [], 0.0)[0]:
            return False  # Never consume pending user typeahead
        import termios
        old = termios.tcgetattr(in_fd)
    except Exception:
        return False
    try:
        raw = list(old)
        raw[3] = raw[3] & ~(termios.ICANON | termios.ECHO)
        raw[6] = list(raw[6])
        raw[6][termios.VMIN] = 0
        raw[6][termios.VTIME] = 0
        termios.tcsetattr(in_fd, termios.TCSANOW, raw)
        os.write(out_fd, b"\x1b]11;?\x07\x1b[c")
        buf = bytearray()
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if not select.select([in_fd], [], [], remaining)[0]:
                break
            chunk = os.read(in_fd, 256)
            if not chunk:
                break
            buf.extend(chunk)
            if _DA1_REPLY_RE.search(buf):
                break
        detected = _parse_osc11_light(bytes(buf))
        return bool(detected) if detected is not None else False
    except Exception:
        return False
    finally:
        try:
            termios.tcsetattr(in_fd, termios.TCSADRAIN, old)
        except Exception:
            pass


def _display_width(text: str) -> int:
    try:
        from prompt_toolkit.utils import get_cwidth
        return get_cwidth(text)
    except ImportError:
        return len(text)


def _tui_style_dict(no_color: bool, *, light_bg: bool = False) -> dict[str, str]:
    if no_color:
        return {}
    # Subtle, theme-compatible gray surface that preserves normal foreground contrast on dark and light themes.
    user_bg = "#e4e4e4" if light_bg else "#3a3a3a"
    return {
        "brand": "ansicyan bold",
        "brand.dim": "ansibrightblack",
        "border": "ansibrightblack",
        "prompt.glyph": "ansicyan bold",
        "prompt.busy": "ansiyellow bold",
        "placeholder": "ansibrightblack italic",
        "sender": "ansicyan bold",
        "user.glyph": "ansicyan bold",
        "user.bar": "ansibrightblack",
        "user.text": "",
        "user.bg": f"default bg:{user_bg}",
        "user.bg.glyph": f"ansicyan bold bg:{user_bg}",
        "assistant.glyph": "ansicyan bold",
        "muted": "ansibrightblack",
        "muted.bold": "ansibrightblack bold",
        "success": "ansigreen",
        "status.ready": "ansigreen",
        "status.spinner": "ansicyan bold",
        "status.text": "ansibrightblack",
        "status.notice": "ansicyan",
        # Operations and Raven's verdict: the terminal's own colors, never dimmed.
        "tool.ok": "ansigreen",
        "tool.warn": "ansiyellow",
        "tool.failed": "ansired",
        "tool.label": "bold",
        "evidence.id": "ansicyan",
        "evidence.value": "bold",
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
        # prompt_toolkit's default UI style paints class "menu" (our parent
        # class) with bg:#888888, which every menu.* row would inherit as a
        # white box. bg:default clears it back to the terminal background.
        "menu": "bg:default",
        "menu.cmd": "default bg:default",
        "menu.desc": "default bg:default",
        "menu.selected": "ansiblack bg:#5b9bd5",
        "menu.selected.cmd": "ansiblack bg:#5b9bd5",
        "menu.selected.desc": "ansiblack bg:#5b9bd5",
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
