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

    def generate(self, prompt, out):
        session = ConversationSession()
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
