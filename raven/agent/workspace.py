"""Safe workspace-confined filesystem tools with symlink and stale-edit protection."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import difflib
from difflib import SequenceMatcher
import fnmatch
import hashlib
from itertools import islice
import os
from pathlib import Path
import re
import stat
import tempfile
import threading

from . import documents
from .pdf_read import PDFSnapshot
from .registry import ActionClass, ToolResult

MAX_READ_BYTES = 128 * 1024
MAX_WRITE_BYTES = 256 * 1024
MAX_SEARCH_FILE_BYTES = 256 * 1024
MAX_SEARCH_MATCHES = 50
MAX_LIST_ENTRIES = 200
_LOCATE_FILES = 5000  # files examined to resolve one missing path
_SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache"})
_SECRET_EXACT = frozenset({".env", ".npmrc", ".netrc", "id_rsa", "id_ed25519", "id_ecdsa", "credentials.json"})
_SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx")


def file_limit(path: Path, default: int = MAX_WRITE_BYTES) -> int:
    return documents.MAX_BYTES if path.suffix.lower() in documents.FORMATS else default


def _is_secret_path(path: Path) -> bool:
    name = path.name.lower()
    if name in _SECRET_EXACT or name.startswith(".env."):
        return True
    if any(name.endswith(suf) for suf in _SECRET_SUFFIXES):
        return True
    if any(part.casefold() in {".ssh", ".aws", ".raven-owner"} for part in path.parts):
        return True
    return False


def _python_syntax_note(path: Path, source: bytes) -> str:
    """Fast in-process stdlib syntax check for Python files (WP04 verification feedback)."""
    if path.suffix.lower() != ".py":
        return ""
    try:
        compile(source, path.name, "exec", dont_inherit=True)
        return " Syntax check: OK."
    except SyntaxError as exc:
        line_info = f" at line {exc.lineno}" if exc.lineno else ""
        return f" Syntax warning: SyntaxError{line_info}: {exc.msg}."


class WorkspaceError(ValueError):
    """Raised when a workspace path or mutation violates safety boundaries."""


class StaleFile(WorkspaceError):
    """The file no longer matches the version used to prepare the change."""


Fingerprint = tuple[int, int, int, int, int, str]
# Fingerprints measure an open handle. On Windows a path stat can report a different ctime.
READ_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)


@dataclass(frozen=True)
class FileChange:
    path: str
    previous: bytes | None
    source: bytes
    expected: Fingerprint | None


ApplyChange = Callable[[FileChange, Callable[[], ToolResult]], ToolResult]


def _edit_failure(code: str, message: str, *, excerpt: str = "", status: str = "error") -> ToolResult:
    return ToolResult(False, excerpt, f"{code}: {message}", ActionClass.WORKSPACE_WRITE,
                      effect_status=status, code=code)


def _closest_excerpt(source: str, old_text: str) -> str:
    anchor = next((line.strip()[:120] for line in old_text.splitlines() if line.strip()), "")
    if not anchor:
        return ""
    lines = source.splitlines()
    best, score = None, 0.55
    seen = set()
    for index, line in enumerate(lines):
        key = line.strip()[:120]
        if not key or key in seen:
            continue
        seen.add(key)
        ratio = SequenceMatcher(None, anchor, key).ratio()
        if ratio > score:
            best, score = index, ratio
        if score == 1 or len(seen) >= 1024:
            break
    if best is None:
        return ""
    start, end = max(0, best - 1), min(len(lines), best + 3)
    return "Closest source region (use exact text):\n" + "\n".join(
        f"{index + 1}: {lines[index][:120]}" for index in range(start, end)
    )


class Workspace:
    """Anchored workspace boundary with path validation, symlink checks, and stale-file detection."""

    def __init__(self, root: Path | str) -> None:
        resolved = Path(root).resolve(strict=True)
        if any(part.casefold() == ".raven-owner" for part in resolved.parts):
            raise WorkspaceError("Private owner state cannot be a workspace")
        if not resolved.is_dir():
            raise WorkspaceError(f"Workspace root is not a directory: {resolved}")
        st = os.stat(resolved)
        self.root: Path = resolved
        self.identity: tuple[int, int] = (st.st_dev, st.st_ino)
        self._fingerprints: dict[Path, Fingerprint] = {}
        self._pdf: dict[Path, tuple[Fingerprint, PDFSnapshot]] = {}
        self._external: Path | None = None

    def for_operation(self, raw: str, *, recursive: bool = False) -> "Workspace":
        """After approval, anchor an outside operation without changing the session grant."""
        target = Path(raw)
        if not target.is_absolute() or target.is_relative_to(self.root):
            return self
        if ".." in target.parts or _is_secret_path(target):
            raise WorkspaceError("Unsafe external path")
        if os.name == "nt" and (target.drive.startswith("\\") or any(
                ":" in part or part.endswith((" ", ".")) for part in target.parts[1:])):
            raise WorkspaceError("External paths must be local and cannot contain aliases or streams")
        if target.is_symlink() or (os.name == "nt" and target.is_junction()):
            raise WorkspaceError("External links are not supported")
        directory = target if recursive and target.is_dir() else target.parent
        scoped = Workspace(directory)
        if scoped.root != directory:
            raise WorkspaceError("Use the real path without symbolic links")
        scoped._external = target
        scoped._fingerprints = self._fingerprints
        scoped._pdf = self._pdf
        return scoped

    def forget_reads(self) -> None:
        self._fingerprints.clear()
        self._pdf.clear()

    def _forget_file(self, target: Path) -> None:
        self._fingerprints.pop(target, None)
        self._pdf.pop(target, None)

    def verify_root(self) -> None:
        try:
            st = os.stat(self.root)
        except OSError as exc:
            raise WorkspaceError(f"Workspace root is no longer accessible: {exc}") from exc
        if (st.st_dev, st.st_ino) != self.identity:
            raise WorkspaceError("Workspace root identity changed unexpectedly")

    def resolve_path(self, raw: str, *, allow_missing: bool = False, for_write: bool = False) -> Path:
        self.verify_root()
        if not isinstance(raw, str) or not raw.strip() or "\0" in raw:
            raise WorkspaceError("Path must be a non-empty string without NUL bytes")
        candidate = Path(raw)
        if self._external is not None:
            if self.root != self._external and candidate != self._external:
                raise WorkspaceError("Outside the approved file")
            if for_write and any(part.casefold() == ".git" for part in candidate.parts):
                raise WorkspaceError("Direct writes inside .git are not allowed")
        if candidate.is_absolute():
            try:
                rel = candidate.relative_to(self.root)
            except ValueError as exc:
                raise WorkspaceError(f"Path outside workspace root: {raw}") from exc
        else:
            rel = candidate

        if os.name == "nt" and (rel.anchor or any(":" in part or part.endswith((" ", "."))
                                                  for part in rel.parts)):
            raise WorkspaceError("Drive-relative paths, aliases and alternate streams are not allowed")

        # Walk component by component to block traversal and symlink escapes.
        current = self.root
        for part in rel.parts:
            if part in ("", "."):
                continue
            if part == "..":
                raise WorkspaceError(f"Path traversal not allowed: {raw}")
            if for_write and part.casefold() == ".git":
                raise WorkspaceError("Direct writes inside .git are not allowed")
            nxt = current / part
            if os.name == "nt" and nxt.is_junction():
                raise WorkspaceError("Workspace junctions are not supported")
            if nxt.is_symlink():
                if for_write or self._external is not None:
                    raise WorkspaceError(f"Refusing to follow symlink: {raw}")
                target = nxt.resolve()
                try:
                    target.relative_to(self.root)
                except ValueError as exc:
                    raise WorkspaceError(f"Symlink escapes workspace root: {raw}") from exc
                current = target
            else:
                current = nxt

        # Final canonical containment verification.
        resolved = current.resolve() if current.exists() else (current.parent.resolve() / current.name)
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceError(f"Resolved path escapes workspace root: {raw}") from exc

        if self._external is not None and resolved != current:
            raise WorkspaceError("External path changed during validation")
        if _is_secret_path(resolved.relative_to(self.root)):
            raise WorkspaceError(f"Access to sensitive secret file is blocked: {raw}")
        if not allow_missing and not resolved.exists():
            raise WorkspaceError(f"Path does not exist: {raw}")
        return resolved

    def locate(self, raw: str, cancel_event=None) -> tuple[str | None, tuple[str, ...]]:
        """Name the one existing file a missing relative path unambiguously means, else the nearest names.

        Only the workspace's own folder name repeated as a prefix (demo/x in .../demo) or the only file
        with that name qualifies. Lexical and bounded; never outside the root or past the secret filter.
        """
        if self._external is not None or not isinstance(raw, str) or not raw.strip() or "\0" in raw:
            return None, ()
        wanted = Path(raw)
        if wanted.is_absolute():
            try:
                wanted = wanted.relative_to(self.root)
            except ValueError:
                return None, ()
        if not wanted.parts or ".." in wanted.parts:
            return None, ()
        try:
            self.resolve_path(str(wanted))
            return None, ()
        except WorkspaceError as exc:
            if not str(exc).startswith("Path does not exist"):
                return None, ()
        if wanted.parts[0] == self.root.name:
            try:
                return self.rel(self.resolve_path(str(Path(*wanted.parts[1:]) if len(wanted.parts) > 1 else "."))), ()
            except WorkspaceError:
                pass
        exact, folded, names = [], [], {}
        for path in islice(self._files(self.root, "", cancel_event), _LOCATE_FILES):
            relative = path.relative_to(self.root)
            names.setdefault(relative.name, str(relative))
            if relative.name == wanted.name:
                exact.append(str(relative))
            elif relative.name.casefold() == wanted.name.casefold():
                folded.append(str(relative))
        # Bind only when no other file shares the name, even in another letter case.
        found = exact + folded
        if len(found) == 1:
            return found[0], ()
        if found:
            return None, tuple(found[:5])
        close = difflib.get_close_matches(wanted.name, sorted(names), n=3, cutoff=0.8)
        return None, tuple(names[name] for name in close)

    def rel(self, path: Path) -> str:
        if self._external is not None:
            return str(path)
        try:
            return str(path.relative_to(self.root)) or "."
        except ValueError:
            return str(path)

    def _read_bytes_safe(self, path: Path, max_bytes: int = MAX_READ_BYTES) -> tuple[bytes, os.stat_result]:
        self.verify_root()
        try:
            fd = os.open(path, READ_FLAGS)
        except OSError as exc:
            raise WorkspaceError(f"Cannot open file safely: {exc}") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise WorkspaceError(f"Not a regular file: {self.rel(path)}")
            if st.st_nlink != 1:
                raise WorkspaceError("Cannot establish scope for a multiply linked file.")
            checked = self.resolve_path(self.rel(path))
            if checked != path or not os.path.samestat(st, checked.stat()):
                raise StaleFile("Path changed while opening the file.")
            if st.st_size > max_bytes:
                raise WorkspaceError(f"File exceeds {max_bytes} byte limit ({st.st_size} bytes)")
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = os.read(fd, min(65536, max_bytes - total + 1))
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise WorkspaceError(f"File exceeds {max_bytes} byte limit")
                chunks.append(chunk)
            after = os.fstat(fd)
            if (st.st_size, st.st_mtime_ns, st.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise StaleFile(f"File changed during read: {self.rel(path)}")
            return b"".join(chunks), st
        finally:
            os.close(fd)

    @staticmethod
    def _make_fingerprint(data: bytes, st: os.stat_result) -> Fingerprint:
        return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size, hashlib.sha256(data).hexdigest())

    def fingerprint(self, path: str) -> Fingerprint | None:
        """Measure the live version without granting the read prerequisite for edits."""
        target = self.resolve_path(path, allow_missing=True, for_write=True)
        if not target.exists():
            return None
        source, metadata = self._read_bytes_safe(target, file_limit(target))
        return self._make_fingerprint(source, metadata)

    def last_fingerprint(self, path: str) -> Fingerprint | None:
        return self._fingerprints.get(self.root / path)

    def _atomic_write(self, target: Path, data: bytes, *, mode: int | None,
                      expected: Fingerprint | None) -> None:
        self.verify_root()
        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-verify parent stays inside root after mkdir.
        try:
            target.parent.resolve().relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceError("Target parent escapes workspace root") from exc
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".raven-tmp-", delete=False) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
                written = os.fstat(tmp.fileno())
            if mode is not None:
                os.chmod(tmp_path, stat.S_IMODE(mode))
            if self.resolve_path(self.rel(target), allow_missing=True, for_write=True) != target:
                raise StaleFile(f"Edit target changed: {self.rel(target)}")
            if expected is None:
                try:
                    if os.name == "nt":
                        os.rename(tmp_path, target)
                        tmp_path = None
                    else:
                        os.link(tmp_path, target)
                except FileExistsError as exc:
                    raise StaleFile(f"File was created concurrently: {self.rel(target)}") from exc
            else:
                try:
                    current, metadata = self._read_bytes_safe(target, file_limit(target))
                except WorkspaceError as exc:
                    raise StaleFile(f"File changed before publication: {self.rel(target)}") from exc
                if self._make_fingerprint(current, metadata) != expected:
                    raise StaleFile(f"File changed before publication: {self.rel(target)}")
                os.replace(tmp_path, target)
                tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
        self._forget_file(target)
        try:
            if os.name == "nt":
                # On Windows path stat and fstat can report different ctimes.
                # Measure the published file the same way later reads will.
                published, st = self._read_bytes_safe(target, file_limit(target))
                if published != data:
                    return
            else:
                st = os.lstat(target)
        except (OSError, WorkspaceError):
            return  # Publication succeeded. The target became inaccessible before it could be recorded.
        if (st.st_dev, st.st_ino) == (written.st_dev, written.st_ino):
            self._fingerprints[target] = self._make_fingerprint(data, st)

    def _publish_change(self, target: Path, source: bytes, previous: bytes | None,
                        metadata: os.stat_result | None, verb: str, apply: ApplyChange | None) -> ToolResult:
        path = self.rel(target)
        if previous == source:
            return _edit_failure("NO_CHANGE", "The proposed edit is identical to the existing source. No file was modified.",
                                 status="unchanged")
        expected = self._make_fingerprint(previous, metadata) if metadata is not None else None

        def publish() -> ToolResult:
            try:
                self._atomic_write(target, source, mode=metadata.st_mode if metadata else None, expected=expected)
            except StaleFile as exc:
                return _edit_failure("STALE_FILE", str(exc))
            except (WorkspaceError, OSError) as exc:
                return _edit_failure("INVALID_EDIT", f"{verb.capitalize()} failed: {exc}")
            message = f"Edited {path} successfully." if verb == "edit" else f"Wrote {len(source)} bytes to {path}."
            if apply is None:
                message += _python_syntax_note(target, source)
            return ToolResult(True, message, action_class=ActionClass.WORKSPACE_WRITE, target_path=path,
                              summary=f"{verb} {path}", source_changed=True)

        return publish() if apply is None else apply(FileChange(path, previous, source, expected), publish)

    def _files(self, target: Path, pattern: str, cancel_event, *, list_links=False):
        """Yield in display order. Only listings may show links within the root."""
        for directory, dirs, names in os.walk(target, followlinks=False):
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
            parent = Path(directory)
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and not _is_secret_path(Path(d))
                             and not (os.name == "nt" and (parent / d).is_junction()))
            for name in sorted(names):
                if cancel_event is not None and cancel_event.is_set():
                    raise KeyboardInterrupt
                path = parent / name
                relative = path.relative_to(self.root)
                if _is_secret_path(relative):
                    continue
                if pattern and not (fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(str(relative), pattern)):
                    continue
                if path.is_symlink():
                    if not list_links:
                        continue
                    try:
                        path.resolve().relative_to(self.root)
                    except (ValueError, OSError, RuntimeError):
                        continue
                yield path

    def list_files(self, path: str = ".", pattern: str = "", max_entries: int = 100, *,
                   cancel_event: threading.Event | None = None) -> ToolResult:
        try:
            target = self.resolve_path(path)
        except WorkspaceError as exc:
            return ToolResult(ok=False, output="", error=str(exc), effect_status="error")
        if not target.is_dir():
            return ToolResult(ok=False, output="", error=f"Not a directory: {path}", effect_status="error")

        limit = min(max(1, max_entries), MAX_LIST_ENTRIES)
        entries = [self.rel(p) for p in islice(self._files(target, pattern, cancel_event, list_links=True), limit + 1)]
        truncated = len(entries) > limit
        if truncated:
            entries.pop()
        header = f"Files in {self.rel(target)} ({len(entries)}" + ("+, truncated" if truncated else "") + "):"
        body = "\n".join(entries) if entries else "(no matching files)"
        return ToolResult(ok=True, output=f"{header}\n{body}", truncated=truncated, summary=f"list {self.rel(target)}")

    def search_files(self, query: str, path: str = ".", glob: str = "", *,
                     cancel_event: threading.Event | None = None) -> ToolResult:
        if not query:
            return ToolResult(ok=False, output="", error="Search query must not be empty", effect_status="error")
        try:
            target = self.resolve_path(path)
        except WorkspaceError as exc:
            return ToolResult(ok=False, output="", error=str(exc), effect_status="error")

        try:
            regex = re.compile(query)
        except re.error:
            regex = re.compile(re.escape(query))

        files = (target,) if target.is_file() else self._files(target, glob, cancel_event)
        matches: list[str] = []
        truncated = False
        for fpath in files:
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
            try:
                data, _ = self._read_bytes_safe(fpath, max_bytes=MAX_SEARCH_FILE_BYTES)
            except WorkspaceError:
                continue
            if b"\0" in data:
                continue
            text = data.decode("utf-8", errors="replace")
            rel_p = self.rel(fpath)
            for lineno, line in enumerate(text.splitlines(), 1):
                if regex.search(line):
                    clipped = line[:200] + ("..." if len(line) > 200 else "")
                    matches.append(f"{rel_p}:{lineno}: {clipped}")
                    if len(matches) >= MAX_SEARCH_MATCHES:
                        truncated = True
                        break
            if truncated:
                break

        if not matches:
            return ToolResult(ok=True, output=f"No matches for {query!r} in {self.rel(target)}.",
                              summary=f"search {query!r}")
        suffix = f"\n... (stopped at {MAX_SEARCH_MATCHES} matches)" if truncated else ""
        return ToolResult(ok=True, output="\n".join(matches) + suffix, truncated=truncated,
                          summary=f"search {query!r} ({len(matches)} matches)")

    def read_file(self, path: str, start_line: int | None = None, end_line: int | None = None,
                  *, cursor: str | None = None, cancel_event: threading.Event | None = None) -> ToolResult:
        try:
            target = self.resolve_path(path)
            data, st = self._read_bytes_safe(target, file_limit(target, MAX_READ_BYTES))
            suffix = target.suffix.lower()
            if suffix == ".pdf":
                # Only reuse parsing. Authorization and the checked, bounded
                # snapshot (including the byte digest) are fresh for every call.
                fingerprint = self._make_fingerprint(data, st)
                cached = self._pdf.get(target)
                if cached and cached[0] == fingerprint:
                    snapshot = cached[1]
                else:
                    if cached:
                        self._pdf.clear()
                    if cursor is not None:
                        raise documents.DocumentError("PDF changed or cursor expired. Read again without cursor.")
                    snapshot = PDFSnapshot.build(documents.pdf_pages(data, cancel_event))
                result = snapshot.read(self.rel(target), start_line, end_line, cursor)
                if cancel_event is not None and cancel_event.is_set():
                    raise KeyboardInterrupt
                self._pdf.clear()
                self._pdf[target] = fingerprint, snapshot
                self._fingerprints[target] = fingerprint
                return result
            if cursor is not None:
                raise WorkspaceError("Only PDF reads support cursor.")
            if suffix in documents.FORMATS:
                text = documents.document(suffix, data)
            elif b"\0" in data:
                raise WorkspaceError(f"Binary file cannot be read as text: {path}")
            else:
                text = data.decode("utf-8", errors="replace")
        except (WorkspaceError, documents.DocumentError) as exc:
            return ToolResult(ok=False, output="", error=str(exc), effect_status="error")
        self._fingerprints[target] = self._make_fingerprint(data, st)
        lines = text.splitlines()
        total = len(lines)
        start = max(1, start_line or 1)
        end = min(total, max(start, 200 if end_line is None else end_line))
        slice_lines = [f"{i}: {lines[i - 1]}" for i in range(start, end + 1)]
        header = f"File: {self.rel(target)} (lines {start}-{end} of {total})"
        truncated = end < total
        return ToolResult(
            ok=True,
            output=header + "\n" + "\n".join(slice_lines),
            truncated=truncated,
            target_path=self.rel(target),
            summary=f"read {self.rel(target)}:{start}-{end}",
        )

    def write_file(self, path: str, content: str, overwrite: bool = False,
                   *, apply: ApplyChange | None = None) -> ToolResult:
        try:
            source = content.encode("utf-8")
            if b"\0" in source or len(source) > MAX_WRITE_BYTES:
                return _edit_failure("INVALID_EDIT", f"Content must be text up to {MAX_WRITE_BYTES} bytes.")
            target = self.resolve_path(path, allow_missing=True, for_write=True)
            previous, metadata = None, None
            suffix = target.suffix.lower()
            if target.exists():
                if suffix in documents.FORMATS:
                    return _edit_failure("INVALID_EDIT", "Cannot overwrite a document. Use edit_file or a new path.")
                if not overwrite:
                    return _edit_failure("INVALID_EDIT", f"File already exists: {self.rel(target)}. Use edit_file or overwrite.")
                previous, metadata = self._read_bytes_safe(target, file_limit(target))
                expected = self._fingerprints.get(target)
                if expected is not None and self._make_fingerprint(previous, metadata) != expected:
                    raise StaleFile(f"Stale file: {self.rel(target)} was modified externally since last read.")
            elif suffix in documents.FORMATS:
                source = documents.document(suffix, None, content=content)
        except StaleFile as exc:
            return _edit_failure("STALE_FILE", str(exc))
        except (WorkspaceError, UnicodeError, documents.DocumentError) as exc:
            return _edit_failure("INVALID_EDIT", str(exc))
        return self._publish_change(target, source, previous, metadata, "write", apply)

    def edit_file(self, path: str, old_text: str, new_text: str, *, apply: ApplyChange | None = None) -> ToolResult:
        if (not old_text and Path(path).suffix.lower() != ".pdf") or "\0" in old_text or "\0" in new_text:
            return _edit_failure("INVALID_EDIT", "Provide nonempty old_text and text without NUL bytes.")
        try:
            target = self.resolve_path(path, allow_missing=True, for_write=True)
            if not target.exists():
                return _edit_failure("FILE_NOT_FOUND", f"File not found: {self.rel(target)}.")
            previous, metadata = self._read_bytes_safe(target, file_limit(target))
            expected = self._fingerprints.get(target)
            if expected is None:
                return _edit_failure("INVALID_EDIT", "Read the target with read_file before editing it.")
            if self._make_fingerprint(previous, metadata) != expected:
                raise StaleFile(f"Stale file: {self.rel(target)} changed externally since last read; re-read before editing.")
            suffix = target.suffix.lower()
            if suffix in documents.FORMATS:
                source = previous if old_text == new_text else documents.document(
                    suffix, previous, content=new_text, old_text=old_text)
                return self._publish_change(target, source, previous, metadata, "edit", apply)
            text = previous.decode("utf-8")
            # read_file displays logical lines. Restore only an unambiguous ending,
            # before matching so a leading LF cannot split a CRLF pair.
            if "\r\n" in text and "\r" not in old_text and "\r" not in new_text:
                remainder = text.replace("\r\n", "")
                if "\r" not in remainder and "\n" not in remainder:
                    old_text = old_text.replace("\n", "\r\n")
                    new_text = new_text.replace("\n", "\r\n")
            start = text.find(old_text)
            if start < 0:
                if new_text and new_text in text:
                    return _edit_failure("REPLACEMENT_PRESENT", "old_text not found and new_text is already present.")
                return _edit_failure("TARGET_NOT_FOUND", f"old_text not found in {self.rel(target)}.",
                                     excerpt=_closest_excerpt(text, old_text))
            if old_text == new_text:
                return self._publish_change(target, previous, previous, metadata, "edit", apply)
            second = text.find(old_text, start + 1)
            if second >= 0:
                lines = (text.count("\n", 0, start) + 1, text.count("\n", 0, second) + 1)
                return _edit_failure("AMBIGUOUS_MATCH", f"old_text matched repeatedly (lines {lines[0]} and {lines[1]}); "
                                     "provide more surrounding context.")
            source = (text[:start] + new_text + text[start + len(old_text):]).encode("utf-8")
            if len(source) > MAX_WRITE_BYTES:
                return _edit_failure("INVALID_EDIT", f"Edited file exceeds {MAX_WRITE_BYTES} byte limit.")
        except StaleFile as exc:
            return _edit_failure("STALE_FILE", str(exc))
        except (WorkspaceError, UnicodeError, documents.DocumentError) as exc:
            return _edit_failure("INVALID_EDIT", str(exc))
        return self._publish_change(target, source, previous, metadata, "edit", apply)

    def delete_file(self, path: str, *, cancel_event: threading.Event | None = None) -> ToolResult:
        """Remove only the approved regular file. Never follow links or recurse."""
        try:
            target = self.resolve_path(path, for_write=True)
            name = self.rel(target)
            metadata = target.lstat()
            if not stat.S_ISREG(metadata.st_mode):
                raise WorkspaceError("Deletion requires a single regular file.")
            expected = self._fingerprints.get(target)
            if expected is not None:
                # Keep the original path metadata for the final unlink check.
                data, opened = self._read_bytes_safe(target, file_limit(target))
                if not os.path.samestat(metadata, opened) or self._make_fingerprint(data, opened) != expected:
                    raise StaleFile(f"{name} changed since last read. Read it again before deleting.")
            # Pin the parent where supported so a later symlink swap cannot redirect unlink.
            parent = None
            if os.unlink in os.supports_dir_fd:
                parent = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                entry = target.name if parent is not None else target
                if self.resolve_path(path, for_write=True) != target:
                    raise StaleFile(f"Delete target changed: {name}")
                current = os.stat(entry, dir_fd=parent, follow_symlinks=False)
                if not os.path.samestat(metadata, current) or current.st_ctime_ns != metadata.st_ctime_ns:
                    raise StaleFile(f"Delete target changed: {name}")
                if cancel_event is not None and cancel_event.is_set():
                    raise KeyboardInterrupt
                os.unlink(entry, dir_fd=parent)
            finally:
                if parent is not None:
                    os.close(parent)
        except (WorkspaceError, OSError) as exc:
            return ToolResult(False, "", str(exc), ActionClass.DESTRUCTIVE, effect_status="error",
                              code="STALE_FILE" if isinstance(exc, StaleFile) else "INVALID_DELETE")
        self._forget_file(target)
        return ToolResult(True, f"Deleted {name!r}.", action_class=ActionClass.DESTRUCTIVE,
                          target_path=name, summary=f"deleted {name!r}", source_changed=True)
