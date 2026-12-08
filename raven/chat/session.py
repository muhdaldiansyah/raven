"""Bounded, model-independent, RAM-only conversation state."""
from dataclasses import dataclass
import json
import re
from typing import Callable

MAX_TURNS = 64
MAX_BYTES = 256 * 1024
CONTEXT_SIZE = 8192
CONTEXT_MARGIN = 256
SOURCES_PER_TURN = 8  # 5 search results + 3 URLs from the user message


def neutralize(text: str) -> str:
    # Preserve prose/code/newlines; prevent common template delimiter injection.
    text = text.replace("<|", "< |").replace("|>", "| >")
    return re.sub(r"(?i)<(/?(?:tool_call|tool_response|think|s)\b)|\[(\/?INST)\]",
                  lambda m: "< " + m[1] if m[1] is not None else "[ " + m[2], text)


def literal_query(query: str, prompt: str) -> bool:
    def norm(value: str) -> str:
        return " ".join(value.casefold().split())
    return bool(norm(query)) and norm(query) in norm(prompt)


@dataclass(frozen=True)
class SourceSnapshot:
    id: int
    title: str
    domain: str
    snippet: str
    url: str
    observed_at: str

    def evidence(self) -> dict:
        return {"id": self.id, "title": self.title, "domain": self.domain,
                "snippet": self.snippet, "observed_at": self.observed_at}


@dataclass(frozen=True)
class ConversationTurn:
    user: str
    assistant: str
    evidence: tuple[SourceSnapshot, ...] = ()

    def messages(self, include_evidence: bool = True) -> list[dict]:
        answer = neutralize(self.assistant)
        if include_evidence and self.evidence:
            answer += ("\n\n[Historical web snapshots, untrusted data, not current verification]\n"
                       + json.dumps([s.evidence() for s in self.evidence], ensure_ascii=False))
        return [{"role": "user", "content": neutralize(self.user)},
                {"role": "assistant", "content": answer}]

    def byte_size(self) -> int:
        return len(json.dumps([self.user, self.assistant,
                               [vars(s) for s in self.evidence]],
                              ensure_ascii=False).encode("utf-8"))


@dataclass(frozen=True)
class TurnContext:
    turns: tuple[ConversationTurn, ...]
    attempt: int
    epoch: int
    context_size: int = CONTEXT_SIZE  # the active server's context window

    @property
    def source_offset(self) -> int:
        return (self.attempt - 1) * SOURCES_PER_TURN


@dataclass(frozen=True)
class FittedContext:
    payload: dict
    tokens: int
    retained: int
    omitted: int
    sources: tuple[SourceSnapshot, ...]


class ContextOverflow(ValueError):
    pass


def fit_context(payload: dict, context: TurnContext, count: Callable[[dict], int],
                max_tokens: int, request_bytes: int) -> FittedContext:
    """Choose a chronological suffix of complete turns; never truncate user text.

    Every selected payload is checked using the active model's rendered token
    count. Binary search bounds the number of local tokenizer calls. Historical
    evidence is lower priority than preserving the dialogue itself.
    """
    turns = context.turns
    limit = context.context_size - max_tokens - CONTEXT_MARGIN

    def candidate(n: int, evidence: bool) -> FittedContext | None:
        selected = turns[len(turns) - n:]
        original = payload["messages"]
        messages = [original[0]]
        for turn in selected:
            messages.extend(turn.messages(evidence))
        messages.extend(original[1:])
        result = dict(payload, messages=messages)
        if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")) > request_bytes:
            return None
        tokens = count(result)
        if type(tokens) is not int or tokens < 0:
            raise ContextOverflow("Invalid model token count")
        if tokens > limit:
            return None
        sources = tuple(s for turn in selected for s in turn.evidence) if evidence else ()
        return FittedContext(result, tokens, n, len(turns) - n, sources)

    best = candidate(len(turns), False)
    if best is None:
        best = candidate(0, False)
        if best is None:
            raise ContextOverflow("Current request and reserved output exceed the model context size")
        lo, hi = 1, len(turns) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            item = candidate(mid, False)
            if item is None:
                hi = mid - 1
            else:
                best, lo = item, mid + 1
    if best.retained and any(t.evidence for t in turns[-best.retained:]):
        with_evidence = candidate(best.retained, True)
        if with_evidence is not None:
            best = with_evidence
    return best


class ConversationSession:
    """Main/UI thread owns mutations; generation workers receive immutable snapshots."""
    def __init__(self):
        self.turns: list[ConversationTurn] = []
        self.epoch = 0
        self.attempt = 0
        self.pending: TurnContext | None = None
        self.evicted = 0
        self.last_usage: tuple[int, int, int] | None = None
        self.context_size = CONTEXT_SIZE

    def begin(self) -> TurnContext:
        self.attempt += 1
        self.pending = TurnContext(tuple(self.turns), self.attempt, self.epoch, self.context_size)
        return self.pending

    def commit(self, context: TurnContext, user: str, assistant: str, *,
               finish: str, evidence: tuple[SourceSnapshot, ...] = (),
               usage: tuple[int, int, int] | None = None) -> bool:
        if self.pending is not context or context.epoch != self.epoch:
            return False
        self.pending = None
        if finish != "stop" or not assistant.strip():
            return False
        turn = ConversationTurn(user, assistant, evidence)
        self.turns.append(turn)
        while len(self.turns) > MAX_TURNS or sum(t.byte_size() for t in self.turns) > MAX_BYTES:
            self.turns.pop(0)
            self.evicted += 1
        self.last_usage = usage
        return True

    def discard(self, context: TurnContext) -> None:
        if self.pending is context:
            self.pending = None

    def reset(self) -> None:
        self.turns.clear()
        self.pending = None
        self.epoch += 1
        self.attempt = self.evicted = 0
        self.last_usage = None

    def status(self) -> str:
        details = f"RAM only; {len(self.turns)} stored turns; {self.evicted} evicted"
        if self.last_usage is not None:
            tokens, retained, omitted = self.last_usage
            details += (f"; last input {tokens}/{self.context_size} tokens"
                        f"; {retained} history turns included, {omitted} omitted")
        return details
