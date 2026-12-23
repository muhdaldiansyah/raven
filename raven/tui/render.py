"""Presentation of terminal turns, conversations, and session information."""
from dataclasses import dataclass
import re

from raven.chat.turn import Reply
from raven.glyphs import _Glyphs
from raven.text import _sanitize
from .commands import _SLASH_COMMANDS
from .layout import (_truncate_width, _join_visual_lines, _display_width,
                     _merge_fragments, _wrap_styled_line)
from .markdown import _render_md_blocks

_EVENT_STYLES = {
    "info": "class:muted",
    "delivery": "class:muted",
    "success": "class:success",
    "warn": "class:warn",
    "error": "class:error",
}
_MARKS = {"ok": "class:tool.ok", "warn": "class:tool.warn", "failed": "class:tool.failed"}
# Raven's verdict on the request, as distinct from whether each operation ran.
_VERDICTS = {"incomplete": "failed", "unverified": "warn", "passed": "ok"}
_REFERENCE = re.compile(r"((?<![\w./-])E[1-9][0-9]{0,5}(?![\w./-]))")


@dataclass
class ConversationEntry:
    """One semantic entry in a conversation transcript (message or system event)."""
    kind: str  # "message" | "event"
    text: str
    sender: str = ""
    markdown: bool = False
    level: str = "info"
    delivery: tuple[str, str] | None = None  # (state, label)
    footer: str = ""
    warning: str = ""
    operation: object = None  # AgentEvent for kind "operation"
    verdict: tuple[str, str] | None = None  # (verification status, check outcome)


def _lines(lines: list[list[tuple[str, str]]]) -> list[tuple[str, str]]:
    """Join wrapped lines without the space left at each break, so copied text stays clean."""
    trimmed = [line[:-1] + [(line[-1][0], line[-1][1].rstrip(" "))] if line else line for line in lines]
    return _join_visual_lines(trimmed, trailing_newline=True)


def _mark(state: str, glyphs: _Glyphs) -> str:
    return {"ok": glyphs.op_ok, "warn": glyphs.tool_warn, "failed": glyphs.op_failed}[state]


def _format_operation(event, width: int, glyphs: _Glyphs) -> list[tuple[str, str]]:
    """One operation exactly as the runtime recorded it: its outcome, text and result IDs."""
    head = [("", "  "), (_MARKS[event.state], _mark(event.state, glyphs) + " "),
            ("class:tool.label", _sanitize(event.tool)), ("", "  ")]
    pad = [("", " " * sum(_display_width(text) for _, text in head))]
    detail = "" if event.detail == event.tool else _sanitize(event.detail)
    if len(event.results) == 1:
        detail = detail.removesuffix(f" = {event.results[0][1]}")  # shown on the result line
    parts = [("class:evidence.id" if _REFERENCE.fullmatch(part) else "", part)
             for part in _REFERENCE.split(detail) if part]
    lines = _wrap_styled_line(parts, width, head, pad)
    if event.results:
        values: list[tuple[str, str]] = []
        for key, value in event.results:
            values += [("", "  ")] if values else []
            values += [("class:evidence.id", key), ("", " = "), ("class:evidence.value", value)]
        lines += _wrap_styled_line(values, width, pad, pad)
    return _lines(lines)


def _format_verdict(status: str, outcome: str, width: int, glyphs: _Glyphs) -> list[tuple[str, str]]:
    """Raven's own report on the request, kept apart from the model's answer."""
    if not status:
        return []
    state = _VERDICTS.get(outcome)
    style = _MARKS[state] if state else ""
    mark = _mark(state, glyphs) if state else glyphs.dot
    return _lines(_wrap_styled_line([(style, _sanitize(status))], width, [(style, mark + " ")], [("", "  ")]))


def _timing_parts(elapsed: float, reply: Reply, ttft: float | None) -> list[str]:
    parts = [f"{elapsed:.2f}s total"]
    if ttft is not None:
        label = "to reply (incl. tools)" if reply.tool_steps else "TTFT"
        parts.append(f"{ttft:.2f}s {label}")
    if reply.decode_tps is not None:
        parts.append(f"{reply.decode_tps:.1f} tok/s")
    return parts


def _format_footer(elapsed: float, reply: Reply, *, ttft: float | None = None) -> str:
    parts = _timing_parts(elapsed, reply, ttft)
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
            [("class:muted", _truncate_width(f"local llama.cpp {glyphs.dot} /help", max(12, width - 2), glyphs.ellipsis))],
            [],
        ]
        return _join_visual_lines(lines, trailing_newline=True)

    logo_col = 10
    info_rows: list[list[tuple[str, str]]] = [
        [("class:brand", "Raven"), ("class:muted", f" {glyphs.dot} local intelligence")],
        [("", "Local inference"), ("class:muted", f" {glyphs.dot} llama.cpp")],
        [("class:muted", f"Offline chat {glyphs.dot} Optional memory")],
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


def _format_offline_user_message(text: str, width: int, glyphs: _Glyphs) -> list[tuple[str, str]]:
    """Render one submitted user message as a subtle full-width band without a sender label."""
    clean = _sanitize(text).replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    raw_lines = clean.split("\n")
    band_w = max(20, width)
    prose_w = min(max(18, band_w - 2), 104)
    first_prefix = [("class:user.bg.glyph", f"{glyphs.prompt} ")]
    cont_prefix = [("class:user.bg", "  ")]
    out: list[list[tuple[str, str]]] = []
    for idx, line in enumerate(raw_lines):
        first = first_prefix if idx == 0 else cont_prefix
        for row in _wrap_styled_line([("class:user.bg", line)], prose_w, first, cont_prefix):
            pad = max(0, band_w - sum(_display_width(t) for _, t in row))
            if pad:
                row = [*row, ("class:user.bg", " " * pad)]
            out.append(_merge_fragments(row))
    out.append([])
    return _join_visual_lines(out, trailing_newline=True)


def _format_message(
    sender: str,
    text: str,
    width: int,
    glyphs: _Glyphs,
    *,
    markdown: bool = False,
    online: bool = True,
) -> list[tuple[str, str]]:
    """Render one human or AI message in the active offline or online presentation."""
    if markdown:
        lines, _, _ = _render_md_blocks(
            text, width, glyphs, first_marker=True, sender=sender if online else None, close_unclosed_code=True,
        )
        return _join_visual_lines(lines, trailing_newline=True) if lines else []
    if not online:
        return _format_offline_user_message(text, width, glyphs)
    clean = _sanitize(text).replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    raw_lines = clean.split("\n")
    prose_w = min(max(24, width - 2), 104)
    sender_prefix = [("class:sender", f"{_sanitize(sender)} {glyphs.message_sep} ")]
    cont_prefix = [("", "  ")]
    out: list[list[tuple[str, str]]] = []
    for idx, line in enumerate(raw_lines):
        first = sender_prefix if idx == 0 else cont_prefix
        out.extend(_wrap_styled_line([("", line)], prose_w, first, cont_prefix))
    return _join_visual_lines(out, trailing_newline=True)


def _format_user_turn(prompt: str, width: int, glyphs: _Glyphs, *, online: bool = True) -> list[tuple[str, str]]:
    return _format_message("You", prompt, width, glyphs, online=online)


def _format_event(
    level: str,
    text: str,
    *,
    blank_before: bool = False,
    blank_after: bool = True,
) -> list[tuple[str, str]]:
    """Render a system or delivery event with semantic style and explicit text labels."""
    clean = _sanitize(text).replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not clean:
        return []
    if level == "warn" and not clean.startswith("Warning:"):
        clean = f"Warning: {clean}"
    elif level == "error" and not clean.startswith("Error:"):
        clean = f"Error: {clean}"
    style = _EVENT_STYLES.get(level, "class:muted")
    fragments: list[tuple[str, str]] = []
    if blank_before:
        fragments.append(("", "\n"))
    fragments.append((style, clean + "\n"))
    if blank_after:
        fragments.append(("", "\n"))
    return _merge_fragments(fragments)


def _format_delivery(
    state: str,
    label: str,
    *,
    blank_before: bool = True,
    blank_after: bool = True,
) -> list[tuple[str, str]]:
    level = "warn" if state == "unconfirmed" else ("error" if state == "failed" else "delivery")
    return _format_event(level, label, blank_before=blank_before, blank_after=blank_after)


def _format_turn_footer_text(elapsed: float, reply: Reply, glyphs: _Glyphs, *,
                             ttft: float | None = None) -> tuple[str, str]:
    parts = _timing_parts(elapsed, reply, ttft)
    if reply.input_tokens is not None and reply.output_tokens is not None:
        parts.append(f"{reply.input_tokens} in {glyphs.dot} {reply.output_tokens} out")
    elif reply.input_tokens is not None:
        parts.append(f"{reply.input_tokens} in")
    elif reply.output_tokens is not None:
        parts.append(f"{reply.output_tokens} out")
    warning = "Warning: [Truncated response] Output token limit reached." if reply.finish == "length" else ""
    return f" {glyphs.dot} ".join(parts), warning


def _format_turn_footer(elapsed: float, reply: Reply, glyphs: _Glyphs, *,
                        ttft: float | None = None) -> list[tuple[str, str]]:
    summary, warning = _format_turn_footer_text(elapsed, reply, glyphs, ttft=ttft)
    lines: list[list[tuple[str, str]]] = [[]]
    if warning:
        lines.append([("class:warn", warning)])
    lines.append([("class:muted", summary)])
    lines.append([])
    return _join_visual_lines(lines, trailing_newline=True)


def _format_conversation(
    entries: list[ConversationEntry],
    width: int,
    glyphs: _Glyphs,
    *,
    header: list[tuple[str, str]] | None = None,
    online: bool = True,
) -> list[tuple[str, str]]:
    """Render a full conversation identically for live and restored history."""
    out: list[tuple[str, str]] = list(header) if header else []
    last_kind = "header" if out else ""
    # Find the last outgoing message that still holds a confirmed delivery status
    # and was not followed by another incoming conversational message.
    latest_delivered_idx = -1
    for idx, entry in enumerate(entries):
        if entry.kind == "message":
            if entry.delivery and entry.delivery[0] == "delivered":
                latest_delivered_idx = idx
            elif entry.sender != "You":
                latest_delivered_idx = -1

    for idx, entry in enumerate(entries):
        if entry.kind == "operation":
            out.extend(_format_operation(entry.operation, width, glyphs))
            last_kind = "operation"
            continue
        if entry.kind == "message":
            is_offline_user = not online and not entry.markdown
            if last_kind == "event" or (is_offline_user and last_kind == "message"):
                out.append(("", "\n"))
            out.extend(_format_message(
                entry.sender, entry.text, width, glyphs, markdown=entry.markdown, online=online,
            ))
            if entry.verdict:
                out.append(("", "\n"))
                out.extend(_format_verdict(*entry.verdict, width, glyphs))
            if entry.warning:
                out.extend(_format_event("warn", entry.warning, blank_before=True, blank_after=False))
            if entry.footer:
                out.extend(_format_event("delivery", entry.footer, blank_before=not entry.warning, blank_after=True))
                last_kind = "footer"
            elif entry.delivery:
                state, label = entry.delivery
                if state != "delivered" or idx == latest_delivered_idx:
                    out.extend(_format_delivery(state, label, blank_before=True, blank_after=True))
                    last_kind = "delivery"
                else:
                    last_kind = "message"
            else:
                last_kind = "user_offline" if is_offline_user else "message"
        else:
            blank_before = last_kind == "message"
            out.extend(_format_event(entry.level, entry.text, blank_before=blank_before, blank_after=False))
            last_kind = "event"

    if last_kind in ("message", "event"):
        out.append(("", "\n"))
    return _merge_fragments(out)


def _format_help_block(glyphs: _Glyphs) -> list[tuple[str, str]]:
    lines: list[list[tuple[str, str]]] = [
        [],
        [("class:brand", "Commands")],
    ]
    for cmd, desc in _SLASH_COMMANDS:
        lines.append([("", "  "), ("class:sender", f"{cmd:<11}"), ("class:muted", desc)])
    lines.extend([
        [],
        [("class:brand", "Shortcuts")],
        [("", "  "), ("class:sender", f"{'Enter':<12}"), ("class:muted", "Send message or run selected command")],
        [("", "  "), ("class:sender", f"{'Up/Down':<12}"), ("class:muted", "Switch recipient (empty input), move cursor, or navigate menu")],
        [("", "  "), ("class:sender", f"{'Ctrl+P/N':<12}"), ("class:muted", "Recall previous or next input history (also Alt+Up/Down)")],
        [("", "  "), ("class:sender", f"{'Ctrl+J':<12}"), ("class:muted", "Insert newline (also Alt+Enter or trailing \\ + Enter)")],
        [("", "  "), ("class:sender", f"{'Esc':<12}"), ("class:muted", "Cancel active turn or close menu")],
        [("", "  "), ("class:sender", f"{'Ctrl+C':<12}"), ("class:muted", "Cancel turn, clear draft, or exit when empty")],
        [("", "  "), ("class:sender", f"{'Ctrl+L':<12}"), ("class:muted", "Clear screen")],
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
    serving: list[tuple[str, str]] | None = None,
) -> list[tuple[str, str]]:
    """serving: the model and what actually serves it (ModelManager.status_lines), when known."""
    clean_label = _sanitize(label).replace("\n", " ").replace("\t", " ")
    rows = serving or [("Model", clean_label), ("Context", str(context_size))]
    lines: list[list[tuple[str, str]]] = [
        [],
        [("class:brand", f"{glyphs.assistant} "), ("class:md.h3", "Session")],
        *([("", "  "), ("class:muted", f"{key:<11}"), ("", _sanitize(value))] for key, value in rows),
        [("", "  "), ("class:muted", f"{'Output cap':<11}"), ("", f"{max_tokens} tokens")],
        [("", "  "), ("class:muted", f"{'Usage':<11}"), ("", f"{turns} {'turn' if turns == 1 else 'turns'} {glyphs.dot} {total_in} in {glyphs.dot} {total_out} out")],
        [],
    ]
    return _join_visual_lines(lines, trailing_newline=True)
