"""Raven workload execution primitives; the caller owns admission and server safety.

There is intentionally no command-line entry point: a guarded orchestrator must
establish isolation, enforce the resource limits, and own the server lifetime.
"""
import hashlib
import json
from pathlib import Path
from time import monotonic

from raven.runtime import run

HERE = Path(__file__).resolve().parent
WORKLOAD = HERE / "workload.json"


def load_workload(expected_sha256: str) -> dict:
    raw = WORKLOAD.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("Frozen workload hash mismatch")
    workload = json.loads(raw)
    if len(workload["prompts"]) != 16 or len({p["id"] for p in workload["prompts"]}) != 16:
        raise ValueError("Invalid workload identities")
    return workload


def execute(model, workload: dict, output: Path, *, identity: str, check_guard, allow_cached=False, clock=monotonic):
    """Execute one frozen session through Raven, persisting each result.

    check_guard must raise on a stop, before and after each request. The caller
    must separately monitor and terminate its server concurrently during calls.
    output is new and exclusively created, never overwritten.
    """
    if workload["max_output_tokens"] != 192:
        raise ValueError("Unexpected output budget")
    with output.open("x", encoding="utf-8") as stream:
        for prompt in workload["prompts"]:
            check_guard()
            start = clock()
            first = None
            fragments = []

            def on_text(fragment):
                nonlocal first
                check_guard()
                if fragment and first is None:
                    first = clock() - start
                fragments.append(fragment)

            try:
                result = run(model, prompt["prompt"], chat_tokens=workload["max_output_tokens"],
                             on_text=on_text, chat=(identity, "external"))
            except Exception as exc:
                stream.write(json.dumps({"id": prompt["id"], "error": str(exc),
                                         "elapsed_seconds": clock() - start,
                                         "first_content_seconds": first,
                                         "streamed_text": "".join(fragments)}, ensure_ascii=False) + "\n")
                stream.flush()
                raise
            elapsed = clock() - start
            row = {"id": prompt["id"], "result": result, "elapsed_seconds": elapsed,
                   "first_content_seconds": first, "streamed_text": "".join(fragments)}
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            check_guard()
            if (result["status"] not in ("answered", "truncated") or (not allow_cached and result["usage"]["cached_tokens"] != 0)
                    or result["output"] != row["streamed_text"]):
                break
    return output
