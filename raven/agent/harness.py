"""Bound tool continuations by model capacity and observed progress."""
from __future__ import annotations

import hashlib
import json
import re

_GUIDANCE_HEADER = re.compile(r"^(?:\[Raven exact results\] [^\n]*\n)?\[Raven next action\]\n[^\n]+")


class StagnationTracker:
    """Detect repeated identical command outputs (even with exit code 0) without false positives."""

    def __init__(self, *, repeat_threshold: int = 3) -> None:
        self._threshold = max(2, repeat_threshold)
        self._last_cmd: str | None = None
        self._last_hash: str | None = None
        self._streak = 0
        self._nudged = False

    def observe_command(self, command: str, output: str) -> str | None:
        """Return None, 'nudge', or 'stop' when a command repeats identical output."""
        norm_cmd = " ".join(command.strip().split())
        digest = hashlib.sha256(output.strip().encode("utf-8", errors="replace")).hexdigest()[:16]
        if norm_cmd == self._last_cmd and digest == self._last_hash:
            self._streak += 1
        else:
            self._last_cmd = norm_cmd
            self._last_hash = digest
            self._streak = 1
            self._nudged = False
            return None

        if self._streak >= self._threshold and not self._nudged:
            self._nudged = True
            return "nudge"
        if self._nudged and self._streak >= self._threshold + 2:
            return "stop"
        return None


def compact_turn_messages(
    messages: list[dict[str, object]],
    *,
    keep_recent_pairs: int = 6,
    max_body_chars: int = 320,
) -> tuple[list[dict[str, object]], int]:
    """Deterministically compact older intra-turn tool-call/result bodies while preserving protocol validity.

    Never mutates system prompt, original conversation history, or the latest `keep_recent_pairs`
    assistant+tool exchanges. The assistant call is `tool_calls`, or its reply text when the runtime
    cannot parse the template's calls. Returns (new_messages, compacted_count).
    """
    results = [i for i in range(1, len(messages))
               if messages[i].get("role") == "tool" and messages[i - 1].get("role") == "assistant"]
    out = list(messages)
    if len(results) <= keep_recent_pairs:
        return out, 0

    # Retain the most recent verification even if newer tool traffic pushed it out of the window.
    latest_verification = next((i for i in reversed(results)
                                if "\nVerification: " in str(messages[i].get("content", ""))
                                and "Source changed: " in str(messages[i].get("content", ""))), None)
    compacted = 0
    for i in results[:len(results) - keep_recent_pairs]:
        assistant, result = messages[i - 1], messages[i]
        call = _compact_file_call(assistant.get("tool_calls"), max_body_chars)
        if call is not None:
            out[i - 1] = dict(assistant, tool_calls=[call])
            compacted += 1
        content = str(result.get("content", ""))
        if i != latest_verification and len(content) > max_body_chars:
            guidance = _GUIDANCE_HEADER.match(content)
            header = guidance[0] if guidance else content[:160].splitlines()[0]
            stub = f"{header}\n[Earlier tool output compacted ("
            if not content.startswith(stub):
                out[i] = dict(result, content=f"{stub}{len(content)} chars); re-read or re-run if needed.]")
                compacted += 1
    return out, compacted


def _compact_file_call(calls, limit):
    if not isinstance(calls, list) or len(calls) != 1 or not isinstance(calls[0], dict):
        return None
    function = calls[0].get("function") or {}
    name = function.get("name")
    raw = str(function.get("arguments", ""))
    if name not in ("write_file", "edit_file") or len(raw) <= limit:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = None
    path = parsed.get("path") if isinstance(parsed, dict) else None
    stub = json.dumps({"path": path if isinstance(path, str) else "", "_compacted_bytes": len(raw)})
    return dict(calls[0], function={"name": name, "arguments": stub})
