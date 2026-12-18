"""DFlash selection and llama.cpp fallback. Explicit Kapitsa owns its draft in kapitsa.py.

InferLab EXP-002 (frozen at b51748f) measured this on an Apple M2 16 GB with Qwen3.5-4B Q4_K_M,
reasoning off. Results: sustained decode x1.97; code, reasoning and JSON x1.2-1.8; the same
scores on 35 deterministic capability checks (replies differ from conventional decoding only by
near-tie paraphrases). Prose and Indonesian/Malay decoded at 10-18 tok/s, slower than a cool
conventional server (24 tok/s). DFlash is therefore opt-in and never the default.
It is used only when every check in `unavailable` passes; otherwise Raven runs conventionally.
"""
from dataclasses import replace

from raven.errors import RavenError
from raven.models.registry import ModelSettings, inspect_models
from raven.paths import _install_hint, local_path
from raven.setup.assets import DRAFT_PATH, DRAFT_SHA256, DRAFT_SIZE, KAPITSA_DRAFT_DIR, MODEL_FILE, _normalize_platform
from . import runtime

CHOICE = "dflash"
DRAFT_MAX = 7  # qualified --spec-draft-n-max

def offered(model_name: str, runtime: str = "auto", *, system: str | None = None, machine: str | None = None) -> bool:
    """Cheap check for menus: platform, model and the draft that runtime would load (verified at start).
    Auto and llama.cpp load the GGUF draft; explicit Kapitsa loads its own."""
    draft = KAPITSA_DRAFT_DIR / "model.safetensors" if runtime == "kapitsa" else DRAFT_PATH
    try:
        return (_normalize_platform(system, machine) == ("darwin", "arm64") and model_name == MODEL_FILE
                and local_path(draft).is_file())
    except RavenError:
        return False


def unavailable(settings: ModelSettings | None, *, system: str | None = None,
                machine: str | None = None) -> str | None:
    """None when llama.cpp may start DFlash, else the reason it may not."""
    if settings is None or settings.speculative != "dflash":
        return "DFlash is not selected."
    if _normalize_platform(system, machine) != ("darwin", "arm64"):
        return "DFlash is qualified only on Apple Silicon macOS."
    if settings.reasoning != "off":
        return "DFlash requires reasoning off."
    try:
        weights = inspect_models(model_name=settings.model)
        draft = local_path(DRAFT_PATH)
    except (OSError, RavenError):
        return "The selected model is unavailable."
    reason = runtime.optimized_unavailable(weights)  # the runtime DFlash would actually start with
    if reason is not None:
        return reason
    if not draft.is_file():
        return f"The DFlash draft is not installed; run `{_install_hint()} --dflash`."
    if not runtime.matches(draft, DRAFT_SHA256, DRAFT_SIZE):
        return f"The DFlash draft failed SHA-256 verification; run `{_install_hint()} --dflash` to replace it."
    return None


def start_with_fallback(settings, launch, cleanup):
    """Decide DFlash eligibility once. Only startup can be retried, before any user request."""
    if settings is None or settings.speculative != CHOICE or settings.runtime == "kapitsa":
        # Explicit Kapitsa verifies its own draft and never falls back to another decoder.
        return launch(settings), None
    reason = unavailable(settings)
    if reason is None:
        try:
            return launch(settings), None
        except (RavenError, OSError) as error:
            # A failure during warmup may leave the first server alive.
            cleanup()
            first = (str(error).strip().splitlines() or ["startup failed"])[0]
            reason = f"DFlash failed to start ({first})."
    return launch(replace(settings, speculative="off")), f"{reason} Using conventional inference."


def args() -> tuple[str, ...]:
    return ("--spec-type", "draft-dflash", "-md", str(local_path(DRAFT_PATH)), "--spec-draft-n-max", str(DRAFT_MAX))


# /model offers modes. Each is one existing combination of settings, never a stored field of its own:
# choice_of reads the mode back from saved settings, so every earlier configuration keeps working.
# Coding is DFlash decoding of the same model, not a different model or better coding accuracy.
MODES = {"off": ("General", "Reasoning off. Fast everyday chat and general tasks"),
         CHOICE: ("Coding", "Reasoning off + DFlash. Faster code/JSON, can slow prose"),
         "on": ("Reasoning", "Reasoning on. Slower, for complex problem solving"),
         "auto": ("Automatic", "Reasoning auto. Follows the model's default behavior")}


def modes(model: str, runtime: str = "auto", reasoning: bool | None = None) -> tuple[str, ...]:
    """The modes this model and runtime can start, in menu order. reasoning: the loaded model's
    reported thinking support (False hides Reasoning). Kapitsa runs reasoning off or on only."""
    return tuple(mode for mode in MODES if not ((mode == CHOICE and not offered(model, runtime))
                                                or (mode == "on" and reasoning is False)
                                                or (mode == "auto" and runtime == "kapitsa")))


def choice_of(settings: ModelSettings) -> str:
    return CHOICE if settings.speculative == "dflash" else settings.reasoning


def settings_for(model: str, choice: str, runtime: str = "auto") -> ModelSettings:
    return (ModelSettings(model, "off", "dflash", runtime) if choice == CHOICE
            else ModelSettings(model, choice, runtime=runtime))
