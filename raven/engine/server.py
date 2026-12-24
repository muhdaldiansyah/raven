"""Managed local inference server lifecycle: Kapitsa or llama.cpp, one at a time."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import os
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryFile
import threading

from raven.errors import RavenError
from raven.paths import _executable_path, _setup_hint, local_path, workspace_lock
from raven.models.registry import (ADVANCED_MODEL, ModelSettings, find_artifact, inspect_models, validate_artifact,
                                   _load_model_settings, _SPLIT)
from raven.setup.assets import MODEL_FILE
from raven.text import _sanitize
from raven.glyphs import _select_glyphs
from .control import _HOST, _KAPITSA, _wait_ready, _runtime_capabilities
from .process import _attach_windows_job, _close_windows_job, _stop
from .profiles import ORA_M2, RuntimeProfile, preflight, resolve, require_default_capacity
from raven.engine import DEFAULT_CONTEXT_SIZE
from . import kapitsa, ora, reasoning, runtime, speculative


@dataclass(frozen=True)
class Identity:
    """What actually serves, for /status: the logical model and the runtime, weights and decoding in use."""
    model: str       # Qwen3.5-4B, or a custom GGUF's name
    runtime: str     # Kapitsa 0.2.45, llama.cpp b13368
    checkpoint: str  # the weights that runtime loaded
    decoding: str    # MTP depth 4, DFlash draft, conventional

    @property
    def engine(self) -> str:
        """The settings value of this runtime."""
        return "kapitsa" if self.runtime == kapitsa.RUNTIME else "llama.cpp"


KAPITSA_IDENTITY = Identity("Qwen3.5-4B", kapitsa.RUNTIME, kapitsa.CHECKPOINT, kapitsa.DECODING)
KAPITSA_DFLASH = Identity("Qwen3.5-4B", kapitsa.RUNTIME, kapitsa.CHECKPOINT, "DFlash tree")


def llama_identity(settings: ModelSettings, profile: RuntimeProfile, *, prefill: bool = False) -> Identity:
    split = _SPLIT.match(settings.model)
    model = "Qwen3.5-4B" if settings.model == MODEL_FILE else split["stem"] if split else settings.model[:-5]
    decoding = (f"DFlash draft (up to {speculative.DRAFT_MAX} tokens)" if settings.speculative == speculative.CHOICE
                else "conventional")
    if profile is ORA_M2:
        extra = ", direct prefill loaded" if prefill else ""
        decoding = f"conventional (20 CPU / 20 Metal, filtered prefetch{extra})"
    return Identity(model, f"llama.cpp {runtime.tag_of(profile.runtime_dir)}", f"GGUF {settings.model}", decoding)


@dataclass(frozen=True)
class RunningServer:
    """Connection and profile from the same successful launch."""
    connection: tuple[int, str, subprocess.Popen, str]
    profile: RuntimeProfile
    notice: str | None = None  # why Kapitsa did not start, when Auto would have used it
    identity: Identity | None = None


def automatic_settings() -> ModelSettings:
    selected = inspect_models()
    if selected is None:
        raise RavenError(f"Missing GGUF model in models/ (the Default model is Qwen3.5-4B). {_setup_hint()}")
    return ModelSettings(selected.name)


def _require_base() -> None:
    base = local_path(_executable_path())  # the base runtime is always required, also as Kapitsa's fallback
    if not base.is_file() or not os.access(base, os.X_OK):
        raise RavenError(f"The llama-server executable is unavailable ({base}). {_setup_hint()}")


def _server_command(port: int, alias: str, *, settings: ModelSettings | None = None, cancel_event=None
                    ) -> tuple[list[str], dict[str, str], str, RuntimeProfile]:
    _require_base()
    settings = settings or automatic_settings()
    artifact = find_artifact(settings.model)
    weights = artifact.files[0]
    validate_artifact(artifact)
    profile = resolve(artifact, cancel_event=cancel_event)
    executable = local_path(profile.runtime_dir / _executable_path().name)
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RavenError(f"The llama-server executable is unavailable ({executable}). {_setup_hint()}")
    preflight(profile)
    command = [
        str(executable), "-m", str(weights),
        "--host", _HOST, "--port", str(port), "--alias", alias,
        "--parallel", "1", "--ctx-size", str(profile.context),
        "--jinja", "--offline", "--no-context-shift",
        "--reasoning", settings.reasoning, "--cache-ram", "0", "--no-cache-prompt", "--no-webui",
        *profile.args,
    ]
    if settings.speculative == speculative.CHOICE:
        # Check the GGUF draft only on the llama.cpp path, including after a failed Kapitsa start.
        if reason := speculative.unavailable(settings, cancel_event=cancel_event):
            raise RavenError(reason)
        command.extend(speculative.args())
    # DYLD_* could load another build's libraries; each runtime resolves its own via @loader_path.
    env = {key: value for key, value in os.environ.items() if not key.startswith(("LLAMA_", "GGML_", "DYLD_"))}
    env.update(profile.env)
    if profile is ORA_M2:
        ora.verify_shards(artifact, cancel_event=cancel_event)
        preflight(profile)  # Reading two large shards for verification can take several seconds.
    if sys.platform.startswith("linux"):
        lib_dir = str(executable.parent)
        existing = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{lib_dir}:{existing}" if existing else lib_dir
    split = _SPLIT.match(weights.name)
    return command, env, split["stem"] if split else weights.stem, profile


def _read_tail(log, limit: int = 4096) -> str:
    log.seek(0, os.SEEK_END)
    log.seek(max(0, log.tell() - limit))
    return log.read(limit).decode("utf-8", errors="replace").strip()


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind((_HOST, 0))
        return probe.getsockname()[1]


def _stop_server(child: subprocess.Popen, job: list) -> None:
    try:
        _stop(child)
    finally:
        _close_windows_job(job[0])


def _start(stack: ExitStack, lock, port: int, alias: str, command: list[str], env: dict[str, str], label: str,
           profile: RuntimeProfile, server: str, *, spinner: bool, quiet: bool,
           cancel_event: threading.Event | None) -> subprocess.Popen:
    """Spawn one server and wait until it serves this alias; the stack stops it."""
    log = stack.enter_context(TemporaryFile())
    use_spinner = spinner and sys.stderr.isatty() and os.getenv("TERM") != "dumb"
    clean_label = _sanitize(label).replace("\n", " ").replace("\t", " ")
    last_spinner_len = 0
    if not use_spinner and not quiet:
        print(f"Loading {server}...", file=sys.stderr, flush=True)
    elif use_spinner:
        glyphs = _select_glyphs(getattr(sys.stderr, "encoding", None))
        use_ansi = "NO_COLOR" not in os.environ and os.name != "nt"

        def _draw_spinner(tick: int) -> None:
            nonlocal last_spinner_len
            frame = glyphs.spinner[tick % len(glyphs.spinner)]
            msg = f"{frame} Starting Raven {glyphs.dot} {clean_label}{glyphs.ellipsis}"
            pad = max(0, last_spinner_len - len(msg))
            last_spinner_len = max(last_spinner_len, len(msg))
            if use_ansi:
                sys.stderr.write(f"\r\x1b[36m{frame}\x1b[0m Starting Raven \x1b[90m{glyphs.dot} {clean_label}{glyphs.ellipsis}\x1b[0m{' ' * pad}")
            else:
                sys.stderr.write(f"\r{msg}{' ' * pad}")
            sys.stderr.flush()

        def _clear_spinner() -> None:
            if last_spinner_len:
                if use_ansi:
                    sys.stderr.write("\r\x1b[2K")
                else:
                    sys.stderr.write("\r" + (" " * last_spinner_len) + "\r")
                sys.stderr.flush()

    popen_kwargs = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True, "pass_fds": (lock.fileno(),)}
    )
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    if profile is ORA_M2:
        # Keep this launch's private environment for the verified identity.
        env.update(ora.launch_environment(stack, env, command[0], cancel_event=cancel_event))
        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt
    child = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        env=env, **popen_kwargs,
    )
    job: list = [None]
    stack.callback(_stop_server, child, job)
    job[0] = _attach_windows_job(child)
    try:
        _wait_ready(child, port, alias, on_tick=_draw_spinner if use_spinner else None,
                    timeout=profile.startup_seconds, cancel_event=cancel_event)
    except RavenError as error:
        detail = _read_tail(log)
        raise RavenError(f"{error}\n{detail}" if detail else str(error)) from error
    finally:
        if use_spinner:
            _clear_spinner()
    if profile is ORA_M2:
        ora.verify_startup(log, _runtime_capabilities(port).context, prefill=ora.direct_prefill(env))
    if profile.context == DEFAULT_CONTEXT_SIZE:
        require_default_capacity(profile, _runtime_capabilities(port).context)
    return child


def _first_line(error: BaseException) -> str:
    return (str(error).strip().splitlines() or [type(error).__name__])[0]


@contextmanager
def _managed_server_locked(lock, *, spinner: bool = False, settings: ModelSettings | None = None,
                           quiet: bool = False, cancel_event: threading.Event | None = None, verify_default=False):
    """Start the runtime that settings.runtime selects (raven/engine/kapitsa.py).

    Auto tries Kapitsa where it applies. If Kapitsa cannot be built, spawned or made ready (exit, timeout,
    wrong identity on the port, wrong capacity), Raven stops it, drops its registry entry and starts
    llama.cpp once, on a new port, with a notice. An explicitly selected runtime never falls back, and a
    cancel is never retried. A failure after readiness is the caller's."""
    if settings is None or settings.runtime != "kapitsa":
        _require_base()  # also Auto's fallback for Kapitsa
    settings = settings or automatic_settings()
    reason = kapitsa.unavailable(settings, cancel_event=cancel_event)
    cause = None  # why Auto is not on Kapitsa, when the user should know
    if settings.runtime == "kapitsa":
        if reason is not None:
            raise RavenError(f"Kapitsa is selected but cannot start: {reason} Select Auto or llama.cpp in /model.")
        builders = [kapitsa.server_command]
    elif reason is None:
        builders = [kapitsa.server_command, _server_command]
    else:
        builders = [_server_command]
        if settings.runtime == "auto" and reason in (kapitsa.UNVERIFIED, kapitsa.DRAFT_UNVERIFIED):
            cause = reason  # installed but damaged: say so, never silently
    alias = "raven-" + secrets.token_hex(12)
    for build in builders:
        on_kapitsa = build is kapitsa.server_command
        # Only llama.cpp loads the GGUF. Enforce its pin on background startup
        # and on fallback, after the failed Kapitsa child has been reaped.
        if not on_kapitsa and verify_default and settings.model == MODEL_FILE:
            if not runtime.verified_default(find_artifact(MODEL_FILE).files[0], cancel_event=cancel_event):
                detail = "The Default model failed verification. Check /model."
                raise RavenError(f"{cause} {detail}" if cause else detail)
        port = _free_port()
        with ExitStack() as stack:
            try:
                if on_kapitsa:
                    command, env, label, profile = build(port, alias, settings=settings)
                    _KAPITSA[port] = (alias, kapitsa.request_fields(settings))
                    stack.callback(_KAPITSA.pop, port, None)
                else:
                    command, env, label, profile = build(port, alias, settings=settings, cancel_event=cancel_event)
                child = _start(stack, lock, port, alias, command, env, label, profile,
                               "Kapitsa" if on_kapitsa else "llama-server",
                               spinner=spinner, quiet=quiet, cancel_event=cancel_event)
            except (RavenError, OSError) as error:  # never a cancel: KeyboardInterrupt propagates
                if cancel_event is not None and cancel_event.is_set():
                    raise KeyboardInterrupt from error
                if build is builders[-1]:
                    if cause is not None:
                        raise RavenError(f"{cause} llama.cpp failed too: {error}") from error
                    if on_kapitsa:  # selected explicitly: say so, and how to leave it
                        raise RavenError(f"Kapitsa is selected but failed to start ({_first_line(error)}). "
                                         "Select Auto or llama.cpp in /model.") from error
                    raise
                cause = f"Kapitsa failed to start ({_first_line(error)})."
                verify_default = True
                continue
            if on_kapitsa:
                identity = KAPITSA_DFLASH if profile is kapitsa.DFLASH_PROFILE else KAPITSA_IDENTITY
            else:
                identity = llama_identity(settings, profile, prefill=profile is ORA_M2 and ora.direct_prefill(env))
            if settings.reasoning == "on" and settings.model in (MODEL_FILE, ADVANCED_MODEL):
                active = reasoning.ORA if settings.model == ADVANCED_MODEL else reasoning.ACTIVE
                active[port] = alias
                stack.callback(active.pop, port, None)
            yield RunningServer((port, alias, child, label), profile,
                                f"{cause} Using llama.cpp." if cause else None, identity)
            return


@contextmanager
def managed_server(*, spinner: bool = False):
    with workspace_lock() as lock, ExitStack() as stack:
        def launch(settings):
            return stack.enter_context(_managed_server_locked(lock, spinner=spinner, settings=settings))

        server, notice = speculative.start_with_fallback(_load_model_settings(), launch, stack.close)
        for text in (server.notice, notice):
            if text:
                print(_sanitize(text), file=sys.stderr, flush=True)
        yield server
