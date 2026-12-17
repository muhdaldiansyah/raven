"""Immutable conversation history and the identity of a proposed summary."""
from dataclasses import dataclass
import re


def neutralize(text: str) -> str:
    # Preserve prose/code/newlines; prevent common template delimiter injection.
    text = text.replace("<|", "< |").replace("|>", "| >")
    return re.sub(r"(?i)<(/?(?:tool_call|tool_response|think|s)\b)|\[(\/?INST)\]",
                  lambda m: "< " + m[1] if m[1] is not None else "[ " + m[2], text)


@dataclass(frozen=True, slots=True)
class ConversationTurn:
    """One immutable original. IDs are stable within an append-only epoch."""
    user: str
    assistant: str
    exchange_id: int = 0

    @property
    def sequence(self) -> int:
        """Compaction counts covered exchanges starting at one."""
        return self.exchange_id + 1

    def messages(self) -> list[dict]:
        return [{"role": "user", "content": neutralize(self.user)},
                {"role": "assistant", "content": neutralize(self.assistant)}]

    def byte_size(self) -> int:
        return len(self.user.encode("utf-8")) + len(self.assistant.encode("utf-8"))


@dataclass(frozen=True)
class Summary:
    summary_id: str
    session_id: str
    covered_from: int
    covered_through: int
    source_revision: int
    generation: int
    model_id: str
    token_count: int
    text: str


@dataclass(frozen=True)
class Snapshot:
    """Complete uncompacted tail from the archive.

    Sequences are contiguous, one-based, within a session. The adapter must
    obtain all fields from the same authoritative revision and keep the archive.
    """
    session_id: str
    revision: int
    archive_through: int
    summary: Summary | None
    exchanges: tuple[ConversationTurn, ...]

    @property
    def previous_id(self) -> str | None:
        return self.summary.summary_id if self.summary else None


@dataclass(frozen=True)
class Candidate:
    summary: Summary
    runtime_identity: str
    previous_summary_id: str | None
    first_kept_exchange: int
    input_tokens_before: int
    input_tokens_after: int
    request_digest: str
    reported_input_tokens: int | None = None
    reported_output_tokens: int | None = None
    decode_tps: float | None = None
    predicted_ms: float | None = None

    def matches_source(self, snapshot: Snapshot, runtime_identity: str) -> bool:
        """Identity guard only; caller must check atomically and re-fit its request."""
        return (self.summary.session_id == snapshot.session_id
                and self.summary.source_revision == snapshot.revision
                and self.runtime_identity == runtime_identity
                and self.previous_summary_id == snapshot.previous_id)
