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
from raven.errors import RavenError
from raven.glyphs import _select_glyphs
from raven.tui.foreground import Foreground
from raven.tui.markdown import _render_md_blocks

REFUSAL = "I cannot verify that action without an execution record."
GLYPHS = _select_glyphs()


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

    def stream(self, prompt, text, size=3, agent=True, finish="stop", error=None, statuses=None):
        """Shown text, model output needed before the first piece, the reply and the saved history."""
        shown, sent, session = [], [0], ConversationSession()

        def model(*_, on_text=None, **__):
            for i in range(0, len(text), size):
                sent[0] = min(i + size, len(text))
                if on_text:
                    on_text(text[i:i + size])
            if error:
                raise error
            return _StreamOutcome(text, finish)

        def status(value):
            statuses.append((value, sent[0]))

        job = Foreground(None, session, self.agent if agent else None, prompt, 256, True)
        reply = None
        with (
            patch("raven.tui.foreground._runtime_capabilities", return_value=ModelCapabilities(tools=True)),
            patch("raven.chat.turn._count_context_tokens", return_value=120),
            patch("raven.chat.turn._stream_completion", side_effect=model),
        ):
            try:
                reply = job.generate(1, "fixture", Mock(), on_text=lambda s: shown.append((s, sent[0])),
                                     on_status=status if statuses is not None else None,
                                     on_event=None, on_notice=None, on_authorize=self.auth)
            except (KeyboardInterrupt, RavenError):
                self.assertIsNotNone(error)
            job.finish(reply)
        saved = [turn.assistant for turn in session.state.turns]
        return "".join(s for s, _ in shown), shown[0][1] if shown else None, reply and reply.text, saved

    def test_buffered_chat_reports_progress_without_releasing_unverified_text(self):
        prompt = "Create a backup of my photos."
        for text, first in (("  Backup complete. I ran a command.", 3), ("[Workspace actions: wrote backup]", 1)):
            statuses = []
            shown, needed, reply, saved = self.stream(prompt, text, size=1, statuses=statuses)
            self.assertEqual((shown, needed, reply, saved), (REFUSAL, len(text), REFUSAL, [REFUSAL]))
            self.assertEqual(statuses, [("Generating...", 0), ("Drafting...", first)])

    def test_cancelled_buffered_chat_does_not_publish_or_save_a_draft(self):
        for text in ("", "  \n", "Working..."):
            statuses = []
            result = self.stream("Create a backup of my photos.", text, error=KeyboardInterrupt(), statuses=statuses)
            self.assertEqual(result, ("", None, None, []))
            expected = [("Generating...", 0)]
            if text.strip():
                expected.append(("Drafting...", 3))
            self.assertEqual(statuses, expected)

    def test_streaming_text_keeps_its_normal_status(self):
        for prompt in ("Hello", "Write a greeting for Ana."):
            statuses = []
            self.stream(prompt, "Hi, Ana. How are you?", statuses=statuses)
            self.assertEqual(statuses, [("Generating...", 0)])

    def test_drafted_text_appears_before_the_reply_ends(self):
        text = "Selamat ulang tahun, Ibu. Terima kasih atas kasih sayangmu.\n\nSemoga selalu sehat dan bahagia"
        for prompt in ("Buatkan ucapan ulang tahun yang hangat untuk ibu saya.",
                       "Tolong buatkan pesan singkat yang sopan untuk menolak undangan.",
                       "Write a short thank-you note to a neighbor."):
            for size in (1, 4, 400):
                shown, needed, reply, saved = self.stream(prompt, text, size)
                self.assertEqual((shown, reply, saved), (text, text, [text]))
                self.assertLess(needed, 40 if size < 400 else len(text) + 1)
        shown, _, reply, saved = self.stream(prompt, text, finish="length")
        self.assertEqual((shown, reply, saved), (text, text, []))

    def test_rejected_text_never_appears_while_streaming(self):
        prompt = "Buatkan ucapan untuk ibu saya."
        for claim in ("I have created the note.", "Saya telah menyimpan pesan itu.", "All tests passed", "Accuracy:\n 97",
                      "[Workspace actions: wrote note.txt]"):
            for size in (1, 2, 5, 400):
                shown, _, reply, saved = self.stream(prompt, f"Baik. Ini teksnya.\n{claim}\nSelesai.", size)
                self.assertNotIn(claim, shown)
                self.assertNotIn("Selesai", shown)
                self.assertIn(" ".join(shown.split()), [before + REFUSAL for before in (
                    "", "Baik. ", "Baik. Ini teksnya. ", "Baik. Ini teksnya. Accuracy: ")])
                self.assertEqual((reply, saved), (REFUSAL, [REFUSAL]))

    def test_pieces_join_to_the_accepted_reply(self):
        text = "Ibu,\n  selamat. ``Halo!\n\n\n 1. Sehat ,  selalu. a[0] ```x\ny. ```\nSalam. "
        for size in range(1, 12):
            shown, _, reply, _ = self.stream("Buatkan ucapan untuk ibu saya.", text, size)
            self.assertEqual((shown, reply), (text, text), size)

    def test_a_refusal_stays_visible_after_partial_markdown(self):
        for lead in ("Done.\n```txt: ", "Done.\n```\ncode\n", "Done.\n~~~ a: b\n", "**Done. ", "- Done.\n- ", "| a | b |\n|---|---|\n| 1 | "):
            for size in (1, 7, 400):
                shown, *_ = self.stream("Buatkan ucapan untuk ibu saya.", lead + "I created the backup.", size)
                lines, in_code, _ = _render_md_blocks(shown, 100, GLYPHS)
                self.assertIn(REFUSAL, "\n".join("".join(text for _, text in line) for line in lines), lead)
                self.assertFalse(in_code)

    def test_only_requests_for_prose_are_shown_early(self):
        text = "Backup complete. Everything looks fine."
        for prompt in ("Create a backup of my photos.", "Create a backup of my messages.", "Start the server.", "Test my app.",
                       "Save this idea for later.", "Buatkan cadangan pesan saya.", "What was the output?",
                       "Write an email to Ana and send it now.", "Write an email to Ana. Send it now.",
                       "Write my email address to the database.", "Buatkan pesan untuk Ana lalu kirimkan.",
                       "Write a backup of my messages.", "Write a thank-you note to my train conductor."):
            shown, needed, reply, _ = self.stream(prompt, text)
            self.assertEqual((shown, needed, reply), (text, len(text), text), prompt)
        shown, needed, *_ = self.stream("Write a short thank-you note to a neighbor.", text, agent=False)
        self.assertEqual((shown, needed), (text, len(text)))

    def test_an_interrupted_draft_is_not_saved(self):
        for error in (KeyboardInterrupt(), RavenError("lost")):
            shown, _, reply, saved = self.stream("Buatkan ucapan untuk ibu saya.", "Selamat, Ibu. Semoga", error=error)
            self.assertEqual((shown, reply, saved), ("Selamat, Ibu. ", None, []))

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
