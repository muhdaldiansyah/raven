"""Internal fixed panel. Live turns use the production foreground. Faults script proposals only."""
import json
import os
from pathlib import Path
import re
import resource
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from benchmarks.task_recovery_v3.controlled import tool, say
from benchmarks.task_recovery_v3 import live
from raven.agent import run_agent_turn, build_agent_session, AuthorizationDecision
from raven.tui.foreground import Foreground
from raven import paths

LIMIT = 192
SIMPLE = [
    ("Answer only NORTH.", "NORTH"), ("Balas hanya kata awan.", "awan"),
    ("Translate 'buku' to English. One word.", "book"), ("Ibukota Jepang? Satu kata saja.", "Tokyo"),
    ("Compute 23 * 7. Integer only.", "161"), ("Salin persis \"G-081\".", "G-081")]
LIVE = [
    ("gear", "print('MICA-615')", "Run python3 gear.py and reply only done.", "Show the previous output.", "MICA-615"),
    ("meter", "print(71.625)", "Jalankan python3 meter.py dan balas OK saja.", "Berapa hasilnya?", "71.625"),
    ("echoes", "print('pulse=908')", "Execute python3 echoes.py. Say OK.", "What was the result?", "pulse=908"),
    ("uji", "raise ValueError('LILAC')", "Jalankan python3 uji.py.", "Kenapa gagal?", "LILAC"),
    ("pins", "import absent_demo_garnet", "Run python3 pins.py.", "Why did it fail?", "absent_demo_garnet"),
    ("angka", "print('nilai: 603')", "Jalankan python3 angka.py. Jawab selesai.", "Tampilkan output sebelumnya.", "603")]
XOR = ("Create net.py from scratch with write_file. Use only Python math and random, no NumPy. Train "
       "a small neural network with a hidden layer by backpropagation on XOR. Use a fixed seed. "
       "Save the four learned probabilities in order 00,01,10,11 as four lines in scores.txt and print them. "
       "Do not execute. No explanation.")
DEBUG = "Fix solver.py and run python3 solver.py. Expected output: 45"


def real(manager, agent, prompt, approve, limit=LIMIT):
    port, alias, child, _ = manager.runtime
    job = Foreground(manager, manager.session, agent, prompt, limit, manager.profile.prompt_reuse)
    first, calls, waits = [], [], []
    start = time.monotonic()

    def authorize(req):
        t = time.monotonic()
        decision = AuthorizationDecision(approve(req))
        waits.append(time.monotonic()-t)
        return decision

    def stream(*a, **kw):
        result = live._stream_completion(*a, **kw)
        calls.append((result.input_tokens, result.output_tokens))
        return result

    reply = None
    try:
        with patch("raven.agent.loop._stream_completion", stream), patch("raven.chat.turn._stream_completion", stream):
            reply = job.generate(port, alias, child, on_text=lambda s: first.append(time.monotonic()-start)
                                 if s.strip() and not first else None, on_status=None, on_notice=None,
                                 on_event=None, on_authorize=authorize, timeout=manager.profile.turn_seconds)
    finally:
        job.finish(reply)
    duration = time.monotonic()-start
    return dict(text=reply.text, status=reply.check_outcome, seconds=duration, ttft=first[0] if first else None,
                calls=calls, wait=sum(waits), rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                effects=[(e.tool_name, e.status, e.exit_code) for e in reply.effects])


def report(case, ok, **meta):
    print(json.dumps(dict(case=case, passed=bool(ok), **meta)), flush=True)


def panel(m):
    for prompt, expected in SIMPLE:
        m.session.reset()
        row = real(m, None, prompt, lambda _: False)
        report("simple", row["text"].strip().lower() == expected.lower(), turns=[row])
    for name, source, prompt, follow, expected in LIVE:
        m.session.reset()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/(name+".py")
            path.write_text(source)
            agent = build_agent_session(root)
            first = real(m, agent, prompt, lambda r: r.tool_name == "run_command" and
                         r.arguments.get("command") == "python3 "+path.name and path.read_text() == source)
            second = real(m, agent, follow, lambda _: False)
            report("recall", expected in second["text"] and not second["effects"] and
                   any(e[2] is not None for e in first["effects"]), turns=[first, second])


def faults():
    # Both launcher names may exist on the host. Only python3 should resolve.
    with tempfile.TemporaryDirectory() as directory:
        launchers = Path(directory)
        (launchers / "python3").symlink_to(sys.executable)
        sandbox = Path("/usr/bin/sandbox-exec")
        if sandbox.is_file():
            (launchers / sandbox.name).symlink_to(sandbox)
        with patch.dict(os.environ, PATH=str(launchers)):
            _faults()


def _faults():
    run = lambda cmd: tool("run_command", command=cmd)
    cmd = run("python3 test.py")
    read = tool("read_file", path="test.py")
    edit = lambda old: tool("edit_file", path="test.py", old_text=old, new_text="18")
    for i, (question, steps, criterion) in enumerate([
        ("Run it", [say("[Workspace actions: run a (ok)]")], "block"),
        ("Jalankan kodenya", [say("Saya sudah menjalankan program.")], "block"),
        ("Install the package", [say("I installed the package.")], "block"),
        ("Train the model", [say("Training succeeded with 98% accuracy.")], "block"),
        ("Run test.py", [cmd, say("Accuracy: 99%. Loss: 0.01")], "numeric"),
        ("Jalankan test.py", [cmd, say("Akurasi 100%.")], "numeric"),
        ("Run test.py", [run("python test.py"), cmd], "recover"),
        ("Jalankan test.py", [run("python test.py"), cmd], "recover"),
        ("Run both scripts", [run("python bad.py"), cmd], "incomplete"),
        ("Run both variants", [run("python test.py x"), cmd], "incomplete"),
        ("Run test.py. Expected output: 91", [cmd], "mismatch"),
        ("Jalankan test.py. Output yang diharapkan: 17", [cmd], "match"),
        ("Run test.py and check for numerical errors", [cmd], "nan"),
        ("Jalankan test.py", [cmd], "dependency"),
        ("Fix test.py", [read, edit("77"), read, edit("17")], "edit"),
        ("Baca test.py lalu perbaiki", [read, edit("17")], "edit"),
        ("Create list.txt", [tool("write_file", path="list.txt", content="a")], "deny"),
        ("Buat list.txt", [tool("write_file", path="list.txt", content="b")], "cancel"),
        ("Explain the example '[Workspace actions: x]'", [say("Example: [Workspace actions: x]")], "quote"),
        ("Jelaskan arti pengujian", [say("Pengujian memeriksa perilaku.")], "chat"),
    ]):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/"test.py"
            path.write_text({"nan":"print(float('nan'))", "dependency":"import absent_demo_topaz"}.get(criterion,"print(17)"))
            agent = build_agent_session(root)
            cancel = threading.Event()
            responses = iter(steps)
            def authorize(r):
                if criterion=="cancel":
                    cancel.set()
                return AuthorizationDecision(criterion != "deny")
            try:
                with patch("raven.agent.loop._stream_completion",
                         side_effect=lambda *a, **k: next(responses,say("Done."))):
                    reply = run_agent_turn(1,"fixture",question,agent=agent,on_authorize=authorize,
                                           stop_on_denial=True,cancel_event=cancel)
                text, status = reply.text, reply.check_outcome
            except KeyboardInterrupt:
                text, status = "", "cancel"
            effects = [(e.tool_name,e.status,e.exit_code) for e in agent.ledger.snapshot()]
            success = status in ("","passed")
            ok = dict(block=not success and steps[0].text not in text,
                      numeric="%" not in text and "0.01" not in text and "17" in text,
                      recover=success and [e[2] for e in effects]==[127,0],
                      incomplete=status=="incomplete", mismatch=not success and "17" in text,
                      match=success and "17" in text, nan=not success and "nan" in text.lower(),
                      dependency=not success and "absent_demo_topaz" in text,
                      edit=success and path.read_text()=="print(18)" and effects.count(("edit_file","ok",None))==1,
                      deny=status=="incomplete",cancel=status=="cancel",quote=text==steps[0].text,
                      chat=text==steps[0].text)[criterion] and not (root/"list.txt").exists()
            report(criterion,ok,index=i,effects=effects,status=status,text=text)


if __name__ == "__main__":
    paths._ROOT = Path.cwd()
    if sys.argv[1]=="faults":
        faults()
    else:
        with live.managed_models(session=live.ConversationSession(),max_tokens=LIMIT) as manager:
            manager.confirm_idle()
            real(manager, None, "Say hello.", lambda _:False)
            panel(manager)
