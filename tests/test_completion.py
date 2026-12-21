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
