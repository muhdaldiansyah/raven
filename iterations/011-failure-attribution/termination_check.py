"""Deterministic (no LLM, no network) checks of terminal behaviour when tools are exhausted.

Uses the regression suite's scripted-model helpers. Each scenario reports whether the
turn ends with a controlled reply or an exception, and what streamed before it.

    python3 -B iterations/011-failure-attribution/termination_check.py
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_reading import Script, call, run  # noqa: E402
from raven.errors import RavenError  # noqa: E402

RAW_CALL = '<tool_call>\n<function=web_find>\n<parameter=source_id>\n6\n</parameter>\n</function>\n</tool_call>'
SCENARIOS = {
    # Three tool steps, then the tool-less final call answers in text (the tested path).
    "budget_then_text": (Script(call("web_fetch", target="https://example.com/a"), call("web_find", source_id="6", query="x"),
                                call("web_find", source_id="6", query="y"), "Answer [6]."), "Read https://example.com/a"),
    # Same, but the tool-less final call writes a tool call as text (baseline find-en-rfc418, budget-*).
    "budget_then_raw_call": (Script(call("web_fetch", target="https://example.com/a"), call("web_find", source_id="6", query="x"),
                                    call("web_find", source_id="6", query="y"), RAW_CALL), "Read https://example.com/a"),
    # Answer text, then a raw call after it (partial answer already streamed).
    "budget_then_text_and_raw_call": (Script(call("web_fetch", target="https://example.com/a"), call("web_find", source_id="6", query="x"),
                                             call("web_find", source_id="6", query="y"), "Partial answer [6].\n" + RAW_CALL),
                                      "Read https://example.com/a"),
    # A repeated call forces final_only one step early.
    "repeat_then_raw_call": (Script(call("web_fetch", target="https://example.com/a"),
                                    call("web_fetch", target="https://example.com/a"), RAW_CALL), "Read https://example.com/a"),
}
rows = {}
for name, (script, prompt) in SCENARIOS.items():
    try:
        reply, _, _ = run(script, prompt)
        rows[name] = {"outcome": "reply", "text": reply.text, "notes": list(reply.notes),
                      "inference_calls": reply.inference_calls}
    except RavenError as error:
        rows[name] = {"outcome": "error", "error": str(error), "inference_calls": len(script.payloads)}
    rows[name]["final_request"] = {"tool_choice": script.payloads[-1].get("tool_choice"),
                                   "tools": [t["function"]["name"] for t in script.payloads[-1].get("tools", [])]}
print(json.dumps(rows, indent=1))
(Path(__file__).resolve().parent / "termination-check.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
