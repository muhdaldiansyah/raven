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
from raven.engine.stream import RawToolOutput, ToolCall, _StreamOutcome, _ToolTextGuard, _stream_completion, _text_tool_call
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

    def test_native_cutoff_is_drained_and_hidden(self):
        from test_run import _sse_event, sse_server
        chunks = (_sse_event([{"index": 0, "delta": {"content": "<tool_"}}]),
                  _sse_event([{"index": 0, "delta": {"content": "call>\n<function=write_file>partial"}}]),
                  _sse_event([{"index": 0, "delta": {}, "finish_reason": "length"}],
                             usage={"prompt_tokens": 30, "completion_tokens": 64}),
                  b"data: [DONE]\n\n")
        shown = []
        with sse_server(lambda *_: (200, chunks)) as port, self.assertRaises(RawToolOutput) as raised:
            _stream_completion(port, "raven-test", {"messages": []}, allow_tool_calls=True, on_text=shown.append)
        self.assertEqual(raised.exception.tokens, 64)
        self.assertEqual(shown, [])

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
    def test_single_file_constraints_are_scoped(self):
        from raven.agent.execution import single_file_note
        self.assertIn("Zero imports", single_file_note("Write a program in one file without Python libraries", 2048))
        self.assertIn("write_file", single_file_note("Buat kode dalam satu berkas", 1024))
        for question in ("Explain single file code", "Create a program", "Write a poem in one file",
                         "Write a program in one file but do not save it"):
            self.assertEqual(single_file_note(question, 1024), "")

    def test_invalid_standalone_source_never_reaches_approval(self):
        import json
        prompt = "Create a program in one file without any Python libraries"
        def proposed(content):
            call = ToolCall("w", "write_file", json.dumps({"path": "sample.py", "content": content}))
            return _StreamOutcome("", "tool_calls", 100, 40, tool_calls=(call,))
        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp)
            approve = Mock(return_value=AuthorizationDecision(True))
            bad = proposed("from math import sin")
            good = proposed("print(3 ** 2)")
            with patch("raven.agent.loop._stream_completion", side_effect=[bad, proposed("def f(:")]):
                reply = run_agent_turn(1, "local", prompt, agent=agent, on_authorize=approve)
            self.assertEqual(reply.check_outcome, "incomplete")
            approve.assert_not_called()
            self.assertFalse(Path(tmp, "sample.py").exists())
            with patch("raven.agent.loop._stream_completion", side_effect=[
                    bad, good, _StreamOutcome("It works!", "stop", 111, 1)]):
                reply = run_agent_turn(1, "local", prompt, agent=agent, on_authorize=approve)
            self.assertIn("not been verified", reply.text)
            self.assertEqual(approve.call_count, 1)
            self.assertEqual(Path(tmp, "sample.py").read_text(), "print(3 ** 2)")

    def test_explicit_python_with_separate_import_constraint(self):
        import json
        from raven.agent.execution import single_file_note

        prompt = "write 1 file python code raw neural network without any library, pure math only"
        self.assertIn("Zero imports", single_file_note(prompt, 2048))
        for q in ("Write one file of Python code without external libraries",
                  "Write one file of Python code without third-party imports",
                  "Write one file of Python code without any library except math",
                  "Write one file of Python code without any library, except math",
                  "Write one file of JavaScript code without any library"):
            self.assertNotIn("Zero imports", single_file_note(q, 2048))

        def proposal(content):
            args = json.dumps({"path": "model.py", "content": content})
            return _StreamOutcome("", "tool_calls", 100, 40,
                                  tool_calls=(ToolCall("w", "write_file", args),))

        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp, confirm_reads=True)
            approve = Mock(return_value=AuthorizationDecision(True))
            shown = []
            steps = [proposal("import math\nimport random"), proposal("print(2 ** 3)"),
                     _StreamOutcome("I created the file and trained it.", "stop", 210, 12)]
            with patch("raven.agent.loop._stream_completion", side_effect=steps):
                reply = run_agent_turn(1, "local", prompt, agent=agent, on_authorize=approve,
                                       on_text=shown.append, stop_on_denial=True)
            self.assertEqual(approve.call_count, 1)
            self.assertEqual(Path(tmp, "model.py").read_text(), "print(2 ** 3)")
            self.assertIn("Dependency restrictions: PASS", reply.verification_status)
            self.assertIn("Saved model.py", reply.text)
            self.assertIn("not been verified", reply.text)
            self.assertNotIn("trained", reply.text)
            self.assertEqual("".join(shown), reply.text)
            self.assertEqual(reply.output_tokens, 92)

    def test_dynamic_python_is_not_approved_as_import_free(self):
        from raven.agent.python_checks import standalone_issue
        for source in ('exec("import math")', 'load = __import__', 'eval("1+1")'):
            with self.subTest(source=source):
                self.assertTrue(standalone_issue({"path": "trial.py", "content": source}))

    def test_approved_write_and_passing_checks_are_not_a_training_receipt(self):
        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp, confirm_reads=True)
            write = ToolCall("w", "write_file", '{"path":"demo.py","content":"print(1)"}')
            steps = [_StreamOutcome("", "tool_calls", 100, 40, tool_calls=(write,)),
                     _StreamOutcome("The model was trained successfully.", "stop", 120, 11)]
            with patch("raven.agent.loop._stream_completion", side_effect=steps), \
                    patch("raven.agent.loop._ToolTurn.final_evidence", return_value=("checks passed", "passed")):
                reply = run_agent_turn(1, "local", "Write one file of Python code without imports",
                                       agent=agent, on_authorize=lambda req: AuthorizationDecision(True))
            self.assertEqual(reply.check_outcome, "passed")
            self.assertIn("Saved demo.py", reply.text)
            self.assertNotIn("trained", reply.text)

    def test_saved_file_is_distinct_from_unverified_execution(self):
        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp, confirm_reads=True)
            write = ToolCall("w", "write_file", '{"path":"demo.py","content":"print(1)"}')
            steps = [_StreamOutcome("", "tool_calls", 100, 40, tool_calls=(write,)),
                     _StreamOutcome("I created demo.py and trained it.", "stop", 120, 11)]
            shown = []
            with patch("raven.agent.loop._stream_completion", side_effect=steps):
                reply = run_agent_turn(1, "local", "Write one file of Python code", agent=agent,
                                       on_authorize=lambda req: AuthorizationDecision(True), on_text=shown.append)
            self.assertEqual(Path(tmp, "demo.py").read_text(), "print(1)")
            self.assertIn("Saved demo.py", reply.text)
            self.assertIn("unverified", reply.text)
            self.assertEqual(reply.check_outcome, "incomplete")
            self.assertNotIn("trained", "".join(shown))
            self.assertEqual("".join(shown), reply.text)

    def test_native_raw_retry_checks_approval_and_counts_discarded_tokens(self):
        for approved in (False, True):
            with self.subTest(approved=approved), TemporaryDirectory() as tmp:
                agent = build_agent_session(tmp, confirm_reads=True)
                authorize = Mock(return_value=AuthorizationDecision(approved))
                write = ToolCall("id", "write_file", '{"path":"n.txt","content":"complete"}')
                steps = [RawToolOutput(80), _StreamOutcome("", "tool_calls", 100, 20, tool_calls=(write,)),
                         _StreamOutcome("Done.", "stop", 110, 2)]
                with patch("raven.agent.loop._stream_completion", side_effect=steps) as generate:
                    reply = run_agent_turn(1, "local", "Create n.txt", agent=agent, max_tokens=80,
                                           on_authorize=authorize, stop_on_denial=True)
                self.assertEqual(authorize.call_count, 1)
                self.assertEqual(len(reply.effects), 1)
                self.assertEqual(reply.output_tokens, 102 if approved else 100)
                self.assertIn("invalid or cut off", generate.call_args_list[1].args[2]["messages"][2]["content"])
                self.assertEqual(Path(tmp,"n.txt").exists(), approved)
                if approved:
                    self.assertEqual(Path(tmp,"n.txt").read_text(), "complete")

    def test_repeated_raw_replies_stop_without_dispatch(self):
        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp)
            approve, shown = Mock(), []
            with patch("raven.agent.loop._stream_completion", side_effect=RawToolOutput(64)) as generate:
                reply = run_agent_turn(1, "local", "Write a program", agent=agent,
                                       on_text=shown.append, on_authorize=approve)
            self.assertEqual(generate.call_count, 2)
            approve.assert_not_called()
            self.assertEqual(reply.check_outcome, "incomplete")
            self.assertEqual(reply.output_tokens, 128)
            self.assertEqual(shown, [reply.text])
            self.assertFalse(reply.effects)

    def test_raw_following_write_cannot_repeat_it(self):
        with TemporaryDirectory() as tmp:
            agent = build_agent_session(tmp)
            approve = Mock(return_value=AuthorizationDecision(True))
            call = ToolCall("id","write_file",'{"path":"note.txt","content":"once"}')
            with patch("raven.agent.loop._stream_completion", side_effect=[
                    _StreamOutcome("", "tool_calls", 100, 18, tool_calls=(call,)), RawToolOutput(60)]) as generate:
                reply = run_agent_turn(1, "local", "Create note.txt", agent=agent, on_authorize=approve)
            self.assertEqual(reply.check_outcome, "incomplete")
            self.assertEqual((generate.call_count, approve.call_count, len(reply.effects)), (2,1,1))
            self.assertEqual(Path(tmp, "note.txt").read_text(), "once")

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
