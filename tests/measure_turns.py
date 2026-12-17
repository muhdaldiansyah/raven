"""Run from the Raven root with the installed Default model, reasoning and DFlash off.

Measure real foreground turns and isolate fitting with a stub ONLY for generation
in the final long-history probe. No downloads or performance log.
By default all tool calls fail. --allow-calculator permits only local arithmetic.
"""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
from http.client import HTTPConnection
import io
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
import tracemalloc
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
from raven.agent import build_agent_session
from raven.chat.session import ConversationSession
from raven.engine.stream import _StreamOutcome
from raven.models.manager import managed_models
from raven.models.registry import DEFAULT_MODEL, ModelSettings, _load_model_settings
from raven.tui import plain


class Terminal(io.StringIO):
    def isatty(self):
        return True

    def write(self, text):
        if text.strip() and not self.first:
            self.first = perf_counter()
        return super().write(text)


def conversation(manager, agent):
    """Measure submit to first text, next input, and completion of the next prefill."""
    session = manager.session
    terminal = Terminal()
    terminal.first = None
    rows = []
    prompts = iter(["Remember the code LIME. Reply only OK.",
                    "What is 6 times 7? Reply only with the number.",
                    "What is the code? Reply only with the code.",
                    "What is 13 plus 18? Reply only with the number.",
                    "Reply with only the word BLUE.",
                    "What is the code? Reply only with the code."])
    request = HTTPConnection.request
    start = None

    def trace(conn, method, url, *args, **kwargs):
        if start and not terminal.first and method == "POST":
            row = rows[-1]
            row["posts"].append(url)
            if url == "/v1/chat/completions":
                payload = json.loads(args[0])
                payload.pop("model")  # random per-launch alias
                row["sha256"] = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        return request(conn, method, url, *args, **kwargs)

    def submit(*args):
        nonlocal start
        if start:
            complete = perf_counter()
            if not terminal.first or len(session.state.turns) != len(rows):
                raise RuntimeError(terminal.getvalue())
            rows[-1].update(first_ms=round((terminal.first - start) * 1000, 2),
                            complete_ms=round((complete - start) * 1000, 2),
                            answer=session.state.turns[-1].assistant, tokens=session.last_usage[0])
        warm = manager.last_warmup
        warm.join(60)
        outcome, timings, _, _ = warm.snapshot()
        if outcome != "done":
            raise RuntimeError("Prefix warmup failed")
        if start:
            rows[-1]["ready_ms"] = round((perf_counter() - start) * 1000, 2)
        prompt = next(prompts, "/exit")
        if prompt != "/exit":
            rows.append(dict(posts=[], warm_tokens=timings.get("prompt_n")))
            terminal.first = None
            start = perf_counter()
        return prompt

    with patch("builtins.input", submit), patch.object(HTTPConnection, "request", trace), \
            patch.object(plain.performance, "record"), redirect_stdout(terminal):
        status = plain._plain_interactive(*manager.runtime, manager=manager, max_tokens=64, agent=agent)
    if status or len(rows) != 6:
        raise RuntimeError(terminal.getvalue())
    return dict(turns=rows, followup_median_ms=median(row["first_ms"] for row in rows[1:]),
                ready_median_ms=median(row["ready_ms"] for row in rows[1:]))


def fitting(manager):
    """Identical conversation, real slot checks, template and tokenizer, no decode."""
    times = []
    session = manager.session
    for _ in range(12):
        session.reset()
        for i in range(100):
            if not session.commit(session.begin(), f"Item {i} " + "blue " * 100, "green " * 100, finish="stop"):
                raise RuntimeError("Failed to seed archive")
        with redirect_stdout(io.StringIO()), patch("raven.chat.turn._stream_completion",
                                                   return_value=_StreamOutcome("OK", "stop")):
            start = perf_counter()
            status = plain._run_turn(*manager.runtime[:3], "Reply only OK.", manager=manager,
                                     session=session, cache_prompt=True, max_tokens=64)
            times.append(round((perf_counter() - start) * 1000, 2))
        if status or len(session.state.turns) != 101:
            raise RuntimeError("Fitting failed")
    return dict(tokens=session.last_usage[0], median_ms=median(times[1:]), samples_ms=times[1:])


def snapshot_cost():
    """Python allocations for reading a large archive, excluding its construction."""
    session = ConversationSession()
    for i in range(4095):
        if not session.commit(session.begin(), f"item {i}", "yes", finish="stop"):
            raise RuntimeError("Failed to seed archive")
    times = []
    for _ in range(101):
        start = perf_counter()
        snapshot = session.compaction_snapshot()
        times.append((perf_counter() - start) * 1e6)
    tracemalloc.start()
    try:
        snapshot = session.compaction_snapshot()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    if len(snapshot.exchanges) != 4095 or snapshot.exchanges[-1].sequence != 4095:
        raise RuntimeError("Invalid snapshot")
    return dict(median_us=round(median(times[1:]), 2), peak_bytes=peak)


def pressure(manager, agent):
    """Real summary and answer. The chat prefix fits, the workspace prefix needs compaction."""
    session = manager.session
    manager.confirm_idle()
    for i in range(100):
        prefix = f"Item {i} " if i else "The project label is KESTREL. Remember it. "
        if not session.commit(session.begin(), prefix + "blue " * 130, "green " * 130, finish="stop"):
            raise RuntimeError("Failed to seed archive")
    original = session.state.turns
    start = perf_counter()
    with redirect_stdout(io.StringIO()) as output:
        status = plain._run_turn(*manager.runtime[:3], "What is the project label? Reply with only that word.",
                                 manager=manager, session=session, agent=agent, max_tokens=4096,
                                 cache_prompt=True, turn_seconds=manager.profile.turn_seconds)
    preserved = session.state.turns[:100] == original
    correct = (not status and preserved and len(session.state.turns) == 101 and session.state.covered_end > 0
               and output.getvalue().strip() == "KESTREL" and session.pending is None
               and manager._operations.active is None)
    print(json.dumps(dict(seconds=round(perf_counter() - start, 2), preserved=preserved,
                          covered=session.state.covered_end, answer=output.getvalue().strip(), success=correct)))
    if not correct:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pressure", action="store_true", help="Run only the long compaction probe.")
    mode.add_argument("--chat-only", action="store_true", help="Measure chat in a fresh server without other probes.")
    mode.add_argument("--allow-calculator", action="store_true",
                      help="Allow the workspace arithmetic prompt to use only the built-in calculator.")
    args = parser.parse_args()
    if _load_model_settings() != ModelSettings(DEFAULT_MODEL):
        raise SystemExit("Requires Default with reasoning and DFlash off. Selection left unchanged.")
    session = ConversationSession()
    if args.chat_only:
        with managed_models(session=session, max_tokens=64) as manager:
            print(json.dumps(dict(chat=conversation(manager, None))))
        return
    agent = build_agent_session(Path.cwd())
    if args.pressure:
        with managed_models(session=session, max_tokens=4096) as manager, \
                patch.object(agent.registry, "dispatch", side_effect=AssertionError("Unexpected tool request")):
            pressure(manager, agent)
        return
    dispatch = agent.registry.dispatch

    def guarded_dispatch(name, *args_, **kwargs):
        if not args.allow_calculator or name != "calculate":
            raise AssertionError(f"Unexpected tool request: {name}")
        return dispatch(name, *args_, **kwargs)

    print(json.dumps(dict(snapshot=snapshot_cost())), flush=True)
    with managed_models(session=session, max_tokens=64) as manager:
        print(manager.profile.name, file=sys.stderr)
        print(json.dumps(dict(chat=conversation(manager, None))), flush=True)
        session.reset()
        manager.warm()
        with patch.object(agent.registry, "dispatch", side_effect=guarded_dispatch):
            print(json.dumps(dict(workspace=conversation(manager, agent))), flush=True)
        print(json.dumps(dict(fitting=fitting(manager))), flush=True)


if __name__ == "__main__":
    main()
