"""Presentation of terminal turns, sources and session information."""
import urllib.parse

from raven.chat.turn import Reply
from raven.text import _sanitize
from raven.tools.evidence import SearchEvidence, _search_summary_line
from .commands import _SLASH_COMMANDS
from .layout import (_Glyphs, _truncate_width, _join_visual_lines, _display_width,
                     _merge_fragments, _wrap_styled_line)


def _format_footer(elapsed: float, reply: Reply) -> str:
    timing = f"{elapsed:.2f}s (search {reply.search_seconds:.2f}s)" if (reply.searched and reply.search_seconds > 0) else f"{elapsed:.2f}s"
    parts = [timing]
    if reply.decode_tps is not None:
        parts.append(f"{reply.decode_tps:.1f} tok/s")
    if reply.input_tokens is not None:
        parts.append(f"{reply.input_tokens} in")
    if reply.output_tokens is not None:
        parts.append(f"{reply.output_tokens} out")
    return " | ".join(parts)


def _format_welcome_card(width: int, glyphs: _Glyphs) -> list[tuple[str, str]]:
    """Static application identity; live model state belongs in the status bar."""
    if width < 60:
        lines: list[list[tuple[str, str]]] = [
            [("class:brand", "Raven"), ("class:muted", f" {glyphs.dot} " + _truncate_width("local intelligence", max(1, width - 8), glyphs.ellipsis))],
            [("class:muted", _truncate_width(f"local llama.cpp {glyphs.dot} web search {glyphs.dot} /help", max(12, width - 2), glyphs.ellipsis))],
            [],
        ]
        return _join_visual_lines(lines, trailing_newline=True)

    logo_col = 10
    info_rows: list[list[tuple[str, str]]] = [
        [("class:brand", "Raven"), ("class:muted", f" {glyphs.dot} local intelligence")],
        [("", "Local inference"), ("class:muted", f" {glyphs.dot} llama.cpp")],
        [("class:muted", f"Web search {glyphs.dot} RAM-only context")],
        [("class:muted", f"/help {glyphs.dot} ^J newline {glyphs.dot} Esc cancel")],
    ]
    info_widths = [sum(_display_width(t) for _, t in row) for row in info_rows]
    inner_w = min(max(max(info_widths) + logo_col + 7, 56), width - 2)
    out: list[list[tuple[str, str]]] = [
        [("class:border", glyphs.tl + glyphs.h_rule * inner_w + glyphs.tr)],
    ]
    for art, row in zip(glyphs.logo, info_rows):
        art_padded = art + " " * max(0, logo_col - _display_width(art))
        row_w = sum(_display_width(t) for _, t in row)
        right_pad = max(0, inner_w - 2 - logo_col - 3 - row_w)
        out.append(_merge_fragments([
            ("class:border", glyphs.v_rule),
            ("", "  "),
            ("class:brand.dim", art_padded),
            ("", "   "),
            *row,
            ("", " " * right_pad),
            ("class:border", glyphs.v_rule),
        ]))
    out.append([("class:border", glyphs.bl + glyphs.h_rule * inner_w + glyphs.br)])
    out.append([])
    return _join_visual_lines(out, trailing_newline=True)


def _format_user_turn(prompt: str, width: int, glyphs: _Glyphs) -> list[tuple[str, str]]:
    clean = _sanitize(prompt).replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    raw_lines = clean.split("\n")
    prose_w = min(max(24, width - 2), 104)
    out: list[list[tuple[str, str]]] = [[]]
    for idx, line in enumerate(raw_lines):
        first = [("class:user.glyph", f"{glyphs.prompt} ")] if idx == 0 else [("class:user.bar", f"{glyphs.v_rule} ")]
        cont = [("class:user.bar", f"{glyphs.v_rule} ")] if len(raw_lines) > 1 else [("", "  ")]
        out.extend(_wrap_styled_line([("class:user.text", line)], prose_w, first, cont))
    out.append([])
    return _join_visual_lines(out, trailing_newline=True)


def _format_search_result(
    query: str | None,
    evidence: SearchEvidence,
    seconds: float,
    glyphs: _Glyphs,
) -> list[tuple[str, str]]:
    q_text = _truncate_width(_sanitize(query or "").replace("\n", " "), 64, glyphs.ellipsis)
    if evidence.status == "ok" and evidence.op == "search":
        count = len(evidence.source_map)
        summary = f"{count} {'source' if count == 1 else 'sources'}"
    else:
        summary = _search_summary_line(evidence).rstrip(".")
    marker = (("class:tool.ok", f"{glyphs.tool_ok} ") if evidence.status == "ok"
              else ("class:tool.warn", f"{glyphs.tool_warn} "))
    label = {"fetch": "Read page", "find": "Find in page"}.get(evidence.op, "Web search")
    frags: list[tuple[str, str]] = [marker, ("class:tool.label", label)]
    if q_text:
        frags.extend([("", "  "), ("class:tool.query", f'"{q_text}"')])
    frags.append(("class:muted", f"  {glyphs.dot} {summary} {glyphs.dot} {seconds:.2f}s"))
    return _join_visual_lines([_merge_fragments(frags), []], trailing_newline=True)


def _format_search_info_line(info: str, glyphs: _Glyphs) -> list[tuple[str, str]]:
    clean = _sanitize(info).strip()
    if not clean or clean.endswith("..."):
        return []
    ok = clean.endswith(("retrieved.", "Page read.", "Passages found."))
    marker = ("class:tool.ok", f"{glyphs.tool_ok} ") if ok else ("class:tool.warn", f"{glyphs.tool_warn} ")
    return _join_visual_lines([[marker, ("class:tool.label", "Web search"), ("class:muted", f"  {glyphs.dot} {clean}")], []], trailing_newline=True)


def _format_sources_block(sources: tuple[tuple[int, str], ...], width: int, glyphs: _Glyphs) -> list[tuple[str, str]]:
    if not sources:
        return []
    lines: list[list[tuple[str, str]]] = [[], [("", "  "), ("class:muted.bold", "Sources:")]]
    for sid, url in sources:
        clean_url = _sanitize(url)
        host = (urllib.parse.urlsplit(clean_url).hostname or "").removeprefix("www.")
        row: list[tuple[str, str]] = [("", "  "), ("class:source.id", f"[{sid}]"), ("", " ")]
        if host:
            row.extend([("class:source.domain", host), ("class:muted", f" {glyphs.dot} ")])
        row.append(("class:source.url", clean_url))
        lines.append(_merge_fragments(row))
    return _join_visual_lines(lines, trailing_newline=True)


def _format_turn_footer(elapsed: float, reply: Reply, glyphs: _Glyphs) -> list[tuple[str, str]]:
    timing = (
        f"{elapsed:.2f}s (search {reply.search_seconds:.2f}s)"
        if (reply.searched and reply.search_seconds > 0)
        else f"{elapsed:.2f}s"
    )
    parts = [timing]
    if reply.decode_tps is not None:
        parts.append(f"{reply.decode_tps:.1f} tok/s")
    if reply.input_tokens is not None and reply.output_tokens is not None:
        parts.append(f"{reply.input_tokens} in {glyphs.dot} {reply.output_tokens} out")
    elif reply.input_tokens is not None:
        parts.append(f"{reply.input_tokens} in")
    elif reply.output_tokens is not None:
        parts.append(f"{reply.output_tokens} out")
    lines: list[list[tuple[str, str]]] = [[]]
    if reply.finish == "length":
        lines.append([("class:warn", f"{glyphs.tool_warn} "), ("class:warn", "[Truncated response] Output token limit reached.")])
    for note in reply.notes:
        lines.append([("class:warn", f"{glyphs.tool_warn} "), ("class:warn", note)])
    lines.append([("", "  "), ("class:muted", f" {glyphs.dot} ".join(parts))])
    lines.append([])
    return _join_visual_lines(lines, trailing_newline=True)


def _format_help_block(glyphs: _Glyphs) -> list[tuple[str, str]]:
    lines: list[list[tuple[str, str]]] = [
        [],
        [("class:brand", f"{glyphs.assistant} "), ("class:md.h3", "Commands")],
    ]
    for cmd, desc in _SLASH_COMMANDS:
        lines.append([("", "  "), ("class:menu.cmd", f"{cmd:<10}"), ("class:muted", desc)])
    lines.extend([
        [],
        [("", "  "), ("class:md.h3", "Shortcuts")],
        [("", "  "), ("class:menu.cmd", f"{'Enter':<10}"), ("class:muted", "Send prompt or run selected command")],
        [("", "  "), ("class:menu.cmd", f"{'Ctrl+J':<10}"), ("class:muted", "Insert newline (also Alt+Enter or trailing \\ + Enter)")],
        [("", "  "), ("class:menu.cmd", f"{'Up/Down':<10}"), ("class:muted", "Recall prompt history or navigate slash menu")],
        [("", "  "), ("class:menu.cmd", f"{'Esc':<10}"), ("class:muted", "Cancel active response or close slash menu")],
        [("", "  "), ("class:menu.cmd", f"{'Ctrl+C':<10}"), ("class:muted", "Cancel response, clear draft, or exit when empty")],
        [("", "  "), ("class:menu.cmd", f"{'Ctrl+L':<10}"), ("class:muted", "Clear screen")],
        [],
    ])
    return _join_visual_lines(lines, trailing_newline=True)


def _format_model_block(
    label: str,
    max_tokens: int,
    turns: int,
    total_in: int,
    total_out: int,
    glyphs: _Glyphs,
    context_size: int = 8192,
    *,
    runtime: str | None = None,
    artifact: str | None = None,
) -> list[tuple[str, str]]:
    clean_label = _sanitize(label).replace("\n", " ").replace("\t", " ")
    runtime_text = f"{_sanitize(runtime)} (127.0.0.1, ctx {context_size})" if runtime else \
        f"llama-server (127.0.0.1, ctx {context_size})"
    lines: list[list[tuple[str, str]]] = [
        [],
        [("class:brand", f"{glyphs.assistant} "), ("class:md.h3", "Session")],
        [("", "  "), ("class:muted", f"{'Model':<11}"), ("", clean_label)],
        [("", "  "), ("class:muted", f"{'Runtime':<11}"), ("", runtime_text)],
        *([[("", "  "), ("class:muted", f"{'Artifact':<11}"), ("", _sanitize(artifact))]] if artifact else []),
        [("", "  "), ("class:muted", f"{'Output cap':<11}"), ("", f"{max_tokens} tokens")],
        [("", "  "), ("class:muted", f"{'Tools':<11}"), ("", "web_search (ddgs, max 1/turn)")],
        [("", "  "), ("class:muted", f"{'Usage':<11}"), ("", f"{turns} {'turn' if turns == 1 else 'turns'} {glyphs.dot} {total_in} in {glyphs.dot} {total_out} out")],
        [],
    ]
    return _join_visual_lines(lines, trailing_newline=True)
