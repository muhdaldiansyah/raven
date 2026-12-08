"""Stream-safe citation validation against current or historical evidence."""
from collections.abc import Callable
import re

from raven.errors import RavenError


class _CitationStreamFilter:
    """Validate inline numeric citations [n] against turn source_map while streaming Call #2."""

    _TAG = "<tool_call>"

    def __init__(self, source_map: dict[int, str], sink: Callable[[str], None] | None, *,
                 historical_only: bool = False) -> None:
        self._historical_only = historical_only
        self._source_map = source_map
        self._sink = sink
        self.cited_ids: list[int] = []
        self.removed = 0  # citations that matched no available source
        self._emitted: list[str] = []
        self._bracket_buf: str | None = None
        self._tag_buf: str | None = None
        self._tick_run = 0
        self._in_code = False

    @property
    def text(self) -> str:
        return "".join(self._emitted)

    def _emit(self, piece: str) -> None:
        if not piece:
            return
        self._emitted.append(piece)
        if self._sink is not None:
            self._sink(piece)

    def feed(self, chunk: str) -> None:
        out: list[str] = []

        def flush_out() -> None:
            if out:
                self._emit("".join(out))
                out.clear()

        for ch in chunk:
            if self._tag_buf is not None:
                self._tag_buf += ch
                lower = self._tag_buf.lower()
                if lower == self._TAG:
                    raise RavenError("The model server attempted a prohibited second tool call")
                if self._TAG.startswith(lower):
                    continue
                out.append(self._tag_buf)
                self._tag_buf = None
                continue

            if self._bracket_buf is not None:
                if ch == "]":
                    resolved = self._resolve_bracket(self._bracket_buf[1:])
                    if resolved:
                        out.append(resolved)
                    self._bracket_buf = None
                    continue
                if self._historical_only:
                    pending = (self._bracket_buf[1:] + ch).lower()
                    allowed = ("source:".startswith(pending) or
                               (pending.startswith("source:") and pending[7:].isascii() and pending[7:].isdigit()))
                else:
                    allowed = ch in "0123456789, "
                if allowed and len(self._bracket_buf) < 24:
                    self._bracket_buf += ch
                    continue
                out.append(self._bracket_buf)
                self._bracket_buf = None
                # Fall through to handle `ch` normally.

            if ch == "`":
                self._tick_run += 1
                if self._tick_run == 3:
                    self._in_code = not self._in_code
                    self._tick_run = 0
                out.append(ch)
                continue
            self._tick_run = 0

            if not self._in_code and ch == "<":
                flush_out()
                self._tag_buf = "<"
                continue
            if not self._in_code and ch == "[":
                flush_out()
                self._bracket_buf = "["
                continue
            out.append(ch)
        flush_out()

    def _resolve_bracket(self, inner: str) -> str:
        if self._historical_only:
            match = re.fullmatch(r"source:([0-9]{1,16})", inner, re.IGNORECASE)
            if match is None:
                return f"[{inner}]"
            sid = int(match[1])
            if sid not in self._source_map:
                self.removed += 1
                return ""
            if sid not in self.cited_ids:
                self.cited_ids.append(sid)
            return f"[{sid}]"
        parts = [p.strip() for p in inner.split(",")]
        if not parts or not all(p.isdigit() for p in parts):
            return f"[{inner}]"
        nums = [int(p) for p in parts]
        if any(n == 0 for n in nums):
            return f"[{inner}]"
        valid = [n for n in nums if n in self._source_map]
        self.removed += len(nums) - len(valid)
        for n in valid:
            if n not in self.cited_ids:
                self.cited_ids.append(n)
        if not valid:
            return ""
        return "[" + ", ".join(str(n) for n in valid) + "]"

    def finish(self) -> None:
        if self._tag_buf is not None:
            self._emit(self._tag_buf)
            self._tag_buf = None
        if self._bracket_buf is not None:
            self._emit(self._bracket_buf)
            self._bracket_buf = None
