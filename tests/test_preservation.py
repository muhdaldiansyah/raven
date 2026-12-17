"""Exercise the public benchmark scorer and permission policy without inference."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from benchmarks.preserve import CASES, approved, compare, write


class PreservationTests(unittest.TestCase):
    def test_mixed_results_and_repeats(self):
        rows = []
        for case, pair in enumerate(((True, True), (True, False), (False, True), (False, False))):
            for arm, passed in zip("AC", pair):
                rows.append(dict(case=case, arm=arm, passed=passed))
        rows.append(dict(case=1, arm="C", passed=True, repeat=1))
        self.assertEqual(compare(rows, "A", "C"), dict(R=1, L=1, G=1, F=1, N=4, preservation=0.5,
                                                      net_change=0, losses=[1], gains=[2]))

    def test_cases_and_fixture_permissions(self):
        cases = json.loads(CASES.read_text(encoding="utf-8"))
        ids = [case["id"] for case in cases["conversation"] + cases["actions"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertLessEqual(set(cases["sentinels"]), {c["id"] for c in cases["conversation"]})
        for case in cases["actions"]:
            editable = case["files"] if case["approve"] else ()
            for path in (*case["files"], "../outside.txt", ".raven-verify.json"):
                for name in ("edit_file", "write_file", "run_command", "delete_file", "verify"):
                    request = SimpleNamespace(tool_name=name, arguments={"path": path})
                    self.assertEqual(approved(request, editable), name == "edit_file" and path in editable)
            self.assertFalse(approved(SimpleNamespace(tool_name="run_command", arguments={}), editable))

    def test_action_only_report_preserves_failure_and_omits_local_root(self):
        action = dict(case="AC5", set="action", arm="C", passed=False, failed=["file"], tool_names=[],
                      possible_false_success=True, false_incomplete=False, answer=str(Path.cwd()))
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            write(Path(tmp), [action], {"model": "test.gguf"})
            summary = json.loads((Path(tmp) / "summary.json").read_text(encoding="utf-8"))
            row = json.loads((Path(tmp) / "results.jsonl").read_text(encoding="utf-8"))
        self.assertIsNone(summary["A_to_C"]["preservation"])
        self.assertFalse(summary["actions"]["AC5"]["passed"])
        self.assertTrue(summary["actions"]["AC5"]["possible_false_success"])
        self.assertEqual(row["answer"], "<folder>")
