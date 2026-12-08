import importlib.util
import unittest
from internet_lab.extract import *

class ExtractionTests(unittest.TestCase):
    def test_json_exact_decimal(self):
        doc=extract(b'{"qty":1.250,"name":"A"}',"application/json")
        self.assertIn("1.250",doc.blocks[0].text)
    def test_json_adversarial(self):
        for body in (b'{"x":1,"x":2}',b'{"x":NaN}',b'['*60+b'0'+b']'*60):
            with self.assertRaises(ExtractionError): extract(body,"application/json")
    def test_no_generic_date(self):
        doc=extract(b'{"date":"2026-12-08"}',"application/json")
        self.assertFalse(doc.dates)
    def test_terminal_controls(self):
        doc=extract(b'hello\x1b[31m',"text/plain")
        self.assertNotIn("\x1b",doc.blocks[0].text)
    @unittest.skipUnless(importlib.util.find_spec("lxml"),"requires lxml")
    def test_table_code_and_dates(self):
        doc=extract(b'<html><head><meta property="article:modified_time" content="2026-12-08"></head><body><h1>Options</h1><table><tr><th>Qty</th></tr><tr><td>2.50</td></tr></table><pre>--ctx-size 8192</pre><script>evil()</script></body></html>',"text/html")
        self.assertTrue(any("Qty | 2.50" in b.text for b in doc.blocks))
        self.assertTrue(any("--ctx-size 8192" in b.text for b in doc.blocks))
        self.assertFalse(any("evil" in b.text for b in doc.blocks))
        self.assertEqual(doc.dates[0].kind,"modified")
    @unittest.skipUnless(importlib.util.find_spec("defusedxml"),"requires defusedxml")
    def test_xml_dtd_denied(self):
        with self.assertRaises(ExtractionError):
            extract(b'<!DOCTYPE x [<!ENTITY a "x">]><x>&a;</x>',"application/xml")
