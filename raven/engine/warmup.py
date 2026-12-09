"""Prefill the first turn's predictable prefix while the user is still typing.

The server keeps the processed prefix (system prompt and tool schema) in its slot, so the
first real turn re-reads only the user's message. Measured on an M2: Qwen4 first-turn TTFT
24.7 s -> 1.6 s, Fast 3.1 s -> 0.2 s (research/apple-silicon/README.md, E4).

The request streams because llama-server stops a streamed request within ~0.1 s of the
client disconnecting, while a non-streamed one runs its prefill to the end (measured).
A real request sent meanwhile simply waits for the single slot.
"""
from contextlib import suppress
from http.client import HTTPConnection, HTTPException
import json
import socket
import threading

from .control import _HOST, _REPLY_BYTES


class Warmup:
    """One background request; cancel() disconnects it, which frees the slot."""

    def __init__(self, port: int, payload: dict, timeout: float) -> None:
        self._body = json.dumps(dict(payload, stream=True), ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._port, self._timeout = port, timeout
        self._lock = threading.Lock()
        self._sock: socket.socket | None = None
        self._cancelled = False
        self._thread = threading.Thread(target=self._run, name="raven-warmup", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        conn = HTTPConnection(_HOST, self._port, timeout=self._timeout)
        try:
            conn.connect()
            with self._lock:
                if self._cancelled:
                    return
                self._sock = conn.sock
            conn.request("POST", "/v1/chat/completions", self._body, {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                received = 0
                while received <= _REPLY_BYTES and (chunk := response.read(4096)):
                    received += len(chunk)
        except (OSError, HTTPException, ValueError):
            pass  # best effort: the first turn then simply reads its whole prompt
        finally:
            with self._lock:
                self._sock = None
            conn.close()

    @property
    def done(self) -> bool:
        return not self._thread.is_alive()

    def cancel(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._cancelled = True
            sock = self._sock
        if sock is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        self._thread.join(timeout)
