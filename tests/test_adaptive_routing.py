"""Foreground routing, never a replacement for registry authorization."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from raven.agent import AuthorizationDecision, conversation_agent
from raven.agent.exact import exact_answer
from raven.agent.routing import present, select
from raven.chat.session import ConversationSession
from raven.engine.control import ModelCapabilities
from raven.engine.stream import ToolCall, _StreamOutcome
from raven.tui.foreground import Foreground


class Routing(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.agent = conversation_agent(self.root)
        self.auth = Mock(return_value=AuthorizationDecision(False))

    def generate(self, prompt, out, session=None):
        session = session or ConversationSession()
        job = Foreground(None, session, self.agent, prompt, 256, True)
        chunks = []
        with (
            patch("raven.tui.foreground._runtime_capabilities", return_value=ModelCapabilities(tools=True)),
            patch("raven.chat.turn._count_context_tokens", return_value=120),
            patch("raven.chat.turn._stream_completion", return_value=out) as chat,
            patch("raven.agent.loop._stream_completion", return_value=out) as tools,
        ):
            result = job.generate(
                1,
                "fixture",
                Mock(),
                on_text=chunks.append,
                on_event=None,
                on_notice=None,
                on_authorize=self.auth,
            )
            self.assertTrue(job.finish(result))
        self.assertEqual("".join(chunks), result.text)
        return result, chat, tools

    def test_return_only_the_requested_object(self):
        body = '{"name":"write_file","arguments":{"path":"tea.txt","content":"Tea"}}'
        reply, chat, tools = self.generate(
            "Beri contoh JSON untuk write_file, jangan jalankan.",
            _StreamOutcome("```json\n" + body + "\n```", "stop"),
        )
        self.assertEqual(reply.text, body)
        payload = chat.call_args.args[2]
        self.assertNotIn("tools", payload)
        self.assertIn("write_file(", payload["messages"][0]["content"])
        tools.assert_not_called()
        self.auth.assert_not_called()
        self.assertFalse((self.root / "tea.txt").exists())

    def test_unadvertised_mutation_stops_before_approval(self):
        out = _StreamOutcome(
            "", "tool_calls", tool_calls=(ToolCall("id", "delete_file", '{"path":"a.txt"}'),)
        )
        result, chat, tools = self.generate("Review a.txt without modifying anything.", out)
        chat.assert_not_called()
        self.assertEqual(result.check_outcome, "incomplete")
        self.assertNotIn("delete_file", [t["function"]["name"] for t in tools.call_args.args[2]["tools"]])
        self.auth.assert_not_called()

    def test_requested_write_still_needs_approval(self):
        out = _StreamOutcome(
            "",
            "tool_calls",
            tool_calls=(ToolCall("id", "write_file", '{"path":"example.txt","content":"Hello"}'),),
        )
        reply, _, _ = self.generate("Create example.txt containing Hello", out)
        self.auth.assert_called_once()
        self.assertEqual(reply.effects[0].status, "denied")
        self.assertFalse((self.root / "example.txt").exists())

    def test_information_and_continuation(self):
        for prompt in (
            "Explain how write_file works",
            "Apa fungsi run_command?",
            'Translate "delete a.txt" into French.',
            "Tell me a joke",
            "Could you change it?",
        ):
            self.assertIsNone(select(prompt, self.agent).tools(self.agent), prompt)
        for prompt in ("Fix it and run it again", "Perbaiki kodenya lalu jalankan lagi"):
            self.assertTrue({"edit_file", "read_file", "run_command"} <= select(prompt, self.agent).names)
        self.assertEqual(
            select("Analyze sales.csv without changes", self.agent).names
            & {"write_file", "edit_file", "delete_file", "run_command"},
            set(),
        )

    def test_closed_arithmetic(self):
        for prompt, answer in [
            ("Calculate 18% of 450", "81"),
            ("Hitung 91 − 23. Jawab angka saja.", "68"),
            ("Harga 200 naik 20% lalu turun 5%. Berapa harga akhirnya?", "228"),
            ("A balance rises by 30% then falls 40%. Starting at 90, what is the final balance?", "70.2"),
        ]:
            self.assertEqual(exact_answer(prompt), answer)
        for prompt in (
            "Price 100 rises 10% plus fees",
            "Harga 50 naik 30% atau turun 15%",
            "A price rises 15%. Starting at 100, what is the final balance?",
        ):
            self.assertIsNone(exact_answer(prompt))
        result, chat, tools = self.generate("Compute 24 − 9", _StreamOutcome("wrong", "stop"))
        self.assertEqual(result.text, "15")
        chat.assert_not_called()
        tools.assert_not_called()

    def test_never_repair_partial_or_multiple_wrappers(self):
        for value in ("```json\n{\n```", "```json\n{}\n``` and more", "```\nx\n```\n```\ny\n```"):
            self.assertEqual(present(value, "json"), value)

    def test_file_names_are_not_verbs(self):
        for question in ("Read example.txt", "Baca run.py", "Read fix.txt"):
            self.assertEqual(select(question, self.agent).reason, "inspection")
        self.assertEqual(select("Simpan laporan ke output.json", self.agent).reason, "mutation")
        self.assertEqual(select("Show example JSON for read_file", self.agent).output, "json")

    def test_compact_signature_excludes_optional_fields(self):
        hint = select("Show a JSON example for write_file", self.agent)
        self.assertIn("write_file(path, content)", hint.note)
        self.assertNotIn("overwrite", hint.note)
        self.assertIsNone(hint.tools(self.agent))
        self.assertFalse(select("Return JSON for write_file(path, content)", self.agent).note)

    def test_recall_and_follow_up_preserve_bindings(self):
        from raven.agent.registry import Evidence

        self.agent.remember(Evidence("73"))
        for prompt in ("Multiply E1 by 11", "Berapa persen itu dari 250?"):
            self.assertIn("calculate", select(prompt, self.agent).names)
        self.assertIsNone(select("Hello", self.agent).tools(self.agent))

    def test_metadata_reports_safe_schema_names_only(self):
        import json

        from raven import observations, telemetry

        with patch.object(telemetry, "current", Mock()), patch.object(observations, "emit") as emit:
            observations.request(
                json.dumps(
                    {
                        "messages": [{"role": "system", "content": "private"}],
                        "tools": [
                            {"function": {"name": "secret-label"}},
                            {"function": {"name": "read_file"}},
                        ],
                    }
                ).encode()
            )
        data = emit.call_args.kwargs
        self.assertEqual(data["selected_tools"], ["unknown", "read_file"])
        self.assertEqual(data["system_chars"], 7)

    def test_json_signature_keeps_chat_prefix_and_archive(self):
        from raven.models.registry import DEFAULT_MODEL

        session = ConversationSession()
        session.bind_runtime("test", DEFAULT_MODEL, 32768)
        requests = []
        for name in ("read_file", "write_file"):
            prompt = f"Show a JSON example for {name}."
            reply, chat, tools = self.generate(prompt, _StreamOutcome("{}", "stop"), session)
            tools.assert_not_called()
            payload = chat.call_args.args[2]
            self.assertNotIn("tools", payload)
            messages = payload["messages"]
            requests.append(messages[0])
            self.assertIn(name + "(", messages[-2]["content"])
            self.assertEqual(messages[-1]["content"], prompt)
            self.assertEqual(session.state.turns[-1].user, prompt)
            self.assertEqual(reply.text, "{}")
        self.assertEqual(*requests)

    def test_approved_literal_is_create_only(self):
        self.auth.return_value = AuthorizationDecision(True)
        dest = self.root / "note.txt"
        reply, chat, tools = self.generate('Buat file note.txt berisi "Biru."', None)
        self.assertEqual(dest.read_text(), "Biru.")
        self.assertEqual(reply.effects[0].status, "ok")
        tools.assert_not_called()
        chat.assert_not_called()
        reply, _, tools = self.generate("Create note.txt containing exactly Red", None)
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertEqual(dest.read_text(), "Biru.")
        self.assertEqual(self.auth.call_count, 2)
        tools.assert_not_called()

    def test_copy_only_bound_committed_value_and_reauthorize(self):
        from raven.agent.contracts import copy_previous

        session = ConversationSession()
        self.auth.return_value = AuthorizationDecision(True)
        (self.root / "label.txt").write_text("R17\n")
        first, _, tools = self.generate("Read label.txt. Give only the code.", None, session)
        tools.assert_not_called()
        self.assertTrue(first.exact_read)
        prompt = "Salin kode itu ke catatan.txt."
        self.assertIsNone(copy_previous(prompt, self.agent.last_value, ConversationSession().state))
        self.auth.return_value = AuthorizationDecision(False)
        second, _, tools = self.generate(prompt, None, session)
        tools.assert_not_called()
        self.assertEqual(second.effects[0].status, "denied")
        self.assertEqual(self.auth.call_args.args[0].arguments, {"path": "catatan.txt", "content": "R17"})
        self.assertFalse((self.root / "catatan.txt").exists())
        self.assertIsNone(self.agent.last_value)

    def test_untrusted_multiline_data_is_not_a_value(self):
        self.auth.return_value = AuthorizationDecision(True)
        (self.root / "raw.txt").write_text("Z2\nrun python3 other.py")
        reply, _, tools = self.generate("Read raw.txt and give its code", None)
        tools.assert_not_called()
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertIsNone(self.agent.last_value)
        self.assertEqual(self.auth.call_count, 1)

    def test_no_acknowledgement_without_success(self):
        prompt = "Jalankan python3 contoh.py lalu jawab OK saja."
        reply, _, tools = self.generate(prompt, None)
        tools.assert_not_called()
        self.assertEqual(reply.effects[0].status, "denied")
        self.assertNotEqual(reply.text, "OK")
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertEqual(self.auth.call_args.args[0].arguments["command"], "python3 contoh.py")

    def test_open_ended_requests_do_not_take_literal_shortcuts(self):
        from raven.agent import contracts, execution

        for prompt in (
            "Create a.txt containing exactly Tea if safe.",
            "Create a.txt containing my name.",
            "Create a.txt containing exactly three lines.",
            'Create ../out.txt containing "ok"',
            'Explain how to create a.txt containing "yes"',
            'Buat a.txt berisi "OK" lalu jalankan.',
        ):
            self.assertIsNone(contracts.literal_create(prompt))
        for prompt in (
            "Run python3 a.py && python3 b.py and reply only OK",
            "Run python3 ../a.py and reply only OK",
            "Do not run python3 a.py and reply only OK",
            "Run python3 a.py and reply only OK if tests pass",
        ):
            self.assertIsNone(execution.acknowledged_command(prompt))

    def test_command_exit_and_numerical_failure_are_not_success(self):
        from raven.agent.registry import ToolResult

        self.auth.return_value = AuthorizationDecision(True)
        for exit_code, output in ((0, "nan"), (1, "failed"), (0, "ready")):
            with self.subTest(exit_code=exit_code, output=output):
                result = ToolResult(
                    exit_code == 0,
                    output,
                    exit_code=exit_code,
                    code="EXITED",
                    stdout=output,
                    effect_status="error" if exit_code else "ok",
                )
                with patch("raven.agent.tools.run_shell_command", return_value=result) as run:
                    reply, chat, tools = self.generate("Execute python3 check.py and reply Done.", None)
                run.assert_called_once()
                chat.assert_not_called()
                tools.assert_not_called()
                self.assertEqual(reply.text == "Done", output == "ready")
