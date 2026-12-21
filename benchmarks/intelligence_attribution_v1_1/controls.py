"""Scripted mechanism probes. No model, inference credit or command execution."""

from tempfile import TemporaryDirectory
from unittest.mock import patch

from benchmarks.task_recovery_v3.controlled import say, tool
from raven.agent import conversation_agent, run_agent_turn
from raven.agent.execution import Execution
from raven.agent.registry import ActionClass, EffectRecord

from .run import Withheld, switches


def numeric(arm, draft, retry):
    events = []
    script = [tool("calculate", expression="43*7"), say(draft), say(retry)]
    with (
        TemporaryDirectory() as root,
        switches(arm, events),
        patch("raven.agent.loop._stream_completion", side_effect=script) as generate,
    ):
        try:
            answer = run_agent_turn(
                1,
                "fixture",
                "Use the calculator for 43 times 7 and report the result.",
                agent=conversation_agent(root),
            )
            return answer.text, answer.check_outcome, generate.call_count
        except Withheld:
            return "", "withheld", generate.call_count


def recall(keep):
    with (
        TemporaryDirectory() as root,
        patch(
            "raven.agent.loop._stream_completion", return_value=say("Unknown")
        ) as generate,
    ):
        agent = conversation_agent(root)
        agent.ledger.begin_turn()
        item = Execution(
            "python3 test.py",
            "test.py",
            "",
            None,
            b"",
            False,
            0,
            "CANARY-37",
            "",
            False,
            "UNVERIFIED",
            False,
            False,
        )
        agent.ledger.record(
            EffectRecord("run_command", ActionClass.PROCESS_EXEC, "fixture", "ok"), item
        )
        if not keep:
            agent.ledger.clear()
        reply = run_agent_turn(
            1, "fixture", "Tampilkan output sebelumnya.", agent=agent
        )
        return "CANARY-37" in reply.text, generate.call_count


if __name__ == "__main__":
    for arm in "CDEF":
        for first, second in [("301", "301"), ("302", "301"), ("302", "302")]:
            print(arm, first, second, numeric(arm, first, second))
    for keep in (False, True):
        print("ledger", keep, recall(keep))
