"""One turn transaction shared by the synchronous and threaded interfaces."""
from contextlib import suppress
from dataclasses import replace
from functools import partial
import threading

from raven import observations
from raven.agent import recipes, routing
from raven.agent import ActionClass, build_agent_session, conversation_agent, format_committed_reply, run_agent_turn
from raven.chat.session import ConversationSession, SPOKEN_STYLE
from raven.chat.compaction_runtime import compact_context
from raven.chat.turn import check_current, make_request
from raven.chat import output_limit
from raven.engine.control import _runtime_capabilities
from raven.engine.stream import _CHAT_SECONDS
from raven.errors import RavenError
from raven.models.registry import DEFAULT_MODEL
from raven.owner.console import Owner


UNSUPPORTED_TOOLS = ("The loaded chat template reports no tool-call support. "
                     "Use /workspace off for ordinary conversation or /model to choose another model.")


class InteractiveSession:
    """Session commands shared by both terminals. The model manager owns runtime binding."""

    def __init__(self, manager, agent, max_tokens):
        self.manager = manager
        self.agent = agent
        self._requested_tokens = max_tokens
        self.owner = Owner()
        self.history = (manager.session if manager else None) or ConversationSession()
        if manager:
            manager.attach_session(self.history)

    @property
    def max_tokens(self):
        runtime = self.manager.runtime if self.manager and self._requested_tokens is None else None
        return output_limit(runtime[0] if runtime else None, self._requested_tokens)

    def prepare(self):
        if self.manager:
            self.manager.prepare(self.history, self._requested_tokens, tools=self.agent.prompt if self.agent else None)

    def set_spoken(self, spoken: bool) -> None:
        """Short answers while voice is on. Call between turns; the next prompt prefix is prepared again."""
        style = SPOKEN_STYLE if spoken else ""
        if self.history.state.custom_interface or self.history.state.system_instructions == style:
            return
        if self.history.pending or (self.manager and self.manager.starting):
            return  # a turn is running, or the startup worker still binds this session: the next turn asks again
        self.history.set_system_instructions(style)
        with suppress(RavenError):  # a peer's request may hold the model; this prefill is only optional
            self.after_commit()

    def after_commit(self):
        try:
            self.prepare()
        except KeyboardInterrupt:
            pass  # The reply is committed. Only optional prefill was interrupted.

    def reset(self):
        self.owner.used = False
        self.owner.last = self.owner.draft = None
        if self.agent:
            self.agent.reset()
        if self.manager:
            self.manager.reset_context()
        else:
            self.history.reset()

    def workspace_command(self, line):
        """Inspect, revoke or grant standing reads."""
        command = line.strip().casefold()
        if command in ("/workspace off", "/chat"):
            self.agent = conversation_agent(".")
            self.prepare()
            return ("Standing reads revoked. Conversation kept, including any file content already read. "
                    "Use /reset to clear it.")
        if command == "/workspace":
            return self.tools_status()
        if command == "/recipe" or command.startswith("/recipe "):
            return self.recipe_command(line.split()[1:])
        if command.startswith("/workspace "):
            if self.manager and self.manager.runtime and self.manager.capabilities.tools_unsupported:
                return UNSUPPORTED_TOOLS
            if self.owner.store:
                return "Disable memory before granting standing reads. Use /memory off."
            try:
                self.agent = build_agent_session(line.strip()[len("/workspace"):].strip())
            except (ValueError, OSError) as exc:
                return f"Invalid workspace: {exc}"
            self.prepare()
            return f"Workspace set to: {self.agent.workspace.root}\n{STANDING_READS}"
        return None

    def recipe_command(self, words):
        """Save the last verified read-only run, list recipes, or replay one without the model."""
        if self.agent is None or self.agent.registry.confirm_reads:
            return "Recipes replay standing reads. Grant them first with /workspace DIR."
        if not words:
            return recipes.listing(self.agent)
        if words[0] == "save" and len(words) == 2:
            return recipes.save(self.agent, words[1])
        return recipes.run(self.agent, words[0], words[1:])

    def tools_status(self):
        """Authoritative tool scope for /status and /workspace. No model call."""
        if self.agent is None:
            return ("Tools: none. Chat answers come from the model alone. "
                    "/workspace DIR enables file tools, calculate and query_csv.")
        if self.manager and self.manager.runtime:
            caps = self.manager.capabilities
            if self.agent.registry.confirm_reads and not caps.can_use_tools:
                return "Answering without tools. Use /model to select a tool-capable model."
            if caps.tools_unsupported:
                return f"{self.agent.scope}\nTools unavailable. {UNSUPPORTED_TOOLS}"
        names = ", ".join(schema["function"]["name"] for schema in self.agent.registry.schemas())
        return f"{self.agent.scope}\nTools: {names}"


STANDING_READS = ("Raven may list, search and read files here without asking. "
                  "Other paths, writes, deletes and commands ask first. /workspace off revokes standing reads.")


class Foreground:
    """Start and finish on the session owner. Only generate may run on a worker."""

    def __init__(self, manager, session, agent, prompt, max_tokens, cache_prompt, *, owner=None):
        self.owner = owner
        self.storage_notice = ""
        self.manager = manager
        self.session = session
        if agent and agent.registry.confirm_reads and manager and not manager.capabilities.can_use_tools:
            agent = None
        self.agent = agent
        self.prompt = prompt
        self.route = None
        command = prompt.strip().partition(" ")[0]
        self.drafting = (owner and owner.store and command.casefold() in ("/plan", "/teach", "raven,"))
        self.proposal = None
        self.web = prompt.lstrip()[:5].lower() == "/web "
        self.max_tokens = max_tokens
        self.cache_prompt = cache_prompt
        self.effects_before = agent.ledger.position() if agent else 0
        self.lease = manager.begin_foreground() if manager else None
        self.cancel_event = self.lease.cancel_event if self.lease else threading.Event()
        try:
            # Web content must never enter later tool-enabled requests or compaction.
            self.context = session.begin() if session and not self.web and not self.drafting else None
        except BaseException:
            if manager:
                manager.finish_foreground(self.lease)
            raise

    def cancel(self):
        if self.manager:
            self.manager.cancel_foreground(self.lease)
        else:
            self.cancel_event.set()

    def completed_actions(self):
        if not self.agent:
            return []
        return [e.summary for e in self.agent.ledger.snapshot(since=self.effects_before)
                if e.action_class != ActionClass.READ_ONLY and e.status == "ok"]

    def current(self):
        return self.manager.foreground_current(self.lease, self.session, self.context)

    def _compact(self, request, original, on_owner):
        checked = compact_context(self.manager, self.lease, request,
                                  cache_prompt=self.cache_prompt, required=original is None)
        check_current(self.cancel_event, self.current)
        if checked is None:
            return original

        def publish():
            session = self.session
            tools = self.route.tools(self.agent)
            if (session.pending is not self.context
                    or make_request(self.context, self.prompt, self.max_tokens, session.context_size,
                                    tools, self.route.note) != request):
                raise RavenError("Compaction request changed before publication")
            session.discard(self.context)
            if not session.publish_compaction(checked.candidate, checked,
                                              runtime_identity=self.manager.runtime_identity):
                raise RavenError("Stale compaction candidate; original history preserved")
            self.context = session.begin()

        on_owner(lambda: self.manager.publish_foreground(self.lease, publish))
        return checked.fit

    def generate(self, port, alias, child, *, on_text, on_event, on_authorize, on_notice,
                 on_status=None, on_owner=lambda action: action(), timeout=None, context_size=None):
        observations.runtime(self.manager)
        admit = None
        if self.manager and self.context and self.manager.preparing_checkpoint:
            # Kapitsa can count the actual prompt while its single slot is busy.
            admit = partial(self.manager.admit_foreground, self.lease)
        elif self.manager:
            self.manager.admit_foreground(self.lease, use_startup_prefix=not (self.web or self.drafting))
        if self.drafting:
            from raven.owner.drafts import generate
            command, _, request = self.prompt.strip().partition(" ")
            reply, self.proposal = generate(command.casefold(), request, port, alias, child.poll,
                                            self.session.context_size, self.max_tokens,
                                            timeout or _CHAT_SECONDS, self.cancel_event,
                                            cache_prompt=self.cache_prompt)
            check_current(self.cancel_event, None)
            if on_text:
                on_text(reply.text)
            return reply
        if self.web:
            from raven.chat.web import lookup
            if not self.session:
                raise RavenError("Use /web in an interactive Raven session.")
            reply = lookup(self.prompt.strip()[5:].strip(), port, alias, self.session.context_size,
                           self.max_tokens, timeout or _CHAT_SECONDS, self.cancel_event, child.poll,
                           on_authorize, on_status)
            check_current(self.cancel_event, None)
            if on_text:
                on_text(reply.text)
            return reply
        text_tools = False
        if self.agent:
            caps = self.manager.capabilities if self.manager else _runtime_capabilities(port)
            if caps.tools_unsupported:
                raise RavenError(UNSUPPORTED_TOOLS)
            text_tools = caps.tool_text
        managed = self.manager is not None and self.context is not None
        evidence = ""
        if managed and self.owner and (not self.agent or self.agent.registry.confirm_reads):
            try:
                ids, evidence = self.owner.evidence(self.prompt)
            except Exception as error:
                raise RavenError("Cannot read private references. Check owner storage.") from error
            if ids and on_notice:
                on_notice("Private references: " + ", ".join(f"#{n}" for n in ids))
        self.route = routing.select(self.prompt, self.agent, self.context)
        # Keep the system prefix stable. The existing temporary reference path
        # counts the signature without altering the archived user message.
        if self.route.note and self.context and self.context.runtime_model_id == DEFAULT_MODEL and not evidence:
            evidence = self.route.note.strip()
            self.route = replace(self.route, note="")
        return run_agent_turn(
            port, alias, self.prompt, agent=self.agent, max_tokens=self.max_tokens, route=self.route,
            on_text=on_text, on_status=on_status, on_event=on_event, on_authorize=on_authorize,
            child_poll=child.poll, cancel_event=self.cancel_event, context=self.context,
            cache_prompt=self.cache_prompt, timeout_seconds=timeout or _CHAT_SECONDS,
            context_size=context_size, on_notice=on_notice,
            recovery_current=self.current if managed else None,
            evidence=evidence, stop_on_denial=True, text_tools=text_tools, admit=admit,
            compact=(lambda request, fitted: self._compact(request, fitted, on_owner))
                    if managed else None,
        )

    def finish(self, reply=None, *, outcome=None, fatal=False):
        """After worker join, require positive idle proof before committing or releasing."""
        session, context = self.session, self.context

        history = None

        def publish():
            nonlocal history
            if self.drafting and reply is not None:
                self.owner.draft = self.proposal
            if reply is not None and context is not None:
                history = format_committed_reply(reply)
                session.commit(context, self.prompt, history, finish=reply.finish,
                               usage=reply.context_usage, output_reservation=reply.output_reservation,
                               query_augmented=reply.query_augmented)

        try:
            if not fatal:
                if self.manager:
                    self.manager.finish_foreground(self.lease, publish)
                elif not self.cancel_event.is_set():
                    publish()
        finally:
            if context is not None:
                session.discard(context, outcome=outcome)
        committed = context is not None and session.is_committed(context)
        if context is not None:
            observations.committed(reply, committed, history)
        if self.agent:
            self.agent.last_value = None
            if committed and reply.exact_read:
                self.agent.last_value = (session.state.turns[-1], reply.text)
        if committed and self.owner:
            self.storage_notice = self.owner.completed(session.state.turns[-1], reply)
        return committed
