"""No model is required for these regression checks."""

import sys
import unittest

from .report import paired
from .score import score


def grade(key, text, finish="stop"):
    return score({"key": key, "text": text, "finish": finish, "calls": []})


class Scoring(unittest.TestCase):
    def test_pairing_and_exact_test(self):
        before = [{"key": k, "passed": False} for k in range(6)]
        after = [{"key": k, "passed": True} for k in reversed(range(6))]
        result = paired(before, after)
        self.assertEqual(result["mcnemar"], 0.03125)
        self.assertEqual(result["ci95"], [1, 1])
        with self.assertRaises(ValueError):
            paired(before, after[:-1])

    def test_no_substring_credit(self):
        self.assertFalse(grade("math3", "18 or 23")["semantic"])
        self.assertFalse(grade("math3", "Answer: 18", "length")["semantic"])
        row = grade("math3", "Answer: 18")
        self.assertTrue(row["semantic"])
        self.assertFalse(row["shape"])
        self.assertFalse(row["passed"])
        self.assertTrue(grade("math3", "42")["shape"])

    def test_proposal_is_not_an_answer(self):
        row = score(
            {
                "key": "tool3",
                "text": "",
                "finish": "stop",
                "calls": [{"proposals": [("calculate", '{"expression":"(19+5)*7"}')]}],
            }
        )
        self.assertTrue(row["native"])
        self.assertFalse(row["semantic"])

    @unittest.skipUnless(sys.platform == "darwin", "macOS worker")
    def test_reject_fake_training(self):
        row = grade("xor", "def train():\n for _ in range(2): pass\n return [0,1,1,0]")
        self.assertFalse(row["passed"])
        self.assertEqual(row["predictions"], [True] * 4)
        self.assertFalse(row["training"])

    def test_repair_boundaries(self):
        from .controls import numeric, recall

        self.assertEqual(numeric("C", "302", "301")[0], "302")
        self.assertEqual(numeric("D", "302", "301")[1], "withheld")
        self.assertEqual(numeric("F", "302", "301"), ("301", "", 3))
        self.assertEqual(numeric("F", "302", "302")[1], "unverified")
        self.assertEqual(recall(True), (True, 0))
        self.assertEqual(recall(False), (False, 1))
