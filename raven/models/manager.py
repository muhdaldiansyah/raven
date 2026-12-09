"""Own the active model and runtime; restore the previous pair on failed switches."""
from contextlib import contextmanager
import sys
import threading

from raven.errors import RavenError
from raven.paths import workspace_lock
from raven.engine.control import ModelCapabilities
from raven.engine import profiles
from raven.engine.llama import LLAMA
from raven.engine.runtime import Runtime
from raven.engine.server import _managed_server_locked
from raven.engine.warmup import Warmup
from raven.chat.turn import warmup_payload
from .registry import (FAST_MODEL, ModelSettings, inspect_models, list_models, validate_artifact,
                       find_artifact, _load_model_settings, _save_model_settings)
from . import runtime_policy


class ModelManager:
    """Own exactly one managed child while retaining the workspace lock."""
    def __init__(self, lock):
        self.lock = lock
        self.settings: ModelSettings | None = None
        self.runtime = None
        self.capabilities = ModelCapabilities()
        self.profile = profiles.GENERIC
        self.adapter: Runtime = LLAMA
        self.notice = ""  # why the active runtime is not the chosen or recommended one
        self._server = None
        self._warmup: Warmup | None = None

    @property
    def request_fields(self) -> dict:
        """Fields every chat request to the active runtime carries (thinking control)."""
        return self.adapter.request_fields(self.settings.reasoning if self.settings else "off")

    def start(self, settings: ModelSettings | None, *, spinner: bool = False,
              quiet: bool = False, cancel_event: threading.Event | None = None,
              runtime: Runtime | None = None):
        """Start settings on runtime, or on the runtime the policy selects for them."""
        if self._server is not None:
            raise RavenError("A model is already running.")
        note = ""
        if runtime is None and settings is not None:
            runtime, note = runtime_policy.select(settings.model, settings.reasoning)
        adapter = runtime or LLAMA
        server = _managed_server_locked(self.lock, spinner=spinner, settings=settings,
                                        quiet=quiet, cancel_event=cancel_event, runtime=adapter)
        runtime = server.__enter__()
        try:
            caps = adapter.capabilities(runtime[0])
            if settings is not None and settings.reasoning == "on" and caps.reasoning is False:
                raise RavenError("The loaded chat template reports no thinking support.")
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
        except BaseException:
            server.__exit__(*sys.exc_info())
            raise
        self._server, self.runtime, self.adapter, self.notice = server, runtime, adapter, note
        self.settings = settings or ModelSettings(inspect_models().name)
        self.capabilities = caps
        self.profile = adapter.profile(self.settings)
        self.warm()

    def warm(self) -> None:
        """Prefill the next first turn in the background (interactive sessions only:
        one-shot runs never create a ModelManager). Safe to call again after /reset."""
        self.stop_warmup()
        if self.runtime is None or not self.profile.prompt_reuse:
            return
        self._warmup = Warmup(self.runtime[0], self._warmup_payload(), self.profile.turn_seconds)

    def _warmup_payload(self) -> dict:
        return warmup_payload(self.runtime[1], tools_enabled=self.capabilities.tools is not False,
                              tool_guidance=self.profile.tool_guidance, fields=self.request_fields)

    def stop_warmup(self) -> None:
        """Disconnect an unfinished warm-up so the slot is free (cancel, switch, exit)."""
        warmup, self._warmup = self._warmup, None
        if warmup is not None:
            warmup.cancel()

    def confirm_idle(self) -> None:
        """After a cancelled or timed-out turn: free the slot of any warm-up a queued
        turn waited behind, then wait for the server to release it."""
        self.stop_warmup()
        if self.runtime is not None:
            self.adapter.confirm_idle(self.runtime[0], self.runtime[2], self.profile.cancel_seconds,
                                      self._warmup_payload())

    def close(self):
        self.stop_warmup()
        server = self._server
        self.runtime = None
        if server is not None:
            try:
                server.__exit__(None, None, None)
            finally:
                self._server = None

    def switch(self, settings: ModelSettings, *, runtime: str | None = None,
               cancel_event: threading.Event | None = None) -> tuple[bool, str]:
        """Change model and/or runtime transactionally. runtime is an explicit choice from
        /runtime, saved for this model only after the new pair is running; without it the
        model's saved choice or the policy decides. Artifacts must already be in place."""
        if runtime is not None:
            target, note = runtime_policy.RUNTIMES.get(runtime), ""
            if target is None:
                return False, f"Unknown inference runtime: {runtime}"
        else:
            target, note = runtime_policy.select(settings.model, settings.reasoning)
        if settings == self.settings and target is self.adapter:
            try:
                _save_model_settings(settings, runtime=runtime)
            except (RavenError, OSError) as error:
                return False, f"Model is active but selection could not be saved: {error}"
            return True, ("Runtime already active; selection saved." if runtime else
                          "Model already active; selection saved.")
        previous, previous_adapter = self.settings, self.adapter
        if previous is None or self.runtime is None:
            raise RavenError("No active model to switch from.")
        # Validate before stopping the known-good server.
        try:
            if target is LLAMA:
                candidate = inspect_models(model_name=settings.model)
                if candidate is None:
                    raise RavenError("Selected model is unavailable.")
                validate_artifact(find_artifact(candidate.name))
            else:
                option = next(o for o in runtime_policy.options(settings.model, settings.reasoning)
                              if o.runtime is target)
                if not option.selectable:
                    raise RavenError(f"{target.name} is not compatible: {option.reason}")
                if not option.need.ready:
                    raise RavenError(f"{target.name} is not ready ({option.state.lower()}).")
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
        except (RavenError, OSError, KeyboardInterrupt) as error:
            return False, str(error) or "Model change cancelled."
        self.close()
        try:
            self.start(settings, quiet=True, cancel_event=cancel_event, runtime=target)
            _save_model_settings(settings, runtime=runtime)
        except (RavenError, OSError, KeyboardInterrupt) as error:
            self.close()
            try:
                self.start(previous, quiet=True, runtime=previous_adapter)
            except (RavenError, OSError) as rollback:
                raise RavenError(f"Model change failed and rollback failed: {rollback}") from error
            what = "Runtime" if settings == previous else "Model"
            return False, f"{what} change failed; previous {what.lower()} restored. {str(error) or 'Cancelled.'}"
        self.notice = note
        if settings == previous:
            return True, f"Runtime changed to {target.name} {target.version} ({self.runtime[3]})."
        suffix = f" {note}" if note else ""
        return True, f"Model changed to {self.runtime[3]} on {target.name} (reasoning: {settings.reasoning}).{suffix}"


    def activate_runtime(self, runtime: str, *, cancel_event: threading.Event | None = None,
                         progress=None) -> tuple[bool, str]:
        """/runtime: acquire what the runtime needs for the active model (selecting it is
        the user's authorization), then switch transactionally. The current runtime keeps
        serving until the new one is verified and running."""
        from raven.setup import runtimes as install
        settings = self.settings
        if settings is None or self.runtime is None:
            return False, "No active model."
        option = next((o for o in runtime_policy.options(settings.model, settings.reasoning)
                       if o.runtime.id == runtime), None)
        if option is None:
            return False, f"Unknown inference runtime: {runtime}"
        if not option.selectable:
            return False, f"{option.runtime.name} is not available: {option.reason or option.need.unavailable}"
        if not option.need.ready:
            try:
                if option.runtime.id == "kapitsa":
                    install.install_kapitsa(cancel_event=cancel_event, progress=progress)
                else:
                    install.install_llama(settings.model, cancel_event=cancel_event, progress=progress)
            except KeyboardInterrupt:
                return False, "Runtime installation cancelled; partial downloads resume next time."
            except (RuntimeError, OSError) as error:
                return False, f"{option.runtime.name} installation failed: {error}"
        if progress is not None:
            progress("Loading model...")
        return self.switch(settings, runtime=runtime, cancel_event=cancel_event)


def _start_selected(manager: ModelManager, settings: ModelSettings | None, *, spinner: bool) -> None:
    """Start on the policy's runtime; if a runtime other than llama.cpp fails to start,
    keep the working llama.cpp path for this session and say why."""
    if settings is None:
        manager.start(None, spinner=spinner)
        return
    runtime, note = runtime_policy.select(settings.model, settings.reasoning)
    try:
        manager.start(settings, spinner=spinner, runtime=runtime)
        manager.notice = note
    except (RavenError, OSError) as error:
        if runtime is LLAMA:
            raise
        manager.start(settings, spinner=spinner, runtime=LLAMA)
        manager.notice = f"{runtime.name} could not start ({error}); using llama.cpp for this session."


@contextmanager
def managed_models(*, spinner: bool = False, offer_fast=None):
    """Start the saved model. If it fails and offer_fast(error) explicitly accepts,
    start the Fast model for this session only; never fall back silently."""
    with workspace_lock() as lock:
        manager = ModelManager(lock)
        settings = _load_model_settings()
        try:
            try:
                _start_selected(manager, settings, spinner=spinner)
            except (RavenError, OSError) as error:
                fast_ready = any(p.name == FAST_MODEL for p in list_models())
                if (offer_fast is None or settings is None or settings.model == FAST_MODEL
                        or not fast_ready or not offer_fast(error)):
                    raise
                _start_selected(manager, ModelSettings(FAST_MODEL), spinner=spinner)
            yield manager
        finally:
            manager.close()
