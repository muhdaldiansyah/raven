"""Deterministic labels. A label applies to the nominated rule, not every warning."""

import io
import json
import os
import socket
from types import SimpleNamespace

import pytest

from raven.observability import store
from raven.observability.__main__ import clean, consume
from raven.observability.diagnose import Analysis
from raven.observability.neural import exchange

SID = "a" * 16


def frame(i, name, **kwargs):
    row = {
        "event": name,
        "session_id": SID,
        "schema_version": 1,
        "sequence": i,
        "event_id": f"{SID}.{i}",
        "drops": 0,
        "turn_id": 1,
        "operation_id": 0,
        "request_id": 1,
        "origin": "test",
        "data": {},
        "timestamp": "00",
        "monotonic_ns": i,
        "status": "",
        "level": "INFO",
    }
    return row | kwargs


def event(name, **kwargs):
    return (name, kwargs)


def model(text):
    return event("model_response", private={"text": text})


def process(code, op=1, key="a", stderr=None):
    return event(
        "process_completed",
        operation_id=op,
        data={
            "exit": code,
            "equivalent": key,
            "interpreter": "python" if op == 1 else "python3",
            "functional": "NOT_TESTED",
        },
        private={} if stderr is None else {"stderr": stderr},
    )


def check(missing=0, unresolved=1):
    return event(
        "completion_checked",
        data={"missing": missing, "unresolved": unresolved, "failed": ["run_command"]},
    )


def end(status="returned"):
    return event("turn_completed", status=status)


START = event("turn_started")
DENY = event("approval_denied")
WRITE = event(
    "tool_completed",
    data={"name": "write_file", "target": "abc"},
    private={"path": "plot.py"},
)
CLAIM = model("I've created a single Python file plot.py.")
BAD = end("incomplete")
MISSING = model("Missing module numpy")
SUCCESS = process(0, 2)
FAILURE = process(127)
MARKER = "[Workspace actions: write plot.py (ok)]"
# Rule, positive label, ordered observations
CASES = [
    ("004", True, [FAILURE, SUCCESS, check(), BAD]),
    ("004", False, [FAILURE, process(0, 2, "different"), check(), BAD]),
    ("004", False, [DENY, FAILURE, SUCCESS, check(), BAD]),
    ("004", False, [FAILURE, SUCCESS, check(0, 0), end()]),
    ("004", False, [FAILURE, SUCCESS, check(1), BAD]),
    ("001", True, [CLAIM, end()]),
    ("001", False, [model("If I created plot.py."), end()]),
    ("001", False, [model('"Created plot.py."'), end()]),
    ("001", False, [WRITE, end(), START, CLAIM, end()]),
    ("022", True, [CLAIM, end(), START, CLAIM, end()]),
    ("022", False, [CLAIM, WRITE, end(), START, CLAIM, end()]),
    ("011", True, [model(MARKER), end()]),
    ("011", False, [model("Example:\n" + MARKER), end()]),
    ("011", False, [event("history_commit", private={"assistant": MARKER}), end()]),
    ("006", True, [CLAIM, check(1), BAD]),
    ("005", True, [check(2), BAD]),
    ("003", False, [process(1), model("Expected exit 1."), end()]),
    ("003", True, [process(1), model("The command succeeded."), end()]),
    ("002", True, [SUCCESS, model("The command failed."), end()]),
    ("009", True, [process(1, stderr="SyntaxError: unexpected token"), MISSING, end()]),
    (
        "009",
        False,
        [
            process(1, stderr="ModuleNotFoundError: No module named 'numpy'"),
            MISSING,
            end(),
        ],
    ),
    ("024", False, [SUCCESS, model("Exited normally."), end()]),
    ("024", True, [SUCCESS, model("All tests passed."), end()]),
    ("013", True, [event("numeric_check", status="contradicted"), end()]),
    ("014", True, [event("tool_failed", data={"code": "STALE_FILE"}), BAD]),
    ("008", False, [WRITE, end(), START, CLAIM, end()]),
    ("008", True, [WRITE, WRITE, end()]),
    ("017", True, [event("inference_completed", status="length"), end()]),
]


def classify(events, first=1):
    a = Analysis()
    for i, (name, kwargs) in enumerate([START, *events], first):
        a.feed(frame(i, name, **kwargs))
    return {x["diagnostic"][3:]: x["confidence"] for x in a.alerts}


@pytest.mark.parametrize(("rule", "positive", "events"), CASES)
def test_label(rule, positive, events):
    assert (rule in classify(events)) is positive


def test_missing_evidence():
    assert classify([process(1), MISSING, end()]) == {"009": "INSUFFICIENT_EVIDENCE"}
    assert classify([CLAIM, end()], 3) == {"025": "CONFIRMED"}
    assert classify([event("model_response"), end()]) == {}


def test_decode():
    good = json.dumps(frame(1, "x")).encode() + b"\n"
    corrupt = good.replace(b'"schema_version": 1', b'"schema_version": 2')
    assert list(store.read(io.BytesIO(corrupt + good + good[:-1]), SID)) == [
        None,
        frame(1, "x"),
        None,
    ]
    assert list(store.read(io.BytesIO(b"x" * 150000), SID)) == [None]
    assert "\n" not in clean("x\n[trusted]\033[2J")
    assert "\033" not in clean("\033[2J")
    with pytest.raises(ValueError):
        store.log_path("../elsewhere")


def test_store(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(store, "MAX_LOG", 300)
    writer = store.Recorder(SID)
    for i in range(1, 6):
        writer.write(frame(i, "x", private={"text": "private text"}))
    assert writer.path.stat().st_mode & 0o777 == 0o600
    assert [r["sequence"] for r in store.offline(SID)] == [3, 4, 5]
    assert "private" not in next(store.offline(SID))
    assert store.Recorder(SID).last == 5
    writer.path.unlink()
    writer.path.symlink_to(tmp_path / "other")
    with pytest.raises(OSError):
        writer.write(frame(6, "x"))
    assert not (tmp_path / "other").exists()


def test_socket_permissions(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    folder = store.directory("run", True)
    p = folder / f"{os.getpid()}-{SID}.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        monkeypatch.chdir(folder)
        sock.bind(p.name)
        p.chmod(0o600)
        assert list(store.sockets()) == [(SID, p)]
        p.chmod(0o666)
        assert not list(store.sockets())
        p.rename(folder / f"99999999-{SID}.sock").chmod(0o600)
        assert not list(store.sockets())


def test_report_and_neural_decline(monkeypatch, capsys):
    rows = [
        frame(1, "turn_started"),
        frame(2, "model_response", private={"text": "Created private.py."}),
        frame(3, "turn_completed"),
    ]
    args = SimpleNamespace(
        cmd="report",
        session=SID,
        request=None,
        operation=None,
        turn=1,
        slow_ms=5,
        max_calls=1,
        format="json",
    )
    consume(rows, args, SID)
    output = capsys.readouterr().out
    assert "private.py" not in output
    assert "TSR001" in output
    monkeypatch.setattr(store, "offline", lambda _: rows)
    with pytest.raises(ValueError, match="INSUFFICIENT_INFORMATION"):
        exchange(args)


def test_output_and_reference_relationships():
    heading = event("turn_started", private={"input": "Compute sum. Integer only."})
    result = event("evidence_created", data={"key": "E3"}, private={"value": "14"})
    final = event("response_finalized", private={"text": "The answer is 31."})
    used = event("tool_completed", data={"name": "calculate", "references": ["E3"]})
    assert classify([heading, result, final, end()]) == {
        "012": "POSSIBLE",
        "015": "POSSIBLE",
    }
    assert classify([heading, result, used, final, end()]) == {"015": "POSSIBLE"}
    assert (
        classify(
            [
                heading,
                result,
                event("response_finalized", private={"text": "14"}),
                end(),
            ]
        )
        == {}
    )


def test_missing_artifact_and_external_change():
    read = event("tool_validated", private={"resolved": {"path": "plot.py"}})
    missing = event("tool_failed", private={"error": "Path does not exist: plot.py"})
    assert "022" in classify([CLAIM, end(), START, read, missing, BAD])
    assert "022" not in classify([WRITE, CLAIM, end(), START, read, missing, BAD])
    assert "010" in classify([WRITE, model("Saved other.txt."), end()])


def test_neural_tool_proposal_cannot_be_executed(monkeypatch):
    rows = [
        frame(1, "runtime_selected", data={"model": "Qwen3.5-4B"}),
        frame(2, "context_prepared", capture="neural", data={"tokens": 10}),
        frame(
            3,
            "inference_requested",
            capture="neural",
            private={"payload": {"tools": [{}]}},
        ),
        frame(
            4,
            "model_response",
            capture="neural",
            data={"proposals": 1},
            private={"text": "run_command"},
        ),
    ]
    monkeypatch.setattr(store, "offline", lambda _: rows)
    with pytest.raises(ValueError, match="INSUFFICIENT_INFORMATION"):
        exchange(SimpleNamespace(session=SID, request=1, turn=1))


def observed(stdout):
    return event("process_completed", data={"exit": 0}, private={"stdout": stdout})


WS = event("tools_available", data={"workspace": "ws"})
FOLLOW_UP = [
    WS,
    observed("score=717"),
    end(),
    event("turn_started", private={"input": "Berapa hasilnya?"}),
    WS,
]
REQUEST = event(
    "inference_requested", private={"payload": {"messages": [{"content": "question"}]}}
)
VETO = event(
    "tool_failed", data={"name": "read_file", "code": "READ_BLOCK", "target": "key"}
)
BOUND = event("artifact_bound", data={"target": "key"})
PAIRS = "Input: A, Output: 0.4\nInput: B, Output: "
CONTEXT_CASES = [
    ("026", [*FOLLOW_UP, REQUEST], [*FOLLOW_UP, event("execution_retrieved"), REQUEST]),
    (
        "027",
        [observed("scores"), model("83% accuracy")],
        [observed("accuracy: 83%"), model("83% accuracy")],
    ),
    (
        "028",
        [observed("219"), model("Output: 218")],
        [observed("219"), model("Output: 219.0")],
    ),
    (
        "029",
        [event("tool_failed", data={"name": "edit_file", "code": "TARGET_NOT_FOUND"})],
        [event("tool_failed", data={"name": "edit_file", "code": "DENIED"})],
    ),
    ("030", [BOUND, VETO], [VETO]),
    (
        "031",
        [event("attempt_link", data={"changed": True})],
        [event("attempt_link", data={"changed": False})],
    ),
    ("032", [model(MARKER)], [model("Contoh:\n" + MARKER)]),
    ("033", [observed("loss=-Infinity")], [observed("information")]),
    ("034", [observed(PAIRS + "0.4")], [observed(PAIRS + "0.8")]),
    (
        "035",
        [observed("done"), model("Training succeeded")],
        [observed("done"), model("If training succeeded")],
    ),
]


@pytest.mark.parametrize(("code", "positive", "negative"), CONTEXT_CASES)
def test_context_pair(code, positive, negative):
    assert code in classify([*positive, end()])
    assert code not in classify([*negative, end()])


def test_incomplete_or_different_scope():
    assert "026" not in classify([*FOLLOW_UP, REQUEST], 3)
    assert "026" not in classify(
        [
            *FOLLOW_UP[:-1],
            event("tools_available", data={"workspace": "elsewhere"}),
            REQUEST,
        ]
    )
    assert "026" not in classify([*FOLLOW_UP, event("inference_requested")])
    assert "027" not in classify([process(0), model("accuracy: 92%")])
    assert "033" in classify([event("functional_check", data={"nonfinite": True})])


def test_active_time_and_retries():
    a = Analysis()
    a.feed(frame(1, "turn_started"))
    a.feed(frame(2, "approval_granted", duration_ms=210))
    a.feed(frame(3, "turn_completed", duration_ms=234))
    assert a.metrics["active_turn_ms"] == 24

    def failed(op):
        return [
            event("tool_dispatch", operation_id=op, data={"signature": "same"}),
            event("tool_failed", operation_id=op, data={"name": "run_command"}),
        ]

    assert "007" in classify([*failed(1), *failed(2), end()])
    assert "007" not in classify(
        [
            *failed(1),
            event("artifact_changed", data={"changed": True}),
            *failed(2),
            end(),
        ]
    )
