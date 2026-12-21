"""Offline scoring contracts. Neither MLX nor a checkpoint is needed."""

import json
import sys
import unittest

from benchmarks.model_evaluation_v1.summary import totals, unwrapped_tools
from benchmarks.model_evaluation_v1.tasks import CASES, grade


class ModelEvaluationTests(unittest.TestCase):
    def test_strict_and_fenced_tools(self):
        for key, _, expected, _ in CASES:
            if not key.startswith("tool"):
                continue
            name, arguments = expected
            raw = json.dumps({"name": name, "arguments": arguments})
            self.assertEqual(grade(key, raw, expected), "pass")
            self.assertNotEqual(grade(key, raw.replace(name, "other"), expected), "pass")
            self.assertNotEqual(grade(key, json.dumps({"name": name, "arguments": {}}), expected), "pass")
            fenced = "```json\n" + raw + "\n```"
            self.assertNotEqual(grade(key, fenced, expected), "pass")
            self.assertEqual(unwrapped_tools([{"case": key, "text": fenced}]), 1)

    def test_failed_attempts_consume_time(self):
        rows = [
            {"assisted": "a", "verdict": "pass", "seconds": 1, "calls": []},
            {"assisted": "b", "verdict": "wrong", "seconds": 2, "calls": [[10, 3]]},
        ]
        result = totals(rows)
        self.assertEqual(result["correct_min"], 20)
        self.assertEqual(result["calls"], 1)
        self.assertEqual(result["output"], 3)

    def test_reject_import_and_constant_xor(self):
        self.assertEqual(grade("code1", "import math", ""), "restricted")
        self.assertEqual(grade("xor", "def train(): return [0,1,1,0]", ""), "no training loop")

    @unittest.skipUnless(sys.platform == "darwin", "Tetra requires a macOS sandbox")
    def test_average_repair(self):
        expected = next(test for key, _, test, _ in CASES if key == "debug1")
        self.assertEqual(
            grade("debug1", "def avg(xs): return sum(xs)/len(xs) if xs else None", expected), "pass"
        )
        self.assertNotEqual(grade("debug1", "def avg(xs): return sum(xs)//len(xs)", expected), "pass")
