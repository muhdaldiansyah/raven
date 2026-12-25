"""Own the active model and restore the previous model on failed switches."""
from contextlib import contextmanager
from dataclasses import replace
from functools import wraps
import os
import sys
import threading
import time
from uuid import uuid4

from raven.errors import RavenError, StreamCleanupError
from raven.chat.lifecycle import OperationGate, OperationLease
from raven.paths import _executable_path, _install_hint, local_path, workspace_lock
from raven.engine.control import ModelCapabilities, _confirm_idle, _runtime_capabilities
from raven.engine.context import _count_text_tokens, template_tokens
from raven.engine import profiles, speculative
from raven.engine.server import Identity, _managed_server_locked, automatic_settings
from raven.engine.warmup import Warmup
from raven.chat.session import ConversationSession
from raven.chat.context_projection import ToolPrompt
from raven.chat import DEFAULT_MAX_TOKENS, output_limit
from raven.chat.turn import next_prefix_payload, warmup_payload
from .registry import (CHECKED_TEMPLATES, DEFAULT_MODEL, ModelSettings, list_models, validate_artifact,
                       find_artifact, _load_model_settings, _save_model_settings, _saved_settings)


TEMPLATE_NOTICE = ("Raven has not checked the chat template inside this model file. A template can add hidden "
                   "instructions to your messages, so use models only from a source you trust.")


def _serialized(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        with self._transition_lock:
            return method(self, *args, **kwargs)
    return guarded


class ModelManager:
    """Own exactly one managed child while retaining the workspace lock."""
    def __init__(self, lock, *, session: ConversationSession | None = None,
                 max_tokens: int | None = DEFAULT_MAX_TOKENS, tools: ToolPrompt | None = None,
                 background=False):
        self.lock = lock
        self._transition_lock = threading.RLock()
        self._operations = OperationGate()
        self._session = session
        self._context_runtime_identity: str | None = None
        self._prepare_max_tokens = max_tokens
        self._prepare_tools = tools
        self.settings: ModelSettings | None = None
        self.runtime = None
        self.capabilities = ModelCapabilities()
        self.profile = profiles.GENERIC
        self._server = None
        self._warmup: Warmup | None = None
        self._ora_scope = None
        self._preparation_idle_pending = False
        self._background = background
        self._startup_thread: threading.Thread | None = None
        self._startup_done = threading.Event()
        self._startup_cancel = threading.Event()
        self._startup_requested = threading.Event()
        self._startup_warmup: Warmup | None = None
        self._startup_error = ""
        self._startup_load_seconds: float | None = None
        self.last_warmup: Warmup | None = None  # the most recent background prefill, for measurement
        self._generation = 0  # changes whenever the server stops: preparations for it are void
        self.speculative_active = False  # DFlash flags passed to the running server
        self.notice: str | None = None   # what the user should know about this launch
        self._fallback: str | None = None  # the part of it that explains why another profile or runtime serves
        self._runtime_notice: str | None = None  # why Kapitsa did not start, when Auto would have used it
        self.identity: Identity | None = None  # what actually serves, for /status

    @property
    def session(self) -> ConversationSession | None:
        return self._session

    @property
    def runtime_identity(self) -> str | None:
        return self._context_runtime_identity

    @property
    def context_model_id(self) -> str | None:
        return self.running_settings.model if self.runtime is not None and self.running_settings else None

    def _bind_session(self, cancel_event=None) -> None:
        if self._session is None or self.runtime is None:
            return
        port = self.runtime[0]
        self._session.bind_runtime(
            self._context_runtime_identity, self.context_model_id,
            self.capabilities.context or self.profile.context,
            lambda text: _count_text_tokens(port, text, deadline=time.monotonic() + 10,
                                            cancel_event=cancel_event),
            port=port, alias=self.runtime[1],
        )

    @_serialized
    def attach_session(self, session: ConversationSession) -> None:
        """Establish the same authoritative session for all interactive consumers."""
        self._require_no_foreground()
        if self._session is not None and self._session is not session:
            raise RavenError("Model manager already owns a different conversation session")
        if self._session is None:
            self._session = session
            self._bind_session()

    @_serialized
    def start(self, settings: ModelSettings | None, *, spinner: bool = False,
              quiet: bool = False, cancel_event: threading.Event | None = None, warm=True):
        self._require_no_foreground()
        if self._server is not None:
            raise RavenError("A model is already running.")
        # A previous close may have stopped the server without draining its
        # client worker. Do not start a replacement until that owner is gone.
        if self._warmup is not None:
            self.stop_warmup()
        self.notice = self._fallback = self._runtime_notice = None
        settings = settings or automatic_settings()

        def launch(selected):
            self._launch(selected, spinner=spinner, quiet=quiet, cancel_event=cancel_event, warm=warm)

        _, notice = speculative.start_with_fallback(settings, launch, self.close)
        self._fallback = " ".join(filter(None, (notice, self._runtime_notice))) or None
        announce = self.template_unchecked and not self._is_saved(settings.model)
        self.notice = " ".join(filter(None, (self._fallback, TEMPLATE_NOTICE if announce else None))) or None
        self.speculative_active = self.settings.speculative == speculative.CHOICE
        self.settings = settings

    def take_notice(self) -> str:
        """The launch notice, once. A background launch can finish before anything could show it."""
        notice, self.notice = self.notice, None
        return notice or ""

    @property
    def template_unchecked(self) -> bool:
        """The template came from a model file and is not one a maintainer has read. Kapitsa's files are pinned."""
        return (self.identity is not None and self.identity.engine != "kapitsa"
                and self.capabilities.template not in CHECKED_TEMPLATES)

    @staticmethod
    def _is_saved(model: str) -> bool:
        try:
            saved = _saved_settings()
        except (OSError, ValueError, RavenError, TypeError):
            return False
        return saved is not None and saved.model == model

    @property
    def idle_label(self):
        if self.settings:
            choice = "" if self.settings.runtime == "auto" else f" ({self.settings.runtime})"
            return f"{self.settings.model} selected{choice}"
        return self.notice or "No local AI model installed. Use /model for setup."

    @property
    def starting(self) -> bool:
        return self._startup_thread is not None and not self._startup_done.is_set()

    @property
    def startup_phase(self) -> str:
        if self.starting and self._startup_load_seconds is None:
            return "Loading model…"
        warmup = self._startup_warmup
        if self.starting or (warmup is not None and not warmup.done):
            return "Preparing prompt cache…"
        return ""

    def startup_status(self) -> str:
        if phase := self.startup_phase:
            return phase
        if self._startup_error:
            return self._startup_error
        if self._startup_load_seconds is None:
            return ""
        status = f"Startup model load {self._startup_load_seconds:.2f}s"
        if self._startup_warmup is not None:
            outcome, timings, started, ended = self._startup_warmup.snapshot()
            if started is not None and ended is not None:
                state = "" if outcome == "done" else f" ({outcome})"
                status += f" · background prefill {ended - started:.2f}s{state}"
                if outcome == "done" and type(tokens := timings.get("prompt_n")) is int:
                    status += f" ({tokens} tokens)"
        return status

    def begin_startup(self) -> bool:
        """Start installed-only preparation after the terminal has opened."""
        selected = self.settings
        if (not self._background or self._startup_thread is not None or self.runtime is not None
                or selected is None):
            return False
        try:
            executable = local_path(_executable_path())
            if not executable.is_file() or not os.access(executable, os.X_OK):
                return False
        except (RavenError, OSError):
            return False
        self._startup_thread = threading.Thread(target=self._prepare_startup, args=(selected,), name="raven-startup")
        try:
            self._startup_thread.start()
        except RuntimeError as error:
            self._startup_thread = None
            self._startup_error = f"Could not start model preparation: {error}"
            return False
        except BaseException:
            self._startup_cancel.set()
            self._startup_thread = None
            raise
        return True

    def _prepare_startup(self, selected: ModelSettings):
        try:
            with self._transition_lock:
                if (self._startup_cancel.is_set() or self.settings != selected or self.runtime is not None
                        or self._operations.active is not None):
                    return
                saved = _saved_settings()
                if saved is not None and saved != selected:
                    return  # Do not automatically load a replacement for a missing selection.
                started = time.monotonic()
                self._ensure_local(self._startup_cancel)
                self._startup_load_seconds = time.monotonic() - started
                if not (self._startup_requested.is_set() or self._startup_cancel.is_set()):
                    self.prepare(self._session, self._prepare_max_tokens, tools=self._prepare_tools,
                                 cancel_event=self._startup_cancel)
                    self._startup_warmup = self._warmup
        except (RavenError, ValueError, OSError) as error:
            detail = (str(error).splitlines() or [type(error).__name__])[0]
            self._startup_error = f"Startup preparation failed: {detail}"
        except KeyboardInterrupt:
            self._startup_error = "Startup preparation cancelled."
        finally:
            self._startup_done.set()

    def stop_startup(self):
        self._startup_cancel.set()
        worker = self._startup_thread
        if worker is not None:
            self._startup_done.wait()
            worker.join()

    def ensure_local(self, cancel_event=None, *, warm=False):
        """Reuse the startup launch. Skip prefill if input arrives before it starts."""
        if self.starting:
            self._startup_requested.set()
            try:
                while not self._startup_done.wait(0.05):
                    if cancel_event is not None and cancel_event.is_set():
                        raise KeyboardInterrupt
                if self._startup_error and self.runtime is None:
                    raise RavenError(self._startup_error)
            except KeyboardInterrupt:
                self.stop_startup()
                raise
            finally:
                self._startup_requested.clear()
        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt
        self._ensure_local(cancel_event, warm=warm)

    @_serialized
    def _ensure_local(self, cancel_event=None, *, warm=False):
        """Avoid a speculative prefill when the first prompt is already waiting."""
        if self.runtime is not None:
            return
        if self.settings is None:
            raise RavenError(self.idle_label)
        selected = self.settings
        try:
            self.start(selected, quiet=True, cancel_event=cancel_event, warm=warm)
        except BaseException:
            self.close()
            self.settings = selected
            raise

    def speculative_status(self) -> str | None:
        """For /status: None when DFlash is neither selected nor reported."""
        if self._fallback:
            return self._fallback
        if self.speculative_active:
            return "DFlash active"
        return "off" if self.settings is not None and self.settings.speculative != "off" else None

    @property
    def running_settings(self) -> ModelSettings | None:
        """The settings the server actually runs (DFlash off after a fallback, the runtime that started),
        so measurements are never filed under a runtime that did not serve them."""
        settings = self.settings
        if settings is not None and settings.speculative != "off" and not self.speculative_active:
            settings = replace(settings, speculative="off")
        if settings is not None and self.runtime is not None and self.identity is not None:
            settings = replace(settings, runtime=self.identity.engine)
        return settings

    def status_lines(self) -> list[tuple[str, str]]:
        """/status: the selected model and what actually serves it."""
        identity, settings = self.identity, self.settings
        if self.runtime is None or identity is None or settings is None:
            return []
        runtime = identity.runtime + ("" if settings.runtime == "auto" else " (selected)")
        mode = speculative.MODES[speculative.choice_of(self.running_settings)][0]
        return [("Model", identity.model), ("Runtime", runtime), ("Mode", mode), ("Checkpoint", identity.checkpoint),
                ("Decoding", identity.decoding), ("Reasoning", settings.reasoning.title()),
                ("Context", str(self.capabilities.context or self.profile.context)),
                *([("Template", "not checked by Raven")] if self.template_unchecked else [])]

    def _launch(self, settings: ModelSettings, *, spinner: bool, quiet: bool,
                cancel_event: threading.Event | None, warm: bool) -> None:
        server = _managed_server_locked(self.lock, spinner=spinner, settings=settings, verify_default=self.starting,
                                        quiet=quiet, cancel_event=cancel_event)
        running = server.__enter__()
        try:
            runtime, profile = running.connection, running.profile
            self._runtime_notice = running.notice
            caps = _runtime_capabilities(runtime[0])
            caps = replace(caps, context=profiles.active_capacity(profile, caps.context))
            if settings.reasoning == "on" and caps.reasoning is False:
                raise RavenError("The loaded chat template reports no thinking support.")
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt
        except BaseException:
            server.__exit__(*sys.exc_info())
            raise
        self._server, self.runtime = server, runtime
        self.settings = settings
        self.capabilities = caps
        self.profile = profile
        self.identity = running.identity
        self._context_runtime_identity = uuid4().hex
        self._bind_session(cancel_event)
        if warm:
            self.warm()

    @_serialized
    def warm(self) -> None:
        """Prefill the next first turn in the background (interactive sessions only:
        one-shot runs never create a ModelManager). Safe to call again after /reset."""
        self.prepare(self._session, self._prepare_max_tokens, tools=self._prepare_tools)

    @_serialized
    def reset_context(self) -> None:
        self._require_no_foreground()
        self._session.reset()
        self.warm()

    @_serialized
    def prepare(self, session, max_tokens: int | None, *, tools: ToolPrompt | None = None, cancel_event=None) -> None:
        """Prepare only the model-visible prefix. The worker has no tool handlers.

        Remember the current prompt shape for reset and model switching. Foreground
        admission always fits its own request and confirms the slot is idle.
        """
        self._require_no_foreground()
        if self._session is not None and self._session is not session:
            raise RavenError("Preparation requires the authoritative manager session")
        self._prepare_max_tokens, self._prepare_tools = max_tokens, tools
        # For ordinary chat, optional schemas would invalidate the shared prefix.
        kapitsa_active = self.identity is not None and self.identity.engine == "kapitsa"
        if tools and (self.capabilities.tools_unsupported or (tools.optional and (
                not self.capabilities.can_use_tools or kapitsa_active or self.profile is profiles.ORA_M2))):
            tools = None
        if self.runtime is None or not self.profile.prompt_reuse or (session is not None and not session.can_admit()):
            self._drain_preparation()
            return
        port, alias = self.runtime[:2]
        generation = self._generation
        state = session.state if session is not None else None
        # An identical payload can outlive a reset or a server restart.
        scope = None
        if self.profile is profiles.ORA_M2:
            scope = (generation, self.runtime, self.runtime_identity, self.context_model_id,
                     session, state.epoch if state else None)
        # Ora can compare a completed prefill before discarding it. Never
        # count against an in-flight llama slot, nor skip an owed idle check.
        completed_ora = (scope is not None and scope == self._ora_scope and self._warmup is not None
                         and self._warmup.done and self._warmup.outcome == "done")
        if completed_ora and not self._preparation_idle_pending:
            # HTTP completion can precede slot release. Keep the digest
            # available for matches(), but require idle before fitting.
            _confirm_idle(port, self.runtime[2], self.profile.cancel_seconds)
        elif not kapitsa_active or self._preparation_idle_pending:
            self._drain_preparation()

        def stale():
            return (self._generation != generation or (session is not None and session.state is not state)
                    or (cancel_event is not None and cancel_event.is_set()))

        # Kapitsa counts on the CPU without taking the inference slot. Keep an
        # identical request only while we still own it, with no intervening turn.
        try:
            if (self.profile is profiles.ORA_M2 and os.environ.get("RAVEN_ORA_WARMUP") == "64"
                    and not tools and not (state and state.turns)):
                # Only prepare the shared beginning. The foreground still fits the full conversation.
                prefix = warmup_payload(alias, system_instructions=state.system_instructions if state else "")
                ids = template_tokens(port, prefix, deadline=time.monotonic() + 4, cancel_event=cancel_event)
                payload = ({"model": alias, "prompt": ids[:64], "max_tokens": 1, "temperature": 0,
                            "cache_prompt": True} if ids else None)
            elif state is None:
                payload = warmup_payload(alias, tools=tools)
            else:
                payload = next_prefix_payload(port, alias, state, output_limit(port, max_tokens), tools=tools,
                                              cancel_event=cancel_event, query_checkpoint=kapitsa_active)
        except (RavenError, OSError, ValueError):
            payload = None  # best effort only
        except KeyboardInterrupt:
            self._drain_preparation()
            raise
        if self._warmup is not None:
            if payload is not None and not stale() and self._warmup.matches(payload):
                return
            self._drain_preparation()
        if payload is None or stale() or self._startup_requested.is_set():
            return
        warmup = Warmup(port, payload, self.profile.turn_seconds)
        self._warmup = warmup
        self._ora_scope = scope
        try:
            warmup.start()
            self.last_warmup = warmup
            if stale():
                self.stop_warmup()
        except BaseException:
            if self.last_warmup is warmup:
                self.last_warmup = None
            self.stop_warmup()
            raise

    def _require_no_foreground(self) -> None:
        if self._operations.active is not None:
            raise RavenError("A foreground operation still owns the runtime")

    def _drain_preparation(self) -> None:
        # A completed client stream is not positive server-slot idle proof.
        # Preserve that obligation even if stop_warmup already joined the worker.
        self.stop_warmup()
        if self._preparation_idle_pending and self.runtime is not None:
            _confirm_idle(self.runtime[0], self.runtime[2], self.profile.cancel_seconds)
            self._preparation_idle_pending = False

    @_serialized
    def begin_foreground(self) -> OperationLease:
        if self.runtime is None:
            raise RavenError("No active model runtime")
        return self._operations.acquire("user", self._generation)

    def _require_foreground(self, lease: OperationLease) -> None:
        if (self._operations.active is not lease or
                lease.runtime_generation != self._generation or self.runtime is None):
            raise RavenError("Foreground operation no longer owns this runtime")

    @property
    def preparing_checkpoint(self) -> bool:
        warmup = self._warmup
        return (self.identity is not None and self.identity.engine == "kapitsa"
                and warmup is not None and warmup is not self._startup_warmup and not warmup.done)

    @_serialized
    def admit_foreground(self, lease: OperationLease, checkpoint=None, deadline=None, *, use_startup_prefix=True) -> None:
        """Drain any preparation before dispatch; required compaction shares this lease."""
        self._require_foreground(lease)
        try:
            warmup = self._warmup
            if (lease.kind == "user" and use_startup_prefix and warmup is not None
                    and warmup is self._startup_warmup
                    and not (self.profile is profiles.ORA_M2 and warmup.token_prefix)):
                # Wake when the worker exits. Check cancellation during long prefills.
                while not warmup.done and not lease.cancel_event.is_set():
                    warmup.join(0.01)
            elif (lease.kind == "user" and checkpoint is not None and deadline is not None
                  and self.preparing_checkpoint and warmup.matches(checkpoint)):
                # Cancelling mid-prefill discards whole chunks the user needs.
                while not warmup.done and not lease.cancel_event.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    warmup.join(min(0.05, remaining))
            # Even a successful preparation can finish its HTTP stream just
            # before the server marks its slot idle. Require positive proof.
            self.confirm_idle()
        except (RavenError, OSError) as error:
            raise StreamCleanupError(f"Cannot drain previous preparation: {error}") from error
        if lease.cancel_event.is_set():
            raise KeyboardInterrupt

    def cancel_foreground(self, lease: OperationLease) -> bool:
        return self._operations.cancel(lease)

    @_serialized
    def confirm_foreground_idle(self, lease: OperationLease) -> None:
        self._require_foreground(lease)
        try:
            self.confirm_idle()
        except (RavenError, OSError) as error:
            raise StreamCleanupError(f"Cannot confirm foreground runtime idleness: {error}") from error

    @_serialized
    def publish_foreground(self, lease: OperationLease, publication):
        """Publish a validated intermediate candidate without releasing the lease."""
        self._require_foreground(lease)
        return self._operations.publish(lease, publication)

    def owns_foreground(self, lease: OperationLease) -> bool:
        return self._operations.active is lease

    @_serialized
    def foreground_current(self, lease, session, context) -> bool:
        """Check the live managed V2 lease and exact authoritative snapshot."""
        return (self._operations.active is lease and not lease.cancel_event.is_set()
                and lease.runtime_generation == self._generation and self.runtime is not None
                and self._context_runtime_identity is not None and self.context_model_id is not None
                and session is not None and self._session is session
                and context is not None and session.pending is context
                and context.runtime_identity == self._context_runtime_identity
                and (context.runtime_port, context.runtime_alias) == self.runtime[:2])

    @_serialized
    def finish_foreground(self, lease: OperationLease, publication=None) -> None:
        """After the caller has joined the producer, verify idle, publish, release.

        On uncertain cleanup the owner remains held; callers must exit the
        managed runtime rather than admit another request.
        """
        self.confirm_foreground_idle(lease)
        try:
            if publication is not None and not lease.cancel_event.is_set():
                self._operations.publish(lease, publication)
        finally:
            self._operations.finish(lease, lambda: None)

    @_serialized
    def stop_warmup(self) -> None:
        """Disconnect an unfinished warm-up and retain ownership until its worker stops.

        A stopped worker does not by itself prove that the server slot is idle.
        Callers recovering from a cancelled request must also confirm server idleness.
        """
        warmup = self._warmup
        if warmup is None:
            return
        # Joining the worker alone does not prove the slot is idle. Set this
        # before any interruptible cleanup so a later preparation cannot skip it.
        self._preparation_idle_pending = True
        try:
            warmup.cancel()
        finally:
            if self._warmup is warmup and warmup.done:
                self._warmup = None
                self._ora_scope = None
        if self._warmup is warmup:
            raise RavenError("The prompt preparation worker did not stop")

    @_serialized
    def confirm_idle(self) -> None:
        """After a cancelled or timed-out turn: free the slot of any warm-up a queued
        turn waited behind, then wait for the server to release it."""
        self.stop_warmup()
        if self.runtime is not None:
            _confirm_idle(self.runtime[0], self.runtime[2], self.profile.cancel_seconds)
            self._preparation_idle_pending = False

    def has_local_model(self) -> bool:
        """True if a local model is already running or installed without needing downloads."""
        if self.runtime is not None:
            return True
        if self.settings is None:
            return False
        return local_path(_executable_path()).is_file()

    @_serialized
    def _try_begin_remote(self, cancel_event: threading.Event | None = None) -> OperationLease | None:
        if self.starting or self._startup_requested.is_set() or self._operations.active is not None:
            return None
        if self.runtime is None:
            if not self.has_local_model():
                raise RavenError("No local AI model available.")
            self._ensure_local(cancel_event=cancel_event)
        return self._operations.acquire("remote", self._generation)

    def run_isolated(self, system_prompt: str, user_prompt: str, *, max_tokens: int = 256,
                     timeout_seconds: float = 30.0, cancel_event: threading.Event | None = None) -> str | None:
        """Run one bounded, tool-free, history-free completion on the single local server.

        Returns None when the local server is busy with another operation so the owner's
        active conversation is never interrupted.
        """
        from raven.engine.stream import _stream_completion
        if self.starting:
            deadline = time.monotonic() + timeout_seconds
            while self.starting:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or self._startup_requested.is_set():
                    return None
                if cancel_event is not None and cancel_event.is_set():
                    raise KeyboardInterrupt
                self._startup_done.wait(min(0.05, remaining))
            timeout_seconds = deadline - time.monotonic()
            if timeout_seconds <= 0:
                return None
        if self._operations.active is not None:
            return None
        lease = self._try_begin_remote(cancel_event=cancel_event)
        if lease is None:
            return None
        stop = cancel_event or lease.cancel_event
        try:
            self.admit_foreground(lease)
            port, alias, child, _ = self.runtime
            payload = {
                "model": alias,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "max_tokens": max_tokens,
                "stream": True,
                "cache_prompt": False,
            }
            outcome = _stream_completion(
                port, alias, payload, allow_tool_calls=False,
                child_poll=child.poll, timeout_seconds=timeout_seconds, cancel_event=stop,
            )
            return outcome.text.strip()
        finally:
            self.finish_foreground(lease)

    @_serialized
    def close(self):
        if self._operations.active is not None:
            self._operations.close_admission()
        self._generation += 1
        self._context_runtime_identity = None
        self.identity = None
        if self._session is not None:
            self._session.unbind_runtime()
        try:
            self.stop_warmup()
        finally:
            server = self._server
            self.runtime = None
            try:
                if server is not None:
                    try:
                        server.__exit__(None, None, None)
                    finally:
                        self._server = None
            finally:
                try:
                    if self._warmup is not None:
                        self.stop_warmup()
                finally:
                    self.last_warmup = None
        self._preparation_idle_pending = False

    @_serialized
    def switch(self, settings: ModelSettings, *, cancel_event: threading.Event | None = None) -> tuple[bool, str]:
        self._require_no_foreground()
        # Reselecting DFlash after a fallback retries it; anything else already active is not restarted.
        if self.runtime and settings == self.settings and not (settings.speculative == "dflash" and not self.speculative_active):
            try:
                _save_model_settings(settings)
            except (RavenError, OSError) as error:
                return False, f"Model is active but selection could not be saved: {error}"
            return True, "Model already active; selection saved."
        previous = self.settings
        was_running = self.runtime is not None
        # Validate before stopping the known-good server.
        try:
            validate_artifact(find_artifact(settings.model))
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
            if not was_running:
                self.settings = previous
                return False, str(error) or "Model change cancelled."
            try:
                self.start(previous, quiet=True)
            except (RavenError, OSError) as rollback:
                raise RavenError(f"Model change failed and rollback failed: {rollback}") from error
            return False, f"Model change failed; previous model restored. {str(error) or 'Cancelled.'}"
        served = f" on {self.identity.runtime}" if self.identity else ""
        mode = speculative.MODES[speculative.choice_of(self.running_settings)][0]
        message = f"Model changed to {self.runtime[3]}{served} ({mode} mode{', DFlash' if self.speculative_active else ''})."
        return True, f"{message} {self.take_notice()}".strip()


@contextmanager
def managed_models(*, deferred=False, background=False, spinner: bool = False, offer_default=None,
                   session: ConversationSession | None = None,
                   max_tokens: int | None = DEFAULT_MAX_TOKENS, tools: ToolPrompt | None = None):
    """Start the saved model. If it fails and offer_default(error) explicitly accepts,
    start the Default model for this session only; never fall back silently, never
    fall back from Default itself, and never change the saved selection."""
    with workspace_lock() as lock:
        manager = ModelManager(lock, session=session, max_tokens=max_tokens, tools=tools, background=background)
        try:
            if deferred:
                try:
                    manager.settings = _load_model_settings()
                    if manager.settings is None and list_models():
                        manager.notice = "No local AI model selected. Choose one in /model."
                except (OSError, RavenError) as error:
                    manager.notice = f"Model unavailable. {error} Check /model."
                yield manager
                return
            settings = _load_model_settings()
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
            try:
                manager.stop_startup()
            finally:
                manager.close()
