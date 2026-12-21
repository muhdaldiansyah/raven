"""Matched V6 foreground cases with Kapitsa's own request_finished counters."""

import json
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

from benchmarks.adaptive_routing_v6 import run
from benchmarks.adaptive_routing_v6.report import reduce
from benchmarks.model_evaluation_v1.probe import Health
from raven.agent import routing
from tests.acceptance import KapitsaObserver

CASES = {case[1]: case for case in run.cases() if case[0] == "new"}
ORDER = ["chat1", "create", "read", "inspect", "chat2", "receipt", "follow"]


def stable(route, agent):
    # Diagnostic counterfactual on synthetic fixtures only. The original
    # dispatch scope and V6 trial authorization remain in force.
    if route.names:
        return agent.prompt_for(
            frozenset(
                (
                    "read_file",
                    "list_files",
                    "search_files",
                    "edit_file",
                    "write_file",
                    "run_command",
                )
            )
        )
    return None


def measure(manager, observer, mode, key):
    with TemporaryDirectory() as folder:
        start = monotonic()
        row = run.trial(manager, "D", CASES[key], Path(folder))
        calls = [c for t in row["turns"] for c in t["calls"]]
        for _ in range(100):
            events = observer.since(start)
            if len(events) >= len(calls):
                break
            sleep(0.01)
        assert len(events) == len(calls) and calls, (key, len(events), len(calls))
        for event, call in zip(events, calls):
            assert event["prompt_tokens"] == call["input"], (event, call["input"])
            event["schemas"] = len(call["schemas"])
        score = reduce(row)
        assert not score["unexpected_success"]
        print(
            json.dumps(
                {
                    "mode": mode,
                    "key": key,
                    "passed": score["passed"],
                    "seconds": score["seconds"],
                    "events": events,
                    "first_ms": [
                        round(t["calls"][0]["first"] * 1000, 2)
                        for t in row["turns"]
                        if t["calls"]
                    ],
                }
            ),
            flush=True,
        )


def main(modes):
    if not __debug__ or run._load_model_settings() != run.ModelSettings(
        "Qwen3.5-4B-Q4_K_M.gguf"
    ):
        raise SystemExit("Expect assertions and the default model")
    for name in ("kapitsa", "llama-server"):
        if subprocess.run(["pgrep", "-x", name], check=False, capture_output=True).returncode != 1:
            raise SystemExit("Close other servers first")
    health = Health()
    try:
        with run.managed_models(
            session=run.ConversationSession(), max_tokens=1024
        ) as manager:
            manager.confirm_idle()
            port, alias, child, _ = manager.runtime
            assert (
                manager.identity == run.KAPITSA_IDENTITY
                and manager.session.context_size == 32768
            )
            health.child = child.pid
            observer = KapitsaObserver(Path.cwd())
            with run.monitor():
                sleep(0.4)
                run._stream_completion(
                    port,
                    alias,
                    run.normal_payload(alias, "", "Answer OK.", 8, cache_prompt=True),
                )
                sleep(0.2)
                assert observer.requests, "Missing engine events"
                for mode in modes:
                    assert mode in ("normal", "stable", "reverse")
                    with (
                        patch.object(routing.Route, "tools", stable)
                        if mode == "stable"
                        else nullcontext()
                    ):
                        for key in (
                            ORDER
                            if mode != "reverse"
                            else ["chat1", "inspect", "read", "create", "follow"]
                        ):
                            health.check()
                            measure(manager, observer, mode, key)
                assert not run.telemetry.current.drops
            health.child = None
    finally:
        health.close()
        print(
            json.dumps(
                {
                    "thermal": max(r["thermal"] for r in health.history),
                    "pressure": max(r["pressure"] for r in health.history),
                    "swapouts": health.history[-1]["swapout_pages"]
                    - health.history[0]["swapout_pages"],
                }
            ),
            file=sys.stderr,
        )


if __name__ == "__main__":
    main(sys.argv[1:] or ["normal", "reverse", "stable"])
