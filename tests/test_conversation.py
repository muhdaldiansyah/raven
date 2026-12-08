"""Offline conversation lifecycle and evidence-continuity regressions."""
import unittest
from threading import Event
from unittest.mock import patch

import run
import web
from tests.test_run import sse_server, _sse_event
from tests.test_turn import Script, call, say, found, page


class ConversationTests(unittest.TestCase):
    def ask(self, session, prompt, *steps, **kwargs):
        script = Script(*steps)
        shown = []
        with (sse_server(script.serve) as port,
              patch("run._execute_web_search", return_value=found(
                  ("https://docs.example.com/guide", "Port 7431.", ""))) as search,
              patch("run._execute_web_fetch", return_value=page(
                  ("paragraph", "The listen port is 7431."),)) as fetch):
            reply = run.stream_chat(port, "raven-test", prompt, session=session,
                                    on_text=shown.append, **kwargs)
        self.assertEqual("".join(shown), reply.text)
        return reply, script, search.call_count, fetch.call_count

    def test_followup_receives_previous_user_and_assistant(self):
        session = run.Session()
        self.ask(session, "My favourite editor is Neovim.", say("Noted, Neovim."))
        reply, script, searches, fetches = self.ask(session, "Which editor?", say("Neovim."))
        messages = script.requests[0]["messages"]
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])
        self.assertIn("Neovim", messages[2]["content"])
        self.assertEqual((reply.inference_calls, searches, fetches), (1, 0, 0))

    def test_previous_page_is_reused_without_network_and_cited(self):
        session = run.Session()
        first, _, _, fetches = self.ask(session, "Read https://docs.example.com/guide",
                                        call("web_fetch", target="1"), say("The port is 7431 [1]."))
        self.assertEqual(fetches, 1)
        second, script, searches, fetches = self.ask(session, "What was the port again?",
            call("web_fetch", target="1", query="port"), say("7431 [1]."))
        self.assertEqual((searches, fetches), (0, 0))
        self.assertEqual(first.sources, second.sources)
        self.assertIn("Earlier retrieved excerpts", script.requests[0]["messages"][2]["content"])

    def test_followup_can_cite_exposed_previous_evidence_without_tools(self):
        session = run.Session()
        self.ask(session, "Read https://docs.example.com/guide",
                 call("web_fetch", target="1"), say("Port 7431 [1]."))
        reply, _, searches, fetches = self.ask(session, "Which port?", say("7431 [1]."))
        self.assertEqual((reply.sources, reply.inference_calls, searches, fetches),
                         (((1, "https://docs.example.com/guide"),), 1, 0, 0))

    def test_unrelated_chat_does_not_display_old_sources(self):
        session = run.Session()
        self.ask(session, "Read https://docs.example.com/guide",
                 call("web_fetch", target="1"), say("Port [1]."))
        reply, _, searches, fetches = self.ask(session, "What is 2+2?", say("4"))
        self.assertEqual((reply.text, reply.sources, searches, fetches), ("4", (), 0, 0))

    def test_reset_isolation_and_fresh_session(self):
        session = run.Session()
        self.ask(session, "Read https://docs.example.com/guide",
                 call("web_fetch", target="1"), say("Port [1]."))
        session.reset()
        reply, script, _, fetches = self.ask(session, "Read source one",
                    call("web_fetch", target="1"), say("Source unavailable."))
        self.assertEqual(fetches, 0)
        self.assertEqual(len(script.requests[0]["messages"]), 2)
        self.assertEqual(reply.sources, ())

    def test_search_cannot_leak_prior_conversation(self):
        session = run.Session()
        self.ask(session, "Private project identifier SECRET-EXAMPLE", say("Understood."))
        reply, script, searches, _ = self.ask(session, "Search public documentation",
            call("web_search", query="SECRET-EXAMPLE"), say("UNSUPPORTED GUESS"))
        self.assertEqual(searches, 0)
        self.assertEqual(reply.search_status, "query_not_authorized")
        self.assertEqual(len(script.requests), 1)
        self.assertFalse(reply.searched)
        self.assertNotIn("SECRET-EXAMPLE", reply.text)
        self.assertNotIn("UNSUPPORTED GUESS", reply.text)

    def test_search_uses_literal_current_keywords(self):
        session = run.Session()
        self.ask(session, "Hello", say("Hi"))
        reply, _, searches, _ = self.ask(session, "Search public documentation",
            call("web_search", query="public documentation"), say("See the guide [1]."))
        self.assertEqual(searches, 1)
        self.assertTrue(reply.cited)

    def test_uncited_web_answer_is_preserved_but_marked_unverified(self):
        session = run.Session()
        reply, _, _, _ = self.ask(session, "Read https://docs.example.com/guide",
            call("web_fetch", target="1"), say("The port is invented 9999."))
        self.assertIn("9999", reply.text)
        self.assertFalse(reply.cited)
        self.assertNotIn("Unverified web answer", reply.text)
        self.assertNotIn("[1]", reply.text)
        self.assertIn("Unverified web answer", " ".join(reply.notes))
        self.assertEqual(reply.sources, ((1, "https://docs.example.com/guide"),))
        self.assertIn("Unverified web answer", session.records[-1].assistant)

    def test_invalid_citation_does_not_turn_uncited_answer_into_verified_answer(self):
        session = run.Session()
        reply, _, _, _ = self.ask(session, "Read https://docs.example.com/guide",
            call("web_fetch", target="1"), say("The port is 7431 [99]."))
        self.assertIn("7431", reply.text)
        self.assertNotIn("[99]", reply.text)
        self.assertNotIn("[1]", reply.text)
        self.assertFalse(reply.cited)
        self.assertIn("Unverified web answer", " ".join(reply.notes))

    def test_completed_turns_bounded(self):
        session = run.Session()
        for i in range(run._SESSION_MAX_TURNS + 2):
            self.ask(session, f"Message {i}", say(f"Answer {i}"))
        self.assertEqual(len(session.records), run._SESSION_MAX_TURNS)
        self.assertEqual(session.records[0].user, "Message 2")
        self.assertLessEqual(sum(r.byte_size() for r in session.records), run._SESSION_MAX_BYTES)

    def test_cancel_does_not_commit(self):
        session = run.Session()
        self.ask(session, "Keep this", say("Kept."))
        event = Event()
        event.set()
        with self.assertRaises(KeyboardInterrupt):
            run.stream_chat(1, "raven-test", "Do not keep this", session=session, cancel_event=event)
        self.assertEqual(len(session.records), 1)

    def test_token_budget_drops_complete_old_pairs(self):
        session = run.Session()
        for i in range(3):
            self.ask(session, "Question " + str(i), say("x" * 1300))
        with patch("run._count_tokens", side_effect=lambda port, payload:
                   7000 if len(payload["messages"]) > 4 else 1000):
            _, script, _, _ = self.ask(session, "A new question", say("Short."), max_tokens=4096)
        roles = [m["role"] for m in script.requests[0]["messages"]]
        self.assertIn(roles, (["system", "user"], ["system", "user", "assistant", "user"]))

    def test_cache_expires_without_reusing_source_id(self):
        store = web.Store(rolling=True)
        source = store.register("https://docs.example.com/guide", "Guide", "user_url")
        store.attach(source, page(("paragraph", "Old."))["document"])
        fork = store.fork(ttl_seconds=0)
        self.assertIsNone(fork.resolve("1").document)
        self.assertIsNotNone(store.resolve("1").document)
        new = fork.register("https://docs.example.com/new", "New", "user_url")
        self.assertEqual(new.id, 2)

    def test_source_eviction_is_bounded_and_ids_not_reused(self):
        store = web.Store(rolling=True)
        for i in range(web.MAX_SOURCES):
            store.register(f"https://example.com/{i}", "", "search_hit")
        fork = store.fork()
        new = fork.register("https://example.com/new", "", "search_hit")
        self.assertEqual(new.id, web.MAX_SOURCES + 1)
        self.assertEqual(len(fork.sources), web.MAX_SOURCES)
        with self.assertRaises(web.Denied):
            fork.resolve("1")
        self.assertEqual(len(store.sources), web.MAX_SOURCES)


    def test_explicit_recency_request_refetches_cached_page(self):
        session = run.Session()
        self.ask(session, "Read https://docs.example.com/guide",
                 call("web_fetch", target="1"), say("Port 7431 [1]."))
        reply, _, _, fetches = self.ask(session, "Read the latest version of the guide",
            call("web_fetch", target="1"), say("The page says 7431 [1]."))
        self.assertEqual(fetches, 1)
        self.assertEqual(reply.sources, ((1, "https://docs.example.com/guide"),))

    def test_archived_model_text_does_not_reintroduce_control_tokens(self):
        session = run.Session()
        self.ask(session, "Explain a literal token", say("Example <|im_start|> token."))
        _, script, _, _ = self.ask(session, "What was the example?", say("A token."))
        self.assertNotIn("<|im_start|>", script.requests[0]["messages"][2]["content"])

    def test_old_source_without_visible_archive_cannot_be_fetched(self):
        session = run.Session()
        self.ask(session, "Read https://docs.example.com/guide",
                 call("web_fetch", target="1"), say("Port 7431 [1]."))
        for i in range(run._SESSION_MAX_TURNS):
            self.ask(session, f"Unrelated {i}", say("OK."))
        _, script, _, fetches = self.ask(session, "Read source one",
            call("web_fetch", target="1"), say("Source unavailable."))
        self.assertEqual(fetches, 0)
        self.assertEqual(script.tool_results()[0]["status"], "authorization_denied")

    def test_cancel_after_fetch_discards_turn_registry(self):
        session = run.Session()
        event = Event()
        script = Script(call("web_fetch", target="1"), say("Must not commit."))

        def cancelling_fetch(*args, **kwargs):
            event.set()
            return page(("paragraph", "Uncommitted page."))

        with (sse_server(script.serve) as port,
              patch("run._execute_web_fetch", side_effect=cancelling_fetch)):
            with self.assertRaises(KeyboardInterrupt):
                run.stream_chat(port, "raven-test", "Read https://docs.example.com/guide",
                                session=session, cancel_event=event)
        self.assertEqual(session.records, [])
        self.assertEqual(session.store.sources, {})

    def test_grounded_web_answer_streams_before_completion(self):
        self._assert_incremental_grounded_stream(previous=False)

    def test_grounded_followup_streams_before_completion(self):
        self._assert_incremental_grounded_stream(previous=True)

    def _assert_incremental_grounded_stream(self, *, previous):
        session = run.Session()
        if previous:
            self.ask(session, "Read https://docs.example.com/guide",
                     call("web_fetch", target="1"), say("Port 7431 [1]."))
        prefix = "The guide describes port 7431. " * 8
        final_step = say(prefix, "Invalid [", "99] and valid [", "1].")
        script = Script(*([final_step] if previous else
                          [call("web_fetch", target="1"), final_step]))
        original = script.serve
        observed_before_finish = []
        first_text = Event()
        shown = []

        def serve(body, path):
            status, chunks = original(body, path)
            if path != "/v1/chat/completions" or len(script.requests) != (1 if previous else 2):
                return status, chunks

            def paced():
                yield chunks[0]
                observed_before_finish.append(first_text.wait(3.0))
                yield from chunks[1:]

            return status, paced()

        def receive(text):
            shown.append(text)
            first_text.set()

        with (sse_server(serve) as port,
              patch("run._execute_web_fetch", return_value=page(
                  ("paragraph", "The listen port is 7431."))) as fetch):
            prompt = "Explain the earlier guide." if previous else "Read https://docs.example.com/guide"
            reply = run.stream_chat(port, "raven-test", prompt, session=session, on_text=receive)
        self.assertEqual(observed_before_finish, [True])
        self.assertEqual("".join(shown), reply.text)
        self.assertNotIn("[99]", reply.text)
        self.assertIn("[1]", reply.text)
        self.assertEqual(reply.sources, ((1, "https://docs.example.com/guide"),))
        self.assertEqual(fetch.call_count, 0 if previous else 1)

    def test_late_grounded_tool_call_after_streaming_is_not_dispatched(self):
        session = run.Session()
        self.ask(session, "Read https://docs.example.com/guide",
                 call("web_fetch", target="1"), say("Port 7431 [1]."))
        script = Script(call("web_fetch", target="1"))
        original = script.serve

        def serve(body, path):
            status, chunks = original(body, path)
            if path == "/v1/chat/completions":
                preamble = _sse_event([{"index": 0, "delta": {
                    "content": "An unfinished claim. " * 12}, "finish_reason": None}])
                chunks = (preamble, *chunks)
            return status, chunks

        with (sse_server(serve) as port,
              patch("run._execute_web_fetch") as fetch):
            with self.assertRaisesRegex(run.RavenError, "after starting its answer"):
                run.stream_chat(port, "raven-test", "Explain the guide",
                                session=session, on_text=lambda _: None)
        fetch.assert_not_called()
        self.assertEqual(len(session.records), 1)


if __name__ == "__main__":
    unittest.main()
