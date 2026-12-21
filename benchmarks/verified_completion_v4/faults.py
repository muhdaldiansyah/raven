"""Scripted decisions, real registry, temporary files. No inference server."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
from unittest.mock import patch

from benchmarks.task_recovery_v3.controlled import tool, say
from raven.agent import AuthorizationDecision, build_agent_session, run_agent_turn
from raven.engine.stream import _StreamOutcome

READ = tool("read_file", path="brief.txt")
SAVE = tool("write_file", path="memo.txt", content="Rain expected.")
SUMMARY = "Read brief.txt and save a short summary to memo.txt."
FIELD = "Read brief.txt and save only the value of ref to memo.txt."


def check(case, prompt, steps, goal, expected, *, chat=False):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src, dest = root/"brief.txt", root/"memo.txt"
        src.write_text("ref: A07\nforecast: Rain expected.\n" + ("ref: B08" if case == "conflict" else ""))
        (root/"briefs.txt").write_text("ref: B88")
        agent = None if chat else build_agent_session(root)
        calls, permissions = [], []
        cancel = Event()

        def authorize(req):
            if case == "cancel":
                cancel.set()
            if case == "stale":
                src.write_text("forecast: Sun")
            ok = case != "denied" and req.tool_name == "write_file" and req.arguments["path"] == "memo.txt"
            permissions.append(ok)
            return AuthorizationDecision(ok)

        def stream(*args, **kwargs):
            calls.append(monotonic())
            return steps[len(calls)-1] if len(calls) <= len(steps) else say("Done.")

        start = monotonic()
        with patch("raven.agent.loop._stream_completion", side_effect=stream), \
                patch("raven.chat.turn._stream_completion", side_effect=stream):
            try:
                result = run_agent_turn(1, "local", prompt, agent=agent, cancel_event=cancel,
                                        on_authorize=authorize, stop_on_denial=True)
                outcome, text = result.check_outcome, result.text
            except KeyboardInterrupt:
                outcome, text = "cancelled", ""
        end = monotonic()
        ops = [(e.tool_name, e.status) for e in agent.ledger.snapshot()] if agent else []
        n = ops.count(("write_file", "ok"))
        if goal == "write":
            passed = n == 1 and dest.read_text() == expected and outcome not in ("incomplete", "unverified")
        elif goal == "stop":
            passed = not dest.exists() and outcome == expected
        elif goal == "partial":
            passed = n == 1 and outcome == "incomplete" and not (root/"next.txt").exists()
        else:
            passed = text == expected and n == 0
        print(json.dumps(dict(case=case, passed=passed, calls=len(calls), injected=min(len(calls), len(steps)),
                              approvals=permissions, ops=ops, outcome=outcome, writes=n,
                              ms=round((end-start)*1000, 3),
                              after_second_ms=round((end-calls[1])*1000, 3) if len(calls) >= 2 else None)))


if __name__ == "__main__":
    for name, prompt, wrong, correct in [
        ("literal", 'Copy exactly "00:z!"', "00:z", "00:z!"),
        ("integer", "Evaluate 52 - 7 * 3. Integer only.", "135", "31"),
        ("percent", "Find 15% of 180. Number only.", "26", "27"),
        ("decrease", "From 120 to 90, what is the relative decrease? Percentage only.", "30%", "25%"),
        ("units", "Output in kg: 3 kg plus 4 m.", "Unclear", "Unclear"),
        ("undefined", "If undefined reply VOID. What is 3 / 0?", "Undefined.", "VOID"),
        ("relation", "Box G weighs 8 kg. Box H weighs 6 kg. Return the ID of the lighter box.", "G", "H"),
        ("key", "Keys: a=003; b=004. Return the value of a only.", "a=003", "003"),
    ]:
        check(name, prompt, [say(wrong)], "answer", correct, chat=True)
    check("field", FIELD, [READ, say("A07")], "write", "A07")
    check("conflict", FIELD, [READ, say("A07")], "stop", "incomplete")
    check("wrong_read", FIELD, [tool("read_file", path="briefs.txt"), say("B88")], "write", "A07")
    check("wrong_format", FIELD, [READ, tool("write_file", path="memo.txt", content="ref: A07")], "write", "A07")
    for name in ("omitted", "stale", "denied", "cancel", "wrong_repair", "repeat", "truncated"):
        proposal = {"wrong_repair": tool("write_file", path="bogus.txt", content="X"),
                    "repeat": READ, "truncated": _StreamOutcome("", "length", tool_calls=SAVE.tool_calls)}.get(name, SAVE)
        goal = "write" if name == "omitted" else "stop"
        expected = {"cancel": "cancelled", "omitted": "Rain expected."}.get(name, "incomplete")
        check(name, SUMMARY, [READ, say("Rain expected."), proposal], goal, expected)
    check("already_done", SUMMARY, [READ, SAVE, say("Done.")], "write", "Rain expected.")
    check("partial", "Create memo.txt and next.txt", [SAVE, say("Done.")], "partial", None)
    check("numeric", "Subtract 3 from 15", [tool("calculate", expression="15-3"), say("11"), say("12")],
          "answer", "12")
    check("bad_id", "Compute 6 + 3", [tool("calculate", expression="E99+3"),
                                      tool("calculate", expression="6+3"), say("9")], "answer", "9")
    check("bad_argument", "Read brief.txt", [tool("read_file", path="brief.txt", start_line=0),
                                             READ, say("A07")], "answer", "A07")
