"""Offline regression tests for Raven's search authorization/failure boundary."""
import json
import time
import unittest
from unittest.mock import patch

import run


def history_session():
    session = run.Session()
    session.records.append(run._HistoryTurn(
        "My private project is AcmeInternal", "Understood.", (), "2026-12-08"))
    return session


def tool_outcome(query):
    return run._StreamOutcome(
        "", "tool_calls", input_tokens=30, output_tokens=10,
        tool_calls=(run.ToolCall("call_1", "web_search",
                                 json.dumps({"query": query})),))


class SearchAuthorizationTests(unittest.TestCase):
    def authorize(self, query, prompt, *, history=True, exposed=False):
        return run._authorize_search_query(
            query, prompt, history_restricted=history, exposed_external=exposed)

    def test_literal_query(self):
        self.assertEqual(self.authorize("llama.cpp", "Cari llama.cpp"),
                         ("llama.cpp", "ok"))

    def test_reformulated_latest_version(self):
        for history in (False, True):
            with self.subTest(history=history):
                self.assertEqual(self.authorize(
                    "llama.cpp latest version 2026", "Apa versi terbaru llama.cpp?",
                    history=history), ("llama.cpp latest version", "ok"))

    def test_malay_version(self):
        self.assertEqual(self.authorize("Python release", "Apakah versi terkini Python?"),
                         ("Python latest version", "ok"))

    def test_english_version(self):
        self.assertEqual(self.authorize("latest llama.cpp build 2026",
                                        "What is the latest llama.cpp release?"),
                         ("llama.cpp latest version", "ok"))

    def test_news_today(self):
        self.assertEqual(self.authorize("AI news today", "Cari berita AI hari ini"),
                         ("AI news today", "ok"))

    def test_recent_news_is_not_today(self):
        self.assertEqual(run._project_current_search("Cari berita AI terbaru"),
                         "AI latest news")

    def test_history_term_not_exported_in_projection(self):
        self.assertEqual(self.authorize("llama.cpp latest version AcmeInternal",
                                        "Apa versi terbaru llama.cpp?"),
                         ("llama.cpp latest version", "ok"))

    def test_ambiguous_follow_up_does_not_export_history(self):
        self.assertEqual(self.authorize("AcmeInternal latest version",
                                        "Berapa versi terbarunya?"),
                         (None, "query_not_authorized"))

    def test_sensitive_query_not_retried(self):
        self.assertEqual(self.authorize("llama.cpp password=secret123",
                                        "Apa versi terbaru llama.cpp?"),
                         (None, "privacy_blocked"))

    def test_sensitive_prompt_not_projected(self):
        self.assertIsNone(run._project_current_search(
            "Apa versi terbaru Python? password=secret123"))

    def test_compound_request_not_blindly_projected(self):
        self.assertIsNone(run._project_current_search(
            "Apa versi terbaru Python dan MariaDB?"))

    def test_post_evidence_boundary(self):
        self.assertEqual(self.authorize("llama.cpp", "Cari llama.cpp", exposed=True),
                         (None, "authorization_denied"))

    def test_distinct_status_labels(self):
        self.assertNotEqual(
            run._search_summary_line(run.SearchEvidence("query_not_authorized", (), {})),
            run._search_summary_line(run.SearchEvidence("authorization_denied", (), {})))

    def test_denial_never_invokes_provider(self):
        turn = run._Turn("Berapa versi terbarunya?", "two", time.monotonic() + 30,
                         None, None, history_session())
        with patch.object(run, "_execute_web_search") as provider:
            evidence, result, status = turn.search({"query": "AcmeInternal"}, lambda *_: None)
        provider.assert_not_called()
        self.assertEqual(turn.searches, 0)
        self.assertEqual(status, "query_not_authorized")
        self.assertEqual(result["results"], [])


class SearchFailureTests(unittest.TestCase):
    def invoke(self, prompt, query, failure="timeout"):
        session = history_session()
        chunks, traces = [], []
        with patch.multiple(run, _SEARCH_PROVIDER_ORDER="ddgs",
                            _SEARCH_FALLBACK_ENABLED=False), \
                patch.object(run, "_stream_completion", return_value=tool_outcome(query)) as model, \
                patch.object(run, "_count_tokens", return_value=100), \
                patch.object(run, "_execute_web_search",
                             return_value=run._error_evidence(failure)) as provider:
            reply = run.stream_chat(0, "test", prompt, session=session,
                                    on_text=chunks.append, on_trace=traces.append)
        return reply, model, provider, chunks, traces, session

    def test_terminal_provider_failures_do_not_reenter_model(self):
        for failure in ("timeout", "no_results", "rate_limited", "unavailable"):
            with self.subTest(failure=failure):
                reply, model, provider, chunks, _, session = self.invoke(
                    "Apa versi terbaru llama.cpp?", "llama.cpp latest version 2026", failure)
                model.assert_not_called()
                self.assertEqual(reply.inference_calls, 0)
                self.assertGreaterEqual(provider.call_count, 1)
                self.assertLessEqual(provider.call_count, run._MAX_SEARCH_INVOCATIONS)
                for call in provider.call_args_list:
                    self.assertEqual(call.args[0], "llama.cpp latest version")
                self.assertEqual(reply.search_status, failure)
                self.assertFalse(reply.cited)
                self.assertEqual(reply.sources, ())
                self.assertEqual("".join(chunks), reply.text)
                self.assertIn("[Retrieval failed:", session.records[-1].assistant)
                self.assertNotIn("v0.0.90", reply.text)

    def test_denial_does_not_reenter_model_or_trace_query(self):
        reply, model, provider, chunks, traces, _ = self.invoke(
            "Which one should I search?", "AcmeInternal latest version")
        model.assert_called_once()
        provider.assert_not_called()
        self.assertFalse(reply.searched)
        self.assertEqual(reply.search_status, "query_not_authorized")
        self.assertEqual("".join(chunks), reply.text)
        self.assertNotIn("AcmeInternal", json.dumps(traces))

    def test_privacy_failure_does_not_invoke_provider(self):
        reply, model, provider, _, traces, _ = self.invoke(
            "Look up llama.cpp", "llama.cpp password=secret123")
        model.assert_called_once()
        provider.assert_not_called()
        self.assertEqual(reply.search_status, "privacy_blocked")
        self.assertNotIn("secret123", json.dumps(traces))

    def test_explicit_search_runs_before_any_model_inference(self):
        from tests.test_turn import found
        chunks = []
        session = history_session()
        with patch.multiple(run, _SEARCH_PROVIDER_ORDER="ddgs",
                            _SEARCH_FALLBACK_ENABLED=False):
            for prompt, expected in (
                ("Apa versi terbaru Python?", "Python latest version"),
                ("Apa versi terbaru MariaDB?", "MariaDB latest version"),
                ("Apa versi terbaru llama.cpp?", "llama.cpp latest version"),
            ):
                with self.subTest(prompt=prompt):
                    def pretend_model(*args, **kwargs):
                        provider.assert_called_once()
                        self.assertEqual(provider.call_args.args[0], expected)
                        messages = args[2]["messages"]
                        self.assertEqual(messages[-1]["role"], "tool")
                        self.assertEqual(json.loads(messages[-1]["content"])["status"], "ok")
                        kwargs["on_text"]("Verified result [1].")
                        return run._StreamOutcome("Verified result [1].", "stop", 20, 8)
                    chunks.clear()
                    with patch.object(run, "_execute_web_search", return_value=found(
                            ("https://docs.example.com/release", "Release evidence", ""))) as provider, \
                            patch.object(run, "_stream_completion", side_effect=pretend_model) as model, \
                            patch.object(run, "_count_tokens", return_value=100):
                        reply = run.stream_chat(0, "test", prompt, session=session,
                                                on_text=chunks.append)
                    model.assert_called_once()
                    self.assertEqual(reply.inference_calls, 1)
                    self.assertEqual(reply.tool_calls, 1)
                    self.assertTrue(reply.searched)
                    self.assertEqual("".join(chunks), reply.text)
                    self.assertIn("[1]", reply.text)

    def test_ambiguous_latest_request_clarifies_without_model_or_provider(self):
        chunks = []
        with patch.object(run, "_stream_completion") as model, \
                patch.object(run, "_execute_web_search") as provider:
            reply = run.stream_chat(0, "test", "Berapa versi terbarunya?",
                                    session=history_session(), on_text=chunks.append)
        model.assert_not_called()
        provider.assert_not_called()
        self.assertEqual(reply.search_status, "ambiguous_search_subject")
        self.assertEqual(reply.inference_calls, 0)
        self.assertFalse(reply.searched)
        self.assertEqual("".join(chunks), reply.text)
        self.assertIn("software", reply.text)

    def test_explicit_today_with_stale_or_undated_results_does_not_generate(self):
        from tests.test_turn import found
        for date in ("2024-01-01T00:00:00Z", ""):
            with self.subTest(date=date), \
                    patch.multiple(run, _SEARCH_PROVIDER_ORDER="ddgs", _SEARCH_FALLBACK_ENABLED=False), \
                    patch.object(run, "_execute_web_search", return_value=found(
                        ("https://example.org/news", "Old or undated story", date))) as provider, \
                    patch.object(run, "_stream_completion") as model:
                reply = run.stream_chat(0, "test", "Cari berita AI hari ini",
                                        session=history_session())
                model.assert_not_called()
                provider.assert_called_once()
                self.assertEqual(provider.call_args.kwargs["timelimit"], "d")
                self.assertEqual(reply.search_status, "freshness_unverified")
                self.assertEqual(reply.sources, ())
                self.assertFalse(reply.cited)

    def test_ordinary_chat_still_streams(self):
        chunks = []
        def pretend_model(*args, **kwargs):
            kwargs["on_text"]("Semantic parsing")
            return run._StreamOutcome("Semantic parsing", "stop", 20, 8)
        with patch.object(run, "_stream_completion", side_effect=pretend_model) as model, \
                patch.object(run, "_count_tokens", return_value=100):
            reply = run.stream_chat(0, "test", "Apa itu semantic parsing?",
                                    on_text=chunks.append)
        model.assert_called_once()
        self.assertEqual(reply.text, "Semantic parsing")
        self.assertEqual(chunks, ["Semantic parsing"])


class FetchRecoveryTests(unittest.TestCase):
    def invoke(self, *steps):
        from tests.test_run import sse_server
        from tests.test_turn import Script, found, page
        script = Script(*steps)
        chunks = []
        url = "https://docs.example.com/releases"
        with (sse_server(script.serve) as port,
              patch.multiple(run, _SEARCH_PROVIDER_ORDER="ddgs", _SEARCH_FALLBACK_ENABLED=False),
              patch.object(run, "_execute_web_search", return_value=found(
                  (url, "Latest release is 12.3.4.", ""))) as provider,
              patch.object(run, "_execute_web_fetch", return_value=page(
                  ("paragraph", "Latest release is 12.3.4."))) as fetcher):
            reply = run.stream_chat(port, "raven-test", "Apa versi terbaru MariaDB?",
                                    session=history_session(), on_text=chunks.append)
        provider.assert_called_once()
        self.assertEqual(provider.call_args.args[0], "MariaDB latest version")
        self.assertEqual("".join(chunks), reply.text)
        return reply, script, fetcher, url

    def test_unauthorized_homepage_corrected_to_source_id(self):
        from tests.test_turn import call, say
        reply, script, fetcher, url = self.invoke(
            call("web_fetch", target="https://docs.example.com/"),
            call("web_fetch", target="1"),
            say("Versi 12.3.4 [1]."))
        fetcher.assert_called_once()
        self.assertEqual(fetcher.call_args.args[0], url)
        self.assertEqual(len(script.requests), 3)
        self.assertEqual(reply.text, "Versi 12.3.4 [1].")
        self.assertTrue(reply.cited)
        self.assertIn("authorized numeric source ID", script.tool_results(1)[-1]["message"])

    def test_second_unauthorized_target_returns_safe_limitation(self):
        from tests.test_turn import call
        reply, script, fetcher, url = self.invoke(
            call("web_fetch", target="https://docs.example.com/"),
            call("web_fetch", target="https://unlisted.example.org/"))
        fetcher.assert_not_called()
        self.assertEqual(len(script.requests), 2)
        self.assertEqual(reply.search_status, "fetch_recovery_failed")
        self.assertEqual(reply.sources, ((1, url),))
        self.assertFalse(reply.cited)

    def test_prohibited_final_call_after_correction_does_not_dispatch(self):
        from tests.test_turn import call
        reply, script, fetcher, url = self.invoke(
            call("web_fetch", target="https://docs.example.com/"),
            call("web_fetch", target="1"),
            call("web_fetch", target="https://unlisted.example.org/"))
        fetcher.assert_called_once()
        self.assertEqual(fetcher.call_args.args[0], url)
        self.assertEqual(len(script.requests), 3)
        self.assertEqual(reply.search_status, "fetch_recovery_failed")
        self.assertFalse(reply.cited)

    def test_uncited_answer_after_denial_is_not_published(self):
        from tests.test_turn import call, say
        reply, script, fetcher, url = self.invoke(
            call("web_fetch", target="https://docs.example.com/"),
            say("Unsupported version 99.99.99"))
        fetcher.assert_not_called()
        self.assertEqual(reply.search_status, "fetch_recovery_failed")
        self.assertNotIn("99.99.99", reply.text)
        self.assertEqual(reply.sources, ((1, url),))
        self.assertFalse(reply.cited)


if __name__ == "__main__":
    unittest.main()
