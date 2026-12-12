"""Bounded, model-independent, RAM-only conversation state."""
from dataclasses import dataclass
import json
import re
from typing import Callable

MAX_TURNS = 64
MAX_BYTES = 256 * 1024
CONTEXT_SIZE = 8192
CONTEXT_MARGIN = 256
# When the active window must move, restart it from a recent block of whole exchanges no larger
# than this many history tokens (and pairs). Rebuilding the block is the one-off rollover cost;
# until the next rollover the prompt keeps the same start, so the server reuses its prefix.
ROLLOVER_TOKENS = 512
ROLLOVER_TURNS = 16
# After a committed turn the next prompt prefix is prefilled in the background (plan_next). The
# window it prepares leaves room for a next message of this many tokens; a longer message that
# no longer fits rolls the window over on demand, as before.
PREPARE_RESERVE = 256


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
    first: int = 0   # absolute index of turns[0] (exchanges evicted from the store before it)
    start: int = 0   # absolute index of the first exchange in the active window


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
    """Send the active window (stored exchanges from context.start) whole while it fits, so
    the prompt start stays fixed and the server can reuse its prefix. When it no longer fits,
    or the store evicted part of it, roll over once to the longest recent suffix within the
    rollover budget. Never re-include omitted exchanges; never truncate user text.
    FittedContext.omitted counts every stored exchange before the selected start."""
    turns = context.turns
    limit = context.context_size - max_tokens - CONTEXT_MARGIN

    def candidate(n: int, ceiling: int) -> FittedContext | None:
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
        if tokens > ceiling:
            return None
        return FittedContext(result, tokens, n, len(turns) - n)

    active = len(turns) - max(0, context.start - context.first)
    if context.start >= context.first:
        best = candidate(active, limit)
        if best is not None:
            return best
    bare = candidate(0, limit)
    if bare is None:
        raise ContextOverflow("Current request and reserved output exceed the model context size")
    # A block that refills the store or the context would roll over again at once (measured:
    # a 64-pair block churned every turn at ~8 s), so it never exceeds half of either.
    ceiling = min(bare.tokens + ROLLOVER_TOKENS, (bare.tokens + limit) // 2)
    best, lo, hi = bare, 1, min(active, ROLLOVER_TURNS, MAX_TURNS // 2)
    while lo <= hi:
        mid = (lo + hi) // 2
        item = candidate(mid, ceiling)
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
        self.start = 0  # absolute index of the first exchange in the active window
        self.last_usage: tuple[int, int, int] | None = None
        self.context_size = CONTEXT_SIZE

    def begin(self) -> TurnContext:
        self.attempt += 1
        self.pending = TurnContext(tuple(self.turns), self.attempt, self.epoch, self.context_size,
                                   first=self.evicted, start=self.start)
        return self.pending

    def plan_next(self, payload: dict, count: Callable[[dict], int], max_tokens: int,
                  request_bytes: int) -> FittedContext:
        """Fit the window the next request will send, given `payload` with an empty user message.
        If the next request would have to roll over (the store evicted part of the active window,
        or fewer than PREPARE_RESERVE tokens would remain for its message), the rollover is
        published now, so its prefill can run before the user's next request instead of during it.
        Nothing is published if fitting fails."""
        context = TurnContext(tuple(self.turns), self.attempt, self.epoch, self.context_size,
                              first=self.evicted, start=self.start)
        fitted = fit_context(payload, context, count, max_tokens + PREPARE_RESERVE, request_bytes)
        self.start = max(self.start, context.first + fitted.omitted)
        return fitted

    def commit(self, context: TurnContext, user: str, assistant: str, *,
               finish: str, usage: tuple[int, int, int] | None = None) -> bool:
        if self.pending is not context or context.epoch != self.epoch:
            return False
        self.pending = None
        if finish != "stop" or not assistant.strip():
            return False
        if usage is not None:
            # Publish the window start chosen for this request only with a valid commit.
            self.start = max(self.start, context.first + usage[2])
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
        self.attempt = self.evicted = self.start = 0
        self.last_usage = None

    def status(self) -> str:
        details = f"RAM only; {len(self.turns)} stored turns; {self.evicted} evicted"
        if self.last_usage is not None:
            tokens, retained, omitted = self.last_usage
            details += (f"; last input {tokens}/{self.context_size} tokens"
                        f"; {retained} history turns included, {omitted} omitted")
        return details
