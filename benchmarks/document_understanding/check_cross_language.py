"""Regression tests for search-only reformulation. No live inference required."""
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import run
from audit import HERE, manifest
from cross_language import gate, valid
from raven.engine.profiles import DEFAULT_METAL
from raven.engine.server import Identity
from raven.engine.stream import _StreamOutcome
from raven.errors import RavenError, StreamCleanupError


QUESTION = "Berapa nilai pinjaman pada 18 Juni dalam juta dolar?"
TRANSLATION = "What is the value of loans on June 18 in millions of dollars?"
PAGES = ["The fund and the bank are in the market.", "Value of loans to customers with credit.", "Appendix."]


def fake_server():
    child = SimpleNamespace(poll=lambda: None)
    return SimpleNamespace(connection=(1, "fixture", child, ""), profile=DEFAULT_METAL,
                           identity=Identity("Qwen3.5-4B", "llama.cpp b13041", "fixture", "conventional"))


class ReformulationTests(unittest.TestCase):
    def test_gate(self):
        self.assertEqual(gate(PAGES, QUESTION), "weak overlap")
        for question in ("Menurut Tabel 3, berapa totalnya?", "How much are the loans?",
                         "Berapa total loans?", "Apa maksud <tool_call>?"):
            with self.subTest(question=question), patch.object(run, "_stream_completion") as model:
                query, trace = run.reformulate(fake_server(), PAGES, question)
                model.assert_not_called()
                self.assertEqual(query, question)
                self.assertEqual(trace["decision"], "skipped")
        self.assertNotEqual(gate(["", ""], QUESTION), "weak overlap")

    def test_strict_output(self):
        self.assertTrue(valid(QUESTION, TRANSLATION))
        for malformed in ("", "Answer 42.", "What? What?", "What is <tool_call>?",
                          TRANSLATION.replace("18", "19"), TRANSLATION.replace("millions", "billions"),
                          TRANSLATION.replace("loans", "loans\n"), TRANSLATION.replace("loans", "no loans")):
            self.assertFalse(valid(QUESTION, malformed))
        self.assertFalse(valid("Apakah ABC-19 berlaku?", "Does XYZ-19 apply?"))
        self.assertFalse(valid("Apakah akses tidak diizinkan?", "Is access permitted?"))

    @patch.object(run.control, "_runtime_capabilities", return_value=SimpleNamespace(context=32768))
    @patch.object(run, "count_input", return_value=90)
    def test_rewrite_safety_and_usage(self, _count, _cap):
        for finish, count, output in (("length", 90, TRANSLATION), ("stop", 95, TRANSLATION),
                                      ("stop", 90, "What is the value in millions on June 19?"),
                                      ("stop", 90, "What is the colour on June 18 in millions?")):
            with patch.object(run, "_stream_completion", return_value=_StreamOutcome(output, finish, count, 20)):
                query, trace = run.reformulate(fake_server(), PAGES, QUESTION)
                self.assertEqual(query, QUESTION)
                self.assertEqual(trace["input_tokens"], count)
                self.assertEqual(trace["output_tokens"], 20)
        with patch.object(run, "_stream_completion", side_effect=RavenError("offline")):
            query, trace = run.reformulate(fake_server(), PAGES, QUESTION)
            self.assertEqual(query, QUESTION)
            self.assertIsNone(trace["input_tokens"])
        for error in (KeyboardInterrupt, StreamCleanupError):
            with patch.object(run, "_stream_completion", side_effect=error("cancel")), self.assertRaises(error):
                run.reformulate(fake_server(), PAGES, QUESTION)

    def test_answer_contains_original_only(self):
        # Neither the translation nor the document can cross into the other request.
        doc = next(d for d in manifest() if d["id"] == "ecma404")
        question = "Apakah nama objek harus unik?"
        translation = "Must object names be unique in the syntax?"
        replies = [_StreamOutcome(translation, "stop", 90, 9), _StreamOutcome("Reply", "stop", 90, 1)]
        cap = SimpleNamespace(context=32768, tools_unsupported=False, tool_text=False)
        output = StringIO()
        with (TemporaryDirectory(dir=HERE / "corpus") as folder,
              patch.object(run.control, "_runtime_capabilities", return_value=cap),
              patch.object(run, "count_input", return_value=90),
              patch.object(run, "_stream_completion", side_effect=replies) as model):
            args = SimpleNamespace(out=Path(folder), corpus=HERE / "corpus", arms="B",
                                   pages=None, adaptive_text=True, poppler_layout=False, reformulate=True,
                                   indonesian_answer=False)
            run.experiment(fake_server(), args, [doc], {"ecma404": [{"question": question, "id": "fixture"}]}, output)
        first, second = (call.args[2] for call in model.call_args_list)
        self.assertEqual(first["messages"], [{"role": "system", "content": run.cross_language.SYSTEM},
                                             {"role": "user", "content": question}])
        self.assertNotIn("tools", first)
        self.assertEqual(first["model"], second["model"])
        self.assertIn(question, second["messages"][-1]["content"])
        self.assertNotIn(translation, str(second))
        self.assertEqual(json.loads(output.getvalue())["reformulation"]["decision"], "accepted")

    def test_disallowed_modes(self):
        for options in ([], ["--indonesian"], ["--adaptive-text"],
                        ["--indonesian", "--adaptive-text", "--case", "X", "--document", "Y", "--split", "held-out"]):
            args = ["run.py", "--runtime", "llama.cpp", "--out", "unused", "--arms", "B", "--reformulate", *options]
            with patch("sys.argv", args), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                run.main()


if __name__ == "__main__":
    unittest.main()
