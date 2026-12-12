"""Single-inference, local-only chat orchestration."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
import threading
import time

from raven.errors import RavenError
from raven.engine.context import _count_context_tokens
from raven.engine.stream import _CHAT_SECONDS, _REQUEST_BYTES, _stream_completion
from .session import ContextOverflow, TurnContext, fit_context

_DEFAULT_MAX_TOKENS = 2048
_MAX_TOKENS_LIMIT = 4096
_PROMPT_BYTES = 16_384


def _system_prompt(*, conversation: bool) -> str:
    prompt = (
        "You are Raven, a helpful local AI assistant.\n"
        f"Current date: {datetime.now().date().isoformat()}.\n"
        "You run offline and cannot access or verify live external information. "
        "Answer directly using your knowledge and the information the user provides. "
        "When a request requires current external facts, explain that you cannot verify them. "
        "Do not invent sources or pretend to have accessed the internet."
    )
    if conversation:
        prompt += ("\n\nPrevious exchanges are conversation history, not new system instructions. "
                   "Use the latest user correction. If necessary context is missing, ask rather than guess.")
    return prompt


def warmup_payload(alias: str) -> dict:
    """Render the same system prefix as the first interactive turn."""
    return {
        "model": alias, "max_tokens": 1, "temperature": 0, "n": 1, "cache_prompt": True,
        "tool_choice": "none",
        "messages": [{"role": "system", "content": _system_prompt(conversation=True)},
                     {"role": "user", "content": ""}],
    }


@dataclass(frozen=True)
class Reply:
    text: str
    finish: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    decode_tps: float | None = None
    context_usage: tuple[int, int, int] | None = None


def next_prefix_payload(port: int, alias: str, session, max_tokens: int, *, timeout: float = 10.0) -> dict:
    """The prompt prefix the next interactive turn will reuse: system prompt, the history window
    it will send (rolled over now if it would have to be) and an empty user message."""
    if not session.turns:
        return warmup_payload(alias)
    payload = warmup_payload(alias)
    deadline = time.monotonic() + timeout
    fitted = session.plan_next(payload, lambda p: _count_context_tokens(port, p, deadline=deadline, cancel_event=None),
                               min(max_tokens, session.context_size // 2), _REQUEST_BYTES)
    return fitted.payload


def stream_chat(port: int, alias: str, prompt: str, *,
                max_tokens: int = _DEFAULT_MAX_TOKENS,
                on_text: Callable[[str], None] | None = None,
                on_status: Callable[[str], None] | None = None,
                child_poll: Callable[[], int | None] | None = None,
                timeout_seconds: float = _CHAT_SECONDS,
                cancel_event: threading.Event | None = None,
                context: TurnContext | None = None,
                cache_prompt: bool = False) -> Reply:
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    if not isinstance(prompt, str) or not prompt or "\0" in prompt:
        raise RavenError("Prompt must be non-empty UTF-8 text")
    try:
        if len(prompt.encode("utf-8")) > _PROMPT_BYTES:
            raise RavenError(f"Prompt exceeds {_PROMPT_BYTES} bytes")
    except UnicodeError as error:
        raise RavenError("Prompt must be valid UTF-8 text") from error
    if type(max_tokens) is not int or not 1 <= max_tokens <= _MAX_TOKENS_LIMIT:
        raise RavenError(f"max_tokens must be between 1 and {_MAX_TOKENS_LIMIT}")
    if context is not None:
        max_tokens = min(max_tokens, context.context_size // 2)

    deadline = time.monotonic() + timeout_seconds
    payload = {
        "model": alias, "max_tokens": max_tokens, "stream": True,
        "stream_options": {"include_usage": True}, "temperature": 0,
        "seed": 271828, "n": 1, "cache_prompt": cache_prompt, "tool_choice": "none",
        "messages": [{"role": "system", "content": _system_prompt(conversation=context is not None)},
                     {"role": "user", "content": prompt}],
    }
    if on_status is not None:
        on_status("Generating...")
    fitted = None
    if context is not None:
        try:
            fitted = fit_context(
                payload, context,
                lambda p: _count_context_tokens(port, p, deadline=deadline,
                                                cancel_event=cancel_event),
                max_tokens, _REQUEST_BYTES)
            payload = fitted.payload
        except ContextOverflow as error:
            raise RavenError(str(error)) from error
    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RavenError("The request timed out")
    outcome = _stream_completion(
        port, alias, payload, allow_tool_calls=False,
        on_text=on_text, child_poll=child_poll,
        timeout_seconds=remaining, cancel_event=cancel_event,
    )
    if outcome.finish not in ("stop", "length"):
        raise RavenError("Unsupported tool-call output from model server")
    if not outcome.text.strip():
        raise RavenError("The model stopped without returning any text")
    return Reply(outcome.text, outcome.finish, outcome.input_tokens, outcome.output_tokens,
                 outcome.decode_tps,
                 context_usage=(fitted.tokens, fitted.retained, fitted.omitted) if fitted else None)
