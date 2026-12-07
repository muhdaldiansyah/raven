"""Bounded chat completions on a literal loopback address."""

from collections.abc import Callable
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
import ipaddress
import re
import socket
from sys import float_info
from threading import Timer
from time import monotonic
from urllib.parse import urlsplit

from .contracts import RavenError, decode, encode, invalid, text

DEFAULT_MODEL = "qwen3.5-4b"
_REPLY_BYTES = 131_072
_STREAM_BYTES = 1_048_576


@dataclass(frozen=True)
class Reply:
    text: str
    finish: str
    output_tokens: int
    input_tokens: int
    cached_tokens: int = 0
    decode_tps: float | None = None


def _abort(sock: socket.socket) -> None:
    with suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)


def _active_models(document: dict) -> list[str]:
    models = document.get("data")
    if not isinstance(models, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("id"), str)
        or ("active" in item and type(item["active"]) is not bool) for item in models
    ):
        raise RavenError("protocol", "The local provider returned an invalid model list")
    active_only = any("active" in item for item in models)
    return [item["id"] for item in models if not active_only or item.get("active") is True]


class LocalModel:
    """One bounded HTTP transport for explicitly identified local models."""

    def __init__(self, endpoint: str, model: str = DEFAULT_MODEL, *,
                 exited: Callable[[], int | None] | None = None):
        try:
            address = urlsplit(text(endpoint, "Endpoint", 512))
            host = ipaddress.ip_address(address.hostname or "")
            port = address.port
        except ValueError as error:
            raise invalid("Use a literal loopback HTTP completion endpoint") from error
        if (address.scheme != "http" or not host.is_loopback or address.username is not None
                or address.password is not None or address.query or address.fragment
                or address.path != "/v1/chat/completions" or port is None or port == 0
                or "%" in address.netloc):
            raise invalid("Use http://127.0.0.1:PORT/v1/chat/completions or its IPv6 equivalent")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}", text(model, "Model", 160)):
            raise invalid("Invalid local model identifier")
        self.host, self.port, self.model = str(host), port, model
        self._exited = exited

    @classmethod
    def discover(cls, endpoint: str, seconds: float = 1.0) -> "LocalModel | None":
        probe = cls(endpoint)
        deadline = monotonic() + seconds

        def remaining():
            left = deadline - monotonic()
            if left <= 0:
                raise RavenError("timeout", "The model discovery deadline passed")
            return left

        try:
            document = probe._get("/v1/models", remaining, connect_timeout=0.25)
        except RavenError as error:
            if error.code == "timeout" or (error.code == "unavailable" and "loading or busy" in str(error)):
                raise
            return None
        try:
            active = _active_models(document)
        except RavenError:
            return None
        try:
            if probe._get("/health", remaining).get("status") != "ok":
                raise RavenError("unavailable", "The local model server is loading or busy")
        except RavenError as error:
            if error.code in ("unavailable", "timeout"):
                raise
        if len(active) != 1:
            return None
        try:
            return cls(endpoint, active[0])
        except RavenError:
            return None

    def verify(self, seconds: float = 5, *, require_health: bool = False) -> None:
        deadline = monotonic() + seconds

        def remaining():
            left = deadline - monotonic()
            if left <= 0:
                raise RavenError("timeout", "The model discovery deadline passed")
            return left

        if require_health and self._get("/health", remaining).get("status") != "ok":
            raise RavenError("unavailable", "The local model is still loading")
        if _active_models(self._get("/v1/models", remaining)).count(self.model) != 1:
            raise RavenError("model_mismatch", "The requested model is not active on this endpoint")

    def complete(self, messages: list, *, max_tokens: int,
                 remaining: Callable[[], float],
                 on_text: Callable[[str], None] | None = None) -> Reply:
        payload = {
            "model": self.model, "messages": messages, "max_tokens": max_tokens, "stream": on_text is not None,
            "temperature": 0, "seed": 271828, "n": 1, "cache_prompt": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if on_text is not None:
            payload["stream_options"] = {"include_usage": True}
        body = encode(payload).encode("utf-8")
        if len(body) > 65_536:
            raise RavenError("budget", "The full request exceeds the transport byte limit")

        with self._request("/v1/chat/completions", body, remaining) as response:
            status = response.status
            content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            if status == 200 and on_text is not None and content_type == "text/event-stream":
                return _stream_reply(response, self.model, remaining, on_text)
            wire = _read_wire(response, remaining)
        if status != 200:
            if status == 400:
                try:
                    info = decode(wire).get("error", {})
                    types = (info.get("type"), info.get("code"))
                except (RavenError, AttributeError):
                    types = ()
                if any(kind in ("exceed_context_size", "exceed_context_size_error", "context_length_exceeded")
                       for kind in types):
                    raise RavenError("budget", "The full request exceeds the provider context")
            raise _http_error(status)
        return _reply(wire, self.model)

    def _get(self, path: str, remaining: Callable[[], float], *,
             connect_timeout: float | None = None) -> dict:
        with self._request(path, None, remaining, connect_timeout=connect_timeout) as response:
            if response.status != 200:
                raise _http_error(response.status)
            wire = _read_wire(response, remaining)
        try:
            document = decode(wire)
        except RavenError as error:
            raise RavenError("protocol", "The local provider returned invalid discovery data") from error
        if not isinstance(document, dict):
            raise RavenError("protocol", "The local provider returned invalid discovery data")
        return document

    @contextmanager
    def _request(self, path: str, body: bytes | None, remaining: Callable[[], float], *,
                 connect_timeout: float | None = None):
        if self._exited is not None and (code := self._exited()) is not None:
            raise RavenError("runtime", f"The managed model server exited with code {code}")
        timeout = remaining()
        connection = HTTPConnection(
            self.host, self.port,
            timeout=timeout if connect_timeout is None else min(timeout, connect_timeout),
        )
        timer = None
        try:
            try:
                connection.connect()
            except TimeoutError as error:
                if connect_timeout is not None:
                    raise RavenError(
                        "unavailable", "No local model server is listening at the selected endpoint",
                    ) from error
                raise
            if connect_timeout is not None:
                connection.sock.settimeout(remaining())
            # Socket timeouts cover individual operations. The timer also bounds
            # headers or a body that arrive in many short reads.
            timer = Timer(remaining(), _abort, args=(connection.sock,))
            timer.daemon = True
            timer.start()
            if body is None:
                connection.request("GET", path)
            else:
                connection.request("POST", path, body, {"Content-Type": "application/json"})
            with connection.getresponse() as response:
                yield response
        except TimeoutError as error:
            raise RavenError("timeout", "The local provider exceeded the request deadline") from error
        except ConnectionRefusedError as error:
            remaining()
            raise RavenError("unavailable", "No local model server is listening at the selected endpoint") from error
        except (OSError, HTTPException) as error:
            remaining()
            raise RavenError("provider", "The local provider connection failed") from error
        finally:
            if timer:
                timer.cancel()
            connection.close()


def _read_wire(response, remaining: Callable[[], float]) -> bytes:
    wire = response.read(_REPLY_BYTES + 1)
    remaining()
    if len(wire) > _REPLY_BYTES:
        raise RavenError("protocol", "The local provider response exceeds the byte limit")
    return wire


def _http_error(status: int) -> RavenError:
    if status in (401, 403):
        return RavenError("authentication", f"The local server rejected access (HTTP {status})")
    if status == 503:
        return RavenError("unavailable", "The local model server is loading or busy")
    return RavenError("provider", f"The local provider returned HTTP {status}")


def _token_counts(usage: dict) -> tuple[int, int, int]:
    prompt, output = usage["prompt_tokens"], usage["completion_tokens"]
    details = usage.get("prompt_tokens_details")
    if details is not None and not isinstance(details, dict):
        raise ValueError
    cached = 0 if details is None else details.get("cached_tokens", 0)
    if any(type(value) is not int or value < 0 for value in (prompt, output, cached)) or cached > prompt:
        raise ValueError
    return output, prompt, cached


def _decode_speed(timings) -> float | None:
    rate = timings.get("predicted_per_second") if isinstance(timings, dict) else None
    return float(rate) if type(rate) in (int, float) and 0 < rate <= float_info.max else None


def _reply(wire: bytes, model: str) -> Reply:
    try:
        document = decode(wire)
        choices = document["choices"]
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError
        choice = choices[0]
        message = choice["message"]
        content = message.get("content")
        finish = choice["finish_reason"]
        if (finish not in ("stop", "length")
                or (content is not None and not isinstance(content, str))
                or message.get("tool_calls") not in (None, [])
                or message.get("function_call") is not None):
            raise ValueError
        if content is not None:
            text(content, "Model response", _REPLY_BYTES, empty=True)
        counts = _token_counts(document["usage"])
        reply = Reply(content or "", finish, *counts,
                      decode_tps=_decode_speed(document.get("timings")))
    except (AttributeError, KeyError, TypeError, ValueError, RavenError) as error:
        raise RavenError("protocol", "The local provider returned an invalid completion") from error
    if document.get("model") != model:
        raise RavenError("model_mismatch", "The completion did not identify the requested model")
    return reply


def _events(response, remaining: Callable[[], float]):
    parts = []
    size = 0
    while line := response.readline(min(_REPLY_BYTES, _STREAM_BYTES - size) + 1):
        remaining()
        size += len(line)
        if len(line) > _REPLY_BYTES or size > _STREAM_BYTES:
            raise RavenError("protocol", "The local provider stream exceeds the byte limit")
        line = line.rstrip(b"\r\n")
        if not line and parts:
            yield b"\n".join(parts)
            parts.clear()
        elif line.startswith(b"data:"):
            parts.append(line[5:].removeprefix(b" "))
    remaining()


def _stream_reply(response, model: str, remaining: Callable[[], float],
                  on_text: Callable[[str], None]) -> Reply:
    fragments = []
    size = 0
    finish = counts = decode_tps = None
    for event in _events(response, remaining):
        if event == b"[DONE]":
            if finish is None:
                break
            if counts is None:
                raise RavenError("protocol", "The local provider stream omitted final token usage")
            return Reply("".join(fragments), finish, *counts, decode_tps=decode_tps)
        try:
            chunk = decode(event)
            if not isinstance(chunk, dict):
                raise ValueError
        except (RavenError, ValueError) as error:
            raise RavenError("protocol", "The local provider returned an invalid stream event") from error
        if "error" in chunk:
            raise RavenError("provider", "The local provider reported an error during generation")
        if chunk.get("model") != model:
            raise RavenError("model_mismatch", "The stream did not identify the requested model")

        content = None
        try:
            choices = chunk["choices"]
            if not isinstance(choices, list) or len(choices) > 1:
                raise ValueError
            if choices:
                choice = choices[0]
                delta = choice["delta"]
                if (finish is not None or choice.get("index", 0) != 0 or not isinstance(delta, dict)
                        or delta.get("role") not in (None, "assistant")):
                    raise ValueError
                finish = choice.get("finish_reason")
                if (finish == "tool_calls" or delta.get("tool_calls") not in (None, [])
                        or delta.get("function_call") is not None):
                    raise ValueError
                if finish not in (None, "stop", "length"):
                    raise ValueError
                content = delta.get("content")
                if content is not None:
                    text(content, "Streamed response", _REPLY_BYTES, empty=True)
                    size += len(content.encode("utf-8"))
                    if size > _REPLY_BYTES:
                        raise ValueError
            if chunk.get("usage") is not None:
                if finish is None or counts is not None:
                    raise ValueError
                counts = _token_counts(chunk["usage"])
            if finish is not None and "timings" in chunk:
                decode_tps = _decode_speed(chunk["timings"])
        except (AttributeError, TypeError, KeyError, ValueError, RavenError) as error:
            raise RavenError("protocol", "The local provider returned an invalid stream event") from error
        if content:
            fragments.append(content)
            on_text(content)
    raise RavenError("incomplete", "The local provider stream closed before completion")
