"""Isolated bounded DDGS worker and subprocess management."""
from collections.abc import Callable
from contextlib import suppress
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time

from raven.errors import RavenError
from raven.engine.process import _attach_windows_job, _close_windows_job
from raven.paths import local_path, _install_hint
from .config import (
    _SEARCH_VERSION, _SEARCH_DIR, _SEARCH_MAX_RESULTS, _SEARCH_HTTP_TIMEOUT,
    _SEARCH_BACKEND, _SEARCH_REGION, _SEARCH_SAFESEARCH, _SEARCH_DEADLINE_SECONDS,
    _SEARCH_OUTPUT_BYTES,
)
from .protocol import _privacy_block_reason
from .evidence import SearchEvidence, _error_evidence, _normalize_search_results, _SEARCH_STATUS_MESSAGES


def _search_worker_main() -> int:
    """Internal bounded DDGS worker invoked inside an isolated subprocess."""
    logging.disable(logging.CRITICAL)

    def _emit(payload: dict[str, object]) -> int:
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        os._exit(0)

    try:
        raw = sys.stdin.buffer.read(65_537)
        if not raw or len(raw) > 65_536:
            return _emit({"status": "invalid_query", "results": []})
        req = json.loads(raw.decode("utf-8"))
        if not isinstance(req, dict):
            return _emit({"status": "invalid_query", "results": []})
        query = req.get("query")
        search_dir = req.get("search_dir")
        max_results = int(req.get("max_results", _SEARCH_MAX_RESULTS))
        timeout = int(req.get("timeout", _SEARCH_HTTP_TIMEOUT))
        backend = str(req.get("backend", _SEARCH_BACKEND))
        region = str(req.get("region", _SEARCH_REGION))
        safesearch = str(req.get("safesearch", _SEARCH_SAFESEARCH))
        if not isinstance(query, str) or not query.strip():
            return _emit({"status": "invalid_query", "results": []})
        if isinstance(search_dir, str) and search_dir and search_dir not in sys.path:
            sys.path.insert(0, search_dir)
        try:
            import ddgs
            from ddgs import DDGS
            from ddgs.exceptions import DDGSException, RatelimitException, TimeoutException
            if getattr(ddgs, "__version__", None) != _SEARCH_VERSION:
                return _emit({"status": "unavailable", "results": [], "reason": "version_mismatch"})
        except ImportError:
            return _emit({"status": "unavailable", "results": [], "reason": "missing_dependency"})

        try:
            with DDGS(timeout=timeout, verify=True) as client:
                rows = client.text(
                    query,
                    region=region,
                    safesearch=safesearch,
                    max_results=max_results,
                    backend=backend,
                )
        except RatelimitException:
            return _emit({"status": "rate_limited", "results": []})
        except TimeoutException:
            return _emit({"status": "timeout", "results": []})
        except DDGSException as error:
            msg = str(error).lower()
            if "no results found" in msg:
                return _emit({"status": "no_results", "results": []})
            if "timed out" in msg or "timeout" in msg:
                return _emit({"status": "timeout", "results": []})
            if "ratelimit" in msg or "429" in msg:
                return _emit({"status": "rate_limited", "results": []})
            return _emit({"status": "unavailable", "results": []})
        except Exception:
            return _emit({"status": "unavailable", "results": []})

        if not rows:
            return _emit({"status": "no_results", "results": []})
        slim = [
            {
                "title": r.get("title", ""),
                "href": r.get("href") or r.get("url") or "",
                "body": r.get("body") or r.get("snippet") or "",
            }
            for r in list(rows)[: max_results * 2]
            if isinstance(r, dict)
        ]
        return _emit({"status": "ok", "results": slim})
    except Exception:
        return _emit({"status": "unavailable", "results": []})


def _kill_process_tree(proc: subprocess.Popen, job: int | None = None) -> None:
    if os.name == "nt":
        _close_windows_job(job)
        if proc.poll() is None:
            with suppress(OSError):
                proc.kill()
        with suppress(OSError, subprocess.TimeoutExpired):
            proc.wait(timeout=1.0)
        return
    if proc.poll() is None:
        with suppress(OSError):
            os.killpg(proc.pid, signal.SIGTERM)
        with suppress(OSError):
            proc.terminate()
        try:
            proc.wait(timeout=0.3)
        except subprocess.TimeoutExpired:
            with suppress(OSError):
                os.killpg(proc.pid, signal.SIGKILL)
            with suppress(OSError):
                proc.kill()
            with suppress(OSError):
                proc.wait(timeout=2.0)


def _search_worker_command() -> list[str]:
    bootstrap = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "from raven.tools.web_search import _search_worker_main; raise SystemExit(_search_worker_main())"
    )
    return [sys.executable, "-B", "-c", bootstrap, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))]


def _run_worker(command: list[str], payload: bytes, *, deadline_seconds: float, output_cap: int,
                cancel_event: threading.Event | None,
                child_poll: Callable[[], int | None] | None) -> tuple[str, bytes]:
    """Run one isolated worker under a parent-owned deadline: ok | timeout | overflow."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("LLAMA_")}
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    popen_kwargs = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )

    job: int | None = None
    proc = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        close_fds=True,
        **popen_kwargs,
    )

    chunks: list[bytes] = []
    overflow = threading.Event()
    reader_done = threading.Event()

    def _read_stdout() -> None:
        total = 0
        try:
            assert proc.stdout is not None
            while data := proc.stdout.read(4096):
                total += len(data)
                if total > output_cap:
                    overflow.set()
                    return
                chunks.append(data)
        except OSError:
            pass
        finally:
            reader_done.set()

    reader = threading.Thread(target=_read_stdout, daemon=True)
    deadline = time.monotonic() + max(0.05, deadline_seconds)
    try:
        job = _attach_windows_job(proc)
        reader.start()
        assert proc.stdin is not None
        try:
            proc.stdin.write(payload)
            proc.stdin.flush()
        except OSError:
            pass
        finally:
            with suppress(OSError):
                proc.stdin.close()

        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
            if child_poll is not None and (code := child_poll()) is not None:
                raise RavenError(f"The managed model server exited with code {code}")
            if overflow.is_set():
                return "overflow", b""
            left = deadline - time.monotonic()
            if left <= 0:
                return "timeout", b""
            if reader_done.wait(timeout=min(0.05, left)):
                with suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=min(0.2, max(0.01, deadline - time.monotonic())))
                break
    except BaseException:
        _kill_process_tree(proc, job)
        job = None
        raise
    finally:
        if proc.poll() is None:
            _kill_process_tree(proc, job)
            job = None
        else:
            _close_windows_job(job)
            job = None
        for stream in (proc.stdin, proc.stdout):
            if stream is not None:
                with suppress(OSError):
                    stream.close()
        if reader.ident is not None:
            reader.join(timeout=1.0)

    return ("overflow", b"") if overflow.is_set() else ("ok", b"".join(chunks).strip())


def _execute_web_search(
    query: str,
    *,
    deadline_seconds: float = _SEARCH_DEADLINE_SECONDS,
    cancel_event: threading.Event | None = None,
    child_poll: Callable[[], int | None] | None = None,
) -> SearchEvidence:
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    if _privacy_block_reason(query) is not None:
        return _error_evidence("privacy_blocked")

    search_dir = local_path(_SEARCH_DIR)
    payload = json.dumps({
        "query": query,
        "search_dir": str(search_dir),
        "max_results": _SEARCH_MAX_RESULTS,
        "timeout": _SEARCH_HTTP_TIMEOUT,
        "backend": _SEARCH_BACKEND,
        "region": _SEARCH_REGION,
        "safesearch": _SEARCH_SAFESEARCH,
    }, ensure_ascii=False, allow_nan=False).encode("utf-8")

    outcome, raw_out = _run_worker(_search_worker_command(), payload, deadline_seconds=deadline_seconds,
                                   output_cap=_SEARCH_OUTPUT_BYTES, cancel_event=cancel_event,
                                   child_poll=child_poll)
    if outcome == "timeout":
        return _error_evidence("timeout")
    if outcome != "ok" or not raw_out:
        return _error_evidence("unavailable")
    try:
        doc = json.loads(raw_out.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return _error_evidence("unavailable")
    if not isinstance(doc, dict):
        return _error_evidence("unavailable")
    status = doc.get("status")
    if status == "ok":
        return _normalize_search_results(doc.get("results"))
    if status == "unavailable" and doc.get("reason") == "missing_dependency":
        return _error_evidence(
            "unavailable",
            f"Web search dependency is missing. Run `{_install_hint()}` first. Do not call tools again; inform the user clearly.",
        )
    if isinstance(status, str) and status in _SEARCH_STATUS_MESSAGES:
        return _error_evidence(status)
    return _error_evidence("unavailable")
