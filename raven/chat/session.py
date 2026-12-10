"""Bounded, model-independent, RAM-only conversation state."""
from dataclasses import dataclass
import json
import re
from typing import Callable

MAX_TURNS = 64
MAX_BYTES = 256 * 1024
CONTEXT_SIZE = 8192
CONTEXT_MARGIN = 256


def neutralize(text: str) -> str:
    # Preserve prose/code/newlines; prevent common template delimiter injection.
    text = text.replace("<|", "< |").replace("|>", "| >")
    return re.sub(r"(?i)<(/?(?:tool_call|tool_response|think|s)\b)|\[(\/?INST)\]",
                  lambda m: "< " + m[1] if m[1] is not None else "[ " + m[2], text)


@dataclass(frozen=True)
class ConversationTurn:
    user: str
    assistant: str

    def messages(self) -> list[dict]:
        return [{"role": "user", "content": neutralize(self.user)},
                {"role": "assistant", "content": neutralize(self.assistant)}]

    def byte_size(self) -> int:
        return len(json.dumps([self.user, self.assistant], ensure_ascii=False).encode("utf-8"))


@dataclass(frozen=True)
class TurnContext:
    turns: tuple[ConversationTurn, ...]
    attempt: int
    epoch: int
    context_size: int = CONTEXT_SIZE


@dataclass(frozen=True)
class FittedContext:
    payload: dict
    tokens: int
    retained: int
    omitted: int


class ContextOverflow(ValueError):
    pass


def fit_context(payload: dict, context: TurnContext, count: Callable[[dict], int],
                max_tokens: int, request_bytes: int) -> FittedContext:
    """Choose a chronological suffix of complete turns; never truncate user text."""
    turns = context.turns
    limit = context.context_size - max_tokens - CONTEXT_MARGIN

    def candidate(n: int) -> FittedContext | None:
        selected = turns[len(turns) - n:]
        original = payload["messages"]
        messages = [original[0]]
        for turn in selected:
            messages.extend(turn.messages())
        messages.extend(original[1:])
        result = dict(payload, messages=messages)
        if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")) > request_bytes:
            return None
        tokens = count(result)
        if type(tokens) is not int or tokens < 0:
            raise ContextOverflow("Invalid model token count")
        if tokens > limit:
            return None
        return FittedContext(result, tokens, n, len(turns) - n)

    best = candidate(len(turns))
    if best is None:
        best = candidate(0)
        if best is None:
            raise ContextOverflow("Current request and reserved output exceed the model context size")
        lo, hi = 1, len(turns) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            item = candidate(mid)
            if item is None:
                hi = mid - 1
            else:
                best, lo = item, mid + 1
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
               finish: str, usage: tuple[int, int, int] | None = None) -> bool:
        if self.pending is not context or context.epoch != self.epoch:
            return False
        self.pending = None
        if finish != "stop" or not assistant.strip():
            return False
        turn = ConversationTurn(user, assistant)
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
