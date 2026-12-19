"""Small offline invariants for the paired representation study."""
import unittest

import score
import study


class DesignTests(unittest.TestCase):
    def test_pair_boundary(self):
        plan = study.schedule()
        self.assertEqual(len(set(plan)), 36)
        self.assertEqual(sum(arm == "A" for _, _, arm in plan[::2]), 9)
        for first, second in zip(plan[::2], plan[1::2], strict=True):
            self.assertEqual(first[:2], second[:2])
            left, right = study.messages(*first), study.messages(*second)
            self.assertEqual(left[0], right[0])
            self.assertEqual([r["role"] for r in left], ["system", "user"])
            split = "\n\nAvailable PDF evidence follows.\n"
            pre, a = left[1]["content"].split(split)
            other, b = right[1]["content"].split(split)
            self.assertEqual(pre, other)
            self.assertNotEqual(a, b)
            self.assertEqual(a.split(), b.split())
            for marker in study.LANDMARKS[first[0]]:
                self.assertEqual(a.count(marker), 1)
                self.assertEqual(b.count(marker), 1)

    def test_all_cells_including_blanks_and_indent(self):
        score.check_facts()
        for source in study.load("evidence.json").values():
            for blocks in source["pages"].values():
                for block in blocks:
                    if not isinstance(block, dict):
                        continue
                    rows = block["rows"]
                    for aligned in (True, False):
                        lines = study.table(rows, aligned).splitlines()
                        # The first field's indentation distinguishes parent and child rows.
                        back = []
                        for line in filter(bool, lines):
                            head, *tail = line.split("|")
                            back.append([head.rstrip(), *(s.strip() for s in tail)])
                        self.assertEqual(rows, back)

    def test_scoring(self):
        row = dict(case="bonds", wording=1, finish="stop", input_tokens=42, output_tokens=12, seconds=1, distance=8)
        for flags, passed in [("FQRCGZ", 1), ("FQRCG", 0), ("FQRCGZU", 0), ("FQRCGZX", 0), ("FQRCZ", 0)]:
            entry = dict(case="bonds", wording=1, flags=flags)
            self.assertEqual(score.grade(row, entry)["strict"], passed)
            self.assertEqual(score.grade(dict(row, finish="length"), entry)["strict"], 0)
        self.assertEqual(score.compare([1, 0, 1], [0, 1, 1]),
                         dict(A=[1, 0, 1], B=[0, 1, 1], gain=1, loss=1, both=1, neither=0))


if __name__ == "__main__":
    unittest.main()
