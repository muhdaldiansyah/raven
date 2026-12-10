"""Deterministic llama-server settings for a logical model.

A profile is chosen from GGUF metadata alone, never from runtime probing, so the
same files always start the same way. Only measured, qualified settings belong
here; they were measured on an Apple M2 with 16 GB RAM.
"""
from dataclasses import dataclass, replace
import subprocess
import sys

from raven.chat.session import CONTEXT_SIZE
from raven.engine.stream import _CHAT_SECONDS
from raven.errors import RavenError
from raven.models.gguf import architecture
from raven.models.registry import ModelArtifact, ModelSettings, find_artifact, inspect_models


@dataclass(frozen=True)
class RuntimeProfile:
    name: str
    context: int
    args: tuple[str, ...] = ()
    startup_seconds: int | None = None  # None: the default readiness limit
    env: tuple[tuple[str, str], ...] = ()
    needs_normal_pressure: bool = False  # streams weights through the file cache
    turn_seconds: float = _CHAT_SECONDS    # bound on one whole chat turn, tools included
    prompt_reuse: bool = False             # reuse the slot's in-RAM prefix between requests
    tool_guidance: str = ""                # extra system-prompt line, sent only while web tools are offered
    # llama-server checks cancellation only between logical batches (2048 tokens), so a
    # cancelled prefill can hold the slot for one whole batch.
    cancel_seconds: float | None = None    # None: the default cancel-confirmation limit


# Prompt reuse keeps the slot's prefix in RAM between requests (--cache-ram stays 0).
# Hybrid recurrent models (qwen35) resume only from a context checkpoint; four are enough
# for chat turns. Measured on Qwen3.5-4B: follow-up TTFT 2.9-3.6 s -> ~0.5 s, footprint 0.62 GiB.
GENERIC = RuntimeProfile("llama.cpp", CONTEXT_SIZE, ("--ctx-checkpoints", "4"), prompt_reuse=True)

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
    # Prefill runs at ~40-50 tok/s, so re-reading the system prompt, tools and history
    # every request costs 12-22 s. Reusing the slot's own prefix (RAM only; --cache-ram
    # stays 0) cut follow-up TTFT to ~2-3 s. The hybrid recurrent layers can only resume
    # from a context checkpoint, so a few are kept.
    prompt_reuse=True,
    # A 700-token prompt is one uncancellable batch of ~22 s at ~30 tok/s (measured).
    cancel_seconds=60,
    # Measured, wording-sensitive: without this, Qwen4 refuses general news requests ("ada berita apa hari ini?")
    # as if it had no internet access, while still searching for specific facts.
    tool_guidance=("Use web_search for current officeholders, such as who the president is now, even if you "
                   "think you know. You have live web access through web_search. Requests in any language for "
                   "news (berita, kabar, info terbaru), headlines, weather, prices, scores or anything about "
                   "today or the latest events require web_search; never claim you lack internet or news access "
                   "when web_search is offered. Example: \"ada berita apa hari ini?\" -> "
                   "web_search(\"berita hari ini Indonesia\")."),
)

# Qwen4-35B-A3B Ora 2.6bpw: its 11.9 GB backbone fits Metal's working set, so every layer runs
# on the GPU and only the per-layer embedding table stays on the CPU (read on demand).
# Measured on an M2 16 GiB, reasoning off, same workload as QWEN4_SSD (research/apple-silicon,
# 2026-12-10): decode 21.4 vs 13.4-13.9 t/s, 1.46k-token prefill 193 vs 68 t/s, follow-up TTFT
# ~0.5 vs 1.3-1.7 s. Cost: ~11 GiB wired for as long as the server runs, idle included (QWEN4_SSD:
# ~0.2 GiB); pressure stayed normal with no swap on a host without heavy apps. Not measured: answer
# quality against QWEN4_SSD and use alongside heavy desktop apps. Other qwen4exp files keep QWEN4_SSD.
QWEN4_METAL = replace(
    QWEN4_SSD,
    name="llama.cpp qwen4 metal",
    args=("--load-mode", "mmap", "--lazy-mode", "on", "--no-repack",
          "--n-gpu-layers", "999", "--override-tensor", "per_layer_token_embd=CPU", "--fit", "off",
          "--flash-attn", "on", "--threads", "4", *_THREAD_TUNING, "--ctx-checkpoints", "4"),
    env=(),
)

_BY_ARCHITECTURE = {"qwen4exp": QWEN4_SSD}
_BY_FILE = {("qwen4exp", "Qwen4-35B-A3B-Ora-2.6bpw-00001-of-00002.gguf"): QWEN4_METAL}


def resolve(artifact: ModelArtifact) -> RuntimeProfile:
    arch = architecture(artifact.files[0]) or ""
    return _BY_FILE.get((arch, artifact.name)) or _BY_ARCHITECTURE.get(arch, GENERIC)


def for_settings(settings: ModelSettings | None) -> RuntimeProfile:
    """The profile the server would use for these settings; GENERIC when unknown."""
    try:
        weights = inspect_models(model_name=settings.model if settings is not None else None)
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
        if level is not None and level > 1:
            raise RavenError("System memory pressure is elevated; this model streams its weights from "
                             "the SSD and would make the Mac unresponsive. Close other apps, or select the Default model.")
