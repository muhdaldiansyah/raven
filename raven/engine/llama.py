"""llama.cpp (llama-server b13041) runtime adapter: the established Raven runtime.

Uses llama-server's /health and /v1/models for readiness and identity, /props for the
allocated context and template capabilities, /apply-template + /tokenize for exact
context accounting and /slots for idle confirmation. Thinking is a server flag.
"""
import os
import sys

from raven.errors import RavenError
from raven.paths import _executable_path, _install_hint, local_path
from raven.models.registry import (ModelSettings, find_artifact, inspect_models, validate_artifact,
                                   FAST_MODEL, DEFAULT_MODEL, _SPLIT)
from raven.setup.assets import LLAMA_TAG
from .control import _HOST, _confirm_idle, _runtime_capabilities, _wait_ready
from .context import _count_context_tokens
from .profiles import RuntimeProfile, for_settings, preflight, resolve
from .runtime import Artifact, Launch, Runtime

# Quantization of the pinned logical models; other GGUFs are not inspected for it.
_KNOWN_QUANT = {FAST_MODEL: "Q4_K_M", DEFAULT_MODEL: "AD-IQ2-PLE4-Mixed-v1 (IQ2 mix)"}


def _server_command(port: int, alias: str, *, settings: ModelSettings | None = None
                    ) -> tuple[list[str], dict[str, str], str, RuntimeProfile]:
    executable = local_path(_executable_path())
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RavenError(f"The llama-server executable is unavailable ({executable}). Run `{_install_hint()}` first.")
    weights = inspect_models(model_name=settings.model if settings is not None else None)
    if weights is None:
        raise RavenError(f"Missing GGUF model in models/. Run `{_install_hint()}` first.")
    artifact = find_artifact(weights.name)
    validate_artifact(artifact)
    profile = resolve(artifact)
    preflight(profile)
    command = [
        str(executable), "-m", str(weights),
        "--host", _HOST, "--port", str(port), "--alias", alias,
        "--parallel", "1", "--ctx-size", str(profile.context),
        "--jinja", "--offline", "--no-context-shift",
        "--reasoning", settings.reasoning if settings else "off", "--cache-ram", "0", "--no-cache-prompt", "--no-webui",
        *profile.args,
    ]
    env = {key: value for key, value in os.environ.items() if not key.startswith(("LLAMA_", "GGML_"))}
    env.update(profile.env)
    if sys.platform.startswith("linux"):
        lib_dir = str(executable.parent)
        existing = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{lib_dir}:{existing}" if existing else lib_dir
    split = _SPLIT.match(weights.name)
    return command, env, split["stem"] if split else weights.stem, profile


class LlamaRuntime(Runtime):
    id = "llama.cpp"
    name = "llama.cpp"
    version = LLAMA_TAG
    process_name = "llama-server"
    reasoning_modes = ("off", "auto", "on")

    def launch(self, port, alias, settings):
        return Launch(*_server_command(port, alias, settings=settings))

    def wait_ready(self, child, port, alias, *, on_tick=None, timeout=None):
        if on_tick is None:
            _wait_ready(child, port, alias, timeout=timeout)
        else:
            _wait_ready(child, port, alias, on_tick=on_tick, timeout=timeout)

    def capabilities(self, port):
        return _runtime_capabilities(port)

    def request_fields(self, reasoning):
        return {}  # thinking is the server's --reasoning flag

    def count_tokens(self, port, payload, *, deadline, cancel_event):
        return _count_context_tokens(port, payload, deadline=deadline, cancel_event=cancel_event)

    def confirm_idle(self, port, child, timeout, probe):
        _confirm_idle(port, child, timeout)

    def profile(self, settings):
        return for_settings(settings)

    def artifact(self, settings):
        name = settings.model if settings is not None else ""
        return Artifact(name, "GGUF", _KNOWN_QUANT.get(name, "unknown"))


LLAMA = LlamaRuntime()
