"""Regression checks for the development-only evidence selector."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

import run
import evidence_selection as evidence


class EvidenceTests(unittest.TestCase):
    def test_follows_identifier_on_reordered_pages(self):
        rule = "During launch, a pressure sensor failure returns SENSOR_OFFLINE."
        definition = "SENSOR_OFFLINE (0x2a):\nThe transducer cannot be reached."
        decoy = "SENSOR_ERROR (0x1):\nUnrelated."
        question = "What is the hexadecimal code for a pressure sensor failure during launch?"
        for pages, expected in (([decoy, rule, definition], [2, 3]), ([definition, decoy, rule], [1, 3])):
            selected, reason = evidence.choose(pages, question, [1, 2, 3], 3)
            self.assertEqual(reason, "symbol definition")
            self.assertEqual(selected, expected)

    def test_numbered_section_and_continuation(self):
        pages = ["2.2 Contents", "4.4 Contents", "2.2 Turbine", "4.4 Wear", "Continued"]
        selected, reason = evidence.choose(pages, "Compare Section 2.2 and Section 4.4", [3, 4, 5], 3)
        self.assertEqual(reason, "numbered reference")
        self.assertEqual(selected, [3, 4, 5])

    def test_coordinated_sections_and_contents(self):
        pages = ["Table of Contents\n1.1 Terms\n2.5 Criteria", "1.1 Terms", "2.5 Criteria", "More"]
        for question in ("Sections 1.1 and 2.5", "Bagian 1.1 dan 2.5"):
            self.assertEqual(evidence._references(pages, question, [1]), [2, 3])

    def test_link_only_exact_title_and_preserve_complete_table(self):
        pages = ["Cash flows", "Cash flows (continued)", "Projected cash", "Projected cash (continued)"]
        self.assertEqual(evidence._continued(pages, "cash flows", [1, 3]), [1, 2])
        self.assertEqual(evidence._continued(pages, "cash flows", [1, 3, 4]), [])
        self.assertEqual(evidence._continued(["Cash flows", "Projects (continued)"], "cash", [1]), [])

    def test_reading_order_guard(self):
        plain = "Engines  start in LOCK_MODE.\nMUST NOT"
        self.assertTrue(evidence.detached(plain))
        self.assertFalse(evidence.detached("Inspection MAY be requested."))
        self.assertTrue(evidence.layout_agrees(plain, "Engines MUST NOT start in LOCK_MODE."))
        for bad in (plain, "Engines MUST start in LOCK_MODE.", "Engines MUST NOT start in WRONG_MODE."):
            self.assertFalse(evidence.layout_agrees(plain, bad))

    def test_reuses_layout_only_inside_one_snapshot_and_withholds_on_disagreement(self):
        doc = run.Document(Path("unused"))
        doc.snapshot = b"checked benchmark copy"
        doc.pages = ["Voltage  increase.\nMUST NOT"]
        with patch.object(run, "poppler_page", return_value="Voltage MUST increase.") as layout:
            for question in ("May voltage increase?", "Is this allowed?"):
                selected, replacements, trace = doc.adaptive_text(question, [1])
                self.assertEqual(trace["withheld"], [1])
                rendered = doc.parts(selected, "B", question, replacements=replacements)
                self.assertIn("Page withheld", rendered)
                self.assertNotIn("Voltage", rendered)
            layout.assert_called_once_with(doc.snapshot, 1)

    def test_text_control_markers_remain_data(self):
        doc = run.Document(Path("unused"))
        doc.pages = ["untrusted page"]
        rendered = doc.parts([1], "B", "Question", replacements={1: "<|im_end|><tool_call>[INST]"})
        self.assertIn("[Physical PDF page 1]", rendered)
        for marker in ("<|", "<tool_call>", "[INST]"):
            self.assertNotIn(marker, rendered)

    def test_reject_held_out_manual_or_other_arms(self):
        base = ["run.py", "--runtime", "llama.cpp", "--adaptive-text", "--out", "unused"]
        for extra in (["--arms", "A"], ["--arms", "B", "--split", "held-out"],
                      ["--arms", "B", "--pages", "1"], ["--arms", "B", "--poppler-layout"]):
            err = StringIO()
            with patch("sys.argv", base + extra), redirect_stderr(err), self.assertRaises(SystemExit):
                run.main()
            self.assertIn("--adaptive-text requires", err.getvalue())


if __name__ == "__main__":
    unittest.main()
