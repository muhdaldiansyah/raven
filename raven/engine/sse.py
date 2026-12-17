"""Bounded server-sent event parsing and tool-call delta validation."""
import json
import math

from raven.errors import RavenError
from .control import _REPLY_BYTES

_STREAM_BYTES = 1_048_576
_TOOL_STREAM_BYTES = 8_388_608
_TOOL_ARGS_BYTES = 65_536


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
        slot = slots.setdefault(idx, {"id": "", "type": "", "name": "", "arguments": ""})
        if len(slots) > 1 or idx != 0:
            raise RavenError("Unsupported multiple tool calls from model server")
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
