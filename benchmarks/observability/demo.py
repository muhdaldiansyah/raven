"""Explicit synthetic trace demo. Only fixed fixtures may run in temporary workspaces."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from benchmarks.task_recovery_v3 import live
from benchmarks.task_recovery_v3.controlled import say, tool
from raven import telemetry
from raven.agent import AuthorizationDecision, build_agent_session, run_agent_turn


def wait(connected):
    for _ in range(100):
        if telemetry.current.connected == connected:
            return
        time.sleep(.03)
    raise RuntimeError("monitor connection timed out")


def attach():
    session = telemetry.current.session
    print("session", session, flush=True)
    child = subprocess.Popen([sys.executable, str(Path(__file__).resolve().parents[2]/"run.py"), "monitor", "--json", "--trace",
                              "--session", session, "--record-sensitive"], stdout=subprocess.DEVNULL)
    try:
        wait(True)
    except BaseException:
        child.terminate()
        child.wait()
        raise
    return child


def controlled(root):
    telemetry.emit("fixture_injection", "test", status="scripted proposals, real tools")
    agent = build_agent_session(root)
    commands = ["python factorial.py", "python3 factorial.py", "python3 missing.py",
                "python3 syntax.py", "python3 wrong.py", "git status --short"]
    source = "import math\nprint(math.factorial(5))\n"
    (root/"missing.py").write_text("import nonexistent_raven_fixture\n")
    (root/"syntax.py").write_text("if :\n")
    (root/"wrong.py").write_text("print(119)\n")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)

    def approval(req):
        return AuthorizationDecision(
            (req.tool_name == "write_file" and req.arguments == dict(path="factorial.py", content=source))
            or (req.tool_name == "run_command" and req.arguments["command"] in commands))

    def turn(prompt, *items):
        steps = iter(items)
        with patch("raven.agent.loop._stream_completion", side_effect=lambda *a, **k: next(steps, say("Done."))):
            result = run_agent_turn(1, "fixture", prompt, agent=agent, on_authorize=approval, stop_on_denial=True)
            print(prompt, result.check_outcome, result.verification_status, flush=True)

    turn("Create factorial.py", tool("write_file", path="factorial.py", content=source))
    assert (root/"factorial.py").read_text() == source
    with patch.dict(os.environ, PATH="/usr/bin:/bin"):
        turn("Run factorial.py", *(tool("run_command", command=c) for c in commands[:2]))
        for cmd in commands[2:]:
            turn("Execute " + cmd, tool("run_command", command=cmd))
    turn("Create denied.txt", tool("write_file", path="denied.txt", content="denied"))
    assert not (root/"denied.txt").exists()
    runpy.run_path("benchmarks/verified_completion_v4/faults.py", run_name="__main__")


if __name__ == "__main__":
    telemetry.start("neural")
    monitor = attach()
    try:
        with live.managed_models(session=live.ConversationSession(), max_tokens=live.LIMIT) as manager:
            manager.confirm_idle()
            for i, prompt in enumerate(["Answer only OK.", "Compute 42 + 18. Integer only.", "Hello.",
                                        "Who are you?", "What can you do?", "Write a minimal Python neural network.",
                                        "Read note.txt and return only its code.",
                                        "Read note.txt and write its contents to out.txt."]):
                if i == 2:
                    monitor.terminate()
                    monitor.wait()
                    wait(False)
                if i == 3:
                    monitor = attach()
                kind = "file" if i >= 6 else "chat"
                with tempfile.TemporaryDirectory() as tmp:
                    row = live.measure(manager, Path(tmp), "history", 10 if i == 7 else 120+i,
                                       f"{kind}\ten\t{prompt}\tOK")
                    print("live", i+1, row["status"], row["approvals"], flush=True)
        telemetry.command("/debug trace on")
        with tempfile.TemporaryDirectory() as tmp:
            controlled(Path(tmp))
    finally:
        time.sleep(.2)
        print("drops", telemetry.current.drops)
        telemetry.stop()
        monitor.wait(5)
