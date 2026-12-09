"""Which inference runtime runs which logical model on this host.

The compatibility matrix separates support (is this runtime/model/host combination
qualified, experimental, unverified or unsupported?) from installation (is the runtime
and the model's runtime-specific artifact present and verified?). Only real, pinned
runtimes appear. The policy never downloads and never activates an incompatible or
unverified-install runtime by itself:

- an explicit user choice (per logical model, in .raven/config.json) wins while it is
  compatible and installed; otherwise llama.cpp runs and the reason is reported;
- with no explicit choice, the recommended runtime runs if it is installed and verified,
  else llama.cpp. Kapitsa is recommended for Fast on Apple Silicon only once its
  production qualification gate (KAPITSA_FAST_QUALIFIED) has passed.
"""
from dataclasses import dataclass
from pathlib import Path

from raven.engine.host import Host, detect
from raven.engine.kapitsa import KAPITSA
from raven.engine.llama import LLAMA
from raven.engine.runtime import Runtime
from raven.errors import RavenError
from raven.setup import assets, runtimes as install
from .registry import FAST_MODEL, _load_runtime_preferences

RUNTIMES: dict[str, Runtime] = {LLAMA.id: LLAMA, KAPITSA.id: KAPITSA}
# Production gate for Kapitsa as the Fast default (research/apple-silicon/README.md, E6).
KAPITSA_FAST_QUALIFIED = False
_KAPITSA_MIN_MEMORY = 16 * 2**30  # Kapitsa's own guidance for Qwen3.5-4B: 16-24 GB Macs

QUALIFIED, EXPERIMENTAL, UNVERIFIED, UNSUPPORTED = "qualified", "experimental", "unverified", "unsupported"


@dataclass(frozen=True)
class Option:
    runtime: Runtime
    support: str                 # qualified | experimental | unverified | unsupported
    reason: str                  # why it is not qualified, or what is missing
    need: install.Need
    recommended: bool = False

    @property
    def selectable(self) -> bool:
        return self.support != UNSUPPORTED and not self.need.unavailable

    @property
    def state(self) -> str:
        """Short installation label for selectors."""
        if self.support == UNSUPPORTED:
            return "Unsupported"
        if self.need.unavailable:
            return "Model missing"
        if self.need.runtime_bytes:
            return "Not installed"
        if self.need.artifact_bytes:
            return "Model download needed"
        if self.need.verify:
            return "Verification needed"
        return "Installed"


def _llama_option(model: str, host: Host, root: Path | None) -> Option:
    try:
        assets.platform_asset()
    except RuntimeError as error:
        return Option(LLAMA, UNSUPPORTED, str(error), install.Need())
    need = install.llama_need(model, root)
    if host.os == "macos" and host.apple_silicon:
        return Option(LLAMA, QUALIFIED, "", need)
    return Option(LLAMA, UNVERIFIED, "Offline and mocked tests only on this platform", need)


def _kapitsa_option(model: str, reasoning: str, host: Host, root: Path | None) -> Option:
    if host.os != "macos" or not host.apple_silicon:
        return Option(KAPITSA, UNSUPPORTED, "Kapitsa is released for Apple Silicon macOS only", install.Need())
    if host.os_version and host.os_version < assets.KAPITSA_MIN_MACOS:
        return Option(KAPITSA, UNSUPPORTED, "Kapitsa needs macOS 14 or later", install.Need())
    if model != FAST_MODEL:
        return Option(KAPITSA, UNSUPPORTED, "No verified Kapitsa artifact for this model", install.Need())
    need = install.kapitsa_need(root)
    if reasoning not in KAPITSA.reasoning_modes:
        return Option(KAPITSA, UNSUPPORTED, "Kapitsa supports thinking Off or On; change it in /model", need)
    if host.memory_bytes is not None and host.memory_bytes < _KAPITSA_MIN_MEMORY:
        return Option(KAPITSA, UNVERIFIED, "Not verified on Macs with less than 16 GB", need)
    if not KAPITSA_FAST_QUALIFIED:
        return Option(KAPITSA, EXPERIMENTAL, "Production qualification has not passed", need)
    return Option(KAPITSA, QUALIFIED, "", need)


def options(model: str, reasoning: str, *, host: Host | None = None,
            root: Path | None = None) -> tuple[Option, ...]:
    """Every implemented runtime for this model, the recommended one marked."""
    host = host or detect()
    rows = [_llama_option(model, host, root), _kapitsa_option(model, reasoning, host, root)]
    best = next((o for o in rows if o.runtime is KAPITSA and o.support == QUALIFIED), rows[0])
    return tuple(Option(o.runtime, o.support, o.reason, o.need, o is best) for o in rows)


def select(model: str, reasoning: str, *, explicit: str | None = None, host: Host | None = None,
           root: Path | None = None) -> tuple[Runtime, str]:
    """The runtime to start and, when it is not the one chosen or recommended, why."""
    rows = {o.runtime.id: o for o in options(model, reasoning, host=host, root=root)}
    if explicit is None:
        explicit = _load_runtime_preferences(root).get(model)
    if explicit is not None:
        chosen = rows.get(explicit)
        if chosen is None:
            raise RavenError(f"Unknown inference runtime: {explicit}")
        if chosen.selectable and chosen.need.ready:
            return chosen.runtime, ""
        problem = chosen.reason if not chosen.selectable else chosen.state.lower()
        return LLAMA, f"{chosen.runtime.name} is not ready for this model ({problem}); using llama.cpp."
    best = next(o for o in rows.values() if o.recommended)
    if best.runtime is not LLAMA and best.need.ready:
        return best.runtime, ""
    return LLAMA, ""
