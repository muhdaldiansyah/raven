"""Streaming chat completion transport with cancellation and bounded output."""
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
import json
import queue
import socket
import threading
import time

from raven.errors import RavenError
from .control import _HOST, _REPLY_BYTES
from .sse import _iter_sse_events, _parse_sse_chunk, _accumulate_tool_deltas, _update_metrics

_CHAT_SECONDS = 180
_REQUEST_BYTES = 65_536


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class _StreamOutcome:
    text: str
    finish: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    decode_tps: float | None = None
    predicted_ms: float | None = None
    tool_calls: tuple[ToolCall, ...] = ()


class _Call1TextGuard:
    """Hold back only leading whitespace / raw <tool_call prefix on Call #1."""

    _TAG = "<tool_call>"

    def __init__(self, sink: Callable[[str], None] | None) -> None:
        self._sink = sink
        self._held = ""
        self._flushed = False
        self._suppressed = False

    def suppress(self) -> None:
        self._suppressed = True
        self._held = ""

    def feed(self, text: str) -> None:
        if self._suppressed or not text:
            return
        if self._flushed:
            if self._sink is not None:
                self._sink(text)
            return
        self._held += text
        stripped = self._held.lstrip()
        if not stripped:
            if len(self._held) > 16:
                self._flush()
            return
        lower = stripped.lower()
        if len(lower) < len(self._TAG) and self._TAG.startswith(lower):
            return
        if lower.startswith(self._TAG):
            self._suppressed = True
            self._held = ""
            raise RavenError("Unsupported raw tool-call output from model server")
        self._flush()

    def finish(self) -> None:
        if not self._suppressed and self._held:
            self._flush()

    def _flush(self) -> None:
        self._flushed = True
        if self._held and self._sink is not None:
            self._sink(self._held)
        self._held = ""


def _has_reasoning(chunk: dict) -> bool:
    choices = chunk.get("choices")
    delta = choices[0].get("delta") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
    return isinstance(delta, dict) and bool(delta.get("reasoning_content"))


def _client_decode_rate(metrics, first_at: float | None, end: float):
    """Fill decode rate from the client clock when the server reported no timings:
    tokens after the first one over the time since the first one arrived."""
    in_tok, out_tok, tps, pred_ms = metrics
    if tps is None and first_at is not None and out_tok is not None and out_tok > 1 and end > first_at:
        seconds = end - first_at
        tps, pred_ms = (out_tok - 1) / seconds, seconds * 1000.0
    return in_tok, out_tok, tps, pred_ms


def _stream_completion(
    port: int,
    alias: str,
    payload: dict[str, object],
    *,
    allow_tool_calls: bool = False,
    on_text: Callable[[str], None] | None = None,
    child_poll: Callable[[], int | None] | None = None,
    timeout_seconds: float = _CHAT_SECONDS,
    cancel_event: threading.Event | None = None,
    client_timing: bool = False,
) -> _StreamOutcome:
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(body) > _REQUEST_BYTES:
        raise RavenError("The request exceeds the transport byte limit")

    deadline = time.monotonic() + timeout_seconds
    events: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=64)
    cancelled = threading.Event()
    sock_lock = threading.Lock()
    active_sock: list[socket.socket | None] = [None]

    def _put(item: tuple[str, object]) -> None:
        while not cancelled.is_set():
            try:
                events.put(item, timeout=0.1)
                return
            except queue.Full:
                continue

    def _abort_socket() -> None:
        cancelled.set()
        with sock_lock:
            sock = active_sock[0]
        if sock is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

    def _worker() -> None:
        conn = HTTPConnection(_HOST, port, timeout=max(0.1, deadline - time.monotonic()))
        try:
            conn.connect()
            with sock_lock:
                active_sock[0] = conn.sock
                if cancelled.is_set():
                    return
            conn.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                if response.status != 200:
                    raw_err = response.read(_REPLY_BYTES)
                    if response.status == 400:
                        with suppress(ValueError, UnicodeError, AttributeError):
                            info = json.loads(raw_err.decode("utf-8")).get("error", {})
                            if any(info.get(k) in ("exceed_context_size", "exceed_context_size_error", "context_length_exceeded")
                                   for k in ("type", "code")):
                                raise RavenError("The request exceeds the model context size")
                    raise RavenError(f"The model server returned HTTP {response.status}")
                if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "text/event-stream":
                    raise RavenError("The model server did not return an SSE stream")

                fragments: list[str] = []
                text_bytes = 0
                tool_slots: dict[int, dict[str, str]] = {}
                tool_args_bytes = 0
                finish: str | None = None
                metrics: tuple[int | None, int | None, float | None, float | None] = (None, None, None, None)
                first_at: float | None = None  # first generated delta, for runtimes without timings

                for raw_event in _iter_sse_events(response):
                    if cancelled.is_set():
                        return
                    if raw_event == b"[DONE]":
                        if finish is None:
                            break
                        if client_timing:
                            metrics = _client_decode_rate(metrics, first_at, time.monotonic())
                        if tool_slots:
                            if finish != "tool_calls":
                                raise RavenError("Unsupported tool-call output from model server")
                            slot = tool_slots[0]
                            if slot["type"] not in ("", "function"):
                                raise RavenError("Unsupported tool-call output from model server")
                            tc = ToolCall(slot["id"], slot["name"], slot["arguments"])
                            _put(("done", _StreamOutcome("", finish, *metrics, tool_calls=(tc,))))
                            return
                        if finish == "tool_calls":
                            raise RavenError("Unsupported tool-call output from model server")
                        full = "".join(fragments)
                        if not full:
                            raise RavenError("The model stopped without returning any text")
                        _put(("done", _StreamOutcome(full, finish, *metrics)))
                        return
                    content, tc_deltas, finish, chunk = _parse_sse_chunk(
                        raw_event, alias, finish, allow_tool_calls=allow_tool_calls
                    )
                    if first_at is None and (content or tc_deltas or _has_reasoning(chunk)):
                        first_at = time.monotonic()
                    if tc_deltas:
                        tool_args_bytes = _accumulate_tool_deltas(tool_slots, tc_deltas, tool_args_bytes)
                        _put(("tool_seen", None))
                    if content is not None:
                        try:
                            text_bytes += len(content.encode("utf-8"))
                        except UnicodeError as error:
                            raise RavenError("The model server returned invalid UTF-8 text") from error
                        if text_bytes > _REPLY_BYTES:
                            raise RavenError("The model response exceeded the byte limit")
                        if content and not tool_slots:
                            fragments.append(content)
                            _put(("text", content))
                    metrics = _update_metrics(chunk, finish, metrics)
                raise RavenError("The model stream closed before completion")
        except RavenError as error:
            _put(("error", error))
        except TimeoutError:
            _put(("error", RavenError("The request timed out")))
        except (OSError, HTTPException) as error:
            _put(("error", RavenError(f"Connection to model server failed: {error}")))
        except Exception as error:
            _put(("error", RavenError(f"Unexpected stream error: {error}")))
        finally:
            with sock_lock:
                active_sock[0] = None
            conn.close()

    worker = threading.Thread(target=_worker, daemon=True)
    worker.start()
    guard = _Call1TextGuard(on_text) if allow_tool_calls else None
    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
            left = deadline - time.monotonic()
            if left <= 0:
                _abort_socket()
                raise RavenError("The request timed out")
            if child_poll is not None and (code := child_poll()) is not None:
                _abort_socket()
                raise RavenError(f"The managed model server exited with code {code}")
            try:
                kind, value = events.get(timeout=min(0.2, left))
            except queue.Empty:
                if not worker.is_alive() and events.empty():
                    raise RavenError("The response stream worker stopped unexpectedly")
                continue
            if kind == "tool_seen":
                if guard is not None:
                    guard.suppress()
            elif kind == "text":
                if guard is not None:
                    guard.feed(value)
                elif on_text is not None:
                    on_text(value)
            elif kind == "done":
                if guard is not None:
                    guard.finish()
                return value
            elif kind == "error":
                raise value
    except BaseException:
        _abort_socket()
        raise
    finally:
        worker.join(timeout=1.0)
