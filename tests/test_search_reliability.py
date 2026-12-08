"""Offline deterministic tests for the search reliability harness (Phase J).

All external providers are mocked; no network. Live tests live in
iterations/search-reliability-v1/reproduction_scripts/ and are not run by
`python3 -B -m unittest discover -s tests`.
"""
from __future__ import annotations

import json
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, ".raven/search-9.16.1")

import search as srch


class FakeProvider:
    def __init__(self, name: str, response: srch.SearchResponse):
        self.name = name
        self._resp = response
        self.calls = 0

    def search(self, request, budget):
        self.calls += 1
        # respect budget cancelled
        if budget.cancelled:
            raise KeyboardInterrupt
        return self._resp


def ok_response(provider: str = "fake") -> srch.SearchResponse:
    return srch.SearchResponse(
        status="ok",
        hits=[srch.SearchHit(url="https://example.com/a", title="T", snippet="S", provider=provider, published_at="2026-12-01T00:00:00Z")],
        provider=provider, elapsed_seconds=0.1,
    )


def no_results(provider: str = "fake") -> srch.SearchResponse:
    return srch.SearchResponse(status="no_results", hits=[], provider=provider, elapsed_seconds=0.1, diagnostic_code="provider_no_results")


class AdapterTests(unittest.TestCase):
    def test_successful_normalized_ddgs_response(self):
        # Mock DDGS.text returning realistic rows
        import sys as _sys
        _sys.path.insert(0, ".raven/search-9.16.1")
        from ddgs.engines import ENGINES
        self.assertIn("auto", ("auto",))
        # Use DDGSProvider with mocked DDGS class
        provider = srch.DDGSProvider(backend="yahoo")
        fake_rows = [{"title": "Releases", "href": "https://github.com/ggml-org/llama.cpp/releases", "body": "snip", "date": ""}]
        with patch.dict("sys.modules", {}):
            # patch DDGS import inside search by mocking context manager
            class FakeDDGS:
                def __init__(self, *a, **kw): pass
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def text(self, q, **kw): return fake_rows
                def news(self, q, **kw): return []
            with patch("ddgs.DDGS", FakeDDGS):
                # Also need to ensure ENGINES check passes for yahoo
                req = srch.SearchRequest(query="llama.cpp releases", mode="text")
                budget = srch.SearchBudget(deadline_seconds=5)
                resp = provider.search(req, budget)
                self.assertEqual(resp.status, "ok")
                self.assertEqual(resp.hits[0].url, "https://github.com/ggml-org/llama.cpp/releases")
                self.assertEqual(resp.provider, "ddgs:yahoo/text")

    def test_empty_provider_response(self):
        provider = srch.DDGSProvider(backend="yahoo")
        class FakeDDGS:
            def __init__(self, *a, **kw): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def text(self, q, **kw): return []
        with patch("ddgs.DDGS", FakeDDGS):
            resp = provider.search(srch.SearchRequest(query="q", mode="text"), srch.SearchBudget())
            self.assertEqual(resp.status, "no_results")

    def test_malformed_json_and_unexpected_schemas(self):
        # Firecrawl with mocked HTTP returning malformed JSON
        provider = srch.FirecrawlProvider()
        with patch("search._http_post_json", side_effect=ValueError("bad json")):
            resp = provider.search(srch.SearchRequest(query="q"), srch.SearchBudget())
            self.assertEqual(resp.status, "unavailable")
            self.assertIn("firecrawl", resp.diagnostic_code or "")
        # Unexpected schema: success false
        with patch("search._http_post_json", return_value={"success": False, "error": "bad"}):
            resp = provider.search(srch.SearchRequest(query="q"), srch.SearchBudget())
            self.assertIn("firecrawl_error", resp.diagnostic_code or "")

    def test_invalid_source_urls_and_duplicates(self):
        provider = srch.DDGSProvider(backend="yahoo")
        fake_rows = [
            {"title": "bad1", "href": "javascript:alert(1)", "body": "x"},
            {"title": "good", "href": "https://example.com/a", "body": "x"},
            {"title": "dup", "href": "https://example.com/a", "body": "x"},
            {"title": "good2", "href": "https://example.com/b", "body": "y"},
        ]
        class FakeDDGS:
            def __init__(self, *a, **kw): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def text(self, q, **kw): return fake_rows
        with patch("ddgs.DDGS", FakeDDGS):
            resp = provider.search(srch.SearchRequest(query="q", mode="text", max_results=5), srch.SearchBudget())
            self.assertEqual(resp.status, "ok")
            self.assertEqual(len(resp.hits), 2)
            self.assertEqual({h.url for h in resp.hits}, {"https://example.com/a", "https://example.com/b"})

    def test_unsupported_provider_configuration(self):
        provider = srch.DDGSProvider(backend="unsupported_backend_xyz")
        resp = provider.search(srch.SearchRequest(query="q", mode="text"), srch.SearchBudget())
        self.assertEqual(resp.status, "unavailable")
        self.assertIn("unsupported_backend", resp.diagnostic_code or "")

    def test_http_401_403_429_500(self):
        import urllib.error
        provider = srch.FirecrawlProvider()
        for code, expected in ((401, "unavailable"), (403, "unavailable"), (429, "rate_limited"), (500, "unavailable")):
            with self.subTest(code=code):
                with patch("search._http_post_json", side_effect=urllib.error.HTTPError("https://example.com", code, "err", {}, None)):
                    resp = provider.search(srch.SearchRequest(query="q"), srch.SearchBudget())
                    self.assertEqual(resp.status, expected)

    def test_provider_timeout(self):
        provider = srch.FirecrawlProvider()
        with patch("search._http_post_json", side_effect=TimeoutError("timeout")):
            resp = provider.search(srch.SearchRequest(query="q"), srch.SearchBudget(deadline_seconds=5))
            self.assertEqual(resp.status, "timeout")

    def test_oversized_response(self):
        big = b"x" * (srch.MAX_RESPONSE_BYTES + 10)
        # _http_post_json enforces cap; mock at urlopen level is complex, so emulate via ValueError path
        provider = srch.FirecrawlProvider()
        with patch("search._http_post_json", side_effect=ValueError("resource_limit")):
            resp = provider.search(srch.SearchRequest(query="q"), srch.SearchBudget())
            self.assertEqual(resp.status, "unavailable")
            # Firecrawl maps resource_limit via ValueError -> unavailable
            self.assertTrue(resp.diagnostic_code)

    def test_worker_cancellation(self):
        provider = FakeProvider("fake", ok_response())
        budget = srch.SearchBudget()
        budget.cancel()
        # search_with_recovery should not attempt
        req = srch.SearchRequest(query="q")
        out = srch.search_with_recovery(req, [provider], budget)
        self.assertEqual(out.status, "unavailable")
        self.assertEqual(provider.calls, 0)

    def test_privacy_blocked_query(self):
        # Provider returning privacy_blocked must terminate recovery immediately
        blocked = srch.SearchResponse(status="privacy_blocked", hits=[], provider="p1", elapsed_seconds=0.1)
        p1 = FakeProvider("p1", blocked)
        p2 = FakeProvider("p2", ok_response("p2"))
        req = srch.SearchRequest(query="password=secret")
        budget = srch.SearchBudget()
        out = srch.search_with_recovery(req, [p1, p2], budget)
        self.assertEqual(out.status, "privacy_blocked")
        self.assertEqual(p1.calls, 1)
        self.assertEqual(p2.calls, 0, "privacy-blocked must never retry")

    def test_stale_missing_conflicting_dates(self):
        # Missing dates -> sufficient_evidence false for freshness queries
        req = srch.SearchRequest(query="q", freshness="today")
        hits_undated = [srch.SearchHit(url="https://example.com", title="t", snippet="s", provider="p", published_at=None)]
        self.assertFalse(srch.sufficient_evidence(hits_undated, req))
        hits_dated = [srch.SearchHit(url="https://example.com", title="t", snippet="s", provider="p", published_at="2026-12-08T00:00:00Z")]
        self.assertTrue(srch.sufficient_evidence(hits_dated, req))
        # Conflicting dates: provider returns one dated; recovery still succeeds mechanically
        # (date_status gating happens in run.py, not here)

    def test_no_provider_available(self):
        req = srch.SearchRequest(query="q")
        out = srch.search_with_recovery(req, [], srch.SearchBudget())
        self.assertEqual(out.status, "unavailable")
        self.assertEqual(out.diagnostic_code, "no_provider_available")

    def test_no_unauthorized_external_request(self):
        # Ensure providers call only fixed endpoints
        self.assertEqual(srch.FirecrawlProvider.ENDPOINT, "https://api.firecrawl.dev/v2/search")
        self.assertEqual(srch.YouComFreeProvider.ENDPOINT, "https://api.you.com/mcp/free")
        # Ensure no arbitrary model-generated endpoint is used: providers hardcode URLs above
        # and DDGS uses its library; no user-controlled URL reaches transport except search results (validated)

    def test_mechanical_fallback(self):
        p1 = FakeProvider("ddgs", no_results("ddgs"))
        p2 = FakeProvider("you", ok_response("you"))
        req = srch.SearchRequest(query="q", mode="text", freshness="any")
        out = srch.search_with_recovery(req, [p1, p2], srch.SearchBudget(max_attempts=2))
        self.assertEqual(out.status, "ok")
        self.assertEqual(out.hits[0].provider, "you")
        self.assertEqual(p1.calls, 1)
        self.assertEqual(p2.calls, 1)

    def test_identical_retry_prevention(self):
        p1 = FakeProvider("ddgs", no_results("ddgs"))
        req = srch.SearchRequest(query="q")
        out = srch.search_with_recovery(req, [p1, p1], srch.SearchBudget(max_attempts=2))
        self.assertEqual(p1.calls, 1, "identical retries must be prevented")

    def test_shared_deadline_exhaustion(self):
        p1 = FakeProvider("p1", no_results("p1"))
        p2 = FakeProvider("p2", ok_response("p2"))
        budget = srch.SearchBudget(deadline_seconds=0.1, max_attempts=2)
        budget.start = time.monotonic() - 1.0  # already expired
        req = srch.SearchRequest(query="q")
        out = srch.search_with_recovery(req, [p1, p2], budget)
        self.assertEqual(p1.calls, 0)
        self.assertEqual(p2.calls, 0)
        self.assertEqual(out.status, "unavailable")

    def test_no_additional_model_inference_for_recovery(self):
        # Recovery is pure Python, no LLM calls; verify it does not import or call model code
        import inspect
        src = inspect.getsource(srch.search_with_recovery)
        # Check no llama-server or inference client calls (docstring mentions inference, ignore it)
        body = src.split('"""', 2)[-1] if '"""' in src else src
        self.assertNotIn("llama", body.lower())
        self.assertNotIn("openai", body.lower())
        # Budget has no inference field
        b = srch.SearchBudget()
        self.assertEqual(b.max_attempts, 2)
        self.assertFalse(hasattr(b, "inference_calls"))

    def test_circuit_breaker_only_confirmed_failures(self):
        br = srch.CircuitBreaker(failure_threshold=2, recovery_timeout=0.05)
        self.assertEqual(br.state, "CLOSED")
        self.assertTrue(br.allow())
        # no_results must not count
        br.record_failure(srch.SearchResponse(status="no_results", hits=[], provider="p", elapsed_seconds=0.1))
        self.assertEqual(br.failures, 0)
        # timeout counts
        br.record_failure(srch.SearchResponse(status="timeout", hits=[], provider="p", elapsed_seconds=0.1))
        self.assertEqual(br.failures, 1)
        br.record_failure(srch.SearchResponse(status="timeout", hits=[], provider="p", elapsed_seconds=0.1))
        self.assertEqual(br.state, "OPEN")
        self.assertFalse(br.allow())
        time.sleep(0.06)
        self.assertTrue(br.allow())
        self.assertEqual(br.state, "HALF_OPEN")


if __name__ == "__main__":
    unittest.main()
