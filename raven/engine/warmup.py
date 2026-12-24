"""Prefill the first turn's predictable prefix while the user is still typing.

The server keeps the processed prefix (system prompt) in its slot, so the
first real turn re-reads only the user's message. Prior measurements on an M2: Qwen4 first-turn TTFT
24.7 s -> 1.6 s, Qwen3.5-4B 3.1 s -> 0.2 s.

The request streams because llama-server stops a streamed request within ~0.1 s of the
client disconnecting, while a non-streamed one runs its prefill to the end (measured).
A real request sent meanwhile simply waits for the single slot.
"""
from contextlib import suppress
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import socket
import threading
import time

from raven.engine import encode_request, reasoning
from .control import _HOST, _REPLY_BYTES, request_fields


class Warmup:
    """One background request; start() launches it and cancel() disconnects it, freeing the slot.

    outcome is None until finished, then "done" (the server finished the prefill), "cancelled"
    or "failed". timings holds the server's own report of the finished request (prompt_n is
    the number of prompt tokens it actually processed), so callers can account for background
    computation separately from foreground requests."""

    def __init__(self, port: int, payload: dict, timeout: float) -> None:
        self._port, self._timeout = port, timeout
        self.token_prefix = "prompt" in payload
        body = self._encode(payload)
        self._digest = sha256(body).digest()
        self._lock = threading.Lock()
        self._sock: socket.socket | None = None
        self._started = False
        self._cancelled = False
        self.outcome: str | None = None
        self.timings: dict = {}
        self.started: float | None = None
        self.ended: float | None = None
        # The manager retains timings after the thread exits. Let the worker release the transcript.
        self._thread = threading.Thread(target=self._run, args=(body,), name="raven-warmup", daemon=True)

    def _encode(self, payload):
        payload = {**payload, **reasoning.ora_fields(self._port, payload)}
        return encode_request({**request_fields(self._port), **payload, "stream": True})

    def matches(self, payload: dict) -> bool:
        """Compare a running or successful request without retaining its text."""
        if sha256(self._encode(payload)).digest() != self._digest:
            return False
        with self._lock:
            return self._started and not self._cancelled and self.outcome in (None, "done")

    def start(self) -> None:
        """Start the background request thread once; safe under interruption or prior cancel."""
        with self._lock:
            if self._started or self._cancelled:
                return
            self._started = True
            self.started = time.monotonic()
            thread = self._thread
        try:
            thread.start()
        except BaseException as exc:
            # Even if startup was interrupted before ident became observable,
            # a late bootstrap must never submit a request.
            with self._lock:
                was_cancelled = self._cancelled
                self._cancelled = True
                if thread.ident is None and not thread.is_alive():
                    self._started = False
                    if self.outcome is None:
                        self.ended = time.monotonic()
                        self.outcome = "cancelled" if (was_cancelled or isinstance(exc, KeyboardInterrupt)) else "failed"
            raise

    def _run(self, body: bytes) -> None:
        with self._lock:
            if self._cancelled:
                if self.outcome is None:
                    self.ended = time.monotonic()
                    self.outcome = "cancelled"
                return
        conn = HTTPConnection(_HOST, self._port, timeout=self._timeout)
        data = b""
        try:
            conn.connect()
            with self._lock:
                if self._cancelled:
                    return
                self._sock = conn.sock
            path = "/v1/completions" if self.token_prefix else "/v1/chat/completions"
            conn.request("POST", path, body, {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                while len(data) <= _REPLY_BYTES and (chunk := response.read(4096)):
                    data += chunk
                if response.status != 200:
                    data = b""
        except (OSError, HTTPException, ValueError):
            pass  # best effort: the next turn then simply reads its whole prompt
        finally:
            done = b"data: [DONE]" in data
            timings = _timings(data) if done else {}
            ended = time.monotonic()
            with self._lock:
                self._sock = None
                self.timings = timings
                self.ended = ended
                self.outcome = "done" if done else "cancelled" if self._cancelled else "failed"
            with suppress(OSError):
                conn.close()

    @property
    def done(self) -> bool:
        with self._lock:
            if not self._started:
                return self.outcome is not None
            # is_alive() is also False before Thread.start() has completed.
            # An outcome can precede socket cleanup and actual thread exit.
            return self._thread.ident is not None and not self._thread.is_alive()

    def snapshot(self) -> tuple[str | None, dict, float | None, float | None]:
        """Nonblocking atomic snapshot of (outcome, timings, started, ended)."""
        with self._lock:
            return self.outcome, dict(self.timings), self.started, self.ended

    def join(self, timeout: float | None = None) -> None:
        with self._lock:
            started = self._started
        if started:
            with suppress(RuntimeError):
                self._thread.join(timeout)

    def cancel(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._cancelled = True
            sock = self._sock
            started = self._started
            if not started and self.outcome is None:
                self.ended = time.monotonic()
                self.outcome = "cancelled"
        if sock is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        if started:
            with suppress(RuntimeError):
                self._thread.join(timeout)
            if self._thread.ident is not None and not self._thread.is_alive():
                with self._lock:
                    if self.outcome is None:
                        self.ended = time.monotonic()
                        self.outcome = "cancelled"


def _timings(data: bytes) -> dict:
    """The last `timings` object of an SSE body, or {}."""
    for line in reversed(data.split(b"\n")):
        if line.startswith(b"data: {") and b'"timings"' in line:
            with suppress(ValueError, UnicodeError):
                timings = json.loads(line[6:].decode("utf-8")).get("timings")
                if isinstance(timings, dict):
                    return timings
    return {}
