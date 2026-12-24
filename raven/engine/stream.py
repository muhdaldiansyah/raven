"""Streaming chat completion transport with cancellation and bounded output."""
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from http.client import HTTPConnection, HTTPException
import json
import queue
import socket
import sys
import threading
import time

from raven.engine import encode_request
from raven import observations as obs
from raven.errors import RavenError, StreamCleanupError
from . import reasoning
from .control import _HOST, _REPLY_BYTES, request_fields
from .sse import (_TOOL_ARGS_BYTES, _TOOL_STREAM_BYTES, _iter_sse_events, _parse_sse_chunk,
                  _accumulate_tool_deltas, _update_metrics, generated, measured_decode)

_CHAT_SECONDS = 180
_REQUEST_BYTES = 65_536
_CONNECT_SECONDS = 0.5
_WORKER_JOIN_SECONDS = 1.0


class _WindowsStreamSocket(socket.socket):
    """Poll cancellation below HTTP's buffered reader, including during headers."""

    def __init__(self, connected, cancelled, deadline):
        super().__init__(fileno=connected.detach())
        self.cancelled = cancelled
        self.deadline = deadline
        self.settimeout(0.1)

    def recv_into(self, *args, **kwargs):
        # Winsock shutdown need not wake a pending timed read. A timeout
        # escaping to socket.makefile() would poison the buffered stream.
        while not self.cancelled.is_set():
            try:
                return super().recv_into(*args, **kwargs)
            except TimeoutError:
                if time.monotonic() >= self.deadline:
                    raise
        return 0


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str
    text: str = ""  # the reply text when Raven, not the runtime, parsed the call


@dataclass(frozen=True)
class _StreamOutcome:
    text: str
    finish: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    decode_tps: float | None = None     # the runtime's own figure, else measured_decode (raven/engine/sse.py)
    predicted_ms: float | None = None   # decode time behind decode_tps
    tool_calls: tuple[ToolCall, ...] = ()
    dropped: tuple[ToolCall, ...] = ()  # later calls proposed at once; never run from here


_TAG = "<tool_call>"
_END_TAG = "</tool_call>"


class RawToolOutput(RavenError):
    """A native-tool runtime returned markup as text. Never dispatch the fragment."""

    def __init__(self, tokens=None):
        super().__init__("Unsupported raw tool-call output from model server")
        self.tokens = tokens


class _ToolTextGuard:
    """Buffer a possible raw <tool_call> prefix before displaying prose.

    With text_tools, a reply that may be a whole tool call is held until it is complete.
    """

    def __init__(self, sink: Callable[[str], None] | None, text_tools: bool = False) -> None:
        self._sink = sink
        self._text_tools = text_tools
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
        if len(lower) < len(_TAG) and _TAG.startswith(lower):
            return
        if self._text_tools and (lower.startswith(_TAG) or lower[0] in "{["):
            return
        if lower.startswith(_TAG):
            self._suppressed = True
            self._held = ""
            raise RawToolOutput()
        self._flush()

    def finish(self) -> None:
        if not self._suppressed and self._held:
            self._flush()

    def _flush(self) -> None:
        self._flushed = True
        if self._held and self._sink is not None:
            self._sink(self._held)
        self._held = ""


def _text_tool_call(text: str, finish: str) -> ToolCall | None:
    """One tool call written as reply text, for templates whose calls the runtime cannot parse.

    Accepts exactly `<tool_call>{"name": ..., "arguments": {...}}</tool_call>` or the same object,
    alone or as a one-item list. Anything else is an answer, except a malformed tagged call.
    """
    body = text.strip()
    tagged = body[:len(_TAG)].lower() == _TAG
    if tagged:
        body, _, rest = body[len(_TAG):].partition(_END_TAG)
        if rest.strip():
            raise RavenError("Unsupported multiple tool calls from model server"
                             if rest.strip().lower().startswith(_TAG) else
                             "Unsupported raw tool-call output from model server")
    elif body[:1] not in ("{", "["):
        return None
    try:
        call = json.loads(body)
    except ValueError:
        if not tagged:
            return None
        if finish == "length":
            return ToolCall("", "", "", text)  # cut off: the agent loop reports a truncated call
        raise RavenError("Unsupported raw tool-call output from model server") from None
    if isinstance(call, list) and len(call) > 1 and all(isinstance(c, dict) and "name" in c for c in call):
        raise RavenError("Unsupported multiple tool calls from model server")
    if isinstance(call, list) and len(call) == 1:
        call = call[0]
    if (not isinstance(call, dict) or set(call) != {"name", "arguments"} or not isinstance(call["name"], str)
            or not 0 < len(call["name"]) <= 128 or not isinstance(call["arguments"], (dict, str))):
        if tagged:
            raise RavenError("Unsupported raw tool-call output from model server")
        return None
    arguments = call["arguments"]
    if isinstance(arguments, dict):
        arguments = json.dumps(arguments, ensure_ascii=False)
    if len(arguments.encode("utf-8")) > _TOOL_ARGS_BYTES:
        raise RavenError("Tool-call arguments exceeded byte limit")
    return ToolCall("", call["name"], arguments, text)


def _decode_response(response, alias, allow_tool_calls, cancelled, emit, *, long_stream=False, guard_thinking=False) -> _StreamOutcome | None:
    """Validate the stream and emit incremental display events. Only DONE completes a response."""
    if response.status != 200:
        raw_err = response.read(_REPLY_BYTES)
        if response.status == 400:
            with suppress(ValueError, UnicodeError, AttributeError):
                info = json.loads(raw_err.decode("utf-8")).get("error", {})
                if any(info.get(k) in ("exceed_context_size", "exceed_context_size_error", "context_length_exceeded")
                       for k in ("type", "code")):
                    raise RavenError("The request exceeds the model context size")
        if response.status == 501:
            # llama.cpp explains unsupported models here, e.g. a GGUF that cannot generate chat text.
            detail = ""
            with suppress(ValueError, UnicodeError, AttributeError):
                message = json.loads(raw_err.decode("utf-8")).get("error", {}).get("message", "")
                detail = "".join(c for c in str(message)[:160] if c.isprintable()).strip()
            raise RavenError("The model server does not support chat with the selected model"
                             + (f" ({detail})" if detail else "") + ". Choose another model with /model.")
        raise RavenError(f"The model server returned HTTP {response.status}")
    if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "text/event-stream":
        raise RavenError("The model server did not return an SSE stream")

    fragments: list[str] = []
    text_bytes = 0
    tool_slots: dict[int, dict[str, str]] = {}
    tool_args_bytes = 0
    finish: str | None = None
    metrics: tuple[int | None, int | None, float | None, float | None] = (None, None, None, None)
    first = last = None  # arrival of the first and last generated tokens

    guard = reasoning.RepetitionGuard() if guard_thinking else None
    saw_thinking = False
    leading = []
    stream_limit = _TOOL_STREAM_BYTES if allow_tool_calls or long_stream else None
    for raw_event in _iter_sse_events(response, max_bytes=stream_limit):
        if cancelled.is_set():
            return
        if raw_event == b"[DONE]":
            if finish is None:
                break
            if metrics[2] is None and (measured := measured_decode(metrics[1], first, last)):
                metrics = (*metrics[:2], *measured)
            if tool_slots:
                if finish not in ("tool_calls", "length"):
                    raise RavenError("Unsupported tool-call output from model server")
                slot = tool_slots[0]
                if slot["type"] not in ("", "function"):
                    raise RavenError("Unsupported tool-call output from model server")
                tc = ToolCall(slot["id"], slot["name"], slot["arguments"])
                later = tuple(ToolCall("", s["name"], s["arguments"]) for i, s in sorted(tool_slots.items()) if i)
                return _StreamOutcome("", finish, *metrics, tool_calls=(tc,), dropped=later)
            if finish == "tool_calls":
                raise RavenError("Unsupported tool-call output from model server")
            full = "".join(fragments)
            if guard and saw_thinking and finish == "length" and not fragments:
                raise reasoning.ThinkingStopped(metrics[1])
            if not full:
                raise RavenError("The model stopped without returning any text")
            return _StreamOutcome(full, finish, *metrics)
        content, tc_deltas, finish, chunk = _parse_sse_chunk(
            raw_event, alias, finish, allow_tool_calls=allow_tool_calls
        )
        if guard and not fragments and not content and chunk.get("choices"):
            hidden = chunk["choices"][0]["delta"].get("reasoning_content")
            if isinstance(hidden, str) and hidden:
                saw_thinking = True
                guard.feed(hidden)
        if generated(chunk):
            last = time.monotonic()
            first = first or last
        if tc_deltas:
            if not tool_slots:
                emit(("tool_seen", None))
            tool_args_bytes = _accumulate_tool_deltas(tool_slots, tc_deltas, tool_args_bytes)
        if content is not None:
            try:
                text_bytes += len(content.encode("utf-8"))
            except UnicodeError as error:
                raise RavenError("The model server returned invalid UTF-8 text") from error
            if text_bytes > _REPLY_BYTES:
                raise RavenError("The model response exceeded the byte limit")
            if content and not tool_slots:
                if guard and not fragments and not content.strip():
                    leading.append(content)
                    continue
                if leading:
                    content = "".join(leading) + content
                    leading.clear()
                fragments.append(content)
                emit(("text", content))
        metrics = _update_metrics(chunk, finish, metrics)
    raise RavenError("The model stream closed before completion")


def _stream_completion(
    port: int,
    alias: str,
    payload: dict[str, object],
    *,
    allow_tool_calls: bool = False,
    text_tools: bool = False,
    on_text: Callable[[str], None] | None = None,
    child_poll: Callable[[], int | None] | None = None,
    timeout_seconds: float = _CHAT_SECONDS,
    cancel_event: threading.Event | None = None,
    request_bytes: int | None = None,
    guard_thinking: bool = False,
) -> _StreamOutcome:
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    ora = reasoning.ora_fields(port, payload)
    thinking = reasoning.ACTIVE.get(port) == alias or bool(ora)
    fields = request_fields(port)
    if thinking and not fields and payload.get("tool_choice") in ("none", "auto") and "max_tokens" in payload:
        limit = payload["max_tokens"]
        fields["reasoning_budget_tokens"] = limit - reasoning.reserve(limit)
    body = encode_request({**fields, **payload, **ora})
    if len(body) > (_REQUEST_BYTES if request_bytes is None else request_bytes):
        raise RavenError("The request exceeds the transport byte limit")

    obs.request(body)
    deadline = time.monotonic() + timeout_seconds
    events: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=64)
    cancelled = threading.Event()
    sock_lock = threading.Lock()
    active_sock: socket.socket | None = None

    def stopping() -> bool:
        return cancelled.is_set() or (cancel_event is not None and cancel_event.is_set())

    def _put(item: tuple[str, object]) -> None:
        while not stopping():
            try:
                events.put(item, timeout=0.1)
                return
            except queue.Full:
                continue

    def _abort_socket() -> None:
        cancelled.set()
        with sock_lock:
            sock = active_sock
        if sock is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

    def _worker() -> None:
        nonlocal active_sock
        # An interrupted Thread.start() may still bootstrap the worker later.
        if stopping():
            return
        conn = HTTPConnection(_HOST, port, timeout=min(_CONNECT_SECONDS, max(0.1, deadline - time.monotonic())))
        try:
            conn.connect()
            with sock_lock:
                active_sock = conn.sock
                if stopping():
                    return
                # The connect bound covers the period before the socket can
                # be interrupted. Streaming keeps the original turn deadline.
                conn.sock.settimeout(max(0.1, deadline - time.monotonic()))
            conn.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
            if sys.platform == "win32":
                with sock_lock:
                    if stopping():
                        return
                    active_sock = conn.sock = _WindowsStreamSocket(conn.sock, cancelled, deadline)
            with conn.getresponse() as response:
                outcome = _decode_response(response, alias, allow_tool_calls, cancelled, _put,
                                           long_stream=thinking, guard_thinking=guard_thinking)
                if outcome is not None:
                    _put(("done", outcome))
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
                active_sock = None
            conn.close()

    worker = threading.Thread(target=_worker, daemon=True)
    text_tools = text_tools and allow_tool_calls
    guard = _ToolTextGuard(on_text, text_tools) if allow_tool_calls else None
    rejected_raw = False
    # Prefill can be silent for seconds. Bound the delay before disconnecting
    # when another thread signals cancellation.
    poll_interval = 0.05 if cancel_event is not None else 0.2
    try:
        worker.start()
        while True:
            if stopping():
                raise KeyboardInterrupt
            left = deadline - time.monotonic()
            if left <= 0:
                raise RavenError("The request timed out")
            if child_poll is not None and (code := child_poll()) is not None:
                raise RavenError(f"The managed model server exited with code {code}")
            try:
                kind, value = events.get(timeout=min(poll_interval, left))
            except queue.Empty:
                if not worker.is_alive() and events.empty() and not stopping():
                    raise RavenError("The response stream worker stopped unexpectedly")
                continue
            if stopping():
                raise KeyboardInterrupt
            if kind in ("tool_seen", "text") and not getattr(obs.scope, "first", True):
                obs.scope.first = True
                obs.emit("first_chunk", "runtime", since=obs.scope.started, kind=kind)
            if kind == "tool_seen":
                if guard is not None:
                    guard.suppress()
            elif kind == "text":
                if guard is not None:
                    try:
                        guard.feed(value)
                    except RawToolOutput:
                        # Drain to DONE for token accounting and safe runtime reuse.
                        rejected_raw = True
                elif on_text is not None:
                    on_text(value)
            elif kind == "done":
                if rejected_raw:
                    obs.received(value)
                    raise RawToolOutput(value.output_tokens)
                if text_tools and not value.tool_calls and (call := _text_tool_call(value.text, value.finish)):
                    value = replace(value, text="", tool_calls=(call,))
                    obs.received(value)
                    return value
                if guard is not None:
                    guard.finish()
                obs.received(value)
                return value
            elif kind == "error":
                raise value
    except BaseException:
        _abort_socket()
        raise
    finally:
        # start() can fail before the thread has been launched. The abort
        # event still prevents a late bootstrap from submitting a request.
        if worker.ident is not None:
            worker.join(timeout=_WORKER_JOIN_SECONDS)
            if worker.is_alive():
                _abort_socket()
                raise StreamCleanupError("The response stream worker did not stop; runtime reuse is unsafe")
