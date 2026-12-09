"""Kapitsa runtime adapter: Qwen3.5-4B (MLX 4-bit) on Apple Silicon.

Kapitsa has no /props, /slots, /tokenize or /apply-template (probed on 0.2.44). Raven
uses what it does offer, each checked against chat completions on the real server:

- context window: the active /v1/models entry (context_length, context_fit);
- exact token counts: /v1/messages/count_tokens, given the same messages, tools and
  chat_template_kwargs, matched usage.prompt_tokens in every case measured
  (research/apple-silicon/README.md, E6). The OpenAI payload is converted
  losslessly; anything that cannot be converted exactly is refused, never estimated;
- thinking: chat_template_kwargs.enable_thinking on every request (Off or On; the
  server defaults to thinking on and the counter to off, so it is always explicit);
- idle confirmation: with one slot a request waits for the previous one, so a
  completed one-token probe (the conversation's warm-up) proves the slot is free.

The server runs with a clean environment, loopback only (--private: no Bonjour),
one slot, no SSD prefix cache (the conversation stays in RAM) and no auto-update.
"""
from http.client import HTTPConnection, HTTPException
import json
import os
import time

from raven.chat.session import CONTEXT_SIZE
from raven.errors import RavenError
from raven.models.registry import FAST_MODEL
from raven.setup import assets, runtimes as install
from .context import _context_post
from .control import _HOST, _REPLY_BYTES, _CANCEL_CONFIRM_SECONDS, ModelCapabilities, _http_get_json
from .profiles import RuntimeProfile
from .runtime import Artifact, Launch, Runtime

# Speculative decoding: MTP draft depth (0: off). See research/apple-silicon/README.md, E6.
SPEC_DEPTH = 0
LABEL = "Qwen3.5-4B MLX 4-bit"
PROFILE = RuntimeProfile(f"kapitsa {assets.KAPITSA_VERSION} precise spec{SPEC_DEPTH}", CONTEXT_SIZE,
                         prompt_reuse=True)


def _inexact(payload_value, name: str):
    raise RavenError(f"Cannot count tokens exactly for this request ({name}: {type(payload_value).__name__})")


def to_count_request(payload: dict) -> dict:
    """The Anthropic count_tokens body that renders exactly as this chat payload."""
    system, messages = None, []
    for index, message in enumerate(payload.get("messages", ())):
        role, content = message.get("role"), message.get("content")
        if role == "system" and index == 0 and isinstance(content, str):
            system = content
        elif role in ("user", "assistant") and isinstance(content, str) and not message.get("tool_calls"):
            messages.append({"role": role, "content": content})
        elif role == "assistant" and message.get("tool_calls") and content in (None, ""):
            blocks = []
            for call in message["tool_calls"]:
                function = call.get("function", {})
                try:
                    arguments = json.loads(function.get("arguments", ""))
                except ValueError:
                    _inexact(function.get("arguments"), "tool arguments")
                if call.get("type") != "function" or not isinstance(arguments, dict):
                    _inexact(arguments, "tool call")
                blocks.append({"type": "tool_use", "id": call.get("id"), "name": function.get("name"),
                               "input": arguments})
            messages.append({"role": "assistant", "content": blocks})
        elif role == "tool" and isinstance(content, str) and isinstance(message.get("tool_call_id"), str):
            messages.append({"role": "user", "content": [{"type": "tool_result",
                                                          "tool_use_id": message["tool_call_id"],
                                                          "content": content}]})
        else:
            _inexact(content, f"{role} message")
    body = {"model": payload.get("model"), "messages": messages}
    if system is not None:
        body["system"] = system
    tools = payload.get("tools") or []
    if tools:
        if any(t.get("type") != "function" for t in tools):
            _inexact(tools, "tools")
        body["tools"] = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
                          "input_schema": t["function"]["parameters"]} for t in tools]
    if "chat_template_kwargs" not in payload:
        _inexact(None, "chat_template_kwargs")  # the counter's default differs from chat's
    body["chat_template_kwargs"] = payload["chat_template_kwargs"]
    return body


def _active_model(port: int, timeout: float) -> dict | None:
    status, doc = _http_get_json(port, "/v1/models", timeout)
    if status != 200 or not isinstance(doc, dict) or not isinstance(doc.get("data"), list):
        return None
    active = [m for m in doc["data"] if isinstance(m, dict) and m.get("active") is True]
    return active[0] if len(active) == 1 else None


class KapitsaRuntime(Runtime):
    id = "kapitsa"
    name = "Kapitsa"
    version = assets.KAPITSA_VERSION
    process_name = "Kapitsa"
    server_timings = False       # usage carries prefill_ms only; decode rate is measured by Raven
    reasoning_modes = ("off", "on")

    def launch(self, port, alias, settings):
        if settings is None or settings.model != FAST_MODEL:
            raise RavenError("Kapitsa runs only Qwen3.5-4B (Fast) in Raven.")
        if settings.reasoning not in self.reasoning_modes:
            raise RavenError("Kapitsa supports thinking Off or On, not Auto.")
        if not install.kapitsa_runtime_installed():
            raise RavenError(f"Kapitsa {self.version} is not installed; select it in /runtime to install it.")
        if not install.kapitsa_artifact_verified():
            raise RavenError("The Kapitsa Qwen3.5-4B files are missing or changed since verification; "
                             "select Kapitsa in /runtime to verify or download them.")
        env = {"HOME": os.environ.get("HOME", ""), "PATH": "/usr/bin:/bin",
               "TMPDIR": os.environ.get("TMPDIR", "/tmp"), "KAPITSA_HOME": str(install.kapitsa_home()),
               "KAPITSA_NO_AUTO_UPDATE": "1"}
        argv = [str(install.kapitsa_binary()), "serve", "--model", str(install.kapitsa_model_dir()),
                "--model-id", alias, "--private", "--host", _HOST, "--port", str(port),
                "--context", str(PROFILE.context), "--slots", "1", "--disk-cache", "0",
                "--dflash", "none", "--spec", str(SPEC_DEPTH), "--profile", "precise", "--idle-unload", "0"]
        return Launch(argv, env, LABEL, PROFILE)

    def wait_ready(self, child, port, alias, *, on_tick=None, timeout=None):
        limit = timeout if timeout is not None else (PROFILE.startup_seconds or 60)
        deadline = time.monotonic() + limit
        tick = 0
        while (left := deadline - time.monotonic()) > 0:
            if on_tick is not None:
                on_tick(tick)
                tick += 1
            if (code := child.poll()) is not None:
                raise RavenError(f"The model server exited with code {code} before it was ready")
            try:
                status, doc = _http_get_json(port, "/health", min(0.5, left))
                if status == 200 and isinstance(doc, dict) and doc.get("status") == "ok":
                    model = _active_model(port, min(2.0, max(0.2, deadline - time.monotonic())))
                    if child.poll() is not None:
                        continue
                    if (model is None or model.get("id") != alias
                            or model.get("display_name") != str(install.kapitsa_model_dir())):
                        raise RavenError("A different server responded on the selected local port")
                    v_status, version = _http_get_json(port, "/api/version", min(1.0, max(0.2, left)))
                    if v_status != 200 or not isinstance(version, dict) or version.get("version") != self.version:
                        raise RavenError(f"The Kapitsa server is not the pinned version {self.version}")
                    return
            except (OSError, HTTPException, TimeoutError, ValueError):
                pass
            time.sleep(0.1)
        raise RavenError(f"The model did not become ready within {limit:g} seconds")

    def capabilities(self, port):
        try:
            model = _active_model(port, 2.0)
        except (OSError, HTTPException, ValueError, RavenError):
            return ModelCapabilities()
        sizes = [model.get(k) for k in ("context_length", "context_fit")] if model else []
        sizes = [v for v in sizes if type(v) is int and v > 0]
        return ModelCapabilities(context=min(sizes) if sizes else None)

    def request_fields(self, reasoning):
        return {"chat_template_kwargs": {"enable_thinking": reasoning == "on"}}

    def count_tokens(self, port, payload, *, deadline, cancel_event):
        body = to_count_request({k: v for k, v in payload.items() if k != "stream"})
        result = _context_post(port, "/v1/messages/count_tokens", body, deadline=deadline,
                               cancel_event=cancel_event)
        tokens = result.get("input_tokens")
        if type(tokens) is not int or tokens < 0:
            raise RavenError("Active model tokenizer returned invalid tokens")
        return tokens

    def confirm_idle(self, port, child, timeout, probe):
        deadline = time.monotonic() + (_CANCEL_CONFIRM_SECONDS if timeout is None else timeout)
        body = json.dumps(dict(probe, stream=False, max_tokens=1), ensure_ascii=False).encode("utf-8")
        while (left := deadline - time.monotonic()) > 0:
            if child.poll() is not None:
                raise RavenError("The model server exited while cancelling the request")
            conn = HTTPConnection(_HOST, port, timeout=left)
            try:
                conn.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
                with conn.getresponse() as response:
                    response.read(_REPLY_BYTES)
                    if response.status == 200:
                        return
            except (OSError, HTTPException, TimeoutError):
                time.sleep(0.05)
            finally:
                conn.close()
        raise RavenError("The model server did not release the cancelled request")

    def profile(self, settings):
        return PROFILE

    def artifact(self, settings):
        return Artifact(f"{assets.KAPITSA_MODEL_REPO}@{assets.KAPITSA_MODEL_REVISION[:7]}", "MLX safetensors",
                        "MLX affine 4-bit, group 64 (KQuant)")


KAPITSA = KapitsaRuntime()
