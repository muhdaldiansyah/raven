from collections import Counter
import unittest

from experiments.web_v3 import router
from .mechanisms import classify, request
from .runner import ORDER, check


class Tests(unittest.TestCase):
    def test_design(self):
        check()
        self.assertTrue(all(set(col)==set('ABCD') for col in zip(*ORDER)))
        pairs=Counter(r[i:i+2] for r in ORDER for i in range(3))
        self.assertEqual((len(pairs),max(pairs.values())),(12,1))

    def test_contract(self):
        for a in "BC":
            self.assertEqual(classify(a," LOCAL\n","stop"),"LOCAL")
            for x in ("**LOCAL**","SEARCH\nwhy","LOCAL\n42","local",""):
                self.assertEqual(classify(a,x,"stop"),"INVALID")
            self.assertEqual(classify(a,"SEARCH","length"),"INVALID")
        self.assertEqual(classify("A","LOCAL\n42","stop"),"LOCAL")
        self.assertEqual(classify("A","SEARCH\n42","stop"),"INVALID")

    def test_payload(self):
        a,b,c,d=(request("test","arbitrary",x) for x in "ABCD")
        self.assertEqual(a,router.prompt("test","arbitrary",True))
        self.assertEqual(b["messages"],d["messages"])
        self.assertEqual(c,b | {"grammar":c["grammar"]})
        self.assertFalse(d["post_sampling_probs"])
        self.assertNotIn("grammar",d)
