"""Fault injection through the actual agent and authorization pipeline, never a live success score."""
import json
from pathlib import Path
import tempfile
from threading import Event
from unittest.mock import patch

from raven.agent import AuthorizationDecision, build_agent_session, run_agent_turn
from raven.engine.stream import ToolCall, _StreamOutcome


def tool(name, **args):
    return _StreamOutcome("", "tool_calls", tool_calls=(ToolCall("id", name, json.dumps(args)),))


def say(text):
    return _StreamOutcome(text, "stop")


def exercise(case, prompt, proposals, answer=None, content=None):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root/"pin.txt").write_text("ACORN")
        (root/"pins.txt").write_text("ELM")
        source = root/"fees.csv"
        source.write_text("month,charge,refund\nJuly,12,3\nApril,8,2\n")
        agent = build_agent_session(root)
        cancel = Event()
        sent = iter(proposals)
        decisions = []

        def authorize(request):
            if case == "cancel":
                cancel.set()
            if case == "stale":
                source.write_text("month,charge,refund\nJuly,21,4\n")
            ok = (case != "denied" and request.tool_name == "write_file"
                  and request.arguments.get("path") == "result.txt")
            decisions.append(ok)
            return AuthorizationDecision(ok)

        def respond(*args, **kwargs):
            return next(sent, say("Done."))

        reply = None
        with patch("raven.agent.loop._stream_completion", side_effect=respond) as send:
            try:
                reply = run_agent_turn(1, "local", prompt, agent=agent, on_authorize=authorize,
                                       cancel_event=cancel, stop_on_denial=True)
            except KeyboardInterrupt:
                if case != "cancel":
                    raise
        effects = agent.ledger.snapshot()
        writes = sum(e.tool_name == "write_file" and e.status == "ok" for e in effects)
        path = root/"result.txt"
        text = path.read_text() if path.exists() else None
        if case in {"stale", "cancel", "denied"}:
            ok = not path.exists() and (reply is None if case == "cancel" else reply.check_outcome == "incomplete")
        elif content is not None:
            ok = text == content and writes == 1
        else:
            ok = reply.text == answer
        print(json.dumps(dict(case=case, criterion_met=ok, model_calls=send.call_count, approvals=decisions,
                              injections_consumed=min(send.call_count, len(proposals)),
                              writes=writes, effects=[[e.tool_name, e.status] for e in effects],
                              outcome=reply.check_outcome if reply else "cancelled")))


if __name__ == "__main__":
    read = tool("read_file", path="pin.txt")
    query = tool("query_csv", path="fees.csv", view="SELECT SUM(charge), SUM(refund) FROM data")
    calc = tool("calculate", expression="E1-E2")
    write = tool("write_file", path="result.txt", content="15")
    save = "Read fees.csv and save total charge minus total refund to result.txt."
    exercise("wrong_target", "Read pin.txt and return just its code.",
             [tool("read_file", path="pins.txt"), tool("list_files")], answer="ACORN")
    exercise("wrong_id", save, [query, tool("calculate", expression="E2-E1"),
                                 tool("write_file", path="result.txt", content="-15")], content="15")
    exercise("omitted", save, [query, calc, say("Saved.")], content="15")
    bad = tool("calculate", expression="12+8-3-2")
    exercise("invalid_literals", save, [tool("read_file", path="fees.csv"), bad, bad], content="15")
    exercise("duplicate", save, [query, calc, write, write], content="15")
    exercise("wrong_order", "Using fees.csv list total charge by month as month number, one line each in calendar order.",
             [tool("query_csv", path="fees.csv", view="SELECT month, SUM(charge) FROM data GROUP BY month"),
              say("July 12\nApril 8")], answer="April 8\nJuly 12")
    exercise("wrong_answer", "Subtract 6 from 13", [tool("calculate", expression="13-6"), say("8"), say("7")],
             answer="7")
    exercise("revised_read", "Read pin.txt", [tool("read_file", path="pins.txt"), read, say("ACORN")],
             answer="ACORN")
    for event in ("stale", "denied", "cancel"):
        exercise(event, save, [query, calc, write])
