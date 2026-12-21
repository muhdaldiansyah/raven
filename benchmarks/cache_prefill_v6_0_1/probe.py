"""Matched V6 foreground cases with Kapitsa's own request_finished counters."""

import json
import subprocess
import sys
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

from benchmarks.adaptive_routing_v6 import run
from benchmarks.adaptive_routing_v6.report import reduce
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


# Separate development controls. Keep the locked panel unchanged.
VARIANTS = {
    "read": ["Read pin.txt and show its contents verbatim without any explanation."],
    "inspect": ["Baca status.txt dan tampilkan teksnya saja, tanpa komentar."],
    "create": ["Write the two words Good morning into greeting.txt."],
    "receipt": [
        "Execute python3 probe.py and show its output.",
        "Tampilkan output sebelumnya.",
    ],
    "follow": [
        "Open pin.txt and tell me its contents verbatim.",
        "Put that text in saved.txt using write_file.",
    ],
}


def profile(mode):
    if mode == "stable":
        return patch.object(routing.Route, "tools", stable)
    if mode == "narrow":
        select = routing.select

        def narrow(prompt, agent, context=None):
            route = select(prompt, agent, context)
            if route.names and route.reason in {
                "inspection",
                "analysis",
                "execution",
                "mutation",
            }:
                return replace(
                    route, names=route.names - {"list_files", "search_files"}
                )
            return route

        return patch.object(routing, "select", narrow)
    return nullcontext()


def counters(observer, start, row):
    calls = [c for t in row["turns"] for c in t["calls"]]
    for _ in range(100):
        events = observer.since(start)
        if len(events) >= len(calls):
            break
        sleep(0.01)
    if len(events) != len(calls) or any(
        event["prompt_tokens"] != call["input"] for event, call in zip(events, calls)
    ):
        raise ValueError(f"Unmatched engine events for {row['key']}")
    for event, call in zip(events, calls):
        event["schemas"] = len(call["schemas"])
    return events


def measure(manager, observer, mode, key):
    case = list(CASES[key])
    if mode in ("variant", "narrow") and key in VARIANTS:
        case[3] = VARIANTS[key]
    with TemporaryDirectory() as folder:
        start = monotonic()
        row = run.trial(manager, "D", case, Path(folder))
        events = counters(observer, start, row)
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
    from benchmarks.model_evaluation_v1.probe import Health

    if not __debug__ or run._load_model_settings() != run.ModelSettings(
        "Qwen3.5-4B-Q4_K_M.gguf"
    ):
        raise SystemExit("Expect assertions and the default model")
    for name in ("kapitsa", "llama-server"):
        if (
            subprocess.run(
                ["pgrep", "-x", name], check=False, capture_output=True
            ).returncode
            != 1
        ):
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
                    assert mode in ("normal", "stable", "reverse", "variant", "narrow")
                    order = ORDER
                    if mode == "reverse":
                        order = ["chat1", "inspect", "read", "create", "follow"]
                    elif mode in ("variant", "narrow"):
                        order = [
                            "chat1",
                            "read",
                            "inspect",
                            "create",
                            "chat2",
                            "receipt",
                            "follow",
                        ]
                    with profile(mode):
                        for key in order:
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
