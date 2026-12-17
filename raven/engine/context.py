"""Model-specific template and tokenizer calls for exact context accounting."""
from http.client import HTTPConnection, HTTPException
import json
import threading
import time

from raven.engine import encode_request
from raven.errors import RavenError
from .control import _HOST
from .sse import _STREAM_BYTES


def _context_post(port: int, path: str, data: dict, *, deadline: float,
                  cancel_event: threading.Event | None, response_bytes: int | None = None) -> dict:
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RavenError("The request timed out")
    body = encode_request(data)
    if len(body) > _STREAM_BYTES:
        raise RavenError("Context tokenizer request exceeded its byte limit")
    limit = _STREAM_BYTES if response_bytes is None else response_bytes
    conn = HTTPConnection(_HOST, port, timeout=min(2.0, remaining))
    try:
        conn.request("POST", path, body, {"Content-Type": "application/json"})
        with conn.getresponse() as response:
            raw = response.read(limit + 1)
            if response.status != 200 or len(raw) > limit:
                raise RavenError("Active model context tokenizer unavailable")
            result = json.loads(raw)
        if not isinstance(result, dict):
            raise RavenError("Active model context tokenizer returned invalid data")
    except (OSError, HTTPException, ValueError) as exc:
        raise RavenError("Active model context tokenizer unavailable") from exc
    finally:
        conn.close()
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    if time.monotonic() >= deadline:
        raise RavenError("The request timed out")
    return result


def _count_context_tokens(port: int, payload: dict, *, deadline: float,
                          cancel_event: threading.Event | None,
                           tokenizer_response_bytes: int | None = None) -> int:
    rendered = _context_post(port, "/apply-template",
                             {k: v for k, v in payload.items() if k != "stream"},
                             deadline=deadline, cancel_event=cancel_event)
    prompt = rendered.get("prompt")
    if not isinstance(prompt, str):
        raise RavenError("Active model chat template returned invalid data")
    result = _context_post(port, "/tokenize",
                           {"content": prompt, "add_special": True, "parse_special": True},
                           deadline=deadline, cancel_event=cancel_event,
                           **({"response_bytes": tokenizer_response_bytes}
                              if tokenizer_response_bytes is not None else {}))
    tokens = result.get("tokens")
    if not isinstance(tokens, list) or any(type(t) is not int or t < 0 for t in tokens):
        raise RavenError("Active model tokenizer returned invalid tokens")
    return len(tokens)


def _count_text_tokens(port: int, text: str, *, deadline: float,
                       cancel_event: threading.Event | None) -> int:
    """Count standalone framed-summary text on the active runtime."""
    result = _context_post(port, "/tokenize",
                           {"content": text, "add_special": False, "parse_special": False},
                           deadline=deadline, cancel_event=cancel_event)
    tokens = result.get("tokens")
    if not isinstance(tokens, list) or any(type(t) is not int or t < 0 for t in tokens):
        raise RavenError("Active model tokenizer returned invalid summary tokens")
    return len(tokens)
