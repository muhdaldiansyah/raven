import json
import time
import unittest
from unittest.mock import patch

from raven.tools import evidence, search_policy as sp


class RateLimit(Exception):
    pass


class Timeout(Exception):
    pass


class FakeClient:
    """Records calls; each endpoint returns rows or raises the given exception."""
    def __init__(self, text=(), news=()):
        self.text_result, self.news_result, self.calls = text, news, []

    def _answer(self, result):
        if isinstance(result, BaseException):
            raise result
        return list(result)

    def text(self, query, **kwargs):
        self.calls.append(("text", query, kwargs))
        return self._answer(self.text_result)

    def news(self, query, **kwargs):
        self.calls.append(("news", query, kwargs))
        return self._answer(self.news_result)


NEWS_ROWS = [
    {"title": "Old", "url": "https://a.example/old", "body": "b", "date": "2026-12-01T08:00:00+00:00", "source": "A"},
    {"title": "New", "url": "https://b.example/new", "body": "b", "date": "2026-12-09T07:00:00+00:00", "source": "B"},
    {"title": "Undated", "url": "https://c.example/x", "body": "b", "date": "2 hours ago", "source": "C"},
]
TEXT_ROWS = [{"title": "T", "href": "https://t.example/", "body": "s"}]


def run(client, query, **kwargs):
    return sp.search(client, query, region="us-en", safesearch="moderate", max_results=5, backend="auto",
                     ratelimit=RateLimit, timeout=Timeout, **kwargs)


class NewsDetectionTests(unittest.TestCase):
    def test_news_requests_in_indonesian_malay_and_english(self):
        for q in ("berita Indonesia hari ini", "berita hari ini", "kabar terbaru dunia", "world news today",
                  "latest headlines", "berita politik Malaysia"):
            self.assertTrue(sp.is_news_query(q), q)

    def test_ordinary_and_time_sensitive_fact_queries_are_not_news(self):
        for q in ("harga emas antam hari ini", "presiden Indonesia sekarang", "python release notes",
                  "cuaca Jakarta", "newsletter template"):
            self.assertFalse(sp.is_news_query(q), q)

    def test_full_dates_are_dropped_for_the_news_endpoint(self):
        self.assertEqual(sp.news_query("berita hari ini Indonesia 9 Desember 2026"), "berita hari ini Indonesia")
        self.assertEqual(sp.news_query("top news today December 9, 2026"), "top news today")
        self.assertEqual(sp.news_query("berita 2026-12-09"), "berita")
        self.assertEqual(sp.news_query("berita 2026"), "berita 2026")


class FallbackTests(unittest.TestCase):
    def test_primary_success_needs_no_fallback(self):
        c = FakeClient(text=TEXT_ROWS, news=NEWS_ROWS)
        doc = run(c, "berita Indonesia hari ini")
        self.assertEqual((doc["status"], doc["endpoint"]), ("ok", "text"))
        self.assertEqual([k for k, *_ in c.calls], ["text"])

    def test_empty_news_search_falls_back_newest_first_with_metadata(self):
        c = FakeClient(text=Exception("No results found."), news=NEWS_ROWS)
        doc = run(c, "berita hari ini Indonesia 9 Desember 2026")
        self.assertEqual((doc["status"], doc["endpoint"], doc["primary_status"]), ("ok", "news", "no_results"))
        kind, query, kwargs = c.calls[1]
        self.assertEqual((kind, query, kwargs["timelimit"]), ("news", "berita hari ini Indonesia", "w"))
        self.assertEqual([r["title"] for r in doc["results"]], ["New", "Old", "Undated"])
        self.assertEqual(doc["results"][0], {"title": "New", "href": "https://b.example/new", "body": "b",
                                             "date": "2026-12-09", "publisher": "B"})
        self.assertEqual(doc["results"][2]["date"], "")

    def test_international_news_falls_back_too(self):
        c = FakeClient(text=[], news=NEWS_ROWS)
        self.assertEqual(run(c, "world news today")["endpoint"], "news")

    def test_ordinary_search_never_calls_news(self):
        for primary in ([], Exception("No results found."), Exception("boom"), RateLimit()):
            c = FakeClient(text=primary, news=NEWS_ROWS)
            doc = run(c, "harga emas antam hari ini")
            self.assertNotIn("news", [k for k, *_ in c.calls])
            self.assertEqual(doc["results"], [])

    def test_failures_are_distinguished(self):
        cases = [(Exception("No results found."), "no_results"), (Exception("boom"), "provider_error"),
                 (RateLimit(), "rate_limited"), (Timeout(), "timeout"), (Exception("HTTP 429"), "rate_limited"),
                 (Exception("read timed out"), "timeout")]
        for error, status in cases:
            self.assertEqual(run(FakeClient(text=error), "python docs")["status"], status)

    def test_news_endpoint_errors_are_reported(self):
        for error, status in ((RateLimit(), "rate_limited"), (Exception("boom"), "provider_error"),
                              (Exception("No results found."), "no_results")):
            doc = run(FakeClient(text=Exception("No results found."), news=error), "berita hari ini")
            self.assertEqual((doc["status"], doc["endpoint"]), (status, "news"))
        doc = run(FakeClient(text=Exception("boom"), news=[]), "berita hari ini")
        self.assertEqual(doc["status"], "provider_error")

    def test_no_fallback_after_timeout_or_without_time_left(self):
        c = FakeClient(text=Timeout(), news=NEWS_ROWS)
        self.assertEqual(run(c, "berita hari ini")["status"], "timeout")
        c2 = FakeClient(text=[], news=NEWS_ROWS)
        doc = run(c2, "berita hari ini", time_left=lambda: 3.0, http_timeout=5)
        self.assertEqual((doc["status"], len(c2.calls)), ("no_results", 1))


class EvidenceTests(unittest.TestCase):
    def test_news_results_keep_date_and_publisher_and_are_deduplicated(self):
        rows = sp._news_rows(NEWS_ROWS + [dict(NEWS_ROWS[1])])
        ev = evidence._normalize_search_results(rows)
        self.assertEqual(ev.status, "ok")
        self.assertEqual(len(ev.results), 3)
        self.assertEqual((ev.results[0]["date"], ev.results[0]["publisher"]), ("2026-12-09", "B"))
        self.assertNotIn("date", ev.results[2])
        self.assertEqual(ev.source_map[1], "https://b.example/new")
        self.assertIn('"date": "2026-12-09"', ev.to_tool_json())

    def test_web_results_are_unchanged(self):
        ev = evidence._normalize_search_results(TEXT_ROWS)
        self.assertEqual(set(ev.results[0]), {"id", "title", "domain", "snippet"})

    def test_provider_error_has_its_own_messages(self):
        ev = evidence._error_evidence("provider_error")
        self.assertEqual(ev.status, "provider_error")
        self.assertIn("do not invent", json.loads(ev.to_tool_json())["message"])


class DeadlineTests(unittest.TestCase):
    def test_news_queries_get_room_for_the_fallback(self):
        from raven.chat import turn
        from raven.tools.config import _SEARCH_DEADLINE_SECONDS, _SEARCH_NEWS_DEADLINE_SECONDS
        seen = []
        state = turn._Turn("berita hari ini", 1, 64, time.monotonic() + 60, None, None, None)
        with patch.object(turn, "_execute_web_search",
                          side_effect=lambda q, **kw: seen.append(kw["deadline_seconds"]) or evidence._error_evidence("no_results")):
            for q in ("berita hari ini", "python docs"):
                state.searched = False
                state.prompt = q
                state.search(q, lambda *a: None)
        self.assertEqual(seen, [_SEARCH_NEWS_DEADLINE_SECONDS, _SEARCH_DEADLINE_SECONDS])


if __name__ == "__main__":
    unittest.main()


class RetryTests(unittest.TestCase):
    class Flaky(FakeClient):
        """Text endpoint is empty on the first call and answers on the second."""
        def text(self, query, **kwargs):
            self.calls.append(("text", query, kwargs))
            return [] if len([k for k, *_ in self.calls if k == "text"]) == 1 else list(TEXT_ROWS)

    def test_empty_first_attempt_is_retried_once(self):
        c = self.Flaky()
        doc = run(c, "harga emas antam hari ini")
        self.assertEqual(doc["status"], "ok")
        self.assertTrue(doc["retried"])
        self.assertEqual([k for k, *_ in c.calls], ["text", "text"])

    def test_persistent_emptiness_stops_after_one_retry(self):
        c = FakeClient(text=[], news=[])
        self.assertEqual(run(c, "harga emas antam hari ini")["status"], "no_results")
        self.assertEqual([k for k, *_ in c.calls], ["text", "text"])

    def test_rate_limit_and_timeout_are_not_retried(self):
        for error in (RateLimit(), Timeout()):
            c = FakeClient(text=error)
            self.assertNotEqual(run(c, "harga emas antam hari ini")["status"], "ok")
            self.assertEqual(len(c.calls), 1)

    def test_no_retry_without_time_for_another_request(self):
        c = FakeClient(text=[])
        run(c, "harga emas antam hari ini", time_left=lambda: 1.0, http_timeout=5)
        self.assertEqual(len(c.calls), 1)

    def test_news_request_retries_the_whole_sequence(self):
        c = FakeClient(text=[], news=[])
        run(c, "financial news today 2026-12-09")
        self.assertEqual([k for k, *_ in c.calls], ["text", "news", "text", "news"])
