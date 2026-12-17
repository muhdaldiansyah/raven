"""Operations and Raven's verdict are shown from the runtime record, readable at 80 columns."""
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from raven.agent import AgentEvent, build_agent_session, run_agent_turn
from raven.engine.stream import ToolCall, _StreamOutcome
from raven.glyphs import _ASCII_GLYPHS, _UNICODE_GLYPHS
from raven.tui.plain import _styled
from raven.tui.render import ConversationEntry, _format_conversation, _format_operation, _format_verdict

QUERY = AgentEvent("tool_done", "", state="ok", tool="query_csv", results=(("E1", "18437.29"),),
                   detail="jan.csv · SELECT SUM(amount) FROM data · 6/6 rows before grouping")
SUM = AgentEvent("tool_done", "", state="ok", tool="calculate", results=(("E3", "46057.13"),),
                 detail="E1 + E2 = 18437.29 + 27619.84 = 46057.13")


def text(fragments):
    return "".join(t for _, t in fragments)


def styled(fragments, style):
    return [t for s, t in fragments if s == style]


class TTY(io.StringIO):
    def isatty(self):
        return True


class OperationDisplayTests(unittest.TestCase):
    def test_result_is_its_own_aligned_line(self):
        shown = text(_format_operation(QUERY, 80, _UNICODE_GLYPHS))
        self.assertEqual(shown, "  ✓ query_csv  jan.csv · SELECT SUM(amount) FROM data · 6/6 rows before grouping\n"
                                "               E1 = 18437.29\n")

    def test_expression_keeps_operands_and_leaves_the_value_to_the_result(self):
        fragments = _format_operation(SUM, 80, _UNICODE_GLYPHS)
        self.assertEqual(text(fragments), "  ✓ calculate  E1 + E2 = 18437.29 + 27619.84\n               E3 = 46057.13\n")
        self.assertEqual(styled(fragments, "class:evidence.id"), ["E1", "E2", "E3"])
        self.assertEqual(styled(fragments, "class:evidence.value"), ["46057.13"])
        self.assertEqual(styled(fragments, "class:tool.ok"), ["✓ "])
        self.assertEqual(styled(fragments, "class:tool.label"), ["calculate"])
        self.assertFalse(any("muted" in s for s, _ in fragments))

    def test_long_operations_wrap_under_the_detail(self):
        grouped = AgentEvent("tool_done", "", state="ok", tool="query_csv", results=(("E1", "3.7"), ("E2", "0.3")),
                             detail="sales.csv · SELECT region, SUM(grams) FROM data GROUP BY region "
                                    "ORDER BY SUM(grams) DESC · 3/3 rows before grouping")
        lines = text(_format_operation(grouped, 80, _UNICODE_GLYPHS)).splitlines()
        self.assertEqual(lines, ["  ✓ query_csv  sales.csv · SELECT region, SUM(grams) FROM data GROUP BY region",
                                 "               ORDER BY SUM(grams) DESC · 3/3 rows before grouping",
                                 "               E1 = 3.7  E2 = 0.3"])
        self.assertTrue(all(len(line) <= 80 for line in lines))

    def test_states_marks_and_ascii(self):
        failed = AgentEvent("tool_error", "", state="failed", tool="calculate",
                            detail="jan.csv changed after it was measured. Query it again for a current value.")
        denied = AgentEvent("tool_denied", "", state="warn", tool="write_file", detail="Denied: Create 'a.txt'?")
        self.assertEqual(styled(_format_operation(failed, 80, _UNICODE_GLYPHS), "class:tool.failed"), ["✗ "])
        self.assertEqual(styled(_format_operation(denied, 80, _UNICODE_GLYPHS), "class:tool.warn"), ["▲ "])
        self.assertTrue(text(_format_operation(failed, 80, _ASCII_GLYPHS)).startswith("  x calculate  jan.csv"))
        self.assertTrue(text(_format_operation(QUERY, 80, _ASCII_GLYPHS)).startswith("  + query_csv  "))

    def test_runtime_text_is_sanitized_and_ids_need_word_boundaries(self):
        event = AgentEvent("tool_done", "", state="ok", tool="read_file", detail="read E1.csv\x1b[2J")
        fragments = _format_operation(event, 80, _UNICODE_GLYPHS)
        self.assertNotIn("\x1b", text(fragments))
        self.assertEqual(styled(fragments, "class:evidence.id"), [])

    def test_verdict_is_separate_and_colored_by_outcome(self):
        status = "Earlier operation (calculate) unsuccessful. Task completion unverified."
        self.assertEqual(text(_format_verdict(status, "unverified", 80, _UNICODE_GLYPHS)),
                         "▲ Earlier operation (calculate) unsuccessful. Task completion unverified.\n")
        for outcome, style in (("unverified", "class:tool.warn"), ("incomplete", "class:tool.failed"),
                               ("passed", "class:tool.ok"), ("", "")):
            fragments = _format_verdict(status, outcome, 40, _UNICODE_GLYPHS)
            self.assertEqual(fragments[0][0], style)
            self.assertTrue(all(len(line) <= 40 for line in text(fragments).splitlines()))
        self.assertEqual(_format_verdict("", "unverified", 80, _UNICODE_GLYPHS), [])

    def test_restored_transcript_matches_the_live_lines(self):
        entries = [ConversationEntry("operation", "", operation=QUERY),
                   ConversationEntry("message", "Total 18437.29", sender="Raven", markdown=True,
                                     verdict=("Task completion unverified.", "unverified"))]
        shown = text(_format_conversation(entries, 80, _UNICODE_GLYPHS, online=False))
        self.assertIn(text(_format_operation(QUERY, 80, _UNICODE_GLYPHS)), shown)
        self.assertIn("\n▲ Task completion unverified.\n", shown)


class PlainColorTests(unittest.TestCase):
    def test_color_only_on_a_capable_terminal(self):
        fragments = _format_operation(SUM, 80, _UNICODE_GLYPHS)
        with patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=False):
            os.environ.pop("NO_COLOR", None)
            colored = _styled(fragments, TTY())
            plain = _styled(fragments, io.StringIO())
        self.assertIn("\x1b[36mE1\x1b[0m", colored)
        self.assertIn("\x1b[1m46057.13\x1b[0m", colored)
        self.assertIn("\x1b[32m✓ \x1b[0m", colored)
        self.assertNotIn("\x1b[90m", colored)
        self.assertEqual(plain, text(fragments))
        for env in ({"NO_COLOR": "1", "TERM": "xterm"}, {"TERM": "dumb"}):
            with self.subTest(env), patch.dict(os.environ, env, clear=False):
                if "NO_COLOR" not in env:
                    os.environ.pop("NO_COLOR", None)
                self.assertEqual(_styled(fragments, TTY()), text(fragments))


class RuntimeEventTests(unittest.TestCase):
    def test_events_carry_the_runtime_record(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "jan.csv").write_text("amount\n0.3\n3.7\n")
        agent = build_agent_session(root)
        calls = [("query_csv", {"path": "jan.csv", "view": "SELECT SUM(amount) FROM data"}),
                 ("calculate", {"expression": "E1 * 2"}), ("calculate", {"expression": "E9 * 2"})]
        responses = iter([*(_StreamOutcome("", "tool_calls", tool_calls=(ToolCall("id", n, json.dumps(a)),))
                            for n, a in calls), _StreamOutcome("8.0", "stop")])
        events, streamed = [], []
        with patch("raven.agent.loop._stream_completion", side_effect=lambda *a, **k: next(responses)):
            reply = run_agent_turn(1, "local", "Double the total in jan.csv, times 2", agent=agent,
                                   on_event=events.append, on_text=streamed.append)
        query, double, unknown = [e for e in events if e.state]
        self.assertEqual((query.tool, query.results), ("query_csv", (("E1", "4.0"),)))
        self.assertEqual((double.state, double.detail, double.results),
                         ("ok", "E1 * 2 = 4.0 * 2 = 8.0", (("E2", "8.0"),)))
        self.assertEqual((unknown.state, unknown.tool), ("failed", "calculate"))
        self.assertTrue(unknown.detail.startswith("Unknown result ID E9"))
        self.assertEqual("".join(streamed), "8.0")
        self.assertIn("unsuccessful", reply.verification_status)


if __name__ == "__main__":
    unittest.main()
