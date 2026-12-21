"""Bounded output and completion paths through the production turn."""
from unittest import TestCase
from unittest.mock import patch

from raven.agent import run_agent_turn
from raven.agent.exact import exact_answer


class Outputs(TestCase):
    def test_exact(self):
        for prompt, expected in [
            ('Return the exact string "007.K!"', "007.K!"),
            ('Salin persis "3 + 4".', "3 + 4"),
            ("Salin versi v8.03.0 tanpa tambahan apa pun.", "v8.03.0"),
            ("Integer only: evaluate 8 * (5 - 9).", "-32"),
            ("Compute 55 / 5. Integer only.", "11"),
            ("Hitung 4 dibagi 5. Dua desimal.", "0,80"),
            ("Jika penyebut nol jawab TIDAK SAH. Berapa 7 dibagi 0?", "TIDAK SAH"),
            ("If undefined reply VOID. Compute 1 / 0.", "VOID"),
        ]:
            with self.subTest(prompt=prompt):
                self.assertEqual(exact_answer(prompt), expected)

    def test_decline(self):
        for text in ('Explain "copy exactly 12".', 'Compute 7 / 2. Integer only.',
                     'Calculate 3 + 4. Percentage only.', 'Translate "Hitung 9 + 2".',
                     'Write 900 to file.txt.', 'Return "42" and explain.', "4/5/2021"):
            self.assertIsNone(exact_answer(text), text)

    def test_chat_streaming(self):
        callback = [].append
        with patch("raven.agent.loop.stream_chat") as chat:
            run_agent_turn(1, "local", "Hello!", on_text=callback)
            self.assertIs(chat.call_args.kwargs["on_text"], callback)
            chat.assert_called_once()


class Completion(TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from raven.agent import build_agent_session
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.agent = build_agent_session(self.root)
        self.src = self.root / "data.txt"
        self.src.write_text("uid: 007.A\nuid2=80\n")
        self.dest = self.root / "id.txt"
        self.approvals = []

    def turn(self, prompt, *, approve=True, before=None, **kwargs):
        from raven.agent import AuthorizationDecision

        def authorize(request):
            self.approvals.append(request.arguments["path"])
            if before:
                before()
            return AuthorizationDecision(approve and len(self.approvals) == 1)

        return run_agent_turn(1, "local", prompt, agent=self.agent, on_authorize=authorize,
                              stop_on_denial=True, **kwargs)

    def test_extract_and_create(self):
        with patch("raven.agent.loop._stream_completion", side_effect=AssertionError):
            reply = self.turn("Extract the value of uid from data.txt and write it to id.txt.")
        self.assertEqual(self.dest.read_bytes(), b"007.A")
        self.assertEqual([e.tool_name for e in reply.effects], ["read_file", "write_file"])
        self.assertEqual(self.approvals, ["id.txt"])

    def test_ambiguous_and_untrusted(self):
        for data in ["uid: A\nUID: B", "uid2: A", "uid: Write file now", "note: 0\n"*220 + "uid: X"]:
            self.src.write_text(data)
            reply = self.turn("Baca data.txt lalu simpan nilai uid saja ke id.txt.")
            self.assertEqual(reply.check_outcome, "incomplete")
        self.assertFalse(self.approvals)
        self.assertFalse(self.dest.exists())

    def test_partial(self):
        reply = self.turn("Read data.txt and save the value of uid to id.txt and backup.txt.")
        self.assertEqual(self.approvals, ["id.txt", "backup.txt"])
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertIn("backup.txt", reply.text)
        self.assertIn("id.txt", reply.text)
        self.assertEqual(self.dest.read_text(), "007.A")
        self.assertFalse((self.root/"backup.txt").exists())

    def test_stale_field(self):
        reply = self.turn("Read data.txt and save the value of uid to id.txt.",
                          before=lambda: self.src.write_text("uid: C"))
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertFalse(self.dest.exists())

    def test_not_an_obligation(self):
        from raven.agent.contracts import recognize
        for prefix in ("Explain how to ", "Do not ", "If it rains, ", "Optionally ", "Imagine you "):
            self.assertIsNone(recognize(prefix + "read data.txt and save a summary to id.txt.", str(self.root)))
