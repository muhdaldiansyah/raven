"""Kapitsa runs the Default model on Apple Silicon (M1 or later, macOS 14 or later).

Raven uses MTP depth 4 by default or a verified DFlash drafter in Coding mode, with the same
pinned MLX 4-bit target, one slot, 32,768 tokens and no SSD cache. With the runtime on Auto, every other model,
platform and setting, and every failed check or failed start, uses llama.cpp; a runtime selected
explicitly never falls back (raven/engine/server.py). Measurements are in docs/BENCHMARKS.md.

Kapitsa has no /props, /slots, /tokenize or /apply-template (checked on 0.2.45). Raven uses:
- readiness and capacity: the active /v1/models entry (it also lists Kapitsa's catalog);
- exact counts: /v1/messages/count_tokens, which matched usage.prompt_tokens for system, multi-turn
  and tool round-trip payloads, with thinking off and on;
- thinking: chat_template_kwargs on every request, because Kapitsa defaults to thinking on;
- idle after a cancel: /health only (raven/engine/control.py).
Its engine view (/engine/status, /engine/events) reports slots and per-request timings, but needs a key
from a Unix socket registration that fails when the folder path is long, so Raven does not depend on it.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
import platform
from pathlib import Path

from raven.errors import RavenError
from raven.models.registry import ModelSettings
from raven.paths import _install_hint, local_path
from raven.setup.archive import _llama_installed
from raven.setup.assets import (KAPITSA_ASSET, KAPITSA_DIR, KAPITSA_DRAFT_DIR, KAPITSA_DRAFT_FILES, KAPITSA_FILES,
                                KAPITSA_MODEL_DIR, KAPITSA_STATE, KAPITSA_VERSION, MODEL_FILE, _normalize_platform)
from raven.engine import DEFAULT_CONTEXT_SIZE
from .control import _HOST
from .profiles import RuntimeProfile
from . import runtime

EXECUTABLE = "kapitsa"
SPEC_DEPTH = 4  # Kapitsa's default for the 4B
STAMP = {"tag": f"v{KAPITSA_VERSION}", "asset": KAPITSA_ASSET[0], "sha256": KAPITSA_ASSET[1]}
PROFILE = RuntimeProfile(f"kapitsa {KAPITSA_VERSION} mtp{SPEC_DEPTH}", DEFAULT_CONTEXT_SIZE,
                         turn_seconds=600, prompt_reuse=True, runtime_dir=KAPITSA_DIR)
DFLASH_PROFILE = replace(PROFILE, name=f"kapitsa {KAPITSA_VERSION} dflash")
LABEL = "Qwen3.5-4B (Kapitsa MTP)"
# What /status reports: the pinned files' own config.json says 4-bit affine, group size 64.
RUNTIME = f"Kapitsa {KAPITSA_VERSION}"
CHECKPOINT = "MLX 4-bit (affine, group 64)"
DECODING = f"MTP depth {SPEC_DEPTH}"
UNVERIFIED = "The Kapitsa model files are missing or failed SHA-256 verification."
DRAFT_UNVERIFIED = f"Kapitsa's DFlash draft is missing or failed SHA-256 verification. Run `{_install_hint()} --dflash`."


def supported_host(system: str | None = None, machine: str | None = None, release: str | None = None) -> bool:
    if _normalize_platform(system, machine) != ("darwin", "arm64"):
        return False
    major = (platform.mac_ver()[0] if release is None else release).split(".")[0]
    return major.isdigit() and int(major) >= 14


def installed(root: Path | None = None) -> bool:
    directory = local_path(KAPITSA_DIR, root)
    return _llama_installed(directory, EXECUTABLE, STAMP) and os.access(directory / EXECUTABLE, os.X_OK)


def model_present(root: Path | None = None) -> bool:
    """Cheap: every pinned file exists with its pinned size (no hashing)."""
    directory = local_path(KAPITSA_MODEL_DIR, root)
    try:
        return all((directory / name).is_file() and (directory / name).stat().st_size == size
                   for name, (_, size) in KAPITSA_FILES.items())
    except OSError:
        return False


def model_verified(root: Path | None = None, *, cancel_event=None) -> bool:
    directory = local_path(KAPITSA_MODEL_DIR, root)
    return all(runtime.matches(directory / name, sha256, size, cancel_event=cancel_event)
               for name, (sha256, size) in KAPITSA_FILES.items())


def _draft_directory(root: Path | None) -> Path | None:
    # Kapitsa opens every safetensors file in this directory. Refuse extra shards and links.
    directory = local_path(KAPITSA_MODEL_DIR, root) / KAPITSA_DRAFT_DIR.name
    try:
        if not directory.is_symlink() and {p.name for p in directory.iterdir()} == KAPITSA_DRAFT_FILES.keys():
            return directory
    except OSError:
        return None
    return None


def draft_verified(root: Path | None = None, *, cancel_event=None) -> bool:
    directory = _draft_directory(root)
    return directory is not None and all(
        runtime.matches(directory / name, digest, size, cancel_event=cancel_event)
        for name, (digest, size) in KAPITSA_DRAFT_FILES.items())


def offered(model_name: str) -> bool:
    """Cheap check for menus: a runtime choice exists (the Default on a supported, installed host)."""
    return model_name == MODEL_FILE and supported_host() and installed() and model_present()


def unavailable(settings: ModelSettings | None, root: Path | None = None, *, cancel_event=None) -> str | None:
    """None when these settings start on Kapitsa, else why they use llama.cpp."""
    if settings is None or settings.model != MODEL_FILE:
        return "Kapitsa runs only the Default model."
    if settings.runtime == "llama.cpp":
        return "llama.cpp is selected."
    if settings.reasoning not in ("off", "on"):
        return "Kapitsa does not run Automatic mode (reasoning auto)."
    if not supported_host():
        return "Kapitsa requires Apple Silicon and macOS 14 or later."
    if not installed(root):
        return f"Kapitsa {KAPITSA_VERSION} is not installed or its executable is missing."
    if settings.speculative == "dflash" and cancel_event is not None:
        # Overlap the independent hashes. A missing draft needs no target read.
        if _draft_directory(root) is None:
            return DRAFT_UNVERIFIED
        with ThreadPoolExecutor(max_workers=1) as pool:
            draft = pool.submit(draft_verified, root, cancel_event=cancel_event)
            verified = model_verified(root, cancel_event=cancel_event)
            if not draft.result():
                return DRAFT_UNVERIFIED
            if not verified:
                return UNVERIFIED
        # Recheck file identities and the exact draft set after both reads.
    if settings.speculative == "dflash" and not draft_verified(root, cancel_event=cancel_event):
        return DRAFT_UNVERIFIED
    return None if model_verified(root, cancel_event=cancel_event) else UNVERIFIED


def request_fields(settings: ModelSettings) -> dict:
    return {"chat_template_kwargs": {"enable_thinking": settings.reasoning == "on"}}


def server_command(port: int, alias: str, *, settings: ModelSettings
                   ) -> tuple[list[str], dict[str, str], str, RuntimeProfile]:
    state = local_path(KAPITSA_STATE)
    state.mkdir(parents=True, exist_ok=True)
    dflash = settings.speculative == "dflash"
    draft = (["--dflash", str(local_path(KAPITSA_DRAFT_DIR))] if dflash
             else ["--dflash", "none", "--spec", str(SPEC_DEPTH)])
    command = [
        str(local_path(KAPITSA_DIR) / EXECUTABLE), "serve", "--model", str(local_path(KAPITSA_MODEL_DIR)),
        "--model-id", alias, "--private", "--host", _HOST, "--port", str(port),
        "--context", str(PROFILE.context), "--slots", "1", "--disk-cache", "0", "--idle-unload", "0",
        *draft, "--profile", "precise",
    ]
    # A clean environment: no inherited NI_* tuning, no update checks or prompts, Raven's own state folder.
    env = {"HOME": os.environ.get("HOME", ""), "PATH": "/usr/bin:/bin", "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
           "KAPITSA_HOME": str(state), "KAPITSA_NO_AUTO_UPDATE": "1", "KAPITSA_NO_PROMPT": "1"}
    if dflash:
        env["NI_NO_MTP"] = "1"  # avoid loading a second, unused drafter
        return command, env, "Qwen3.5-4B (Kapitsa DFlash)", DFLASH_PROFILE
    return command, env, LABEL, PROFILE


def _inexact(what: str):
    raise RavenError(f"Cannot count tokens exactly for this request ({what}).")


def count_request(payload: dict) -> dict:
    """The Anthropic count_tokens body that renders as this chat payload, or an error; never an estimate."""
    system, messages = None, []
    for index, message in enumerate(payload.get("messages", ())):
        role, content, calls = message.get("role"), message.get("content"), message.get("tool_calls")
        if role == "system" and index == 0 and isinstance(content, str):
            system = content
        elif role in ("user", "assistant") and isinstance(content, str) and not calls:
            messages.append({"role": role, "content": content})
        elif role == "assistant" and calls and content in (None, ""):
            blocks = []
            for call in calls:
                function = call.get("function") or {}
                try:
                    arguments = json.loads(function.get("arguments", ""))
                except (TypeError, ValueError):
                    _inexact("tool arguments")
                if call.get("type") != "function" or not isinstance(arguments, dict):
                    _inexact("tool call")
                blocks.append({"type": "tool_use", "id": call.get("id"), "name": function.get("name"),
                               "input": arguments})
            messages.append({"role": "assistant", "content": blocks})
        elif role == "tool" and isinstance(content, str) and isinstance(message.get("tool_call_id"), str):
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": message["tool_call_id"], "content": content}]})
        else:
            _inexact(f"{role} message")
    body = {"model": payload.get("model"), "messages": messages}
    if system is not None:
        body["system"] = system
    if tools := payload.get("tools"):
        if any(tool.get("type") != "function" for tool in tools):
            _inexact("tools")
        body["tools"] = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
                          "input_schema": t["function"]["parameters"]} for t in tools]
    if "chat_template_kwargs" not in payload:
        _inexact("chat_template_kwargs")  # the counter's default differs from chat's
    body["chat_template_kwargs"] = payload["chat_template_kwargs"]
    return body
