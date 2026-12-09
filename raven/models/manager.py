"""Own the active model and restore the previous model on failed switches."""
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


class ModelManager:
    """Own exactly one managed child while retaining the workspace lock."""
    def __init__(self, lock):
        self.lock = lock
        self.settings: ModelSettings | None = None
        self.runtime = None
        self.capabilities = ModelCapabilities()
        self.profile = profiles.GENERIC
        self.adapter: Runtime = LLAMA
        self._server = None
        self._warmup: Warmup | None = None

    @property
    def request_fields(self) -> dict:
        """Fields every chat request to the active runtime carries (thinking control)."""
        return self.adapter.request_fields(self.settings.reasoning if self.settings else "off")

    def start(self, settings: ModelSettings | None, *, spinner: bool = False,
              quiet: bool = False, cancel_event: threading.Event | None = None):
        if self._server is not None:
            raise RavenError("A model is already running.")
        adapter = LLAMA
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
        self._server, self.runtime, self.adapter = server, runtime, adapter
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

    def switch(self, settings: ModelSettings, *, cancel_event: threading.Event | None = None) -> tuple[bool, str]:
        if settings == self.settings:
            try:
                _save_model_settings(settings)
            except (RavenError, OSError) as error:
                return False, f"Model is active but selection could not be saved: {error}"
            return True, "Model already active; selection saved."
        previous = self.settings
        if previous is None or self.runtime is None:
            raise RavenError("No active model to switch from.")
        # Validate before stopping the known-good server.
        try:
            candidate = inspect_models(model_name=settings.model)
            if candidate is None:
                raise RavenError("Selected model is unavailable.")
            validate_artifact(find_artifact(candidate.name))
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
        except (RavenError, OSError, KeyboardInterrupt) as error:
            return False, str(error) or "Model change cancelled."
        self.close()
        try:
            self.start(settings, quiet=True, cancel_event=cancel_event)
            _save_model_settings(settings)
        except (RavenError, OSError, KeyboardInterrupt) as error:
            self.close()
            try:
                self.start(previous, quiet=True)
            except (RavenError, OSError) as rollback:
                raise RavenError(f"Model change failed and rollback failed: {rollback}") from error
            return False, f"Model change failed; previous model restored. {str(error) or 'Cancelled.'}"
        return True, f"Model changed to {self.runtime[3]} (reasoning: {settings.reasoning})."


@contextmanager
def managed_models(*, spinner: bool = False, offer_fast=None):
    """Start the saved model. If it fails and offer_fast(error) explicitly accepts,
    start the Fast model for this session only; never fall back silently."""
    with workspace_lock() as lock:
        manager = ModelManager(lock)
        settings = _load_model_settings()
        try:
            try:
                manager.start(settings, spinner=spinner)
            except (RavenError, OSError) as error:
                fast_ready = any(p.name == FAST_MODEL for p in list_models())
                if (offer_fast is None or settings is None or settings.model == FAST_MODEL
                        or not fast_ready or not offer_fast(error)):
                    raise
                manager.start(ModelSettings(FAST_MODEL), spinner=spinner)
            yield manager
        finally:
            manager.close()
