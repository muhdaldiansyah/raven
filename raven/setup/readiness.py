"""What `run.py` needs before Raven starts, and the one-time consented setup of exactly that.

The check is local and cheap: executables, the interface's dependency, the files of the model that
startup would select, GGUF headers and the pinned Default size. SHA-256 is verified when a file is
downloaded and when the runtime is selected, never here, so a ready startup reads no model weights.
"""
from dataclasses import dataclass
import importlib
import importlib.util
import os
from pathlib import Path
import sys

from raven.engine import kapitsa, runtime
from raven.errors import RavenError
from raven.models.registry import (DEFAULT_MODEL, automatic_choice, find_artifact, list_artifacts,
                                   saved_model_problem, validate_artifact, _saved_settings)
from raven.paths import (_MODELS_DIR, _PYFLAKES_DIR, _PYFLAKES_VERSION, _executable_path, _setup_hint, local_path,
                         workspace_lock, write_local_state)
from raven.tui.dependencies import _TUI_VERSION, _load_tui
from . import provision
from .assets import (KAPITSA_ASSET, KAPITSA_DOWNLOAD_SIZE, KAPITSA_VERSION, LLAMA_TAG, MODEL_SIZE, OPTIMIZED_TAG,
                     optimized_asset, platform_asset)
from .dependencies import (_install_documents_optional, _install_pyflakes_optional, _install_tui_locked,
                           documents_available)
from .download import _format_bytes

_TUI_BYTES = 500_000  # prompt_toolkit and wcwidth wheels, approximately
_PYFLAKES_BYTES = 70_000  # the pyflakes wheel, approximately
_KAPITSA_DECLINED = Path(".raven/kapitsa-declined")  # asked once; `--setup` asks again


@dataclass(frozen=True)
class Step:
    key: str      # runtime, optimized, tui, pyflakes, documents, model, repair or kapitsa
    label: str    # what is installed
    reason: str   # why Raven cannot start without it
    size: int
    optional: bool = False


@dataclass(frozen=True)
class Plan:
    steps: tuple[Step, ...] = ()
    problem: str | None = None  # setup cannot fix it; the user's files and selection are left alone

    @property
    def ready(self) -> bool:
        return not self.steps and self.problem is None

    @property
    def keys(self) -> frozenset[str]:
        return frozenset(step.key for step in self.steps)


def _model_need(root: Path | None) -> Step | str | None:
    """The step or the diagnosis for the model that startup would select (registry rules)."""
    artifacts = list_artifacts(root)
    complete = tuple(a.files[0] for a in artifacts if a.complete)
    try:
        saved = _saved_settings(root)
    except (OSError, ValueError, RavenError, TypeError):
        saved = None  # startup reports the unreadable configuration and uses the automatic choice
    if saved is not None and any(p.name == saved.model for p in complete):
        name = saved.model
    else:
        chosen = automatic_choice(complete)
        if chosen is None:
            if saved is not None and saved.model != DEFAULT_MODEL:
                return (f"The saved model is unavailable: {saved_model_problem(saved.model, root)} "
                        "Restore its files in models/, or remove .raven/config.json to set up the Default "
                        "model instead. Raven did not change your selection.")
            return Step("model", "Default model Qwen3.5-4B Q4_K_M", "the Default model is not installed",
                        MODEL_SIZE)
        name = chosen.name
    artifact = find_artifact(name, root)
    for path in artifact.files:
        if not os.access(path, os.R_OK):  # permissions are not damage: never offer a re-download
            return f"Raven cannot read {path}: permission denied. Fix its permissions; the file was not changed."
    try:
        validate_artifact(artifact)
        damaged = name == DEFAULT_MODEL and artifact.files[0].stat().st_size != MODEL_SIZE
    except RavenError as error:
        if name != DEFAULT_MODEL:
            return f"{error} Replace it in models/ or choose another model; Raven did not change your selection."
        damaged = True
    if damaged:
        return Step("repair", "Default model Qwen3.5-4B Q4_K_M, replacing the damaged file",
                    "the Default model failed its size or header check", MODEL_SIZE)
    return None


def _pyflakes_available() -> bool:
    return ((local_path(_PYFLAKES_DIR) / "pyflakes" / "__init__.py").is_file()
            or importlib.util.find_spec("pyflakes") is not None)


def assess(*, tui: bool, extras=True, explicit=False) -> Plan:
    """What the selected model and the chosen interface still need, in installation order.

    Optional wheels join an automatic setup only when it is needed anyway, so a ready installation
    never asks. An explicit `--setup` offers each missing optional wheel on its own.
    """
    try:
        _, _, runtime_size, _ = platform_asset()
        steps = []
        executable = local_path(_executable_path())
        if not executable.exists():
            steps.append(Step("runtime", f"llama.cpp {LLAMA_TAG} runtime", "the llama.cpp runtime is not installed",
                              runtime_size))
            optimized = runtime.optimized()
            if optimized is not None and not runtime.installed(optimized):
                steps.append(Step("optimized", f"llama.cpp {OPTIMIZED_TAG} runtime for the Default model (optional)",
                                  "", optimized_asset()[2], optional=True))
        elif not executable.is_file() or not os.access(executable, os.X_OK):
            return Plan(problem=f"{executable} is not an executable file. Fix its permissions, or remove "
                                "bin/llama/ so setup can reinstall the runtime.")
        if tui:
            try:
                _load_tui()
            except RavenError:
                steps.append(Step("tui", f"Terminal UI (prompt_toolkit {_TUI_VERSION})",
                                  "the terminal UI dependency is not installed", _TUI_BYTES))
        model = _model_need(None)
    except (RavenError, RuntimeError, OSError) as error:
        return Plan(problem=str(error))
    if isinstance(model, str):
        return Plan(problem=model)
    offer = extras and (explicit or model or steps)
    if offer and not _pyflakes_available():
        steps.append(Step("pyflakes", f"Pyflakes {_PYFLAKES_VERSION} for Python name checks (optional)", "",
                          _PYFLAKES_BYTES, optional=True))
    if offer and not documents_available():
        steps.append(Step("documents", "Office and PDF support (optional)", "", 16_000_000, optional=True))
    tail = (model,) if model else ()
    if (extras or model) and _offer_kapitsa(explicit or bool(model or steps), model):  # /model too
        tail += (Step("kapitsa", f"Kapitsa {KAPITSA_VERSION} and its Qwen3.5-4B model, faster on Apple Silicon "
                      "(optional)", "", KAPITSA_ASSET[2] + KAPITSA_DOWNLOAD_SIZE, optional=True),)
    return Plan(tuple(steps) + tail)


def _offer_kapitsa(asked_anyway: bool, model: Step | None) -> bool:
    """New installations get it with the rest; an existing one is asked once."""
    if not kapitsa.supported_host() or (kapitsa.installed() and kapitsa.model_present()):
        return False
    if not (model or any(p.name == DEFAULT_MODEL for p in (a.files[0] for a in list_artifacts()))):
        return False  # only the Default model runs on Kapitsa
    return asked_anyway or not local_path(_KAPITSA_DECLINED).exists()


def _perform(plan: Plan, root: Path, **options) -> None:
    """Install the planned steps; the caller holds the workspace lock."""
    for step in plan.steps:
        if step.key == "runtime":
            provision.install_runtime(root, **options)
        elif step.key == "optimized":  # never fatal: models then start on the base runtime
            provision.install_optimized(root, _executable_path().name, **options)
        elif step.key == "tui":
            _install_tui_locked(root)
            for name in [n for n in sys.modules if n.split(".")[0] in ("prompt_toolkit", "wcwidth")]:
                del sys.modules[name]  # a rejected global copy must not shadow the local one
            importlib.invalidate_caches()
        elif step.key == "pyflakes":  # never fatal: name checks then report NOT_RUN
            _install_pyflakes_optional(root)
        elif step.key == "documents":
            _install_documents_optional(root)
        elif step.key == "kapitsa":  # never fatal: the Default model then runs on llama.cpp
            provision.install_kapitsa(root, **options)
        else:  # model or repair: resumable .part, SHA-256 verified, then an atomic replace
            provision.install_default_model(root, **options)


def _confirm(plan: Plan, root: Path) -> bool:
    total = sum(step.size for step in plan.steps)
    lines = ["Optional components for this folder:" if all(step.optional for step in plan.steps)
             else "Raven needs to set up this folder before it can start:"]
    lines += [f"  {step.label:<64} {'~' if step.key in ('tui', 'pyflakes', 'documents') else ''}{_format_bytes(step.size)}"
              for step in plan.steps]
    part = local_path(_MODELS_DIR / (DEFAULT_MODEL + ".part"), root)
    if plan.keys & {"model", "repair"} and part.is_file():
        lines.append(f"  An interrupted download resumes from {_format_bytes(part.stat().st_size)}.")
    lines.append(f"Download about {_format_bytes(total)} over HTTPS into {root}. "
                 "Runtime and model downloads have pinned SHA-256 checks. Python wheels come from PyPI.")
    print("\n".join(lines), file=sys.stderr, flush=True)
    try:
        answer = input("Download and set up now? [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


def prepare(*, interactive: bool, tui: bool, explicit: bool = False) -> None:
    """Return when Raven can start. Only an interactive invocation asks, downloads and writes."""
    plan = assess(tui=tui, explicit=explicit and interactive)
    if plan.ready:
        return
    if plan.problem is not None:
        raise RavenError(plan.problem)
    if not interactive:
        if all(step.optional for step in plan.steps):
            return
        reasons = "; ".join(step.reason for step in plan.steps if not step.optional)
        raise RavenError(f"Raven is not ready: {reasons}. {_setup_hint()}")
    root = local_path(Path("."))
    if not _confirm(plan, root):
        if all(step.optional for step in plan.steps):
            if "kapitsa" in plan.keys:
                try:
                    write_local_state(_KAPITSA_DECLINED, b"declined\n")
                except OSError:
                    pass  # asked again next time
            print("Optional components skipped; nothing was downloaded.", file=sys.stderr, flush=True)
            return
        raise RavenError("Setup declined; nothing was downloaded.")
    busy = "Another Raven session or setup is running in this folder. Wait for it to finish, then try again."
    with workspace_lock(busy_message=busy):
        current = assess(tui=tui, explicit=explicit)  # another invocation may have finished part of the work
        if current.problem is not None:
            raise RavenError(current.problem)
        if not current.keys <= plan.keys:
            raise RavenError(f"The installation changed during setup; nothing new was downloaded. {_setup_hint()}")
        _perform(current, root)
    remaining = assess(tui=tui)
    if remaining.problem or any(not step.optional for step in remaining.steps):
        raise RavenError(remaining.problem or "Setup did not complete: "
                         + "; ".join(step.reason for step in remaining.steps) + ".")
    print("Setup complete. Starting Raven.", file=sys.stderr, flush=True)


def inference_plan():
    plan = assess(tui=False, extras=False)
    if "model" in plan.keys and any(item.complete for item in list_artifacts()):
        # Advanced is installed but requires an explicit choice in the picker.
        return Plan(tuple(step for step in plan.steps if step.key == "runtime"))
    return plan


def model_setup(ui):
    """Interactive /model when no runtime is loaded. Its session owns the workspace lock."""
    from raven.models.registry import _load_model_settings
    plan = inference_plan()
    if plan.problem:
        return plan.problem
    if plan.steps:
        items = "\n".join(f"{step.label} ({_format_bytes(step.size)})" for step in plan.steps)
        answer = yield (f"{items}\nInstall these verified downloads for local AI? [y/N] "
                        "You can also place your own GGUF in models/.")
        if answer.lower() != "y":
            return "Setup declined. Use /model to try again."
        if inference_plan() != plan:
            return "Installation changed. Check /model again."
        _perform(plan, local_path(Path(".")), cancel_event=ui.cancel, progress=ui.progress)
    manager = ui.manager
    manager.settings = _load_model_settings()
    if manager.settings is None:
        return "Choose an installed model with /model."
    ui.progress("Loading model…")
    manager.ensure_local(ui.cancel, warm=True)
    return f"{manager.runtime[3]} ready. {manager.take_notice()}".strip()
