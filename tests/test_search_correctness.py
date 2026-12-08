"""Correctness remediation tests F01-F10 (deterministic, offline)."""
from __future__ import annotations
import json, sys, time, unittest
from unittest.mock import patch
from pathlib import Path
from datetime import datetime, timezone, timedelta

sys.path.insert(0, ".raven/search-9.16.1")
import search as srch
import web

class FakeProvider:
    def __init__(self, name, resp, delay=0.0):
        self.name=name; self._resp=resp; self._delay=delay; self.calls=0
    def search(self, req, budget):
        self.calls+=1
        if budget.cancelled:
            raise KeyboardInterrupt
        if self._delay:
            time.sleep(self._delay)
        return self._resp

def hit(url="https://example.com/a", title="t", snippet="s", date=None):
    return srch.SearchHit(url=url, title=title, snippet=snippet, provider="p", published_at=date, date_provenance="test" if date else None, retrieved_at="2026-12-08T00:00:00Z")

class EvaluatorTests(unittest.TestCase):
    def test_f01_topic_only_not_intent(self):
        # Query asks for exact identifier b13041; hit mentions topic but wrong version
        case={"query":"llama.cpp b13041 release","freshness":"any"}
        wrong_version={"title":"llama.cpp releases old","snippet":"general llama.cpp overview with b12000 details","published_at":None}
        # Lexical overlap >0 but identifier missing
        # Our grade_hit logic: correct topic but wrong version -> PARTIALLY_RELEVANT, not INTENT_RELEVANT
        # Import graded runner's helper
        import importlib.util, pathlib
        spec = importlib.util.spec_from_file_location("q", "iterations/search-correctness-v1/reproduction_scripts/run_correctness_qualification.py")
        mod = importlib.util.module_from_spec(spec); sys.modules["q"]=mod; spec.loader.exec_module(mod)
        g = mod.grade_hit(case, wrong_version)
        self.assertNotIn(g["intent"], ("INTENT_RELEVANT","SUFFICIENT_EVIDENCE"), f"wrong version should not be intent: {g}")
        self.assertIn(g["intent"], ("TOPICAL_ONLY","PARTIALLY_RELEVANT"))
        # Paraphrase with identifier present and good coverage -> intent
        right={"title":"llama.cpp b13041 release notes","snippet":"llama.cpp b13041 release notes official","published_at":None}
        g2 = mod.grade_hit(case, right)
        self.assertEqual(g2["intent"], "INTENT_RELEVANT")

    def test_f02_stale_not_within(self):
        # Use fresh “today” window; stale date 2020 must be outside
        now=datetime.now(timezone.utc).astimezone()
        bounds=web.window("today", now)
        self.assertIsNotNone(bounds)
        self.assertEqual(web.date_status(["2020-01-01"], bounds), "outside")
        # Within: 1 hour ago same day (safer than noon which may be future)
        within_time = (now - timedelta(hours=1)).isoformat()
        self.assertEqual(web.date_status([within_time], bounds), "within")
        self.assertEqual(web.date_status([None], bounds), "undated")
        # Future-dated
        future=(now+timedelta(days=2)).strftime("%Y-%m-%dT12:00:00+00:00")
        self.assertEqual(web.date_status([future], bounds), "outside")
        # Date-only today -> within or ambiguous but not outside; runner's grade_hit uses same primitive
        import importlib.util
        spec = importlib.util.spec_from_file_location("q", "iterations/search-correctness-v1/reproduction_scripts/run_correctness_qualification.py")
        mod = importlib.util.module_from_spec(spec); sys.modules["q"]=mod; spec.loader.exec_module(mod)
        stale={"title":"news llama.cpp","snippet":"llama.cpp news today","published_at":"2020-01-01"}
        g=mod.grade_hit({"query":"llama.cpp news today","freshness":"today"}, stale)
        self.assertEqual(g["temporal"], "outside")
        self.assertFalse(g["joint"])

    def test_f02_joint_requires_same_hit(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("q", "iterations/search-correctness-v1/reproduction_scripts/run_correctness_qualification.py")
        mod = importlib.util.module_from_spec(spec); sys.modules["q"]=mod; spec.loader.exec_module(mod)
        case={"query":"llama.cpp b13041 release","freshness":"today"}
        # Hit A intent but undated, Hit B dated but irrelevant -> joint false
        hits=[{"title":"llama.cpp b13041 release notes","snippet":"llama.cpp b13041 release notes","published_at":None},
              {"title":"unrelated","snippet":"something else","published_at":datetime.now(timezone.utc).isoformat()}]
        res=mod.grade_case(case, hits)
        self.assertTrue(res["intent_relevant"])
        # temporal eligible? second hit dated but first undated -> temporal false if only counting relevant? Actually our impl counts any within -> second within gives true, but joint false
        self.assertFalse(res["joint"], "relevant and fresh in different hits must not satisfy joint")

class RecoveryTests(unittest.TestCase):
    def test_f04_irrelevant_blocking(self):
        # Irrelevant DDGS hit must not prevent You fallback under E3
        req=srch.SearchRequest(query="llama.cpp b13041 release", freshness="any")
        irrelevant=[hit(url="https://example.com/x", title="unrelated", snippet="something else")]
        self.assertFalse(srch.sufficient_evidence(irrelevant, req))
        ok, state = srch.assess_evidence(irrelevant, req, "E3")
        self.assertFalse(ok)
        self.assertEqual(state, "LOW_RELEVANCE")
        # Legacy E0 would accept (demonstrates bug)
        self.assertTrue(srch.sufficient_evidence(irrelevant, req, "E0"))

    def test_f04_stale_blocking(self):
        req=srch.SearchRequest(query="news today", freshness="today")
        # Stale dated hit: any published_at true under old rule, false under new E3 (needs within)
        stale=[hit(url="https://example.com/a", title="news today", snippet="news today content", date="2020-01-01T00:00:00+00:00")]
        # New policy checks within, old checks any date
        self.assertTrue(srch.sufficient_evidence(stale, req, "E0"))
        self.assertFalse(srch.sufficient_evidence(stale, req, "E3"))

    def test_f03_total_is_cumulative(self):
        p1=FakeProvider("p1", srch.SearchResponse(status="no_results", hits=[], provider="p1", elapsed_seconds=0.01), delay=0.05)
        p2=FakeProvider("p2", srch.SearchResponse(status="ok", hits=[hit(url="https://example.com/b", title="llama.cpp b13041 release", snippet="llama.cpp b13041 release")], provider="p2", elapsed_seconds=0.01), delay=0.05)
        req=srch.SearchRequest(query="llama.cpp b13041 release", freshness="any")
        budget=srch.SearchBudget(deadline_seconds=5, max_attempts=2)
        out=srch.search_with_recovery(req, [p1,p2], budget)
        # Total must be >= sum of delays (~0.10), not just last provider 0.01
        self.assertGreaterEqual(out.elapsed_seconds, 0.09)
        self.assertGreaterEqual(out.provider_attempt_seconds, 0.09)

    def test_cross_provider_dedup(self):
        shared=hit(url="https://example.com/shared", title="llama.cpp b13041 release", snippet="llama.cpp b13041 release")
        p1=FakeProvider("p1", srch.SearchResponse(status="ok", hits=[shared], provider="p1", elapsed_seconds=0.01))
        p2=FakeProvider("p2", srch.SearchResponse(status="ok", hits=[shared, hit(url="https://example.com/b", title="llama.cpp b13041 release", snippet="llama.cpp b13041 release")], provider="p2", elapsed_seconds=0.01))
        req=srch.SearchRequest(query="llama.cpp b13041 release", freshness="any", max_results=5)
        out=srch.search_with_recovery(req, [p1,p2], srch.SearchBudget())
        # Shared appears once, provenance from first provider
        self.assertEqual(len([h for h in out.hits if h.url=="https://example.com/shared"]), 1)

    def test_f07_unsafe_rejected(self):
        req=srch.SearchRequest(query="q", freshness="any")
        resp=srch.SearchResponse(status="ok", hits=[
            hit(url="javascript:alert(1)"),
            hit(url="file:///etc/passwd"),
            hit(url="https://user:pass@example.com/a"),
            hit(url="http://127.0.0.1:8080/health"),
            hit(url="http://169.254.169.254/meta"),
            hit(url="https://example.com/good", title="good title", snippet="good snippet"),
        ], provider="p", elapsed_seconds=0.01)
        out=srch.normalize_and_validate(resp, req)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].url, "https://example.com/good")

class McpTests(unittest.TestCase):
    def _mock_you(self, body_text, content_type="text/event-stream"):
        import io
        mock_resp=unittest.mock.MagicMock()
        mock_resp.read.return_value=body_text.encode()
        mock_resp.headers.get.side_effect=lambda k, d="": {"Content-Type": content_type, "Mcp-Session-Id":"sess-1"}.get(k, d)
        mock_resp.__enter__.return_value=mock_resp
        mock_resp.__exit__.return_value=False
        return mock_resp

    def test_f06_iserror(self):
        sse='event: message\ndata: {"result":{"isError":true,"content":[{"type":"text","text":"quota exhausted"}]},"jsonrpc":"2.0","id":1}\n\n'
        with patch("urllib.request.urlopen", return_value=self._mock_you(sse)), patch("search._TLS"):
            resp=srch.YouComFreeProvider().search(srch.SearchRequest(query="q"), srch.SearchBudget())
            self.assertEqual(resp.status, "rate_limited")

    def test_f06_rpc_error(self):
        sse='event: message\ndata: {"error":{"code":-32001,"message":"auth failed"},"jsonrpc":"2.0","id":1}\n\n'
        with patch("urllib.request.urlopen", return_value=self._mock_you(sse)), patch("search._TLS"):
            resp=srch.YouComFreeProvider().search(srch.SearchRequest(query="q"), srch.SearchBudget())
            self.assertEqual(resp.status, "unavailable")

    def test_f06_id_mismatch_ignored(self):
        # Wrong id must not be accepted; no result -> invalid
        sse='event: message\ndata: {"result":{"content":[{"type":"text","text":"{\\"results\\":{\\"web\\":[]}}"}]},"jsonrpc":"2.0","id":99}\n\n'
        with patch("urllib.request.urlopen", return_value=self._mock_you(sse)), patch("search._TLS"):
            resp=srch.YouComFreeProvider().search(srch.SearchRequest(query="q"), srch.SearchBudget())
            self.assertEqual(resp.status, "unavailable")

    def test_f06_multiline_and_json(self):
        # JSON response (no SSE) also valid
        raw=json.dumps({"result":{"content":[{"type":"text","text": json.dumps({"results":{"web":[{"url":"https://example.com/a","title":"t","description":"d"}]}})}]},"jsonrpc":"2.0","id":1})
        with patch("urllib.request.urlopen", return_value=self._mock_you(raw, content_type="application/json")), patch("search._TLS"):
            resp=srch.YouComFreeProvider().search(srch.SearchRequest(query="q"), srch.SearchBudget())
            self.assertEqual(resp.status, "ok")

    def test_f06_empty_tool_content(self):
        sse='event: message\ndata: {"result":{"content":[]},"jsonrpc":"2.0","id":1}\n\n'
        with patch("urllib.request.urlopen", return_value=self._mock_you(sse)), patch("search._TLS"):
            resp=srch.YouComFreeProvider().search(srch.SearchRequest(query="q"), srch.SearchBudget())
            self.assertEqual(resp.status, "unavailable")

class ArtifactTests(unittest.TestCase):
    def test_f05_immutable_prevents_overwrite(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("q", "iterations/search-correctness-v1/reproduction_scripts/run_correctness_qualification.py")
        mod = importlib.util.module_from_spec(spec); sys.modules["q"]=mod; spec.loader.exec_module(mod)
        tmp, target = mod.create_run_dir("run-test-xyz")
        # Already exists (tmp created), second call must fail (simulated by creating target)
        try:
            # Simulate published run
            import shutil
            if target.exists():
                pass
            else:
                # tmp is new; creating same id again should fail because tmp dir collision or target check
                # Our create_run_dir checks if target exists, not tmp; to simulate overwrite we create target manually then retry
                target.mkdir(parents=True, exist_ok=True)
                with self.assertRaises(FileExistsError):
                    mod.create_run_dir("run-test-xyz")
        finally:
            # Clean temp dirs created in this test (not iteration artifacts)
            import shutil
            for p in [tmp, target]:
                try: shutil.rmtree(p)
                except FileNotFoundError: pass

class LatencyTests(unittest.TestCase):
    def test_percentile_linear(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("q", "iterations/search-correctness-v1/reproduction_scripts/run_correctness_qualification.py")
        mod = importlib.util.module_from_spec(spec); sys.modules["q"]=mod; spec.loader.exec_module(mod)
        self.assertEqual(mod.percentile([1,2,3], 50), 2.0)
        # p95 linear interpolation: sorted [1,1,2,2,...,10,10], index 0.95*19=18.05 => 10
        self.assertEqual(mod.percentile([1,2,3,4,5,6,7,8,9,10]*2, 95), 10.0)

if __name__=="__main__":
    unittest.main()
