import unittest
from datetime import datetime,timezone
from internet_lab.evidence import *
from internet_lab.search import Hit
from internet_lab.extract import extract

NOW=datetime(2026,12,8,1,tzinfo=timezone.utc)
class EvidenceTests(unittest.TestCase):
    def test_stable_id_and_query_identity(self):
        s=Store(NOW,user_urls=("https://example.com/x?a=1&a=2","https://example.com/x?a=2&a=1"))
        self.assertEqual(s.source("1").id,1)
        self.assertEqual(s.source("2").id,2)
        with self.assertRaises(EvidenceError): s.source("https://example.com/x?a=3")
    def test_cache_and_immutable(self):
        s=Store(NOW,user_urls=("https://example.com/",))
        doc=extract(b"fact","text/plain")
        s.attach_document("1",doc,"https://example.com/")
        self.assertIs(s.cached("1")[0],doc)
        with self.assertRaises(EvidenceError): s.network_url("1")
        with self.assertRaises(EvidenceError): s.attach_document("1",doc,"https://example.com/")
    def test_exposed_only_and_post_evidence(self):
        s=Store(NOW,user_urls=("https://example.com/",))
        f=s.register_search_hit(Hit("https://other.example/","Other","fact"))
        self.assertEqual(s.citation_map([f.id]),{2:"https://other.example/"})
        self.assertFalse(s.search_allowed("new query",lambda q: True))
        with self.assertRaises(EvidenceError): validate_citations("fact [1]",s.citation_map([f.id]))
        self.assertEqual(s.citation_map([]),{})
    def test_turn_close(self):
        s=Store(NOW,named_hn="newest")
        self.assertIn("/newest",s.network_url("1"))
        s.close()
        with self.assertRaises(EvidenceError): s.source("1")
    def test_temporal_types(self):
        start=datetime(2026,12,7,16,tzinfo=timezone.utc)
        self.assertEqual(publication_status((DateSignal("modified",NOW.isoformat(),"meta"),),start,NOW),"undated")
        self.assertEqual(publication_status((DateSignal("published","2026-12-08","meta"),),start,NOW),"ambiguous")
        self.assertEqual(publication_status((DateSignal("published",NOW.isoformat(),"meta"),),start,NOW),"eligible")
        self.assertEqual(publication_status((DateSignal("published","2026-12-07T00:00:00Z","meta"),),start,NOW),"stale")
