"""Bounded, model-independent, RAM-only conversation state."""
from dataclasses import dataclass, replace
from uuid import uuid4
from typing import Callable

from raven.engine import CONTEXT_SIZE
from raven.engine.control import _REPLY_BYTES
from raven.errors import RavenError
from . import CONTEXT_MARGIN, MAX_OUTPUT, SUMMARY_LIMIT
from .context_projection import ProjectionError, PublicationCheck, validate_summary_budget
from .history import Candidate, ConversationTurn, Snapshot, Summary, neutralize

MAX_TURNS = 4096  # original archive, independent of active context
MAX_BYTES = 8 * 1024 * 1024  # original UTF-8 text, not serialized requests
MAX_ARCHIVE_USER_BYTES = 192 * 1024  # supports Phase 01 Default; independent of runtime transport
MAX_EXCHANGE_BYTES = MAX_ARCHIVE_USER_BYTES + _REPLY_BYTES

# While voice is on. It changes only the wording: Raven's exact answers and file contracts stay in force.
SPOKEN_STYLE = """You are having a spoken conversation with the user.

Answer directly, naturally, and concisely.

Use one or two short sentences for simple questions. For complex questions, explain the essential points first. Provide more detail when requested or necessary.

Avoid unnecessary introductions, repetition, disclaimers, and Markdown formatting.

Match the user's language. Stop when the question has been adequately answered."""


@dataclass(frozen=True, slots=True)
class SessionState:
    """The immutable published state is also the worker's exact turn snapshot."""
    turns: tuple[ConversationTurn, ...] = ()
    epoch: int = 0
    attempt: int = 0
    in_flight: bool = False
    last_usage: tuple[int, int, int] | None = None
    commit_id: int = 0
    last_commit: tuple[int, int] | None = None  # (epoch, attempt) of the latest valid commit
    system_instructions: str = ""
    archive_bytes: int = 0
    context_revision: int = 0
    summary: Summary | None = None
    summary_tokens: int | None = None  # framed count for this runtime only
    runtime_identity: str | None = None
    runtime_model_id: str | None = None
    runtime_port: int | None = None
    runtime_alias: str | None = None
    context_size: int = CONTEXT_SIZE
    last_output_reservation: int | None = None
    last_context_outcome: str = "not_fitted"
    last_query_augmented: bool = False  # the runtime saw temporary references omitted from history

    @property
    def custom_interface(self) -> bool:
        """Another interface supplied its own instructions, so requests go to the model as they are."""
        return self.system_instructions not in ("", SPOKEN_STYLE)

    @property
    def covered_end(self) -> int:
        return self.summary.covered_through if self.summary else 0


class ArchiveCapacityError(RavenError):
    """A turn cannot be admitted or stored without exceeding archive limits."""


_ARCHIVE_FULL = "Conversation archive capacity reached. History preserved; use /reset to start a new conversation."


class ConversationSession:
    """Main/UI thread owns mutations; generation workers receive immutable snapshots.

    Authoritative history and metadata live in a single immutable SessionState published by
    single-reference assignment, so KeyboardInterrupt can never expose a partially committed state."""

    def __init__(self, *, system_instructions: str = ""):
        self._state = SessionState(system_instructions=system_instructions)
        self._session_key = uuid4().hex

    @property
    def state(self) -> SessionState:
        """Read archive, coverage and transaction metadata from one revision."""
        return self._state

    def set_system_instructions(self, instructions: str) -> None:
        """Owner-thread switch between trusted interface prompts, never retrieved content."""
        state = self._state
        if state.in_flight:
            raise RavenError("Cannot change interface during a turn")
        if not isinstance(instructions, str) or "\0" in instructions or len(instructions.encode()) > 4096:
            raise ValueError("Invalid interface instructions")
        if state.system_instructions != instructions:
            self._publish(replace(state, system_instructions=instructions,
                                  context_revision=state.context_revision + 1,
                                  last_usage=None, last_output_reservation=None,
                                  last_context_outcome="not_fitted"))

    @property
    def context_size(self) -> int:
        return self._state.context_size

    @context_size.setter
    def context_size(self, capacity: int) -> None:
        if type(capacity) is not int or capacity < 2:
            raise ValueError("Invalid context capacity")
        state = self._state
        if state.context_size != capacity:
            self._publish(replace(state, context_size=capacity, summary_tokens=None,
                                  runtime_identity=None, runtime_model_id=None,
                                  runtime_port=None, runtime_alias=None,
                                  in_flight=False, last_usage=None,
                                  last_output_reservation=None, last_context_outcome="not_fitted"))

    def _session_id(self, state: SessionState) -> str:
        return f"{self._session_key}:{state.epoch}"

    def bind_runtime(self, identity: str, model_id: str, capacity: int,
                     count_text: Callable[[str], int] | None = None, *,
                     port: int | None = None, alias: str | None = None) -> bool:
        """Bind a new runtime, retokenizing a saved summary once. Never erase it.

        Called by the serialized runtime owner before preparation. A failed
        summary check leaves it archived and blocks compacted inference.
        """
        if (not isinstance(identity, str) or not identity or not isinstance(model_id, str) or not model_id
                or type(capacity) is not int or capacity < 2
                or (port is not None and (type(port) is not int or not 1 <= port <= 65535))
                or (alias is not None and (not isinstance(alias, str) or not alias))
                or (port is None) != (alias is None)):
            raise ValueError("Invalid runtime binding")
        state = self._state
        tokens = None
        if state.summary is not None and count_text is not None:
            try:
                tokens = validate_summary_budget(state.summary.text, neutralize, count_text,
                                                 limit=min(SUMMARY_LIMIT, capacity // 2))
            except (RavenError, OSError, ValueError):
                pass  # fail closed at fitting; preserve model-independent state
        if self._state is not state:
            return False
        self._publish(replace(state, context_size=capacity, runtime_identity=identity,
                              runtime_model_id=model_id, summary_tokens=tokens,
                              runtime_port=port, runtime_alias=alias,
                              in_flight=False, last_usage=None,
                              last_output_reservation=None,
                              last_context_outcome="summary_unvalidated" if state.summary and tokens is None else "not_fitted"))
        return state.summary is None or tokens is not None

    def unbind_runtime(self) -> None:
        state = self._state
        self._publish(replace(state, runtime_identity=None, runtime_model_id=None,
                              runtime_port=None, runtime_alias=None, summary_tokens=None, in_flight=False,
                              last_usage=None, last_output_reservation=None,
                              last_context_outcome="runtime_unbound"))

    def compaction_snapshot(self) -> Snapshot:
        """Read one coherent revision and only its complete uncompacted archive tail."""
        state = self._state
        covered = state.covered_end
        if not 0 <= covered <= len(state.turns):
            raise ProjectionError("Inconsistent authoritative archive coverage")
        return Snapshot(self._session_id(state), state.context_revision, len(state.turns),
                        state.summary, state.turns[covered:])

    def publish_compaction(self, candidate: Candidate, checked: PublicationCheck,
                           *, runtime_identity: str) -> bool:
        """Single owner atomic publication, after read-only candidate validation.

        Phase 05 serializes cancellation, publication and exclusive runtime use.
        Never performs tokenizer/network calls or writes an ordinary exchange.
        """
        state = self._state
        if (state.in_flight
                or not isinstance(candidate, Candidate) or not isinstance(checked, PublicationCheck)
                or checked.candidate is not candidate
                or not runtime_identity or state.runtime_identity != runtime_identity
                or checked.runtime_identity != runtime_identity
                or candidate.runtime_identity != runtime_identity
                or checked.session_id != self._session_id(state)
                or checked.source_revision != state.context_revision
                or candidate.summary.session_id != checked.session_id
                or candidate.summary.source_revision != checked.source_revision
                or candidate.summary.model_id != state.runtime_model_id):
            return False
        previous = state.summary
        previous_id = previous.summary_id if previous else None
        old_end = state.covered_end
        generation = previous.generation + 1 if previous else 1
        summary = candidate.summary
        if (checked.previous_summary_id != previous_id
                or candidate.previous_summary_id != previous_id
                or checked.summary_id != summary.summary_id
                or checked.covered_end != summary.covered_through
                or summary.covered_from != 1 or not old_end < checked.covered_end < len(state.turns)
                or candidate.first_kept_exchange != checked.covered_end + 1
                or checked.generation != generation or summary.generation != generation
                or not 1 <= checked.summary_tokens <= min(SUMMARY_LIMIT, state.context_size // 2)
                or checked.fit.archive_end != len(state.turns)
                or checked.fit.covered_end != checked.covered_end
                or checked.fit.hard_input != state.context_size - checked.fit.output_reservation - CONTEXT_MARGIN):
            return False
        self._publish(replace(state, summary=summary,
                              summary_tokens=checked.summary_tokens,
                              context_revision=state.context_revision + 1,
                              last_usage=None, last_output_reservation=None,
                              last_context_outcome="summary_published"))
        return True

    @property
    def pending(self) -> SessionState | None:
        state = self._state
        return state if state.in_flight else None

    @property
    def last_usage(self) -> tuple[int, int, int] | None:
        return self._state.last_usage

    def is_committed(self, context: SessionState) -> bool:
        """Return True iff `context` is the transaction published as the latest valid commit."""
        return self._state.last_commit == (context.epoch, context.attempt)

    def can_admit(self) -> bool:
        """Whether a maximal ordinary exchange can be admitted without eviction."""
        state = self._state
        return (len(state.turns) < MAX_TURNS
                and state.archive_bytes + MAX_EXCHANGE_BYTES <= MAX_BYTES)

    def begin(self) -> SessionState:
        if not self.can_admit():
            raise ArchiveCapacityError(_ARCHIVE_FULL)
        state = self._state
        self._state = replace(state, attempt=state.attempt + 1, in_flight=True)
        return self._state

    @staticmethod
    def _build_commit_state(state: SessionState, user: str, assistant: str,
                            usage: tuple[int, int, int] | None,
                            output_reservation: int | None, query_augmented: bool = False) -> SessionState:
        if usage is not None:
            if (len(usage) != 3 or any(type(n) is not int or n < 0 for n in usage)
                    or usage[1] + usage[2] != len(state.turns)):
                raise ValueError("Invalid fitted conversation context")
            if usage[2] != state.covered_end:
                raise ProjectionError("Ordinary turn cannot change compacted coverage")
        if output_reservation is not None:
            if (type(output_reservation) is not int or not 1 <= output_reservation <= min(MAX_OUTPUT, state.context_size // 2)
                    or usage is None or usage[0] + output_reservation + CONTEXT_MARGIN > state.context_size):
                raise ProjectionError("Invalid fitted output reservation")
        exchange = ConversationTurn(user, assistant, len(state.turns))
        added_bytes = exchange.byte_size()
        user_bytes = len(user.encode("utf-8"))
        if user_bytes > MAX_ARCHIVE_USER_BYTES or added_bytes - user_bytes > _REPLY_BYTES:
            raise ArchiveCapacityError("Exchange exceeds conversation message byte limits; history preserved.")
        total_bytes = state.archive_bytes + added_bytes
        if len(state.turns) >= MAX_TURNS or total_bytes > MAX_BYTES:
            raise ArchiveCapacityError(_ARCHIVE_FULL)
        return replace(state,
            turns=state.turns + (exchange,),
            archive_bytes=total_bytes,
            in_flight=False,
            last_usage=usage,
            commit_id=state.commit_id + 1,
            last_commit=(state.epoch, state.attempt),
            context_revision=state.context_revision + 1,
            last_output_reservation=output_reservation,
            last_query_augmented=query_augmented,
            last_context_outcome="complete" if usage is not None else "not_fitted",
        )

    def _publish(self, state: SessionState) -> None:
        self._state = state

    def commit(self, context: SessionState, user: str, assistant: str, *,
               finish: str, usage: tuple[int, int, int] | None = None,
               output_reservation: int | None = None, query_augmented: bool = False) -> bool:
        state = self._state
        if state is not context or not state.in_flight:
            return False
        if finish != "stop" or not assistant.strip():
            self._publish(replace(state, in_flight=False, last_context_outcome="incomplete_response"))
            return False
        try:
            next_state = self._build_commit_state(state, user, assistant, usage, output_reservation,
                                                  query_augmented)
        except (ArchiveCapacityError, ValueError):
            self._publish(replace(state, in_flight=False, last_context_outcome="commit_rejected"))
            raise
        self._publish(next_state)
        return True

    def discard(self, context: SessionState, *, outcome: str | None = None) -> None:
        state = self._state
        if state is context and state.in_flight:
            self._publish(replace(state, in_flight=False,
                                  last_context_outcome=outcome or state.last_context_outcome))

    def resume(self, pairs) -> None:
        """Rebuild complete historical pairs atomically. Never import runtime metadata."""
        state = self._state
        if state.in_flight or state.turns:
            raise ValueError("Use /reset before resuming history.")
        for user, assistant in pairs:
            state = self._build_commit_state(replace(state, attempt=state.attempt + 1),
                                             user, assistant, None, None)
        self._publish(state)

    def reset(self) -> None:
        state = self._state
        self._publish(SessionState(epoch=state.epoch + 1, commit_id=state.commit_id,
                                   system_instructions=state.system_instructions,
                                   context_revision=state.context_revision + 1,
                                   context_size=state.context_size, runtime_identity=state.runtime_identity,
                                   runtime_model_id=state.runtime_model_id, runtime_port=state.runtime_port,
                                   runtime_alias=state.runtime_alias))

    def status(self) -> str:
        state = self._state
        covered = state.covered_end
        generation = state.summary.generation if state.summary else 0
        details = (f"RAM only; {len(state.turns)} stored turns / {MAX_TURNS}; "
                   f"{state.archive_bytes}/{MAX_BYTES} archive bytes; "
                   f"{len(state.turns) - covered} active turns; "
                   f"{covered} summarized turns; 0 evicted; "
                   f"compaction generation {generation}; {covered} summarized; "
                   f"{len(state.turns) - covered} raw turns; 0 uncovered omissions; "
                   f"context status {state.last_context_outcome}")
        if state.summary is not None:
            details += (f"; framed summary {state.summary_tokens} tokens" if state.summary_tokens is not None
                        else "; summary unvalidated for active runtime")
        if state.last_usage is not None:
            tokens, retained, summarized = state.last_usage
            details += (f"; last input {tokens}/{state.context_size} tokens"
                        f"; {retained} history turns included, {summarized} summarized")
            if state.last_output_reservation is not None:
                limit = state.context_size - state.last_output_reservation - CONTEXT_MARGIN
                details += (f"; hard input {limit}; reserved output {state.last_output_reservation}; "
                            f"{limit - tokens} remaining input tokens")
        return details
