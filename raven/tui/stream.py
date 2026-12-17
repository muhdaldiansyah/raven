"""Incremental Markdown block commits for terminal scrollback."""
from raven.glyphs import _Glyphs
from raven.text import _sanitize
from .layout import _join_visual_lines, _merge_fragments
from .markdown import _FENCE_RE, _render_md_blocks


class _StreamBlockCommitter:
    """Incrementally commits completed Markdown blocks to scrollback while streaming the tail live."""

    def __init__(self, glyphs: _Glyphs) -> None:
        self._glyphs = glyphs
        self.reset()

    def reset(self, *, sender: str | None = "Raven") -> None:
        self.has_text = False
        self.pending_raw = ""
        self.started_emitted = False
        self.in_code = False
        self.code_lang = ""
        self.sender = sender

    def _find_safe_split(self, text: str) -> int:
        """Find byte/char index after the latest completed top-level block."""
        in_fence = self.in_code
        lines = text.splitlines(keepends=True)
        pos = 0
        split_at = 0
        for line in lines:
            pos += len(line)
            if not line.endswith("\n"):
                break
            stripped = line[:-1]
            if _FENCE_RE.match(stripped):
                in_fence = not in_fence
                if not in_fence:
                    split_at = pos
                continue
            if not in_fence and not stripped.strip():
                # Avoid splitting a pipe table header/separator away from rows; empty line always ends a block.
                split_at = pos
        return split_at

    def feed(self, chunk: str, width: int, max_live_lines: int) -> list[tuple[str, str]]:
        clean = _sanitize(chunk).replace("\r\n", "\n").replace("\r", "\n")
        if not clean:
            return []
        self.has_text = True
        if not self.started_emitted and not self.pending_raw:
            clean = clean.lstrip("\n")
            if not clean:
                return []
        self.pending_raw += clean

        out: list[tuple[str, str]] = []
        split_at = self._find_safe_split(self.pending_raw) if "\n" in clean else 0
        if split_at > 0:
            commit_text = self.pending_raw[:split_at]
            self.pending_raw = self.pending_raw[split_at:]
            out.extend(self._commit(commit_text, width, close_unclosed_code=False))

        # Safety cap: if an uncommitted block (e.g., long code block or list) grows taller than live viewport,
        # flush leading complete lines so the bottom composer never overflows or clips.
        if "\n" in self.pending_raw:
            preview, _, _ = _render_md_blocks(
                self.pending_raw, width, self._glyphs,
                first_marker=not self.started_emitted,
                sender=self.sender,
                in_code=self.in_code, code_lang=self.code_lang,
            )
            if len(preview) > max_live_lines:
                raw_lines = self.pending_raw.splitlines(keepends=True)
                keep = min(4, max(1, len(raw_lines) // 4))
                if len(raw_lines) > keep:
                    overflow_text = "".join(raw_lines[:-keep])
                    self.pending_raw = "".join(raw_lines[-keep:])
                    out.extend(self._commit(overflow_text, width, close_unclosed_code=False))

        return _merge_fragments(out)

    def _commit(self, text: str, width: int, *, close_unclosed_code: bool) -> list[tuple[str, str]]:
        # Strip trailing single newline before splitting into lines so we don't emit a phantom blank row.
        trailing_blank = text.endswith("\n\n")
        body = text[:-1] if text.endswith("\n") else text
        lines, self.in_code, self.code_lang = _render_md_blocks(
            body, width, self._glyphs,
            first_marker=not self.started_emitted,
            sender=self.sender,
            in_code=self.in_code, code_lang=self.code_lang,
            close_unclosed_code=close_unclosed_code,
        )
        if trailing_blank and lines and lines[-1]:
            lines.append([])
        if any(lines):
            self.started_emitted = True
        return _join_visual_lines(lines, trailing_newline=True)

    def render_live(self, width: int, max_live_lines: int) -> list[tuple[str, str]]:
        if not self.pending_raw.strip():
            return []
        lines, _, _ = _render_md_blocks(
            self.pending_raw, width, self._glyphs,
            first_marker=not self.started_emitted,
            sender=self.sender,
            in_code=self.in_code, code_lang=self.code_lang,
        )
        if not lines:
            return []
        if len(lines) > max_live_lines:
            lines = lines[-max_live_lines:]
        return _join_visual_lines(lines, trailing_newline=False)

    def flush(self, width: int) -> list[tuple[str, str]]:
        if not self.pending_raw and not self.in_code:
            return []
        remaining = self.pending_raw
        self.pending_raw = ""
        if not remaining.strip() and not self.in_code:
            return []
        return self._commit(remaining, width, close_unclosed_code=True)
