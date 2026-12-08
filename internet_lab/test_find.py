import unittest
from internet_lab.extract import Block, Document
from internet_lab.find import *

def document():
    return Document("fixture",(
        Block("heading","Runtime"),
        Block("code","--ctx-size 8192","Runtime"),
        Block("paragraph","Memori bersepadu 16 GB","Hardware"),
        Block("table_row","Qty | 2.50","Stock"),
        Block("paragraph","Unrelated facts")),(),"fixture")

class FindTests(unittest.TestCase):
    def test_offsets(self):
        idx=build_index(document())
        for p in idx.passages:
            self.assertEqual(idx.text[p.start:p.end],p.text)
    def test_identifier(self):
        idx=build_index(document())
        for method in ("exact","lexical","bm25"):
            result=find(idx,"--ctx-size",token_budget=100,count_tokens=len,method=method)
            self.assertTrue(any("--ctx-size" in p.text for p in result))
    def test_no_match_and_empty_budget(self):
        idx=build_index(document())
        self.assertFalse(find(idx,"xyzzy",token_budget=100,count_tokens=len))
        self.assertFalse(find(idx,"Runtime",token_budget=0,count_tokens=len))
    def test_no_partial_table(self):
        idx=build_index(document())
        self.assertFalse(find(idx,"2.50",token_budget=2,count_tokens=len))
        self.assertIn("Qty | 2.50",find(idx,"2.50",token_budget=100,count_tokens=len)[0].text)
    def test_exact_budget_measured_on_packed_text(self):
        idx=build_index(document())
        result=find(idx,"Runtime",token_budget=20,count_tokens=len)
        self.assertLessEqual(len("\n\n".join(p.heading+"\n"+p.text for p in result)),20)
