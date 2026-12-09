"""Width-aware transient activity, menu and status rendering."""
from raven.chat.session import CONTEXT_SIZE
from raven.text import _sanitize
from .layout import _Glyphs, _truncate_width, _display_width, _merge_fragments, _join_visual_lines


_TOOL_STATUSES = ("Searching the web...", "Reading page...", "Searching the page...")


def activity_fragments(cols: int, glyphs: _Glyphs, *, status: str, elapsed: float,
                       spinner_tick: int, active_query: str | None, switching_model: bool,
                       has_text: bool) -> list[tuple[str, str]]:
    frame = glyphs.spinner[spinner_tick % len(glyphs.spinner)]
    if status == "Cancelling...":
        left: list[tuple[str, str]] = [("class:warn", f"{glyphs.tool_warn} "), ("class:warn", "Cancelling...")]
        right_txt = ""
    elif status in _TOOL_STATUSES:
        q_part = f' "{_truncate_width(_sanitize(active_query), max(12, cols - 44), glyphs.ellipsis)}"' if active_query else ""
        left = [
            ("class:status.spinner", f"{frame} "),
            ("class:tool.label", status),
            ("class:tool.query", q_part),
            ("class:status.text", f"  {elapsed:.1f}s"),
        ]
        right_txt = "Esc cancel"
    else:
        phase = ("Loading model..." if switching_model else status
                 if status.startswith(("Checking", "Downloading", "Verifying", "Loading model", "Kept"))
                 else ("Generating..." if has_text else "Thinking..."))
        left = [
            ("class:status.spinner", f"{frame} "),
            ("class:status.text", f"{phase} {elapsed:.1f}s"),
        ]
        right_txt = "Esc cancel"
    left_w = sum(_display_width(t) for _, t in left)
    if right_txt and cols - left_w - len(right_txt) >= 3:
        pad = cols - left_w - len(right_txt) - 1
        return _merge_fragments([*left, ("", " " * pad), ("class:muted", right_txt)])
    return _merge_fragments(left)


def menu_fragments(matches: list[tuple[str, str]], menu_index: int, cols: int,
                   glyphs: _Glyphs) -> list[tuple[str, str]]:
    if not matches:
        return []
    sel = menu_index % len(matches)
    lines: list[list[tuple[str, str]]] = []
    for idx, (cmd, desc) in enumerate(matches):
        desc_fit = _truncate_width(desc, max(8, cols - 15), glyphs.ellipsis)
        if idx == sel:
            row_txt = f"  {cmd:<10} {desc_fit}"
            pad = max(0, min(cols, 76) - _display_width(row_txt))
            lines.append([
                ("class:menu.selected", "  "),
                ("class:menu.selected.cmd", f"{cmd:<10}"),
                ("class:menu.selected.desc", f" {desc_fit}{' ' * pad}"),
            ])
        else:
            lines.append([
                ("", "  "),
                ("class:menu.cmd", f"{cmd:<10}"),
                ("class:menu.desc", f" {desc_fit}"),
            ])
    return _join_visual_lines(lines, trailing_newline=False)


def status_bar_fragments(cols: int, glyphs: _Glyphs, *, status: str, clean_label: str,
                         candidate_label: str | None, notice_text: str, notice_active: bool,
                         last_usage: tuple[int, int, int] | None, choosing_model: bool,
                         has_menu: bool, has_input: bool,
                         context_size: int | None = None, detail: str = "") -> list[tuple[str, str]]:
    if status != "Ready":
        dot_style = "class:warn" if status == "Cancelling..." else "class:status.spinner"
        dot_glyph = glyphs.tool_warn if status == "Cancelling..." else glyphs.tool_ok
        # While switching, the selected candidate is not yet the active model.
        display_label = candidate_label if candidate_label is not None else clean_label
        prefix = f"{status} {glyphs.dot} "
        model_short = _truncate_width(display_label, max(1, cols - _display_width(prefix) - _display_width(dot_glyph) - 2), glyphs.ellipsis)
        left: list[tuple[str, str]] = [
            (dot_style, f"{dot_glyph} "),
            ("class:status.text", prefix + model_short),
        ]
        right_txt = "Esc or ^C cancel"
    elif notice_text and notice_active:
        left = [("class:status.notice", f"{glyphs.tool_ok} {notice_text}")]
        right_txt = ""
    else:
        model_short = _truncate_width(clean_label, max(12, cols - 48), glyphs.ellipsis)
        left = [
            ("class:status.ready", f"{glyphs.tool_ok} "),
            ("class:muted", f"Ready {glyphs.dot} {model_short}"),
        ]
        if detail and cols >= 100:  # runtime and thinking mode, only where they fit
            left.append(("class:muted", f" {glyphs.dot} {_sanitize(detail)}"))
        if last_usage is not None and not choosing_model:
            tokens = last_usage[0]
            left.append(("class:muted", f" {glyphs.dot} input {100 * tokens // (context_size or CONTEXT_SIZE)}%"))
        if choosing_model:
            right_txt = "See model menu | Esc back"
        elif has_menu:
            right_txt = f"Up/Down select {glyphs.dot} Tab complete {glyphs.dot} Enter run"
        elif has_input:
            right_txt = f"Enter send {glyphs.dot} ^J newline {glyphs.dot} ^C clear"
        else:
            right_txt = f"Enter send {glyphs.dot} ^J newline {glyphs.dot} /help"

    left_w = sum(_display_width(t) for _, t in left)
    if right_txt and cols - left_w - _display_width(right_txt) >= 3:
        pad = cols - left_w - _display_width(right_txt) - 1
        return _merge_fragments([*left, ("", " " * pad), ("class:muted", right_txt)])
    return _merge_fragments(left)
