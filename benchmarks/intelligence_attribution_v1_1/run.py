"""Single-server foreground ablations. Raw results are private and never overwritten."""

import json
import os
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter as clock
from time import sleep
from types import SimpleNamespace
from unittest.mock import patch

from benchmarks.model_evaluation_v1.tasks import CASES, question
from raven import observations, telemetry
from raven.agent import AuthorizationDecision, conversation_agent, loop
from raven.agent.tools import AgentSession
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

from .fresh import FRESH


class Withheld(Exception):
    """No further generation at a production repair boundary."""


@contextmanager
def switches(arm, events):
    original = loop.emit

    def observe(event, *args, **kw):
        original(event, *args, **kw)
        if event in (
            "numeric_check",
            "claim_rejected",
            "recovery_started",
            "route_selected",
        ):
            events.append([event, kw.get("reason", kw.get("status", ""))])
        if event == "recovery_started" and arm in ("C", "D"):
            raise Withheld

    with ExitStack() as stack:
        stack.enter_context(patch.object(loop, "emit", observe))
        if arm == "C":
            stack.enter_context(
                patch.object(
                    loop,
                    "verify_answer",
                    return_value=SimpleNamespace(status="off", issues=()),
                )
            )
            stack.enter_context(
                patch.object(loop.execution, "unsupported", return_value=False)
            )
            stack.enter_context(
                patch.object(loop._ToolTurn, "final_evidence", return_value=("", ""))
            )
        if arm == "no-notes":
            original_prompt = AgentSession.prompt
            stack.enter_context(
                patch.object(
                    AgentSession,
                    "prompt",
                    property(
                        lambda agent: replace(
                            original_prompt.fget(agent), instructions=""
                        )
                    ),
                )
            )
        if arm == "no-exact":
            stack.enter_context(patch.object(loop, "exact_answer", return_value=None))
        yield


def measure(manager, arm, prompt, limit, folder):
    manager.session.reset()
    port, alias, child, _ = manager.runtime
    agent = conversation_agent(folder)
    calls, events, visible = [], [], []
    send, receive = observations.emit, observations.received

    def trace(event, *args, **kw):
        if event == "first_chunk":
            calls[-1]["first"] = clock() - start
        send(event, *args, **kw)

    def received(out):
        calls[-1].update(
            input=out.input_tokens,
            output=out.output_tokens,
            finish=out.finish,
            proposals=[(c.name, c.arguments) for c in out.tool_calls + out.dropped],
            draft=out.text,
            end=clock() - start,
        )
        receive(out)

    def stream(p, name, payload, **kw):
        if (payload["temperature"], payload["seed"], payload["max_tokens"]) != (
            0,
            271828,
            limit,
        ):
            raise ValueError("unexpected sampling or token limit")
        calls.append({})
        return _stream_completion(p, name, payload, **kw)

    def display(text):
        if text and not visible:
            visible.append(clock() - start)

    text, check, finish = "", "", ""
    with (
        switches(arm, events),
        patch.object(observations, "emit", trace),
        patch.object(observations, "received", received),
        patch.object(loop, "_stream_completion", stream),
        patch("raven.chat.turn._stream_completion", stream),
    ):
        start = clock()
        if arm in ("A", "B", "instructions"):
            system = _system_prompt(conversation=True)
            if arm == "instructions":
                system += agent.prompt.instructions
            payload = normal_payload(alias, system, prompt, limit, cache_prompt=True)
            if arm == "A":
                payload["messages"].pop(0)
            result = stream(
                port, alias, payload, child_poll=child.poll, on_text=display
            )
            text, finish = result.text, result.finish
        else:
            job = Foreground(manager, manager.session, agent, prompt, limit, True)
            if job.agent is None:
                raise RuntimeError("runtime without native tools")
            reply = None
            try:
                reply = job.generate(
                    port,
                    alias,
                    child,
                    on_text=display,
                    on_event=None,
                    on_notice=None,
                    on_authorize=lambda _: AuthorizationDecision(False),
                    timeout=manager.profile.turn_seconds,
                )
                text, check, finish = reply.text, reply.check_outcome, reply.finish
            except Withheld:
                check = "withheld"
            except RavenError as error:
                check = "error"
                events.append(["error", str(error)])
            finally:
                job.finish(None if arm in ("C", "D", "E") else reply)
        seconds = clock() - start
    effects = [(e.tool_name, e.status) for e in agent.ledger.snapshot(since=0)]
    return {
        "arm": arm,
        "limit": limit,
        "text": text,
        "status": check,
        "finish": finish,
        "seconds": seconds,
        "visible": next(iter(visible), None),
        "calls": calls,
        "events": events,
        "effects": effects,
    }


@contextmanager
def monitor():
    telemetry.start("metadata")
    try:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-S",
                "-B",
                "run.py",
                "monitor",
                "--session",
                telemetry.current.session,
                "--json",
            ],
            stdout=subprocess.DEVNULL,
        )
        try:
            for _ in range(150):
                if telemetry.current.connected:
                    break
                sleep(0.025)
            else:
                raise RuntimeError("monitor did not connect")
            yield
        finally:
            telemetry.stop()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait()
    finally:
        telemetry.stop()


def plan():
    for panel, cases, arms in [("history", CASES, "ABCDEF"), ("transfer", FRESH, "AF")]:
        for arm in arms:
            for key, prompt, _, cap in cases:
                yield panel, arm, key, question(key, prompt), cap
    for cap in (2048, 4096):
        for arm in "AF":
            key, prompt, _, _ = next(c for c in CASES if c[0] == "xor")
            yield "budget", arm, key, question(key, prompt), cap
    for key, prompt, _, cap in CASES + FRESH:
        msg = question(key, prompt)
        if loop.exact_answer(msg) is not None:
            yield "ablate", "no-exact", key, msg, cap
        elif key.startswith(("math", "tool", "arith")):
            yield "ablate", "instructions", key, msg, cap


def targeted():
    # Exploratory follow-up after seeing C. Cross tool instructions with schemas
    # on the historical format regressions and the entire proposal group.
    sample = {
        "id1",
        "en1",
        "logic3",
        "evidence2",
        "code3",
        "debug2",
        "logic5",
        "format1",
        "evidence4",
        "step3",
    }
    for key, prompt, _, cap in CASES + FRESH:
        if key in sample:
            yield "followup", "instructions", key, question(key, prompt), cap
        if (
            key in sample
            or key.startswith(("tool", "math"))
            or key in ("arith3", "arith4")
        ):
            yield "followup", "no-notes", key, question(key, prompt), cap


def main(target, cases):
    from benchmarks.model_evaluation_v1.probe import Health

    if sys.platform != "darwin" or not __debug__:
        raise SystemExit("Use macOS with assertions enabled")
    if _load_model_settings() != ModelSettings("Qwen3.5-4B-Q4_K_M.gguf"):
        raise SystemExit("Expected saved default Qwen settings")
    for name in ("kapitsa", "llama-server"):
        if (
            subprocess.run(
                ["pgrep", "-x", name], stdout=subprocess.DEVNULL, check=False
            ).returncode
            != 1
        ):
            raise SystemExit("Stop other inference first")
    os.umask(0o077)
    with target.open("x") as log:

        def save(**data):
            print(json.dumps(data, ensure_ascii=False), file=log, flush=True)

        health = Health()
        try:
            with managed_models(
                session=ConversationSession(), max_tokens=4096
            ) as manager:
                manager.confirm_idle()
                port, _, child, _ = manager.runtime
                if (
                    manager.identity != KAPITSA_IDENTITY
                    or manager.session.context_size != 32768
                    or request_fields(port)["chat_template_kwargs"]["enable_thinking"]
                ):
                    raise RuntimeError("wrong runtime")
                health.child = child.pid
                save(runtime=str(manager.identity), date=str(date.today()))
                with monitor(), TemporaryDirectory() as root:
                    measure(manager, "A", "Answer only OK.", 8, root)
                    for panel, arm, key, prompt, cap in cases:
                        health.check()
                        row = measure(manager, arm, prompt, cap, root)
                        save(panel=panel, key=key, **row)
                        print(panel, arm, key, cap, flush=True)
                    save(drops=telemetry.current.drops)
                health.child = None
        finally:
            health.close()
            save(health=health.history)


if __name__ == "__main__":
    main(Path(sys.argv[1]), targeted() if sys.argv[2:] == ["--targeted"] else plan())
