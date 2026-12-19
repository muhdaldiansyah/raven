"""Exercise all four benchmark paths with a canned model reply and one public PDF."""
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import run
from audit import HERE, manifest
from diagnose import pagination, reference_pages, window
from raven.engine.profiles import DEFAULT_METAL
from raven.engine.server import Identity
from raven.engine.stream import ToolCall, _StreamOutcome


def simulated_stream(port, alias, payload, **kwargs):
    if kwargs.get("allow_tool_calls") and payload["messages"][-1]["role"] != "tool":
        call = ToolCall(id="smoke", name="read_file", arguments='{"path":"ecma404.pdf"}')
        return _StreamOutcome("", "tool_calls", 100, 10, tool_calls=(call,))
    if kwargs.get("on_text"):
        kwargs["on_text"]("Simulated reply.")
    return _StreamOutcome("Simulated reply.", "stop", 100, 10)


def check_diagnostics():
    lines = ["é" * 40] * 245

    def read(start):
        return window("fixture.pdf", lines, start)[1]

    clipped, complete = window("fixture.pdf", lines, 1)
    assert "lines 1-200" in clipped and len(clipped.encode()) <= 12288
    assert 1 < max(complete) < 200
    assert pagination("fixture.pdf", lines, read, resume=False)["missing_complete_lines"] > 0
    assert pagination("fixture.pdf", lines, read, resume=True)["missing_complete_lines"] == 0
    lines = ["é" * 7000]
    try:
        pagination("fixture.pdf", lines, read, resume=True)
    except ValueError as exc:
        assert "exceeds the tool budget" in str(exc)
    else:
        raise AssertionError("An oversized first line must stop replay")
    pages = ["3.1. Contents", "", "", "3.1. Actual section", "Continued"]
    selected = reference_pages(pages, "Explain Section 3.1", [2, 3, 4], disambiguate=True)
    assert selected == [2, 4, 5]


def main():
    check_diagnostics()
    child = SimpleNamespace(poll=lambda: None)
    running = SimpleNamespace(connection=(1, "fixture", child, ""), profile=DEFAULT_METAL,
                              identity=Identity("Qwen3.5-4B", "llama.cpp b13368", "fixture", "conventional"))
    doc = next(doc for doc in manifest() if doc["id"] == "ecma404")
    cases = {"ecma404": [{"id": "first", "question": "What is JSON?"},
                         {"id": "followup", "question": "What does ECMA say about duplicated names?"}]}
    output = StringIO()
    cap = SimpleNamespace(context=32768, tools_unsupported=False, tool_text=False)
    with (TemporaryDirectory(dir=HERE / "corpus", prefix="smoke-") as temp,
          patch.object(run, "_stream_completion", simulated_stream),
          patch.object(run, "count_input", return_value=100),
          patch.object(run.control, "_runtime_capabilities", return_value=cap),
          patch("raven.chat.turn._count_context_tokens", return_value=100)):
        args = SimpleNamespace(arms="ABCD", out=Path(temp), corpus=HERE / "corpus", pages=None,
                               poppler_layout=False, adaptive_text=False, reformulate=False, indonesian_answer=False)
        run.experiment(running, args, [doc], cases, output)
        diagnostic = StringIO()
        args.arms, args.pages, args.poppler_layout = "B", [11], True
        run.experiment(running, args, [doc], {"ecma404": cases["ecma404"][:1]}, diagnostic)
        manual = json.loads(diagnostic.getvalue())
        evidence = manual["request_steps"][0]["request"]["messages"][-1]["content"]
        assert manual["selected_pdf_pages"] == [11] and evidence.count("[Physical PDF page ") == 1
        assert "[Physical PDF page 11]" in evidence
        assert "does not require that name strings be unique" in " ".join(evidence.split())
    rows = [json.loads(line) for line in output.getvalue().splitlines()]
    assert len(rows) == 8 and all(row["finish"] == "stop" for row in rows), rows
    for row in rows:
        if row["arm"] == "A":
            initial, continuation = row["request_steps"]
            assert initial["request"]["messages"][-1]["role"] == "user"
            assert continuation["request"]["messages"][-1]["role"] == "tool"
            for step in row["request_steps"]:
                assert step["bytes"] == len(run.encode_request(step["request"]))
    assert any("untrusted workspace data" in message["content"] for row in rows if row["arm"] == "A"
               for step in row["request_steps"] for message in step["request"]["messages"] if message["role"] == "tool")
    for turn in (1, 2):
        assert len({tuple(row["selected_pdf_pages"]) for row in rows if row["arm"] != "A" and row["turn"] == turn}) == 1
    assert any(part["type"] == "image_ref" for row in rows if row["arm"] == "D"
               for step in row["request_steps"] for part in step["request"]["messages"][-1]["content"])
    assert "base64," not in output.getvalue()
    print("Two simulated turns per arm passed with Raven read_file and real page rendering.")


if __name__ == "__main__":
    main()
