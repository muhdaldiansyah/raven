"""Deterministic llama-server settings for a logical model.

Architecture selects the general profile. Verified models may use a more specific
profile on hosts with a matching pinned runtime.
"""
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys

from raven.engine import CONTEXT_SIZE, DEFAULT_CONTEXT_SIZE
from raven.engine.stream import _CHAT_SECONDS
from raven.errors import RavenError
from raven.models.gguf import architecture
from raven.models.registry import ModelArtifact, ModelSettings, find_artifact, inspect_models
from raven.paths import _LLAMA_DIR, _OPTIMIZED_DIR
from . import ora, runtime


@dataclass(frozen=True)
class RuntimeProfile:
    name: str
    context: int
    args: tuple[str, ...] = ()
    startup_seconds: int | None = None  # None: the default readiness limit
    env: tuple[tuple[str, str], ...] = ()
    needs_normal_pressure: bool = False  # streams weights through the file cache
    turn_seconds: float = _CHAT_SECONDS    # bound on one whole chat turn
    prompt_reuse: bool = False             # reuse the slot's in-RAM prefix between requests
    # llama-server checks cancellation only between logical batches (2048 tokens), so a
    # cancelled prefill can hold the slot for one whole batch.
    cancel_seconds: float | None = None    # None: the default cancel-confirmation limit
    runtime_dir: Path = _LLAMA_DIR         # which pinned llama.cpp build starts this model


# Prompt reuse keeps the slot's prefix in RAM between requests (--cache-ram stays 0).
# Hybrid recurrent models (qwen35) resume only from a context checkpoint. Measured on Qwen3.5-4B:
# follow-up TTFT 2.9-3.6 s -> ~0.5 s, footprint 0.62 GiB. An agent turn makes several requests
# and each leaves a checkpoint, so four were evicted before the next turn needed the one at its
# start. b13368, M2, the same 10 live agent turns, 4 -> 8 checkpoints: turns resuming at their start
# 3/9 -> 8/9, re-prefilled tokens 14,689 -> 3,934. Each checkpoint is 50 MiB (+155 MiB RSS measured).
# llama-server acts on a cancelled request only between logical batches (default 2,048 tokens),
# so a cancelled long prompt kept the slot busy until its batch finished. Measured on M2 Metal,
# Qwen3.5-4B, 1,884 uncached tokens cancelled at 0.5 s: cancel-to-idle 5.3 s (2048:512) ->
# 1.85 s (256:256) -> 1.37 s (128:128), cold prefill 253 -> 250 -> 248 tok/s (interleaved runs),
# decode and replies unchanged. Other hosts are unmeasured, so they keep llama.cpp's defaults.
_PREFILL_BATCH = ("--batch-size", "128", "--ubatch-size", "128") if sys.platform == "darwin" else ()
GENERIC = RuntimeProfile("llama.cpp", CONTEXT_SIZE, ("--ctx-checkpoints", "8", *_PREFILL_BATCH), prompt_reuse=True)
DEFAULT_BASE = RuntimeProfile("llama.cpp", DEFAULT_CONTEXT_SIZE, GENERIC.args,
                              turn_seconds=600, prompt_reuse=True)
# The verified Default model on Apple Silicon, on the optimized runtime (raven/engine/runtime.py).
# InferLab EXP-002 (M2 16 GB) qualified b13171: explicit Flash Attention gave replies byte-identical to
# b13041 (40 capability + 9 workload + 4 multi-turn), with unchanged cache reuse and cancellation.
# b13368 (llama.cpp v1.2.0) replaced it after a smoke check: identical replies and speed on the same M2.
DEFAULT_METAL = RuntimeProfile("llama.cpp metal-fa", DEFAULT_CONTEXT_SIZE,
                               (*GENERIC.args, "--flash-attn", "on"), turn_seconds=600, prompt_reuse=True,
                               runtime_dir=_OPTIMIZED_DIR)

# Qwen4-35B-A3B (qwen4exp) on unified memory. Every weight stays in the clean,
# reclaimable file cache (mmap) and decodes on the CPU; Metal is used only to
# offload large prefill batches (>= 256 tokens). Measured on an M2 16 GiB:
# keeping dense weights on Metal wires them (+2.2 GiB) and is slower per token;
# routed experts on Metal wire their pages (+10 GiB, unsafe). The 10.7 GiB
# per-layer embedding table is read row by row on demand. Repacking would copy
# weights into anonymous memory, so it stays off. MTP drafting measured slower.
# High worker-thread priority measured +4-5 % decode on macOS (findings.md section 9); polling
# alone gave nothing. Elsewhere it is unmeasured and riskier (real-time threads on Linux as root,
# high priority class on Windows), so only macOS uses it.
_THREAD_TUNING = ("--poll", "100", "--prio", "2") if sys.platform == "darwin" else ()
QWEN4_SSD = RuntimeProfile(
    "llama.cpp qwen4 mmap-cpu",
    CONTEXT_SIZE,
    ("--load-mode", "mmap", "--lazy-mode", "on", "--cpu-moe", "--no-repack",
     "--n-gpu-layers", "0", "--fit", "off", "--flash-attn", "on", "--threads", "4",
     *_THREAD_TUNING, "--ctx-checkpoints", "4"),
    startup_seconds=300,
    env=(("GGML_OP_OFFLOAD_MIN_BATCH", "256"),),
    needs_normal_pressure=True,
    turn_seconds=600,  # ~10 tok/s decode, ~50 tok/s prefill: a 2048-token answer alone is ~200 s
    # Prefill runs at ~40-50 tok/s, so re-reading the system prompt and history
    # every request costs 12-22 s. Reusing the slot's own prefix (RAM only; --cache-ram
    # stays 0) cut follow-up TTFT to ~2-3 s. The hybrid recurrent layers can only resume
    # from a context checkpoint, so a few are kept.
    prompt_reuse=True,
    # A 700-token prompt is one uncancellable batch of ~22 s at ~30 tok/s (measured).
    cancel_seconds=60,

)

# Explicitly selected Ora only. No CPU profile polling, priority or offload overrides.
ORA_M2 = RuntimeProfile(
    "llama.cpp Ora 20/20", 4096,
    ("--no-warmup", "--load-mode", "mmap", "--lazy-mode", "on", "--no-repack",
     "--n-gpu-layers", "999", "--n-cpu-moe", "20", "--override-tensor", "per_layer_token_embd=CPU",
     "--fit", "off", "--flash-attn", "on", "--threads", "4", "--threads-batch", "4",
     "--ctx-checkpoints", "4"),
    startup_seconds=300, needs_normal_pressure=True, turn_seconds=600,
    prompt_reuse=True, cancel_seconds=60, runtime_dir=_OPTIMIZED_DIR,
)

_BY_ARCHITECTURE = {"qwen4exp": QWEN4_SSD}


def resolve(artifact: ModelArtifact, *, cancel_event=None) -> RuntimeProfile:
    if runtime.optimized_unavailable(artifact.files[0], cancel_event=cancel_event) is None:
        return DEFAULT_METAL
    if runtime.verified_default(artifact.files[0], cancel_event=cancel_event):
        return DEFAULT_BASE
    arch = architecture(artifact.files[0])
    if arch == "qwen4exp" and ora.supported(artifact, cancel_event=cancel_event):
        return ORA_M2
    return _BY_ARCHITECTURE.get(arch or "", GENERIC)


def require_default_capacity(profile: RuntimeProfile, reported: int | None) -> None:
    """32K is a launch contract, not a fallback guess; legacy profiles are unchanged."""
    if profile.context == DEFAULT_CONTEXT_SIZE and reported != profile.context:
        raise RavenError(f"Default requires {profile.context} context tokens; server reported {reported!r}.")


def active_capacity(profile: RuntimeProfile, reported: int | None) -> int | None:
    """The launcher already verified Default capacity. Fail on contradictory metadata."""
    if profile.context != DEFAULT_CONTEXT_SIZE:
        return reported
    if reported is not None:
        require_default_capacity(profile, reported)
    return profile.context


def for_settings(settings: ModelSettings | None) -> RuntimeProfile:
    """The profile the server would use for these settings; GENERIC when unknown."""
    try:
        if settings is not None:
            return resolve(find_artifact(settings.model))
        weights = inspect_models()
        return resolve(find_artifact(weights.name)) if weights is not None else GENERIC
    except (OSError, RavenError):
        return GENERIC


def _pressure_level() -> int | None:
    """macOS kernel memory pressure: 1 normal, 2 warning, 4 critical."""
    try:
        out = subprocess.run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
                             capture_output=True, text=True, timeout=2.0)
        return int(out.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def preflight(profile: RuntimeProfile) -> None:
    if profile.needs_normal_pressure and sys.platform == "darwin":
        level = _pressure_level()
        if profile is ORA_M2 and level not in (1, 2, 4):
            raise RavenError("Cannot confirm normal macOS memory pressure for Ora 20/20.")
        if level is not None and level > 1:
            raise RavenError("System memory pressure is elevated; this model streams its weights from "
                             "the SSD and would make the Mac unresponsive. Close other apps, or select the Default model.")
