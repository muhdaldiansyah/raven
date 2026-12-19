"""Bounded server-sent event parsing and tool-call delta validation."""
import json
import math

from raven.errors import RavenError
from .control import _REPLY_BYTES

_STREAM_BYTES = 1_048_576
_TOOL_STREAM_BYTES = 8_388_608
_TOOL_ARGS_BYTES = 65_536
# A measured decode rate needs this many tokens after the first. Kapitsa can deliver
# several per verify cycle, so shorter streams are dominated by a single cycle.
MIN_DECODE_TOKENS = 16


def _iter_sse_events(response, *, max_bytes: int | None = None):
    limit = _STREAM_BYTES if max_bytes is None else max_bytes
    parts, total = [], 0
    while line := response.readline(min(_REPLY_BYTES, limit - total) + 1):
        total += len(line)
        if len(line) > _REPLY_BYTES or total > limit:
            raise RavenError("The model server stream exceeded the byte limit")
        line = line.rstrip(b"\r\n")
        if not line and parts:
            yield b"\n".join(parts)
            parts.clear()
        elif line.startswith(b"data:"):
            parts.append(line[5:].removeprefix(b" "))


def _update_metrics(chunk: dict, finish: str | None,
                    current: tuple[int | None, int | None, float | None, float | None]):
    in_tok, out_tok, tps, pred_ms = current
    if isinstance(usage := chunk.get("usage"), dict):
        if type(p := usage.get("prompt_tokens")) is int and p >= 0:
            in_tok = p
        if type(c := usage.get("completion_tokens")) is int and c >= 0:
            out_tok = c
    if finish is not None and isinstance(timings := chunk.get("timings"), dict):
        rate = timings.get("predicted_per_second")
        if type(rate) in (int, float) and math.isfinite(rate) and rate > 0:
            tps = float(rate)
        ms = timings.get("predicted_ms")
        if type(ms) in (int, float) and math.isfinite(ms) and ms > 0:
            pred_ms = float(ms)
    return in_tok, out_tok, tps, pred_ms


def measured_decode(output_tokens: int | None, first: float | None,
                    last: float | None) -> tuple[float, float] | None:
    """(tokens per second, decode ms) from the arrival of generated tokens, for runtimes that report no
    decode timing (Kapitsa). The first token ends prefill, so the rate is the remaining tokens over the
    time from the first to the last; None when too few tokens make it meaningless."""
    if output_tokens is None or first is None or last is None or output_tokens - 1 < MIN_DECODE_TOKENS:
        return None
    span = last - first
    return ((output_tokens - 1) / span, span * 1000) if span > 0 else None


def generated(chunk: dict) -> bool:
    """The event carries generated tokens: text, reasoning or tool-call arguments (not a role or usage)."""
    choices = chunk.get("choices")
    delta = choices[0].get("delta") if choices and isinstance(choices[0], dict) else None
    return isinstance(delta, dict) and any(delta.get(k) for k in ("content", "reasoning_content", "tool_calls"))


def _parse_sse_chunk(raw_event: bytes, alias: str, finish: str | None, *,
                     allow_tool_calls: bool = False) -> tuple[str | None, list[dict] | None, str | None, dict]:
    try:
        chunk = json.loads(raw_event.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise RavenError("The model server returned malformed stream JSON") from error
    if not isinstance(chunk, dict):
        raise RavenError("The model server returned an invalid stream event")
    if "error" in chunk:
        raise RavenError("The model server reported an error during generation")
    if chunk.get("model") != alias:
        raise RavenError("The stream did not match the managed model identity")

    choices = chunk.get("choices")
    if not isinstance(choices, list) or len(choices) > 1:
        raise RavenError("The model server returned invalid choices in stream")
    if not choices:
        return None, None, finish, chunk

    choice = choices[0]
    delta = choice.get("delta") if isinstance(choice, dict) else None
    if (finish is not None or not isinstance(delta, dict)
            or choice.get("index", 0) != 0 or delta.get("role") not in (None, "assistant")):
        raise RavenError("The model server returned an invalid stream delta")
    if delta.get("function_call") is not None:
        raise RavenError("Unsupported tool-call output from model server")

    raw_tcs = delta.get("tool_calls")
    reason = choice.get("finish_reason")
    if not allow_tool_calls:
        if reason == "tool_calls" or raw_tcs not in (None, []):
            raise RavenError("Unsupported tool-call output from model server")
        if reason not in (None, "stop", "length"):
            raise RavenError(f"Unsupported finish reason from model server: {reason}")
        tc_deltas = None
    else:
        if reason not in (None, "stop", "length", "tool_calls"):
            raise RavenError(f"Unsupported finish reason from model server: {reason}")
        if raw_tcs is not None:
            if not isinstance(raw_tcs, list) or not all(isinstance(item, dict) for item in raw_tcs):
                raise RavenError("Unsupported tool-call output from model server")
            tc_deltas = raw_tcs or None
        else:
            tc_deltas = None

    content = delta.get("content")
    if content is not None and (not isinstance(content, str) or "\0" in content):
        raise RavenError("The model server returned invalid text content")
    return content, tc_deltas, reason, chunk


def _accumulate_tool_deltas(
    slots: dict[int, dict[str, str]],
    deltas: list[dict],
    args_bytes: int,
) -> int:
    for item in deltas:
        idx = item.get("index")
        if type(idx) is not int or idx < 0:
            raise RavenError("Unsupported tool-call output from model server")
        if idx != 0:
            # One call runs per step. Up to three later calls are kept, bounded, only so the agent
            # loop can hold them as not run until the model proposes them again.
            if 0 not in slots:
                raise RavenError("Unsupported multiple tool calls from model server")
            if idx in slots or len(slots) < 4:
                later = slots.setdefault(idx, {"id": "", "type": "", "name": "", "arguments": ""})
                fn = item.get("function") if isinstance(item.get("function"), dict) else {}
                for field, limit in (("name", 128), ("arguments", 4096)):
                    if isinstance(fn.get(field), str) and "\0" not in fn[field]:
                        later[field] = (later[field] + fn[field])[:limit]
            continue
        slot = slots.setdefault(idx, {"id": "", "type": "", "name": "", "arguments": ""})
        for field in ("id", "type"):
            val = item.get(field)
            if val is not None:
                if not isinstance(val, str) or "\0" in val:
                    raise RavenError("Unsupported tool-call output from model server")
                if len(slot[field]) + len(val) > 256:
                    raise RavenError("Tool-call metadata exceeded byte limit")
                slot[field] += val
        fn = item.get("function")
        if fn is not None:
            if not isinstance(fn, dict):
                raise RavenError("Unsupported tool-call output from model server")
            name = fn.get("name")
            if name is not None:
                if not isinstance(name, str) or "\0" in name:
                    raise RavenError("Unsupported tool-call output from model server")
                if len(slot["name"]) + len(name) > 128:
                    raise RavenError("Tool-call function name exceeded byte limit")
                slot["name"] += name
            args = fn.get("arguments")
            if args is not None:
                if not isinstance(args, str) or "\0" in args:
                    raise RavenError("Unsupported tool-call output from model server")
                try:
                    args_bytes += len(args.encode("utf-8"))
                except UnicodeError as error:
                    raise RavenError("Invalid UTF-8 in tool-call arguments") from error
                if args_bytes > _TOOL_ARGS_BYTES:
                    raise RavenError("Tool-call arguments exceeded byte limit")
                slot["arguments"] += args
    return args_bytes
