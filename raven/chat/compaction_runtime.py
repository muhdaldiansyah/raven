"""Synchronous compaction on the current foreground lease and local server."""
from functools import partial
import inspect
import time

from .compaction import Engine, Generated, Limits, Status, compact
from .context_projection import check_publication, compaction_renderer
from .history import neutralize
from .turn import _request_limits
from raven.engine.context import _count_context_tokens, _count_text_tokens
from raven.engine.sse import _STREAM_BYTES
from raven.engine.stream import _REQUEST_BYTES, _stream_completion
from raven.errors import RavenError, StreamCleanupError


def bind_local_engine(*, port: int, alias: str, model_id: str,
                      runtime_identity: str, reasoning_off: bool,
                      limits: Limits, child_poll=None,
                      tokenizer_response_bytes: int | None = None) -> Engine:
    """Use the same transport policies and counters as foreground fitting."""
    if type(port) is not int or not 1 <= port <= 65535:
        raise RavenError("Invalid managed server port")
    if limits.tokenizer_bytes > _STREAM_BYTES:
        raise RavenError("Tokenizer request policy exceeds existing transport")
    if (limits.request_bytes > _REQUEST_BYTES
            and "request_bytes" not in inspect.signature(_stream_completion).parameters):
        raise RavenError("Extended completion transport is not available")
    if tokenizer_response_bytes is not None:
        if type(tokenizer_response_bytes) is not int or tokenizer_response_bytes <= 0:
            raise RavenError("Invalid tokenizer response policy")
        if "tokenizer_response_bytes" not in inspect.signature(_count_context_tokens).parameters:
            raise RavenError("Extended tokenizer response policy is not available")

    def generate(payload, *, deadline, cancel_event):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RavenError("The request timed out")
        outcome = _stream_completion(
            port, alias, payload, allow_tool_calls=False, on_text=None,
            child_poll=child_poll, timeout_seconds=remaining,
            cancel_event=cancel_event, request_bytes=limits.request_bytes,
        )
        return Generated(outcome.text, outcome.finish, outcome.output_tokens,
                         outcome.tool_calls, outcome.input_tokens,
                         outcome.decode_tps, outcome.predicted_ms)

    return Engine(runtime_identity, alias, model_id, reasoning_off,
                  partial(_count_context_tokens, port, tokenizer_response_bytes=tokenizer_response_bytes),
                  partial(_count_text_tokens, port), generate)


def compact_context(manager, lease, request, *, cache_prompt, required):
    """Return a checked publication or None for a soft failure. Never mutate the session."""
    session = manager.session
    runtime_identity = manager.runtime_identity
    model_id = manager.context_model_id
    if (not manager.owns_foreground(lease) or not runtime_identity or not model_id
            or session.state.runtime_identity != runtime_identity):
        raise RavenError("Conversation is not bound to the active managed runtime")
    snapshot = session.compaction_snapshot()
    capacity = session.context_size
    _, request_bytes, options = _request_limits(capacity)
    limits = Limits(capacity, request_bytes, _STREAM_BYTES)
    port, alias, child, _ = manager.runtime
    settings = manager.running_settings
    engine = bind_local_engine(
        port=port, alias=alias, model_id=model_id, runtime_identity=runtime_identity,
        reasoning_off=settings is not None and settings.reasoning == "off",
        limits=limits, child_poll=child.poll, **options,
    )
    renderer = compaction_renderer(alias, cache_prompt=cache_prompt, neutralize=neutralize)
    cancel = lease.cancel_event
    deadline = time.monotonic() + limits.timeout_seconds
    try:
        result = compact(snapshot, request, renderer, engine, limits, cancel_event=cancel)
    except StreamCleanupError:
        raise  # worker termination uncertain, retain the lease through shutdown
    except BaseException:
        manager.confirm_foreground_idle(lease)
        raise
    manager.confirm_foreground_idle(lease)
    if cancel.is_set() or result.status == Status.CANCELLED:
        raise KeyboardInterrupt
    if result.status != Status.CANDIDATE_READY:
        if required:
            raise RavenError(f"Required context compaction failed ({result.status.value}); history preserved")
        return None
    if result.candidate is None:
        raise RavenError("Compaction returned no candidate; history preserved")

    # Independently re-fit the candidate before publication, outside the owner lock.
    return check_publication(
        snapshot, result.candidate, runtime_identity=runtime_identity, model_id=model_id,
        request=request, alias=alias, cache_prompt=cache_prompt, neutralize=neutralize,
        count=lambda p: engine.count_request(p, deadline=deadline, cancel_event=cancel),
        count_text=lambda t: engine.count_text(t, deadline=deadline, cancel_event=cancel),
        capacity=capacity, request_bytes=request_bytes,
    )
