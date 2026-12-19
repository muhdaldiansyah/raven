"""Bounded, page-aware views of an already authorized PDF text snapshot."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import blake2s
import re
import secrets

from raven.chat.history import neutralize
from .documents import DocumentError
from .registry import MAX_TOOL_OUTPUT_BYTES, ToolResult

# A line of isolated normative words can mean the PDF painted them separately
# from the sentence. Their intended position cannot be inferred from word counts.
_MODAL = re.compile(r"(?:(?:MUST|NOT|SHOULD|SHALL|REQUIRED|MAY|RECOMMENDED|OPTIONAL)\b\s*)+")


@dataclass(frozen=True)
class _Page:
    text: str
    end: int
    detached: bool


@dataclass(frozen=True)
class PDFSnapshot:
    pages: tuple[_Page, ...]
    key: bytes

    @classmethod
    def build(cls, texts: list[str]) -> PDFSnapshot:
        pages = []
        end = 0
        for number, raw in enumerate(texts, 1):
            # Preserve the original flattened numbering, including the blank
            # separator after each non-final page. Labels never count as lines.
            text = raw.rstrip() or "[No extractable text]"
            if number < len(texts):
                text += "\n\n"
            lines = text.splitlines()
            end += len(lines)
            # Split first so stripping a NUL cannot merge two line breaks.
            safe = neutralize("\n".join(lines).replace("\0", "")).encode(errors="replace").decode()
            detached = any(_MODAL.fullmatch(line.strip()) for line in safe.split("\n"))
            pages.append(_Page(safe, end, detached))
        return cls(tuple(pages), secrets.token_bytes(16))

    def _cursor(self, line: int, offset: int, range_end: int) -> str:
        # Catch miscopied positions as well as stale snapshots. A cursor never grants access.
        position = f"{line}.{offset}.{range_end}"
        check = blake2s(position.encode(), key=self.key, digest_size=5).hexdigest()
        return f"{position}.{check}"

    def _rows(self, start: int, stop: int) -> Iterator[tuple[int, int, str]]:
        previous = 0
        for page_no, page in enumerate(self.pages, 1):
            if start <= page.end:
                for number, line in enumerate(page.text.split("\n"), previous + 1):
                    if number > stop:
                        return
                    if number >= start:
                        yield page_no, number, line
            previous = page.end
            if previous >= stop:
                return

    def read(self, name: str, start_line: int | None, end_line: int | None, cursor: str | None) -> ToolResult:
        total = self.pages[-1].end
        start = 1 if start_line is None else start_line
        offset = 0
        range_end = 0  # No explicit end_line. Continue in default windows to EOF.
        if cursor is not None:
            if start_line is not None or end_line is not None:
                raise DocumentError("Use the PDF cursor with path only, without a line range.")
            match = re.fullmatch(r"([1-9][0-9]{0,6})\.([0-9]{1,7})\.([0-9]{1,7})\.[0-9a-f]{10}", cursor)
            if not match or cursor != self._cursor(*map(int, match.groups())):
                raise DocumentError("Invalid or expired PDF cursor. Read the file again without cursor.")
            start, offset, range_end = map(int, match.groups())
        if not 1 <= start <= total:
            raise DocumentError(f"PDF line outside 1–{total}.")
        if end_line is not None:
            range_end = min(total, max(start, end_line))
        stop = range_end or min(total, start + 199)
        title = f"File: {neutralize(repr(name))}"
        # Reserve space for the actual line/character range and continuation.
        remaining = MAX_TOOL_OUTPUT_BYTES - len(title.encode()) - 128
        if remaining < 256:
            raise DocumentError("File name too long for the PDF response.")
        markers = []
        warnings = []
        parts = []
        partial = 0
        for page_no, number, line in self._rows(start, stop):
            marker = ""
            if not markers or markers[-1][0] != page_no:
                marker = ("\n" if parts else " ") + f"[Physical PDF page {page_no} of {len(self.pages)}]"
                if self.pages[page_no - 1].detached:
                    marker += " [Reading order uncertain]"
            prefix = marker + f"\n{number}" + (f"+{offset}" if offset else "") + ": "
            available = remaining - len(prefix.encode())
            # Offsets count characters in the sanitized view. Bound the work
            # even when a single line spans hundreds of windows.
            part = line[offset:offset + max(0, available + 1)]
            if len(part.encode()) > available:
                if parts:
                    break  # Leave the entire line for the next window.
                part = part.encode()[:available].decode(errors="ignore")
                # A cut just after '<think' can create a new word boundary.
                if neutralize(part) != part:
                    part = part[:-1]
                partial = offset + len(part)
            if marker:
                markers.append((page_no, number))
                if self.pages[page_no - 1].detached:
                    warnings.append(str(page_no))
            parts.append(prefix + part)
            remaining -= len(parts[-1].encode())
            end = number
            if partial or offset:
                line_size = len(line)
                break

        if offset or partial:
            span = f"line {end} chars {offset + 1}-{partial or line_size} of {line_size}"
        else:
            span = f"lines {start}-{end} of {total}"
        next_cursor = None
        if partial or end < (range_end or total):
            next_cursor = self._cursor(end if partial else end + 1, partial, range_end)
        more = f' next cursor="{next_cursor}"' if next_cursor else (" EOF" if end == total else " End of range")
        first, last = markers[0][0], markers[-1][0]
        location = f"page {first}" if first == last else f"pages {first}-{last}"
        summary = f"read {name!r} (PDF {location}, {span})"
        guidance = ""
        if warnings:
            summary += " [Reading order uncertain]"
            guidance = (f"PDF reading order uncertain on physical pages {', '.join(warnings)}. "
                        "Isolated rule words may change meaning. Do not infer obligations, permissions or "
                        "prohibitions from those pages without checking the rendered source.")
        return ToolResult(True, f"{title} ({span}){more}" + "".join(parts),
                          truncated=bool(next_cursor), target_path=name, summary=summary,
                          pdf_pages=tuple(markers), next_cursor=next_cursor, guidance=guidance)
