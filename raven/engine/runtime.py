"""The inference runtime contract: what Raven needs from one managed local server.

Model identity and runtime identity are separate. ModelSettings names a logical model
(its selection name) and the reasoning mode; a Runtime decides how that model's
runtime-specific artifact is started, verified and spoken to. Chat orchestration,
context fitting, cancellation and the TUI use only this contract, so the conversation
pipeline is not duplicated per engine.

Capabilities a runtime cannot establish are reported as unknown (None), never guessed.
Exact token counting is mandatory: a runtime that cannot count a rendered payload
exactly must raise rather than estimate.
"""
from dataclasses import dataclass
import subprocess
import threading
from collections.abc import Callable

from .control import ModelCapabilities
from .profiles import RuntimeProfile


@dataclass(frozen=True)
class Launch:
    """A server command ready to spawn: argv, environment, display label and profile."""
    argv: list[str]
    env: dict[str, str]
    label: str
    profile: RuntimeProfile


@dataclass(frozen=True)
class Artifact:
    """The runtime-specific weights actually loaded for a logical model."""
    label: str          # e.g. "Qwen3.5-4B-Q4_K_M.gguf" or "nace-ai/Qwen3.5-4B-MLX@9f7d327"
    format: str         # "GGUF" or "MLX safetensors"
    quantization: str   # "Q4_K_M", "MLX affine 4-bit, group 64" or "unknown"


class Runtime:
    """One inference engine. Subclasses implement every method; nothing is inherited silently."""
    id = ""                      # stable identifier persisted in configuration
    name = ""                    # display name
    version = ""                 # pinned release
    process_name = ""            # what the startup message says is loading
    server_timings = True        # streams report decode timings; else Raven measures client-side
    reasoning_modes: tuple[str, ...] = ()

    def launch(self, port: int, alias: str, settings) -> Launch:
        raise NotImplementedError

    def wait_ready(self, child: subprocess.Popen, port: int, alias: str, *,
                   on_tick: Callable[[int], None] | None = None, timeout: float | None = None) -> None:
        """Return once the server answers and identifies as this alias and model; raise otherwise."""
        raise NotImplementedError

    def capabilities(self, port: int) -> ModelCapabilities:
        """Explicit runtime metadata only; unknown fields stay None."""
        raise NotImplementedError

    def request_fields(self, reasoning: str) -> dict:
        """Per-request fields every chat payload must carry (for example thinking control)."""
        raise NotImplementedError

    def count_tokens(self, port: int, payload: dict, *, deadline: float,
                     cancel_event: threading.Event | None) -> int:
        """Exact prompt tokens of this chat payload as the runtime renders it."""
        raise NotImplementedError

    def confirm_idle(self, port: int, child: subprocess.Popen, timeout: float | None, probe: dict) -> None:
        """After a cancelled or timed-out request: return once the slot is free, else raise.
        probe is the conversation's warm-up payload, for runtimes that verify by using the slot."""
        raise NotImplementedError

    def profile(self, settings) -> RuntimeProfile:
        """The profile launch() would use, without starting anything."""
        raise NotImplementedError

    def artifact(self, settings) -> Artifact:
        raise NotImplementedError
