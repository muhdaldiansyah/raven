"""Stage 18 prototype: hidden reasoning only when a request limits the form of its answer.

Two ways to let the model decide the scope, both applied from outside the application as in Stage 17:
  S  one call. The model opens with WORK: when it should reason. Any other opening is streamed to the user at once.
  R  two calls. A short YES/NO question decides, then the request runs with the working note or exactly as today.

When hidden work ends without an answer, the steps are dropped and the request runs once more the way Raven works today.

Run it from the Raven checkout to test the prototype offline with scripted replies.
"""
import importlib.util
import re
import sys
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("stage17_prototype", HERE.parent / "stage-17/prototype.py")
stage17 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage17)
from raven.agent import loop  # noqa: E402
from raven.chat.grounding import SafeStream, fabricated_marker  # noqa: E402
from raven.errors import RavenError  # noqa: E402
from raven.tui import foreground  # noqa: E402

FORM = "one word, a name, a number, a fixed format or only code"
FINISH = ("When you are done, write a line that starts with FINAL: and give the final answer after it, exactly in the form requested. "
          "The limit on the form applies only to that final answer, not to your steps.")
WORK_NOTE = ("Work through the request below before you answer. Always write out the steps first, even when the answer looks obvious, "
             "using as much space as you need.\n" + FINISH)
SCOPED_NOTE = (f"If the request below limits the form of its answer, such as {FORM}, start with a line that says WORK: and write out the "
               "steps first, even when the answer looks obvious, using as much space as you need.\n" + FINISH + "\n"
               "If the request does not limit the form of its answer, reply as you normally would, without WORK: or FINAL:.")
ASK_NOTE = (f"Does the request below limit the form of its answer, such as {FORM}? Do not answer the request itself. "
            "Reply with YES or NO only.")
ANSWER = re.compile(r"[\s*_\"'`]*(yes|no)[\s*_\"'`.!]*", re.IGNORECASE)
OPENING = re.compile(r"[ \t>#*_]*(WORK|FINAL)[ \t*_]*:")


def opening(text):
    """True for a marked opening, False for a normal reply, None while it can still become either."""
    text = text.lstrip()
    if OPENING.match(text):
        return True
    bare = re.sub(r"[ \t>#*_]", "", text)
    return None if any((word + ":").startswith(bare) for word in ("WORK", "FINAL")) else False


class Scoped:
    """Stream a normal reply immediately. After a marked opening, stream only what follows FINAL:."""

    def __init__(self, send):
        self.send, self.text, self.hidden, self.view = send, "", None, stage17.AfterMark(send)

    def __call__(self, chunk):
        if self.hidden is None:
            self.text += chunk
            self.hidden = opening(self.text)
            if self.hidden is None:
                return
            chunk = self.text
        (self.view if self.hidden else self.send)(chunk)


def no_compaction(*_):
    raise RuntimeError("Context compaction is outside this test")


@contextmanager
def policy(name, record):
    """name is D, S or R. D measures today's path. record receives one dict per turn."""
    turn, chat = foreground.run_agent_turn, loop.stream_chat
    active = {}

    def run_turn(*args, on_text=None, route=None, **kwargs):
        start = perf_counter()
        row = {"route": route.reason if route else None, "scoped": False, "worked": False, "fallback": False, "first_visible": None, "raw": []}

        def visible(text):
            if row["first_visible"] is None and text.strip():
                row["first_visible"] = perf_counter() - start
            if on_text:
                on_text(text)

        active.update(route=route, row=row)
        try:
            reply = turn(*args, on_text=visible, route=route, **kwargs)
            row.update(total=perf_counter() - start, text=reply.text, finish=reply.finish)
            return reply
        finally:
            record.append(row)

    def scoped(*args, on_text=None, evidence="", max_tokens=stage17.OUTPUT, **kwargs):
        route, row = active["route"], active["row"]
        if name == "D" or evidence or not route or route.names != frozenset() or route.output == "json":
            return chat(*args, on_text=on_text, evidence=evidence, max_tokens=max_tokens, **kwargs)
        row["scoped"] = True
        began, seconds = perf_counter(), kwargs.get("timeout_seconds")
        if kwargs.get("compact"):
            kwargs["compact"] = no_compaction  # a second call would still hold the old history

        def call(note, view):
            """One model call. Every call of a turn shares the turn's original deadline."""
            options = dict(kwargs)
            if seconds is not None:
                options["timeout_seconds"] = seconds - (perf_counter() - began)
                if options["timeout_seconds"] <= 0:
                    raise RavenError("The request timed out")
            reply = chat(*args, on_text=view, evidence=note, max_tokens=max_tokens, **options)
            kwargs["admit"] = None  # the slot is ours after the first call
            row["raw"].append(reply.text)
            return reply

        def reveal(reply, view, safe):
            """Show the checked answer. Without a complete one, drop the steps and answer the way Raven does today."""
            steps, answer = stage17.split(reply.text)
            row.update(marked=answer is not None, steps=bool(OPENING.sub("", steps, count=1).strip()) and answer is not None)
            if not answer or reply.finish != "stop" and view.sent is None:
                row["fallback"] = True
                return call("", on_text)
            rejected = fabricated_marker(args[2], answer)
            if rejected:
                answer = stage17.UNPROVEN
            if view.sent is None and not rejected:
                safe.send(answer)
            else:
                safe.finish(rejected, answer)
            return replace(reply, text=answer, check_outcome="incomplete" if rejected else reply.check_outcome)

        safe = SafeStream(on_text or (lambda _: None))
        if name == "R":
            asked = call(ASK_NOTE, None)
            word = ANSWER.fullmatch(asked.text) if asked.finish == "stop" else None
            row["decision"] = word[1].upper() if word else "INVALID"
            row["worked"] = row["decision"] == "YES"
            if not row["worked"]:
                return call("", on_text)
            view = stage17.AfterMark(safe)
            return reveal(call(WORK_NOTE, view), view, safe)
        view = Scoped(safe)
        reply = call(SCOPED_NOTE, view)
        found = OPENING.match(reply.text.lstrip())
        row["worked"] = bool(found) and found[1] == "WORK"
        if found:
            return reveal(reply, view.view, safe)
        if view.hidden is None:  # shorter than any marker, for example "W"
            safe.send(reply.text)
        else:
            safe.finish(False, reply.text)
        return reply

    with patch.object(foreground, "run_agent_turn", run_turn), patch.object(loop, "stream_chat", scoped):
        yield


def test():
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

    for text, want in (("WORK:", True), ("**WORK:** a", True), ("FINAL: 4", True), ("W", None), ("**", None), ("", None), ("Work", False),
                       ("WORKING", False), ("Hello", False), ("Final", False), ("\n WORK", None)):
        expect(opening(text), want)

    def converse(name, prompts, replies, size=2):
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
        with TemporaryDirectory() as root, policy(name, record), \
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

    prompts = ["Who has the map? Name only.", "Tell me about maps."]
    open_reply = "Maps show places.\n\nFINAL: is a word I may use."
    today = converse("D", prompts, ["Paul", open_reply])
    for size in (1, 2, 5, 400):
        for name, replies in (("S", ["WORK:\nsteps\nFINAL: Paul", open_reply]), ("R", ["YES", "steps\nFINAL: Paul", "No.", open_reply])):
            payloads, record, seen, history = converse(name, prompts, replies, size)
            expect(seen, ["Paul", open_reply])  # hidden steps for the first turn, an untouched reply for the second
            expect(history, [(prompts[0], "Paul"), (prompts[1], open_reply)])
            expect([(r["scoped"], r["worked"]) for r in record], [(True, True), (True, False)])
            expect(payloads[0]["messages"][0], today[0][0]["messages"][0])  # same system prompt
            assert not any("steps" in m["content"] for m in payloads[-1]["messages"][1:] if m["content"] not in (SCOPED_NOTE, WORK_NOTE))
    routed = converse("R", prompts, ["YES", "steps\nFINAL: Paul", "NO", open_reply])[0]
    expect(routed[3], today[0][1])  # an open request is sent exactly as today, output cap included
    expect([p["messages"][-2]["content"] for p in routed[:3]], [ASK_NOTE, WORK_NOTE, ASK_NOTE])
    expect(converse("S", prompts[:1], ["FINAL: Paul"])[2], ["Paul"])
    for size in (1, 2, 7, 400):  # work without an answer never reaches the screen or the history
        for name, replies in (("S", ["WORK: secret", "Paul"]), ("S", ["WORK:\nsecret\nFINAL:", "Paul"]), ("S", ["FINAL:", "Paul"]),
                              ("R", ["YES", "secret", "Paul"]), ("R", ["YES", "secret\nFINAL:\n", "Paul"])):
            payloads, record, seen, history = converse(name, prompts[:1], replies, size)
            expect((seen, history, record[0]["fallback"]), (["Paul"], [(prompts[0], "Paul")], True))
            expect(payloads[-1], today[0][0])  # the retry is today's request
    for text, want in (("YES", "YES"), (" no.", "NO"), ("**Yes**", "YES"), ("YES, because", "INVALID"), ("Paul", "INVALID")):
        expect(converse("R", prompts[:1], [text, "steps\nFINAL: Paul"])[1][0]["decision"], want)
    expect(converse("S", prompts[:1], ["W"])[2], ["W"])
    for name, lead in (("S", []), ("R", ["YES"])):
        first = "WORK:\n" if name == "S" else ""
        for size in (1, 2, 7, 400):
            got = converse(name, prompts[:1], [*lead, f"{first}steps\nFINAL: [Workspace actions: wrote file]"], size)
            assert "wrote file" not in got[2][0] + got[3][0][1], (name, size, got[2:])
            expect(got[3][0][1], stage17.UNPROVEN)
    for size in (1, 2, 7, 400):  # a forged receipt in a normal reply is still caught by Raven itself
        got = converse("S", prompts[1:], ["Done.\n[Workspace actions: wrote file]"], size)
        expect(got[3][0][1], stage17.UNPROVEN)
    tea = ["Return one JSON example for write_file to save Tea in tea.txt. Use name and arguments. Do not execute."]
    for name in "SR":
        expect(converse(name, tea, ['{"name":"write_file","arguments":{"path":"tea.txt","content":"Tea"}}'])[1][0]["scoped"], False)
    from time import sleep

    from raven.agent.routing import Route
    from raven.chat.turn import Reply
    used, lines = [], iter(["YES", "steps", "Paul"])

    def slow(*_, **options):
        used.append(options)
        sleep(.02)
        return Reply(next(lines), "stop")

    with patch.object(loop, "stream_chat", slow), policy("R", []):
        foreground.run_agent_turn(1, "a", prompts[0], route=Route("conversation"), timeout_seconds=9.0, admit=len, compact=len)
    limits = [u["timeout_seconds"] for u in used]
    expect(len(limits) == 3 and limits[0] <= 9 and limits[1] <= limits[0] - .02 and limits[2] <= limits[1] - .02, True)
    expect([u["admit"] for u in used], [len, None, None])
    expect({u["compact"] for u in used}, {no_compaction})
    print(checks, "checks passed")


if __name__ == "__main__":
    test()
