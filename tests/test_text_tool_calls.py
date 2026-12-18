"""Custom GGUF templates that show tools to the model but whose calls llama.cpp cannot parse.

Measured on llama.cpp b13041: SmolLM3 writes `<tool_call>{...}</tool_call>` and Granite 3.3 writes
`[{"name": ..., "arguments": {...}}]` as reply text. SmolLM3's template drops an assistant message's
`tool_calls` from the prompt, so Raven keeps the call's own text in history after parsing these exact forms.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from raven.agent import AuthorizationDecision, build_agent_session, run_agent_turn
from raven.engine import control
from raven.engine.control import ModelCapabilities
from raven.engine.stream import ToolCall, _StreamOutcome, _ToolTextGuard, _stream_completion, _text_tool_call
from raven.errors import RavenError
from raven.tui.foreground import Foreground, InteractiveSession

SMOLLM3 = '\n<tool_call>\n{"name": "read_file", "arguments": {"path": "notes.txt"}}\n</tool_call>'
GRANITE = '[{"arguments": {"expression": "1234 * 5678"}, "name": "calculate"}]'


class CapabilityTests(unittest.TestCase):
    def caps(self, template):
        with patch("raven.engine.control._http_get_json", return_value=(200, {"chat_template_caps": template})):
            return control._runtime_capabilities(1)

    def test_tools_shown_but_not_parsed_are_read_from_text(self):
        caps = self.caps({"supports_tool_calls": False, "supports_tools": True})
        self.assertTrue(caps.tool_text)
        self.assertFalse(caps.tools_unsupported)

    def test_template_without_tools_stays_unsupported(self):
        self.assertTrue(self.caps({"supports_tool_calls": False, "supports_tools": False}).tools_unsupported)
        self.assertTrue(self.caps({"supports_tool_calls": False}).tools_unsupported)

    def test_native_and_unknown_support_never_use_text_calls(self):
        for template in ({"supports_tool_calls": True, "supports_tools": True}, {"supports_tools": True}):
            caps = self.caps(template)
            self.assertFalse(caps.tool_text)
            self.assertFalse(caps.tools_unsupported)


class ParseTests(unittest.TestCase):
    def test_measured_forms(self):
        self.assertEqual(_text_tool_call(SMOLLM3, "stop"),
                         ToolCall("", "read_file", '{"path": "notes.txt"}', SMOLLM3))
        self.assertEqual(_text_tool_call(GRANITE, "stop"),
                         ToolCall("", "calculate", '{"expression": "1234 * 5678"}', GRANITE))
        bare = '\n{"name": "calculate", "arguments": {"expression": "2 * 3"}}'
        self.assertEqual(_text_tool_call(bare, "stop").name, "calculate")
        self.assertEqual(_text_tool_call('<tool_call>{"name": "list_files", "arguments": "{}"}', "stop").arguments, "{}")

    def test_answers_stay_answers(self):
        for text in ("The meeting starts at nine.", '{"region": "Lab", "grams": 0.3}', "[1, 2, 3]",
                     '{"name": "Ada"}', "[link](https://example.com)", '{"name": "x", "arguments": 3}'):
            self.assertIsNone(_text_tool_call(text, "stop"), text)

    def test_unusable_calls_are_errors(self):
        with self.assertRaisesRegex(RavenError, "multiple"):
            _text_tool_call(SMOLLM3 + SMOLLM3, "stop")
        with self.assertRaisesRegex(RavenError, "multiple"):
            _text_tool_call('[{"name": "a", "arguments": {}}, {"name": "b", "arguments": {}}]', "stop")
        for text in ('<tool_call>{"name": "read_file", "arguments": {"path": ', "<tool_call>read notes.txt</tool_call>",
                     SMOLLM3 + "\nDone."):
            with self.assertRaisesRegex(RavenError, "raw tool-call"):
                _text_tool_call(text, "stop")
        with self.assertRaisesRegex(RavenError, "byte limit"):
            _text_tool_call('{"name": "write_file", "arguments": {"content": "%s"}}' % ("x" * 70_000), "stop")

    def test_cut_off_call_is_reported_as_truncated(self):
        text = '<tool_call>{"name": "write_file", "arguments": {"path": "a.txt", "content": "x'
        self.assertEqual(_text_tool_call(text, "length"), ToolCall("", "", "", text))


class StreamTests(unittest.TestCase):
    def test_guard_holds_possible_calls_only_in_text_mode(self):
        shown = []
        guard = _ToolTextGuard(shown.append, text_tools=True)
        for part in ("\n<tool", "_call>", '{"name"'):
            guard.feed(part)
        self.assertEqual(shown, [])
        with self.assertRaisesRegex(RavenError, "raw tool-call"):
            _ToolTextGuard(shown.append).feed("<tool_call>")
        prose = _ToolTextGuard(shown.append, text_tools=True)
        prose.feed("Nine.")
        self.assertEqual(shown, ["Nine."])

    def test_streamed_call_becomes_a_tool_call_and_is_never_shown(self):
        from test_run import _sse_event, sse_server
        chunks = (*(_sse_event([{"index": 0, "delta": {"content": part}}]) for part in (SMOLLM3[:12], SMOLLM3[12:])),
                  _sse_event([{"index": 0, "delta": {}, "finish_reason": "stop"}]), b"data: [DONE]\n\n")
        shown = []
        with sse_server(lambda *_: (200, chunks)) as port:
            outcome = _stream_completion(port, "raven-test", {"messages": []}, allow_tool_calls=True,
                                         text_tools=True, on_text=shown.append)
            self.assertEqual(outcome.tool_calls, (ToolCall("", "read_file", '{"path": "notes.txt"}', SMOLLM3),))
            self.assertEqual((outcome.text, shown), ("", []))
            # The verified Default path is unchanged: raw call text from a parsing runtime is an error.
            with self.assertRaisesRegex(RavenError, "raw tool-call"):
                _stream_completion(port, "raven-test", {"messages": []}, allow_tool_calls=True, on_text=shown.append)
            # Without tools in the request, text is never read as a call.
            self.assertEqual(_stream_completion(port, "raven-test", {"messages": []}, text_tools=True).text, SMOLLM3)


class AgentTests(unittest.TestCase):
    def test_text_call_runs_and_its_text_stays_in_history(self):
        with TemporaryDirectory() as tmp:
            Path(tmp, "notes.txt").write_text("Teh meeting starts at nine.\n", encoding="utf-8")
            agent = build_agent_session(tmp)
            seen = []

            def fake_stream(_port, _alias, payload, **kwargs):
                seen.append((list(payload["messages"]), kwargs["text_tools"]))
                if len(seen) == 1:
                    return _StreamOutcome("", "stop", 100, 20, 40.0, tool_calls=(
                        ToolCall("", "read_file", '{"path": "notes.txt"}', SMOLLM3),))
                return _StreamOutcome("nine", "stop", 150, 2, 40.0)

            with patch("raven.chat.turn._count_context_tokens", return_value=100), \
                    patch("raven.agent.loop._stream_completion", side_effect=fake_stream):
                reply = run_agent_turn(1234, "alias", "Read notes.txt. What time does the meeting start?",
                                       agent=agent, context_size=8192, text_tools=True,
                                       on_authorize=lambda _request: AuthorizationDecision(True))
        self.assertEqual((reply.text, reply.tool_steps, reply.effects[0].status), ("nine", 1, "ok"))
        messages, text_tools = seen[1]
        self.assertTrue(text_tools)
        self.assertEqual(messages[-2], {"role": "assistant", "content": SMOLLM3})
        self.assertEqual(messages[-1]["role"], "tool")
        self.assertIn("Teh meeting starts at nine.", messages[-1]["content"])

    def test_workspace_is_open_to_text_calls(self):
        caps = ModelCapabilities(tools=False, tool_text=True)
        manager = Mock(capabilities=caps)
        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp)
            chat = InteractiveSession(manager, None, 64)
            self.assertIn("Workspace set to", chat.workspace_command(f"/workspace {tmp}"))
            self.assertNotIn("Tools unavailable", chat.tools_status())
            op = Foreground(manager, None, agent, "Read notes.txt", 64, False)
            with patch("raven.tui.foreground.run_agent_turn", return_value=Mock()) as generate:
                op.generate(1, "local", Mock(), on_text=None, on_event=None, on_authorize=None, on_notice=None)
            op.finish()
        self.assertTrue(generate.call_args.kwargs["text_tools"])

    def test_one_shot_workspace_reads_the_runtime_capabilities(self):
        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp)
            op = Foreground(None, None, agent, "Read notes.txt", 64, False)
            with patch("raven.tui.foreground._runtime_capabilities",
                       return_value=ModelCapabilities(tools=False, tool_text=True)), \
                    patch("raven.tui.foreground.run_agent_turn", return_value=Mock()) as generate:
                op.generate(1, "local", Mock(), on_text=None, on_event=None, on_authorize=None, on_notice=None)
            op.finish()
        self.assertTrue(generate.call_args.kwargs["text_tools"])


if __name__ == "__main__":
    unittest.main()
