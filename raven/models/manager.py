"""Own the active model and restore the previous model on failed switches."""
from contextlib import contextmanager
import sys
import threading

from raven.errors import RavenError
from raven.paths import workspace_lock
from raven.engine.control import ModelCapabilities, _runtime_capabilities
from raven.engine import profiles
from raven.engine.server import _managed_server_locked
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
        self._server = None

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

    def close(self):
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
