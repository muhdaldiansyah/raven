"""Own the active model and restore the previous model on failed switches."""
from contextlib import contextmanager
import sys
import threading

from raven.errors import RavenError
from raven.paths import _install_hint, workspace_lock
from raven.engine.control import ModelCapabilities, _confirm_idle, _runtime_capabilities
from raven.engine import profiles
from raven.engine.server import _managed_server_locked
from raven.engine.warmup import Warmup
from raven.chat.turn import next_prefix_payload, warmup_payload
from .registry import (DEFAULT_MODEL, ModelSettings, inspect_models, list_models, validate_artifact,
                       find_artifact, _load_model_settings, _save_model_settings)


class ModelManager:
    """Own exactly one managed child while retaining the workspace lock."""
    def __init__(self, lock):
        self.lock = lock
        self.settings: ModelSettings | None = None
        self.runtime = None
        self.capabilities = ModelCapabilities()
        self.profile = profiles.GENERIC
        self._server = None
        self._warmup: Warmup | None = None

    def start(self, settings: ModelSettings | None, *, spinner: bool = False,
              quiet: bool = False, cancel_event: threading.Event | None = None):
        if self._server is not None:
            raise RavenError("A model is already running.")
        server = _managed_server_locked(self.lock, spinner=spinner, settings=settings,
                                        quiet=quiet, cancel_event=cancel_event)
        runtime = server.__enter__()
        try:
            caps = _runtime_capabilities(runtime[0])
            if settings is not None and settings.reasoning == "on" and caps.reasoning is False:
                raise RavenError("The loaded chat template reports no thinking support.")
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
        except BaseException:
            server.__exit__(*sys.exc_info())
            raise
        self._server, self.runtime = server, runtime
        self.settings = settings or ModelSettings(inspect_models().name)
        self.capabilities = caps
        self.profile = profiles.for_settings(self.settings)
        self.warm()

    def warm(self) -> None:
        """Prefill the next first turn in the background (interactive sessions only:
        one-shot runs never create a ModelManager). Safe to call again after /reset."""
        self.stop_warmup()
        if self.runtime is None or not self.profile.prompt_reuse:
            return
        port, alias = self.runtime[0], self.runtime[1]
        payload = warmup_payload(alias)
        self._warmup = Warmup(port, payload, self.profile.turn_seconds)

    def prepare(self, session, max_tokens: int) -> None:
        """After a committed turn: prefill the next turn's prompt prefix in the background, so the
        next request re-reads only its own message (the previous reply and any history rollover
        are processed while the user reads or types). A request sent meanwhile waits for the
        single slot and reuses whatever was already processed. Best effort."""
        self.stop_warmup()
        if self.runtime is None or not self.profile.prompt_reuse:
            return
        port, alias = self.runtime[0], self.runtime[1]
        try:
            payload = next_prefix_payload(port, alias, session, max_tokens)
        except (RavenError, OSError, ValueError):
            return  # the next turn then fits and prefills its own window, as before
        self._warmup = Warmup(port, payload, self.profile.turn_seconds)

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
            _confirm_idle(self.runtime[0], self.runtime[2], self.profile.cancel_seconds)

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
def managed_models(*, spinner: bool = False, offer_default=None):
    """Start the saved model. If it fails and offer_default(error) explicitly accepts,
    start the Default model for this session only; never fall back silently, never
    fall back from Default itself, and never change the saved selection."""
    with workspace_lock() as lock:
        manager = ModelManager(lock)
        settings = _load_model_settings()
        try:
            try:
                manager.start(settings, spinner=spinner)
            except (RavenError, OSError) as error:
                default_ready = any(p.name == DEFAULT_MODEL for p in list_models())
                if settings is None or settings.model == DEFAULT_MODEL:
                    if settings is not None and isinstance(error, RavenError):
                        raise RavenError(f"{error} If the Default model is damaged, run "
                                         f"`{_install_hint()} --force` to reinstall it.") from error
                    raise
                if not default_ready:
                    raise RavenError(f"{error} The Default model is not installed; run "
                                     f"`{_install_hint()}` to install it.") from error
                if offer_default is None or not offer_default(error):
                    raise
                manager.start(ModelSettings(DEFAULT_MODEL), spinner=spinner)
            yield manager
        finally:
            manager.close()
