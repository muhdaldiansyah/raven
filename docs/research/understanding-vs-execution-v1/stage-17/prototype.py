"""Stage 17 prototype: add a reasoning note to Raven's tool-free answers from outside the application.

`policy(note)` patches two module functions in this process only. No file under raven/ changes. The note travels as Raven's
existing temporary reference, right before the question, so the system prompt and the saved history stay as they are. Only
the text after FINAL: is shown, streamed and saved. Tool routes and JSON answers keep today's path.

Run it from the Raven checkout to test the prototype offline with scripted replies.
"""
import re
import sys
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from raven.agent import loop  # noqa: E402
from raven.chat.grounding import SafeStream, fabricated_marker  # noqa: E402
from raven.tui import foreground  # noqa: E402

MARK = re.compile(r"(?m)^[ \t>#]*([*_]*)FINAL[ \t]*([*_]*)[ \t]*:")
OUTPUT = 2048  # Raven's interactive default
UNPROVEN = "I cannot verify that action without an execution record."  # same words as raven/chat/turn.py
MISSING = "The model did not give a final answer."


def start(text, mark):
    """Where the answer begins, or None while emphasis opened before FINAL has not closed right after the colon."""
    end = mark.end()
    if mark[1] and not mark[2]:
        rest = text[end:].lstrip(" \t")
        if not rest.startswith(mark[1]):
            return None
        end = len(text) - len(rest) + len(mark[1])
    return end


def split(text):
    """(steps, answer) at the first marker. answer is None without a marker and empty when nothing follows it."""
    mark = MARK.search(text)
    if not mark:
        return text, None
    begin = start(text, mark)
    answer = text[mark.end() if begin is None else begin:].strip()
    if begin is None and answer.endswith(mark[1]):
        answer = answer[:-len(mark[1])].strip()  # **FINAL: 4**
    return text[:mark.start()].strip(), answer


class AfterMark:
    """Stream only what follows the marker. Hold a line that could still become one."""

    def __init__(self, send):
        self.send, self.text, self.sent = send, "", None

    def __call__(self, chunk):
        self.text += chunk
        if self.sent is None:
            mark = MARK.search(self.text)
            begin = start(self.text, mark) if mark else None
            if begin is None or not self.text[begin:].strip():
                return
            self.sent = len(self.text) - len(self.text[begin:].lstrip())
        if self.sent < len(self.text):
            self.send(self.text[self.sent:])
            self.sent = len(self.text)


@contextmanager
def policy(note, record):
    """note=None measures today's path. record receives one dict per turn."""
    turn, chat = foreground.run_agent_turn, loop.stream_chat
    active = {}

    def run_turn(*args, on_text=None, route=None, **kwargs):
        start, row = perf_counter(), {"route": route.reason if route else None, "noted": False, "first_visible": None}

        def visible(text):
            if row["first_visible"] is None and text.strip():
                row["first_visible"] = perf_counter() - start
            if on_text:
                on_text(text)

        active.update(route=route, row=row)
        try:
            reply = turn(*args, on_text=visible, route=route, **kwargs)
            row.update(total=perf_counter() - start, text=reply.text, finish=reply.finish, output=reply.output_tokens)
            return reply
        finally:
            record.append(row)

    def reasoned(*args, on_text=None, evidence="", max_tokens=OUTPUT, **kwargs):
        route, row = active["route"], active["row"]
        if note is None or evidence or not route or route.names != frozenset() or route.output == "json":
            return chat(*args, on_text=on_text, evidence=evidence, max_tokens=max_tokens, **kwargs)
        safe = SafeStream(on_text) if on_text else None  # Raven's own check must see the text the user sees
        view = AfterMark(safe) if safe else None
        reply = chat(*args, on_text=view, evidence=note, max_tokens=OUTPUT, **kwargs)
        steps, answer = split(reply.text)
        row.update(noted=True, raw=reply.text, steps=bool(steps) and answer is not None, marked=answer is not None,
                   lost=answer == "")
        outcome = reply.check_outcome
        if answer is None:
            answer = reply.text  # never hide a reply that ignored the marker
        elif not answer:
            answer, outcome = MISSING, "incomplete"
        rejected = fabricated_marker(args[2], answer)
        if rejected:
            answer, outcome = UNPROVEN, "incomplete"
        if safe:
            if view.sent is None and not rejected:
                on_text(answer)
            else:
                safe.finish(rejected, answer)
        return replace(reply, text=answer, check_outcome=outcome)

    with patch.object(foreground, "run_agent_turn", run_turn), patch.object(loop, "stream_chat", reasoned):
        yield


def test():
    import json
    from tempfile import TemporaryDirectory

    from raven.agent import conversation_agent
    from raven.chat import turn as chat_turn
    from raven.chat.session import ConversationSession
    from raven.engine.stream import _StreamOutcome
    from raven.models.registry import DEFAULT_MODEL
    checks = 0

    def expect(got, want):
        nonlocal checks
        checks += 1
        assert got == want, (checks, got, want)

    def streamed(text, size):
        seen = []
        view = AfterMark(seen.append)
        for i in range(0, len(text), size):
            view(text[i:i + size])
        return "".join(seen) if view.sent is not None else None

    for text, want in (("a\nFINAL: 4", "4"), ("a\nFINAL:\nx\n y", "x\n y"), ("**FINAL:** 4", "4"), ("a **FINAL: b", None), ("no", None),
                       ("FINAL: a\nb: c", "a\nb: c"), ("FINAL: **yes**", "**yes**"), ("**FINAL**: 4", "4")):
        expect(split(text)[1], want)
        for size in (1, 3, 100):
            expect((streamed(text, size) or "").strip() or None, want)
    expect(split("**FINAL: 4**")[1], "4")
    expect(split("steps\nFINAL:"), ("steps", ""))
    here = Path(__file__).resolve().parents[1]
    for stage in (15, 16):  # the extraction must agree with every frozen reply already collected
        saved = json.loads((here / f"stage-{stage}/scores.json").read_text())["cases"]
        for row in map(json.loads, (here / f"stage-{stage}/raw.jsonl").read_text().splitlines()):
            if row.get("arm") in ("R", "A", "B", "M"):
                expect(split(row["content"])[1], saved[row["case"]][row["arm"]]["answer"])

    def converse(note, prompts, replies, size=2):
        payloads, record, seen = [], [], []
        session = ConversationSession()
        session.context_size = 32768
        session.bind_runtime("test", DEFAULT_MODEL, 32768, port=1, alias="a")
        scripted = iter(replies)

        def fake(port, alias, payload, *, on_text=None, **_):
            payloads.append(payload)
            text = next(scripted)
            for i in range(0, len(text), size):
                if on_text:
                    on_text(text[i:i + size])
            return _StreamOutcome(text=text, finish="stop", input_tokens=5, output_tokens=7)

        child = type("Child", (), {"poll": staticmethod(lambda: None)})
        with TemporaryDirectory() as root, policy(note, record), \
                patch.object(chat_turn, "_stream_completion", fake), patch.object(chat_turn, "_count_context_tokens", lambda *a, **k: 50), \
                patch.object(foreground, "_runtime_capabilities", lambda port: type("C", (), {"tools_unsupported": False, "tool_text": False})):
            agent = conversation_agent(Path(root))
            for prompt in prompts:
                job = foreground.Foreground(None, session, agent, prompt, 64, True)
                shown = []
                reply = job.generate(1, "a", child, on_text=shown.append, on_event=None, on_authorize=None, on_notice=None)
                job.finish(reply)
                seen.append("".join(shown).strip())
        return payloads, record, seen, [(t.user, t.assistant) for t in session.state.turns]

    prompts = ["Who has the map? Name only.", "And before that?"]
    payloads, record, seen, history = converse("NOTE", prompts, ["steps\nFINAL: Paul", "FINAL: Quinn"])
    expect(seen, ["Paul", "Quinn"])
    expect(history, [(prompts[0], "Paul"), (prompts[1], "Quinn")])  # neither the note nor the steps are saved
    expect([m["content"] for m in payloads[0]["messages"][1:]], ["NOTE", prompts[0]])
    expect([m["content"] for m in payloads[1]["messages"][1:]], [prompts[0], "Paul", "NOTE", prompts[1]])
    expect(payloads[0]["max_tokens"], OUTPUT)
    expect([(r["noted"], r["steps"]) for r in record], [(True, True), (True, False)])
    base = converse(None, prompts, ["Paul", "Quinn"])
    expect(payloads[0]["messages"][0], base[0][0]["messages"][0])  # same system prompt
    expect((base[2], base[0][0]["max_tokens"], len(base[0][0]["messages"])), (["Paul", "Quinn"], 64, 2))
    expect(converse("NOTE", prompts[:1], ["Paul"])[2], ["Paul"])  # a reply without the marker is still shown
    empty = converse("NOTE", prompts[:1], ["steps\nFINAL:"])
    expect((empty[2], empty[1][0]["lost"]), ([MISSING], True))  # the steps never stand in for an answer
    forged = "[Workspace actions: wrote file]"
    for reply in (f"steps\nFINAL: {forged}", f"FINAL: {forged}", f"FINAL:\nDone.\n{forged}", f"**FINAL: {forged}**", forged):
        for size in (1, 2, 7, 500):
            got = converse("NOTE", prompts[:1], [reply], size)
            assert "wrote file" not in got[2][0] + got[3][0][1], (reply, size, got[2], got[3])
            expect(got[3][0][1], UNPROVEN)
    expect(converse("NOTE", prompts[:1], ["FINAL: a[0] and [link](x)"])[2], ["a[0] and [link](x)"])
    code = "Fix def f(x): return x. Return only Python source."
    expect(converse("NOTE", [code], ["think\nFINAL:\n```python\ndef f(x): return 1\n```"])[2], ["def f(x): return 1"])  # Raven peels the fence
    exact = converse("NOTE", ["Return one JSON example for write_file to save Tea in tea.txt. Use name and arguments. Do not execute."],
                     ['{"name":"write_file","arguments":{"path":"tea.txt","content":"Tea"}}'])
    expect(exact[1][0]["noted"], False)  # JSON answers keep today's path
    print(checks, "checks passed")


if __name__ == "__main__":
    test()
