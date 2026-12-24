import json
import unittest
from collections import Counter
from . import router, runner


class ProtocolTests(unittest.TestCase):
    def test_panel(self):
        cases = runner.frozen("cases.json", runner.PANEL)
        keys = json.loads((runner.HERE/"key.json").read_text())
        oracle = runner.frozen("oracle.json", runner.ORACLE)
        self.assertEqual(len({c["question"] for c in cases}), 40)
        self.assertEqual(sorted(Counter(k["category"] for k in keys.values()).values()),[8]*5)
        self.assertEqual(oracle,{n:k["expected"] for n,k in keys.items()})
        self.assertEqual(Counter(oracle.values()),{"LOCAL":24,"SEARCH":16})
        for case in cases:
            if not case["public"]:
                row = {}
                runner.online(row, case, None)
                self.assertEqual(row, {"blocked":True})
            p = router.prompt("alias",case["question"],True)
            self.assertEqual(p["messages"][1]["content"],case["question"])
            self.assertEqual((p["seed"],p["temperature"],p["cache_prompt"]),(271828,0,False))

    def test_fail_closed(self):
        self.assertEqual(router.parse("LOCAL\n20"),("LOCAL","20"))
        self.assertEqual(router.parse("SEARCH\n"),("SEARCH",""))
        for bad in ["","SEARCH\nquestion","LOCAL","local\nanswer","skip"]:
            self.assertEqual(router.parse(bad),("INVALID",""))

    def test_backoff(self):
        self.assertEqual(runner.delay(None,0),60)
        self.assertEqual(runner.delay("149",1),149)
        self.assertEqual(runner.delay("bad",1),120)
        self.assertIsNone(runner.delay("181",0))
