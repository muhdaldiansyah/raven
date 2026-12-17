"""Lightweight terminal Markdown rendering."""
import re

from raven.glyphs import _Glyphs
from raven.text import _sanitize
from .layout import (
    _display_width, _merge_fragments, _truncate_width, _wrap_styled_line,
)


_INLINE_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_INLINE_CITE_RE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def _render_inline_md(text: str, *, base_style: str = "", allow_citations: bool = True) -> list[tuple[str, str]]:
    """Parse lightweight inline Markdown spans from already-sanitized single-line text."""
    out: list[tuple[str, str]] = []
    n = len(text)
    i = 0

    def emit(style: str, piece: str) -> None:
        if piece:
            out.append((style, piece))

    def combined(extra: str) -> str:
        return f"{base_style} {extra}".strip() if base_style else extra

    while i < n:
        ch = text[i]
        # Inline code: `code`
        if ch == "`":
            end = text.find("`", i + 1)
            if end != -1 and end > i + 1:
                emit("class:md.code", text[i + 1 : end])
                i = end + 1
                continue
        # Bold: **text** or __text__
        if (ch == "*" and i + 1 < n and text[i + 1] == "*") or (
            ch == "_" and i + 1 < n and text[i + 1] == "_"
            and (i == 0 or not text[i - 1].isalnum())
        ):
            marker = text[i : i + 2]
            end = text.find(marker, i + 2)
            if end != -1 and end > i + 2 and not text[i + 2].isspace() and not text[end - 1].isspace():
                if marker == "__" and end + 2 < n and text[end + 2].isalnum():
                    pass
                else:
                    inner = text[i + 2 : end]
                    out.extend(_render_inline_md(inner, base_style=combined("class:md.bold"), allow_citations=allow_citations))
                    i = end + 2
                    continue
        # Italic: *text* (avoid multiplication like 2 * 3)
        if ch == "*" and i + 1 < n and text[i + 1] != "*" and not text[i + 1].isspace():
            end = text.find("*", i + 1)
            if end != -1 and end > i + 1 and not text[end - 1].isspace():
                inner = text[i + 1 : end]
                out.extend(_render_inline_md(inner, base_style=combined("class:md.italic"), allow_citations=allow_citations))
                i = end + 1
                continue
        # Markdown link: [label](https://...) or citation: [1]
        if ch == "[":
            link_match = _INLINE_LINK_RE.match(text, i)
            if link_match:
                emit("class:md.link", link_match.group(1))
                emit("class:muted", f" ({link_match.group(2)})")
                i = link_match.end()
                continue
            if allow_citations:
                cite_match = _INLINE_CITE_RE.match(text, i)
                if cite_match:
                    emit("class:md.cite", cite_match.group(0))
                    i = cite_match.end()
                    continue
        # Plain text run up to the next candidate marker
        j = i + 1
        while j < n and text[j] not in "`*_[":
            j += 1
        emit(base_style, text[i:j])
        i = j

    return _merge_fragments(out)


_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*#*$")
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")
_UL_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_OL_RE = re.compile(r"^(\s*)(\d+[.)])\s+(.*)$")
_QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
_FENCE_RE = re.compile(r"^\s*```(.*)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _render_md_table(
    raw_lines: list[str],
    width: int,
    glyphs: _Glyphs,
    first_prefix: list[tuple[str, str]],
    cont_prefix: list[tuple[str, str]],
) -> list[list[tuple[str, str]]]:
    rows = [_split_table_row(raw_lines[0])]
    for row_line in raw_lines[2:]:
        rows.append(_split_table_row(row_line))
    ncols = max(len(r) for r in rows)
    if ncols == 0:
        return []
    padded = [r + [""] * (ncols - len(r)) for r in rows]
    col_widths = [max(3, max(_display_width(r[c]) for r in padded)) for c in range(ncols)]
    avail = max(16, width - 4 - 3 * (ncols - 1))
    total = sum(col_widths)
    if total > avail:
        scale = avail / max(1, total)
        col_widths = [max(3, int(w * scale)) for w in col_widths]

    out: list[list[tuple[str, str]]] = []
    for r_idx, row in enumerate(padded):
        prefix = first_prefix if r_idx == 0 else cont_prefix
        line_frags: list[tuple[str, str]] = list(prefix)
        for c_idx, cell in enumerate(row):
            if c_idx > 0:
                line_frags.append(("class:border", f" {glyphs.v_rule} "))
            cell_txt = _truncate_width(cell, col_widths[c_idx], glyphs.ellipsis)
            pad = max(0, col_widths[c_idx] - _display_width(cell_txt))
            if r_idx == 0:
                line_frags.append(("class:md.table.head", cell_txt))
            else:
                line_frags.extend(_render_inline_md(cell_txt))
            if pad:
                line_frags.append(("", " " * pad))
        out.append(_merge_fragments(line_frags))
        if r_idx == 0:
            sep_parts = [glyphs.h_rule * w for w in col_widths]
            sep = f"{glyphs.h_rule}{glyphs.cross}{glyphs.h_rule}".join(sep_parts)
            out.append(_merge_fragments([*cont_prefix, ("class:border", sep)]))
    return out


def _render_md_blocks(
    text: str,
    width: int,
    glyphs: _Glyphs,
    *,
    first_marker: bool = False,
    sender: str | None = "Raven",
    in_code: bool = False,
    code_lang: str = "",
    close_unclosed_code: bool = False,
) -> tuple[list[list[tuple[str, str]]], bool, str]:
    """Render sanitized Markdown text into wrapped styled lines."""
    clean = _sanitize(text).replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = clean.split("\n")
    prose_width = min(max(24, width - 2), 104)
    box_width = min(max(24, width - 4), 96)

    out: list[list[tuple[str, str]]] = []
    used_marker = not first_marker
    cont_indent: list[tuple[str, str]] = [("", "  ")]
    sender_label = _sanitize(sender) if sender else ""

    def take_prefix(extra: list[tuple[str, str]] | None = None) -> list[tuple[str, str]]:
        nonlocal used_marker
        if not used_marker:
            base = (
                [("class:sender", f"{sender_label} {glyphs.message_sep} ")]
                if sender_label
                else [("class:assistant.glyph", f"{glyphs.assistant} ")]
            )
        else:
            base = list(cont_indent)
        used_marker = True
        return base + (extra or [])

    i = 0
    n = len(raw_lines)
    while i < n:
        raw = raw_lines[i]
        fence = _FENCE_RE.match(raw)
        if fence:
            if not in_code:
                in_code = True
                code_lang = fence.group(1).strip().split()[0] if fence.group(1).strip() else ""
                header_tag = f" {code_lang} " if code_lang else ""
                rule_len = max(4, box_width - 2 - _display_width(header_tag))
                prefix = take_prefix()
                frags: list[tuple[str, str]] = [*prefix, ("class:md.code.border", glyphs.tl + glyphs.h_rule)]
                if header_tag:
                    frags.append(("class:md.code.lang", header_tag))
                frags.append(("class:md.code.border", glyphs.h_rule * rule_len))
                out.append(_merge_fragments(frags))
            else:
                in_code = False
                code_lang = ""
                out.append(_merge_fragments([
                    *cont_indent,
                    ("class:md.code.border", glyphs.bl + glyphs.h_rule * max(8, box_width - 1)),
                ]))
            i += 1
            continue

        if in_code:
            expanded = raw.expandtabs(4)
            code_prefix = [*take_prefix(), ("class:md.code.border", f"{glyphs.v_rule} ")]
            code_cont = [*cont_indent, ("class:md.code.border", f"{glyphs.v_rule} ")]
            max_code_w = max(16, width - 4)
            if _display_width(expanded) <= max_code_w:
                out.append(_merge_fragments([*code_prefix, ("", expanded)]))
            else:
                out.extend(_wrap_styled_line([("", expanded)], max(20, width - 2), code_prefix, code_cont))
            i += 1
            continue

        if not raw.strip():
            if out and out[-1]:
                out.append([])
            i += 1
            continue

        # Markdown pipe table: header row + separator row (+ data rows)
        if "|" in raw and i + 1 < n and _TABLE_SEP_RE.match(raw_lines[i + 1]):
            table_lines = [raw, raw_lines[i + 1]]
            j = i + 2
            while j < n and "|" in raw_lines[j] and raw_lines[j].strip():
                table_lines.append(raw_lines[j])
                j += 1
            out.extend(_render_md_table(table_lines, width, glyphs, take_prefix(), cont_indent))
            i = j
            continue

        # Horizontal rule
        if _HR_RE.match(raw):
            out.append(_merge_fragments([
                *take_prefix(),
                ("class:md.rule", glyphs.h_rule * min(40, max(12, prose_width - 2))),
            ]))
            i += 1
            continue

        # Heading
        heading = _HEADING_RE.match(raw)
        if heading:
            level = len(heading.group(1))
            style = "class:md.h1" if level == 1 else ("class:md.h2" if level == 2 else "class:md.h3")
            frags = _render_inline_md(heading.group(2), base_style=style)
            out.extend(_wrap_styled_line(frags, prose_width, take_prefix(), cont_indent))
            i += 1
            continue

        # Blockquote
        quote = _QUOTE_RE.match(raw)
        if quote:
            frags = _render_inline_md(quote.group(1), base_style="class:md.quote.text")
            q_first = [*take_prefix(), ("class:md.quote.bar", f"{glyphs.v_rule} ")]
            q_cont = [*cont_indent, ("class:md.quote.bar", f"{glyphs.v_rule} ")]
            out.extend(_wrap_styled_line(frags, prose_width, q_first, q_cont))
            i += 1
            continue

        # Unordered list
        ul = _UL_RE.match(raw)
        if ul:
            indent_spaces = " " * min(len(ul.group(1).expandtabs(2)), 8)
            first = [*take_prefix(), ("", indent_spaces), ("class:md.bullet", f"{glyphs.bullet} ")]
            cont = [*cont_indent, ("", indent_spaces + "  ")]
            frags = _render_inline_md(ul.group(2))
            out.extend(_wrap_styled_line(frags, prose_width, first, cont))
            i += 1
            continue

        # Ordered list
        ol = _OL_RE.match(raw)
        if ol:
            indent_spaces = " " * min(len(ol.group(1).expandtabs(2)), 8)
            num_tok = ol.group(2) + " "
            first = [*take_prefix(), ("", indent_spaces), ("class:md.bullet", num_tok)]
            cont = [*cont_indent, ("", indent_spaces + " " * len(num_tok))]
            frags = _render_inline_md(ol.group(3))
            out.extend(_wrap_styled_line(frags, prose_width, first, cont))
            i += 1
            continue

        # Regular paragraph line
        frags = _render_inline_md(raw)
        out.extend(_wrap_styled_line(frags, prose_width, take_prefix(), cont_indent))
        i += 1

    if close_unclosed_code and in_code:
        out.append(_merge_fragments([
            *cont_indent,
            ("class:md.code.border", glyphs.bl + glyphs.h_rule * max(8, box_width - 1)),
        ]))
        in_code = False
        code_lang = ""

    return out, in_code, code_lang
