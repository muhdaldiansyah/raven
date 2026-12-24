"""Loopback server control protocol, readiness and capability inspection."""
from collections.abc import Callable
from dataclasses import dataclass
import hashlib
from http.client import HTTPConnection, HTTPException
import json
import subprocess
import time

from raven.errors import RavenError

_HOST = "127.0.0.1"
_STARTUP_SECONDS = 60
_CANCEL_CONFIRM_SECONDS = 15.0
_REPLY_BYTES = 131_072

# Kapitsa servers started by this process, by port: (alias, fields every request to them carries).
# Kapitsa has no /props, /slots, /tokenize or /apply-template; see raven/engine/kapitsa.py.
_KAPITSA: dict[int, tuple[str, dict]] = {}


def enforces_grammar(port: int) -> bool:
    """GBNF constrains output on llama-server. Kapitsa 0.2.45 accepts the field and ignores it (X1 probes)."""
    return port not in _KAPITSA


def request_fields(port: int) -> dict:
    entry = _KAPITSA.get(port)
    return dict(entry[1]) if entry else {}


@dataclass(frozen=True)
class ModelCapabilities:
    reasoning: bool | None = None
    tools: bool | None = None   # the runtime parses the template's tool calls
    context: int | None = None  # n_ctx the server actually allocated
    # The template shows tools to the model, but the runtime cannot parse its calls.
    # Raven reads them from the reply text instead (raven/engine/stream.py).
    tool_text: bool = False
    template: str | None = None  # SHA-256 of the only chat template reported, without a final newline

    @property
    def can_use_tools(self) -> bool:
        return self.tools is True or self.tool_text

    @property
    def tools_unsupported(self) -> bool:
        """The template neither parses nor shows tools, so workspace tools cannot work."""
        return self.tools is False and not self.tool_text


def _runtime_capabilities(port: int) -> ModelCapabilities:
    """Use explicit runtime metadata only; missing metadata means unknown."""
    if port in _KAPITSA:
        return _kapitsa_capabilities(port)
    try:
        status, doc = _http_get_json(port, "/props", 2.0)
        if status != 200 or not isinstance(doc, dict):
            return ModelCapabilities()
        settings = doc.get("default_generation_settings")
        n_ctx = settings.get("n_ctx") if isinstance(settings, dict) else None
        context = n_ctx if type(n_ctx) is int and n_ctx > 0 else None
        caps = doc.get("chat_template_caps", {})
        if not isinstance(caps, dict):
            return ModelCapabilities(context=context)
        def flag(*keys):
            for key in keys:
                if type(caps.get(key)) is bool:
                    return caps[key]
            return None
        tools = flag("supports_tool_calls")
        # A model can carry a second template that is used only with tools.
        templates = [key for key in doc if key.startswith("chat_template") and key != "chat_template_caps"]
        template = doc["chat_template"] if templates == ["chat_template"] else None
        return ModelCapabilities(
            reasoning=flag("supports_enable_thinking", "supports_thinking", "supports_reasoning"),
            tools=tools,
            context=context,
            tool_text=tools is False and flag("supports_tools") is True,
            # llama.cpp drops a final newline, which Jinja ignores.
            template=(hashlib.sha256(template.removesuffix("\n").encode("utf-8", "surrogatepass")).hexdigest()
                      if isinstance(template, str) else None),
        )
    except (OSError, HTTPException, ValueError, RavenError):
        return ModelCapabilities()


def _served_models(doc: object) -> list[dict] | None:
    """The /v1/models entries that are loaded; Kapitsa also lists its catalog as inactive entries."""
    if not isinstance(doc, dict) or not isinstance(doc.get("data"), list):
        return None
    return [m for m in doc["data"] if isinstance(m, dict) and m.get("active", True) is True]


def _kapitsa_capabilities(port: int) -> ModelCapabilities:
    """Qwen3.5-4B on Kapitsa parses tool calls and switches thinking; the context is what it fitted."""
    try:
        status, doc = _http_get_json(port, "/v1/models", 2.0)
        models = _served_models(doc) if status == 200 else None
    except (OSError, HTTPException, ValueError, RavenError):
        models = None
    if not models or len(models) != 1:
        return ModelCapabilities()
    sizes = [models[0].get(key) for key in ("context_length", "context_fit")]
    sizes = [size for size in sizes if type(size) is int and size > 0]
    return ModelCapabilities(reasoning=True, tools=True, context=min(sizes) if sizes else None)


def _http_get_json(port: int, path: str, timeout: float) -> tuple[int, object]:
    conn = HTTPConnection(_HOST, port, timeout=max(0.05, timeout))
    try:
        conn.request("GET", path)
        with conn.getresponse() as resp:
            raw = resp.read(_REPLY_BYTES + 1)
            if len(raw) > _REPLY_BYTES:
                raise RavenError("Local server control response exceeded byte limit")
            return resp.status, json.loads(raw.decode("utf-8"))
    finally:
        conn.close()


def _wait_ready(
    child: subprocess.Popen,
    port: int,
    alias: str,
    *,
    on_tick: Callable[[int], None] | None = None,
    timeout: float | None = None,
    cancel_event=None,
) -> None:
    limit = _STARTUP_SECONDS if timeout is None else timeout
    deadline = time.monotonic() + limit
    tick = 0
    while (left := deadline - time.monotonic()) > 0:
        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt
        if on_tick is not None:
            on_tick(tick)
            tick += 1
        if (code := child.poll()) is not None:
            raise RavenError(f"The model server exited with code {code} before it was ready")
        try:
            status, doc = _http_get_json(port, "/health", min(0.5, left))
            if status == 200 and isinstance(doc, dict) and doc.get("status") == "ok":
                m_status, models = _http_get_json(port, "/v1/models", min(2.0, max(0.2, deadline - time.monotonic())))
                if child.poll() is not None:
                    continue
                served = _served_models(models) if m_status == 200 else None
                ids = [m["id"] for m in served if isinstance(m.get("id"), str)] if served is not None else None
                if ids != [alias]:
                    raise RavenError("A different server responded on the selected local port")
                return
        except (OSError, HTTPException, TimeoutError, ValueError):
            pass
        if cancel_event is None:
            time.sleep(0.1)
        elif cancel_event.wait(0.1):
            raise KeyboardInterrupt
    raise RavenError(f"The model did not become ready within {limit:g} seconds")


def _confirm_idle(port: int, child: subprocess.Popen, timeout: float | None = None) -> None:
    deadline = time.monotonic() + (_CANCEL_CONFIRM_SECONDS if timeout is None else timeout)
    if port in _KAPITSA:
        return _kapitsa_idle(port, child, deadline)
    while (left := deadline - time.monotonic()) > 0:
        if child.poll() is not None:
            raise RavenError("The model server exited while cancelling the request")
        try:
            status, doc = _http_get_json(port, "/slots", min(0.5, left))
            # Raven starts exactly one slot (--parallel 1). Health only proves
            # readiness, not that a cancelled request released its slot.
            if (status == 200 and isinstance(doc, list) and len(doc) == 1
                    and isinstance(doc[0], dict)
                    and doc[0].get("is_processing") is False):
                if child.poll() is not None:
                    raise RavenError("The model server exited while cancelling the request")
                return
        except (OSError, HTTPException, TimeoutError, ValueError):
            pass
        time.sleep(0.05)
    raise RavenError("The model server did not release the cancelled request")


def _kapitsa_idle(port: int, child: subprocess.Popen, deadline: float) -> None:
    """Kapitsa reports no slot state, and every request that waits for its one slot replaces the
    slot's cached conversation. It stops a request when its client disconnects and queues the next
    behind it, so a live, answering server suffices and the next turn keeps the cache."""
    while (left := deadline - time.monotonic()) > 0:
        if child.poll() is not None:
            raise RavenError("The model server exited while cancelling the request")
        try:
            status, doc = _http_get_json(port, "/health", min(0.5, left))
            if status == 200 and isinstance(doc, dict) and doc.get("status") == "ok":
                return
        except (OSError, HTTPException, TimeoutError, ValueError):
            pass
        time.sleep(0.05)
    raise RavenError("The model server did not answer after cancelling the request")
