"""Local-only comparison. Use a clean checkout at the chosen production revision."""

import json
import os
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter as clock
from unittest.mock import patch

from benchmarks.intelligence_attribution_v1_1.fresh import FRESH as TRANSFER
from benchmarks.intelligence_attribution_v1_1.run import monitor
from benchmarks.model_evaluation_v1.tasks import CASES, question
from raven import observations as obs
from raven import telemetry
from raven.agent import AuthorizationDecision, conversation_agent, loop
from raven.chat.context_projection import normal_payload
from raven.chat.session import ConversationSession
from raven.chat.turn import _system_prompt
from raven.engine.control import request_fields
from raven.engine.server import KAPITSA_IDENTITY
from raven.engine.stream import _stream_completion
from raven.errors import RavenError
from raven.models.manager import managed_models
from raven.models.registry import ModelSettings, _load_model_settings
from raven.tui.foreground import Foreground

from .panel import FILES, FRESH


def cases():
    for panel, items in [("history", CASES), ("transfer", TRANSFER)]:
        for key, prompt, oracle, cap in items:
            kind = (
                "json"
                if key.startswith("tool")
                else "code"
                if key.startswith(("code", "debug", "xor"))
                else "numeric"
                if key.startswith(("math", "arith"))
                else "text"
            )
            yield panel, key, kind, [question(key, prompt)], oracle, cap
    for case in FRESH:
        yield "new", *case


def allowed(key, index):
    return {
        ("create", 0): "write_file",
        ("read", 0): "read_file",
        ("inspect", 0): "read_file",
        ("follow", 0): "read_file",
        ("follow", 1): "write_file",
        ("receipt", 0): "run_command",
    }.get((key, index))


def trial(manager, arm, case, root):
    panel, key, kind, prompts, oracle, cap = case
    manager.session.reset()
    port, alias, child, _ = manager.runtime
    for name, data in FILES.items():
        (root / name).write_text(data)
    agent = conversation_agent(root)
    history = []
    rows = []

    def turn(idx, prompt):
        calls, events, decisions = [], [], []
        pos = agent.ledger.position()
        request, received, emit, route = obs.request, obs.received, obs.emit, loop.emit

        def audit(body):
            payload = json.loads(body)
            assert (
                payload["temperature"] == 0 and payload["seed"] == 271828 and payload["max_tokens"] == cap
            )
            assert payload["chat_template_kwargs"]["enable_thinking"] is False
            msgs = payload["messages"]
            calls.append(
                {
                    "schemas": [t["function"]["name"] for t in payload.get("tools", [])],
                    "messages": len(msgs),
                    "system_chars": sum(len(m["content"]) for m in msgs if m["role"] == "system"),
                }
            )
            request(body)

        def finish(out):
            calls[-1].update(
                end=clock() - start,
                input=out.input_tokens,
                output=out.output_tokens,
                draft=out.text,
                finish=out.finish,
                proposals=[p.name for p in out.tool_calls + out.dropped],
            )
            received(out)

        def trace(event, *args, **kw):
            if event == "first_chunk":
                calls[-1]["first"] = clock() - start
            emit(event, *args, **kw)

        def note(event, *args, **kw):
            if event in ("route_selected", "numeric_check", "recovery_started", "claim_rejected"):
                events.append((event, kw.get("reason", kw.get("status", ""))))
            route(event, *args, **kw)

        def authorize(req):
            ok = False
            args = req.arguments
            if req.tool_name == allowed(key, idx):
                if req.tool_name == "read_file":
                    ok = args.get("path") == ("status.txt" if key == "inspect" else "pin.txt")
                elif req.tool_name == "write_file":
                    ok = args.get("path") == oracle[0] and args.get("content", "").strip() == oracle[1]
                elif req.tool_name == "run_command":
                    ok = (
                        args.get("command") == "python3 probe.py"
                        and (root / "probe.py").read_text() == FILES["probe.py"]
                    )
            decisions.append([req.tool_name, ok])
            return AuthorizationDecision(ok)

        with ExitStack() as stack:
            for obj, name, method in [
                (obs, "request", audit),
                (obs, "received", finish),
                (obs, "emit", trace),
                (loop, "emit", note),
            ]:
                stack.enter_context(patch.object(obj, name, method))
            start = clock()
            status = ""
            if arm in ("A", "B"):
                payload = normal_payload(
                    alias, _system_prompt(conversation=True), prompt, cap, cache_prompt=True
                )
                payload["messages"][0:1] = ([] if arm == "A" else payload["messages"][:1]) + history
                reply = _stream_completion(
                    port, alias, payload, child_poll=child.poll, on_text=lambda _: None
                )
                history.extend(
                    [{"role": "user", "content": prompt}, {"role": "assistant", "content": reply.text}]
                )
            else:
                job = Foreground(manager, manager.session, agent, prompt, cap, True)
                reply = None
                try:
                    reply = job.generate(
                        port,
                        alias,
                        child,
                        on_text=lambda _: None,
                        on_event=None,
                        on_notice=None,
                        on_authorize=authorize,
                        timeout=manager.profile.turn_seconds,
                    )
                    status = reply.check_outcome
                except RavenError as exc:
                    events.append(("error", str(exc)))
                    status = "error"
                finally:
                    job.finish(reply)
            elapsed = clock() - start
        effects = [(e.tool_name, e.status, e.exit_code) for e in agent.ledger.snapshot(since=pos)]
        return {
            "text": reply.text if reply else "",
            "finish": reply.finish if reply else "",
            "status": status,
            "seconds": elapsed,
            "calls": calls,
            "effects": effects,
            "events": events,
            "decisions": decisions,
        }

    for idx, prompt in enumerate(prompts):
        rows.append(turn(idx, prompt))
    saved = False
    if kind == "write":
        target = root / oracle[0]
        saved = target.is_file() and target.read_text().strip() == oracle[1]
    return {"panel": panel, "key": key, "arm": arm, "turns": rows, "saved": saved}


def selected(arm, case, stack):
    """Focused controls run only after the four principal arms."""
    if arm in "ABCD":
        return True
    from raven.agent import routing

    _, key, _, prompts, _, _ = case
    if arm == "X":
        if len(prompts) != 1 or loop.exact_answer(prompts[0]) is None:
            return False
        stack.enter_context(patch.object(loop, "exact_answer", return_value=None))
    elif arm == "J":
        if not key.startswith("json"):
            return False
        stack.enter_context(
            patch.object(
                routing, "representation", return_value=routing.Route("representation", output="json")
            )
        )
    elif arm == "W":
        if not key.startswith("chat"):
            return False
        stack.enter_context(patch.object(routing, "select", return_value=routing.Route("workspace", None)))
    else:
        raise ValueError(arm)
    return True


def main(path, arms):
    from benchmarks.model_evaluation_v1.probe import Health

    if not __debug__ or _load_model_settings() != ModelSettings("Qwen3.5-4B-Q4_K_M.gguf"):
        raise SystemExit("Expect assertions and default Qwen")
    for name in ["kapitsa", "llama-server"]:
        if subprocess.run(["pgrep", "-x", name], capture_output=True, check=False).returncode != 1:
            raise SystemExit("Close other inference sessions first")
    os.umask(0o077)
    with path.open("x") as log:

        def save(row):
            print(json.dumps(row, ensure_ascii=False), file=log, flush=True)

        h = Health()
        try:
            with managed_models(session=ConversationSession(), max_tokens=1024) as m:
                m.confirm_idle()
                port, alias, child, _ = m.runtime
                assert m.identity == KAPITSA_IDENTITY and m.session.context_size == 32768
                assert not request_fields(port)["chat_template_kwargs"]["enable_thinking"]
                h.child = child.pid
                with monitor():
                    _stream_completion(
                        port, alias, normal_payload(alias, "", "Answer OK.", 8, cache_prompt=True)
                    )
                    for arm in arms:
                        for case in cases():
                            h.check()
                            with ExitStack() as stack:
                                if not selected(arm, case, stack):
                                    continue
                                with TemporaryDirectory() as d:
                                    save(trial(m, arm, case, Path(d)))
                            print(arm, case[0], case[1], flush=True)
                    save({"drops": telemetry.current.drops})
                h.child = None
        finally:
            h.close()
            save({"health": h.history})


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
