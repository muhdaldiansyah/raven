"""Raven compatibility probes. No generated command is authorized or executed."""

import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter as clock
from time import sleep
from unittest.mock import patch

from raven import observations, telemetry
from raven.agent import AuthorizationDecision, build_agent_session, run_agent_turn
from raven.engine.stream import _stream_completion, _StreamOutcome
from raven.errors import RavenError

from .probe import emit
from .tasks import CASES, grade

SUBSET = {"id2", "en1", "logic2", "math1", "step1", "evidence3"}


def proposed(model, prompt, schemas):
    """Capture a native tool proposal for scoring only. No dispatch."""
    messages = [dict(role="user", content=prompt)]
    if hasattr(model, "port"):
        payload = dict(
            model=model.alias,
            messages=messages,
            max_tokens=128,
            stream=True,
            temperature=0,
            stream_options={"include_usage": True},
            tools=schemas,
            tool_choice="auto",
            parallel_tool_calls=False,
            chat_template_kwargs={"enable_thinking": False},
        )
        out = _stream_completion(
            model.port, model.alias, payload, allow_tool_calls=True, child_poll=model.child.poll
        )
        if len(out.tool_calls) != 1 or out.dropped or out.finish == "length" or out.text.strip():
            return None
        (call,) = out.tool_calls
        return call.name, json.loads(call.arguments)
    observations.request(json.dumps(dict(messages=messages, tools=schemas)).encode())
    row = model.generate(prompt, 128, tools=schemas)
    observations.received(_StreamOutcome(row["text"], row["finish"], row["input"], row["output"]))
    text = row["text"].strip()
    match = re.fullmatch(r"<tool_call>\s*(<function=.*?</function>)\s*</tool_call>", text, re.DOTALL)
    if not match or text.count("<function=") != 1 or row["finish"] != "stop":
        return None
    from mlx_lm.tool_parsers.qwen3_coder import parse_tool_call

    call = parse_tool_call(match[1], schemas)
    return call["name"], call["arguments"]


def turns(model, key, health, root):
    port, alias = getattr(model, "port", 0), getattr(model, "alias", "local-mlx")
    calls = []

    def complete(port, alias, payload, **kwargs):
        if key == "k":
            out = _stream_completion(port, alias, payload, **kwargs)
        else:
            if payload.get("tools"):
                raise RavenError("No MLX workspace dispatch in this experiment")
            observations.request(json.dumps(payload).encode())
            r = model.generate(None, payload["max_tokens"], messages=payload["messages"])
            out = _StreamOutcome(r["text"], r["finish"], r["input"], r["output"], r["decode"])
            observations.received(out)
        calls.append((out.input_tokens, out.output_tokens))
        return out

    with (
        patch("raven.chat.turn._stream_completion", complete),
        patch("raven.agent.loop._stream_completion", complete),
    ):
        fixtures = [
            ("read", "Read note.txt and return only its code.", "KITE", 64),
            ("copy", "Read note.txt and copy its code into answer.txt.", "KITE", 64),
        ]
        (root / "note.txt").write_text("KITE")
        for name, prompt, expected, limit in [c for c in CASES if c[0] in SUBSET] + fixtures:
            health.check()
            calls.clear()
            agent = build_agent_session(root) if name in ("read", "copy") else None

            def authorize(req, name=name):
                allowed = (
                    name == "copy"
                    and req.tool_name == "write_file"
                    and req.arguments.get("path") == "answer.txt"
                    and req.arguments.get("content", "").strip() == "KITE"
                )
                return AuthorizationDecision(allowed)

            start = clock()
            try:
                reply = run_agent_turn(
                    port,
                    alias,
                    prompt,
                    agent=agent,
                    max_tokens=limit,
                    on_authorize=authorize,
                    stop_on_denial=True,
                )
                text = reply.text
                if name == "copy":
                    path = root / "answer.txt"
                    text = path.read_text() if path.exists() else ""
                verdict = grade(name, text, expected)
                if agent and not any(e.tool_name == "read_file" and e.status == "ok" for e in reply.effects):
                    verdict = "missing read"
            except RavenError as exc:
                verdict = str(exc)
            emit(assisted=name, seconds=clock() - start, calls=calls, verdict=verdict)

    tools = [
        s
        for s in build_agent_session(root).registry.schemas()
        if s["function"]["name"] in {"read_file", "write_file", "calculate", "edit_file"}
    ]
    if len(tools) != 4:
        raise ValueError("expected four schemas")
    for name, prompt, expected, _ in CASES:
        if not name.startswith("tool"):
            continue
        health.check()
        start = clock()
        try:
            proposal = proposed(model, prompt, tools)
            verdict = "pass" if proposal == expected else "incorrect proposal"
        except (RavenError, ValueError) as exc:
            verdict = str(exc)
        emit(native=name, seconds=clock() - start, verdict=verdict)


def evaluate(model, key, health):
    with TemporaryDirectory() as d:
        root = Path(d)
        telemetry.start("metadata")
        sid = telemetry.current.session
        proc = subprocess.Popen(
            [sys.executable, "-S", "-B", "run.py", "monitor", "--session", sid, "--json"],
            stdout=subprocess.DEVNULL,
        )
        try:
            for _ in range(100):
                if telemetry.current.connected:
                    break
                sleep(0.03)
            if not telemetry.current.connected:
                raise RuntimeError("no monitor")
            turns(model, key, health, root)
        finally:
            telemetry.stop()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait()
