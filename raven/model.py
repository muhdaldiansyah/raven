"""Non-streaming chat completions on a literal loopback address."""

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
import ipaddress
import re
import socket
from threading import Timer
from urllib.parse import urlsplit

from .contracts import RavenError, decode, encode, invalid, text

DEFAULT_ENDPOINT = "http://127.0.0.1:8081/v1/chat/completions"
DEFAULT_MODEL = "qwen3.5-4b"
_REPLY_BYTES = 131_072


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str

    def message(self) -> dict:
        return {"id": self.id, "type": "function",
                "function": {"name": self.name, "arguments": self.arguments}}


@dataclass(frozen=True)
class Reply:
    text: str
    finish: str
    output_tokens: int
    input_tokens: int
    cached_tokens: int = 0
    call: ToolCall | None = None


def _abort(sock: socket.socket) -> None:
    with suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)


class LocalModel:
    """The pinned server applies grammar and retains any reused KV cache."""

    def __init__(self, endpoint: str = DEFAULT_ENDPOINT, model: str = DEFAULT_MODEL):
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
        self.identity = (self.host, port, model)

    def complete(self, messages: list, *, tools: list, schema: dict | None, max_tokens: int,
                 cache: bool, remaining: Callable[[], float]) -> Reply:
        payload = {
            "model": self.model, "messages": messages, "max_tokens": max_tokens, "stream": False,
            "temperature": 0, "seed": 271828, "n": 1, "cache_prompt": cache,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if schema is not None and tools:
            raise invalid("Provider schemas require a tool-free request")
        if tools:
            payload.update(tools=tools, parallel_tool_calls=False)
        if schema is not None:
            payload["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "raven_response", "strict": True, "schema": schema,
            }}
        body = encode(payload).encode("utf-8")
        if len(body) > 65_536:
            raise RavenError("budget", "The full request exceeds the transport byte limit")

        status, wire = self._post(body, remaining)
        if status != 200:
            if status == 400:
                try:
                    info = decode(wire).get("error", {})
                    types = (info.get("type"), info.get("code"))
                except (RavenError, AttributeError):
                    types = ()
                if any(kind in ("exceed_context_size", "exceed_context_size_error") for kind in types):
                    raise RavenError("budget", "The full request exceeds the provider context")
            if schema is not None and status in (400, 415, 422, 501):
                raise RavenError("unsupported", "The local provider rejected the response schema")
            raise RavenError("provider", f"The local provider returned HTTP {status}")
        return _reply(wire)

    def _post(self, body: bytes, remaining: Callable[[], float]) -> tuple[int, bytes]:
        connection = HTTPConnection(self.host, self.port, timeout=remaining())
        timer = None
        try:
            connection.connect()
            # Socket timeouts cover individual operations. The timer also bounds
            # headers or a body that arrive in many short reads.
            timer = Timer(remaining(), _abort, args=(connection.sock,))
            timer.daemon = True
            timer.start()
            connection.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
            with connection.getresponse() as response:
                wire = response.read(_REPLY_BYTES + 1)
                remaining()
                if len(wire) > _REPLY_BYTES:
                    raise RavenError("protocol", "The local provider response exceeds the byte limit")
                return response.status, wire
        except TimeoutError as error:
            raise RavenError("timeout", "The local provider exceeded the request deadline") from error
        except (OSError, HTTPException) as error:
            remaining()
            raise RavenError("provider", "The local provider connection failed") from error
        finally:
            if timer:
                timer.cancel()
            connection.close()


def _reply(wire: bytes) -> Reply:
    try:
        document = decode(wire)
        choices = document["choices"]
        if not isinstance(choices, list) or len(choices) != 1:
            raise ValueError
        choice = choices[0]
        message = choice["message"]
        content = message.get("content")
        finish = choice["finish_reason"]
        if finish not in ("stop", "length", "tool_calls") or (content is not None and not isinstance(content, str)):
            raise ValueError
        if content is not None:
            text(content, "Model response", _REPLY_BYTES, empty=True)
        usage = document["usage"]
        prompt, output = usage["prompt_tokens"], usage["completion_tokens"]
        details = usage.get("prompt_tokens_details")
        if details is not None and not isinstance(details, dict):
            raise ValueError
        cached = 0 if details is None else details.get("cached_tokens", 0)
        if any(type(value) is not int or value < 0 for value in (prompt, output, cached)) or cached > prompt:
            raise ValueError
        calls = message.get("tool_calls")
        if calls is None:
            calls = []
        if not isinstance(calls, list) or len(calls) != int(finish == "tool_calls"):
            raise ValueError
        call = None
        if calls:
            item = calls[0]
            if item["type"] != "function":
                raise ValueError
            function = item["function"]
            call = ToolCall(text(item["id"], "Tool call ID", 128), text(function["name"], "Tool name", 64),
                            text(function["arguments"], "Tool arguments", 32_768))
        return Reply(content or "", finish, output, prompt, cached, call)
    except (AttributeError, KeyError, TypeError, ValueError, RavenError) as error:
        raise RavenError("protocol", "The local provider returned an invalid completion") from error
