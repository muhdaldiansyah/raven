"""Verified resumable HTTPS downloads."""
from contextlib import suppress
import hashlib
import os
import re
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

_CHUNK_BYTES = 1_048_576
_USER_AGENT = "raven-install/1.0"


class _HTTPSOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject non-HTTPS redirects before opening the redirected connection."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme.lower() != "https":
            with suppress(Exception):
                fp.close()
            raise RuntimeError(f"Refusing redirect to non-HTTPS URL: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_HTTPSOnlyRedirectHandler)


def _sha256_file(path: Path, *, cancel_event=None) -> str:
    with path.open("rb") as handle:
        if cancel_event is None:
            return hashlib.file_digest(handle, "sha256").hexdigest()
        digest = hashlib.sha256()
        while chunk := handle.read(_CHUNK_BYTES):
            if cancel_event.is_set():
                raise KeyboardInterrupt
            digest.update(chunk)
        if cancel_event.is_set():
            raise KeyboardInterrupt
        return digest.hexdigest()


def _format_bytes(count: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if count < 1024 or unit == "GiB":
            return f"{count:.1f} {unit}" if unit != "B" else f"{int(count)} B"
        count /= 1024
    return f"{count:.1f} GiB"


def _download(url: str, destination: Path, expected_sha256: str, expected_size: int | None = None,
              *, label: str = "", force: bool = False, cancel_event=None,
              progress=None, quiet: bool = False, on_bytes=None) -> Path:
    """on_bytes(written) reports this file's downloaded bytes, resumed bytes included."""
    def check_cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt

    check_cancel()
    if urllib.parse.urlsplit(url).scheme.lower() != "https":
        raise RuntimeError(f"Refusing non-HTTPS download URL: {url}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_name(destination.name + ".part")
    name = label or destination.name
    if force:
        part.unlink(missing_ok=True)

    offset = part.stat().st_size if part.is_file() else 0
    if expected_size is not None and offset == expected_size:
        if _sha256_file(part, cancel_event=cancel_event) == expected_sha256:
            check_cancel()
            os.replace(part, destination)
            return destination
        part.unlink()
        offset = 0
    elif expected_size is not None and offset > expected_size:
        part.unlink()
        offset = 0

    for attempt in range(2):
        check_cancel()
        headers = {"User-Agent": _USER_AGENT}
        if offset > 0:
            headers["Range"] = f"bytes={offset}-"
        try:
            response = _OPENER.open(urllib.request.Request(url, headers=headers), timeout=60)
        except urllib.error.HTTPError as error:
            if error.code == 416 and offset > 0 and attempt == 0:
                part.unlink(missing_ok=True)
                offset = 0
                continue
            raise RuntimeError(f"Download failed for {name}: HTTP {error.code}") from error
        except OSError as error:
            raise RuntimeError(f"Download failed for {name}: {error}") from error

        with response:
            final_url = response.geturl() if hasattr(response, "geturl") else url
            if final_url and urllib.parse.urlsplit(final_url).scheme.lower() != "https":
                raise RuntimeError(f"Refusing non-HTTPS download destination: {final_url}")

            status = getattr(response, "status", 200)
            if status not in (200, 206) or (status == 206 and offset == 0):
                raise RuntimeError(f"Unexpected HTTP {status} downloading {name}")

            resuming = offset > 0 and status == 206
            resp_headers = getattr(response, "headers", None)
            if resuming:
                content_range = resp_headers.get("Content-Range") if resp_headers is not None else None
                match = re.fullmatch(r"bytes ([0-9]+)-([0-9]+)/([0-9]+)", (content_range or "").strip())
                if not match:
                    raise RuntimeError(f"Invalid resume Content-Range for {name}")
                start, end, total_size = (int(x) for x in match.groups())
                if (start != offset or end != total_size - 1 or start > end
                        or (expected_size is not None and total_size != expected_size)):
                    raise RuntimeError(f"Invalid resume Content-Range for {name}")
                declared_length = resp_headers.get("Content-Length") if resp_headers else None
                if declared_length is not None and (not declared_length.strip().isdigit()
                        or int(declared_length.strip()) != end - start + 1):
                    raise RuntimeError(f"Invalid resume Content-Range for {name}")
            else:
                offset = 0

            length = resp_headers.get("Content-Length") if resp_headers is not None else None
            total = (offset + int(length.strip())) if (length and length.strip().isdigit()) else expected_size
            written, tty, last_report = offset, not quiet and sys.stderr.isatty(), 0.0
            note = f"Resuming {name} at {_format_bytes(offset)}..." if resuming else (
                f"Downloading {name} ({_format_bytes(total)})..." if total else f"Downloading {name}..."
            )
            if not quiet:
                print(note, file=sys.stderr, flush=True)
            with part.open("ab" if resuming else "wb") as out:
                while chunk := response.read(_CHUNK_BYTES):
                    check_cancel()
                    written += len(chunk)
                    if expected_size is not None and written > expected_size:
                        out.close()
                        part.unlink(missing_ok=True)
                        raise RuntimeError(f"Download exceeded expected size for {name}")
                    out.write(chunk)
                    if on_bytes is not None:
                        on_bytes(written)
                    now = time.monotonic()
                    if progress and now - last_report >= 0.25:
                        progress(f'Downloading model... {_format_bytes(written)} / {_format_bytes(total or expected_size or written)}')
                        last_report = now
                    if tty and (now - last_report >= 0.25 or (total and written >= total)):
                        pct = f" ({written * 100 / total:5.1f}%)" if total else ""
                        print(f"\r  {_format_bytes(written)}{pct}", end="", file=sys.stderr, flush=True)
                        last_report = now
            if tty:
                print(file=sys.stderr, flush=True)
            if expected_size is not None and written < expected_size:
                raise RuntimeError(
                    f"Incomplete download for {name} ({written}/{expected_size} bytes). Retry the download to resume."
                )
        break

    check_cancel()
    if progress:
        progress("Verifying SHA-256...")
    if not quiet:
        print(f"Verifying SHA-256 for {name}...", file=sys.stderr, flush=True)
    actual = _sha256_file(part, cancel_event=cancel_event)
    if actual != expected_sha256:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"SHA-256 mismatch for {name}: expected {expected_sha256}, got {actual}")
    check_cancel()
    os.replace(part, destination)
    return destination
