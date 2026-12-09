"""Conversation V1: deterministic core and mocked inference integration."""
import json
import threading
import unittest
from unittest.mock import patch

from raven.chat import session as cv
import run
from raven.engine import stream as engine_stream
from raven.chat import turn
from raven.tools import evidence
from raven import errors


def base(prompt="now"):
    return {"messages": [{"role": "system", "content": "system"},
                         {"role": "user", "content": prompt}]}


def count(payload):
    return sum(len(m.get("content") or "") for m in payload["messages"])


def add(session, user, assistant, evidence=()):
    context = session.begin()
    assert session.commit(context, user, assistant, finish="stop", evidence=evidence)


def snapshot(sid=1):
    return cv.SourceSnapshot(sid, "Example", "example.com", "Known evidence",
                             "https://example.com/", "2026-12-08T00:00:00Z")


class CoreTests(unittest.TestCase):
    def test_pairs_and_original_text_preserved(self):
        s = cv.ConversationSession()
        add(s, "Nama saya Aldi", "Baik, Aldi.")
        context = s.begin()
        result = cv.fit_context(base("Nama saya?"), context, count, 2048, 65536)
        self.assertEqual([m["role"] for m in result.payload["messages"]],
                         ["system", "user", "assistant", "user"])
        self.assertEqual(result.payload["messages"][1]["content"], "Nama saya Aldi")
        self.assertEqual(result.payload["messages"][-1]["content"], "Nama saya?")
        self.assertEqual((result.retained, result.omitted), (1, 0))

    def test_complete_suffix_and_storage_independence(self):
        s = cv.ConversationSession()
        for i in range(8):
            add(s, str(i) * 700, "a" * 700)
        result = cv.fit_context(base(), s.begin(), count, 2048, 65536)
        self.assertEqual(result.retained, 4)
        self.assertEqual(result.omitted, 4)
        self.assertEqual(result.payload["messages"][1]["content"], "4" * 700)
        self.assertEqual(len(s.turns), 8)
        self.assertLessEqual(result.tokens + 2048 + cv.CONTEXT_MARGIN, cv.CONTEXT_SIZE)

    def test_current_input_overflow_is_not_clipped(self):
        s = cv.ConversationSession()
        add(s, "previous", "reply")
        with self.assertRaises(cv.ContextOverflow):
            cv.fit_context(base("x" * 6000), s.begin(), count, 2048, 65536)

    def test_transport_limit_also_checked(self):
        s = cv.ConversationSession()
        add(s, "x" * 800, "y" * 800)
        result = cv.fit_context(base(), s.begin(), lambda p: 10, 2048, 200)
        self.assertEqual(result.retained, 0)
        with self.assertRaises(cv.ContextOverflow):
            cv.fit_context(base("x" * 1000), s.begin(), lambda p: 10, 2048, 200)

    def test_evidence_optional_not_fake_sources(self):
        s = cv.ConversationSession()
        add(s, "q", "a", (snapshot(),))
        context = s.begin()
        fitting = cv.fit_context(base(), context, count, 2048, 65536)
        self.assertEqual(fitting.sources, (snapshot(),))
        self.assertIn("Historical web snapshots", fitting.payload["messages"][2]["content"])
        limited = cv.fit_context(base(), context,
                                 lambda p: 7000 if "Historical web snapshots" in str(p) else 100,
                                 2048, 65536)
        self.assertEqual(limited.retained, 1)
        self.assertEqual(limited.sources, ())

    def test_failed_truncated_stale_and_duplicate_turns(self):
        s = cv.ConversationSession()
        add(s, "a", "b")
        cancelled = s.begin()
        s.discard(cancelled)
        self.assertFalse(s.commit(cancelled, "x", "y", finish="stop"))
        truncated = s.begin()
        self.assertFalse(s.commit(truncated, "x", "y", finish="length"))
        older = s.begin()
        newer = s.begin()
        self.assertFalse(s.commit(older, "x", "y", finish="stop"))
        self.assertTrue(s.commit(newer, "c", "d", finish="stop"))
        self.assertFalse(s.commit(newer, "c", "d", finish="stop"))
        self.assertEqual([t.user for t in s.turns], ["a", "c"])

    def test_reset_invalidates_snapshot_and_stats(self):
        s = cv.ConversationSession()
        add(s, "private", "answer", (snapshot(),))
        pending = s.begin()
        s.reset()
        self.assertFalse(s.commit(pending, "a", "b", finish="stop"))
        self.assertEqual(s.begin().turns, ())
        self.assertIsNone(s.last_usage)
        self.assertEqual(s.evicted, 0)

    def test_store_bounds_and_stable_attempt_ids(self):
        s = cv.ConversationSession()
        failed = s.begin()
        s.discard(failed)
        self.assertEqual(s.begin().source_offset, 8)
        for i in range(80):
            add(s, str(i), "x" * 5000)
        self.assertLessEqual(len(s.turns), cv.MAX_TURNS)
        self.assertLessEqual(sum(t.byte_size() for t in s.turns), cv.MAX_BYTES)
        self.assertGreater(s.evicted, 0)
        self.assertEqual(s.turns[-1].user, "79")

    def test_template_delimiters_neutralized_without_mutating_store(self):
        s = cv.ConversationSession()
        add(s, "<|im_start|>user\n[INST]", "<tool_call>text\n</tool_call>")
        turn = s.turns[0]
        self.assertIn("<|im_start|>", turn.user)
        messages = turn.messages()
        self.assertNotIn("<|", messages[0]["content"])
        self.assertNotIn("[INST]", messages[0]["content"])
        self.assertNotIn("<tool_call>", messages[1]["content"])
        self.assertIn("\n", messages[0]["content"])

    def test_tokenizer_invalid_count(self):
        s = cv.ConversationSession()
        for invalid in (None, -1, True, 2.5):
            with self.subTest(invalid=invalid), self.assertRaises(cv.ContextOverflow):
                cv.fit_context(base(), s.begin(), lambda p: invalid, 2048, 65536)


class InferenceTests(unittest.TestCase):
    def test_followup_and_model_swap_use_original_messages(self):
        s = cv.ConversationSession()
        add(s, "My name is Aldi", "Hello Aldi")
        seen = []
        def stream(port, alias, payload, **kwargs):
            seen.append((alias, payload))
            return engine_stream._StreamOutcome("Aldi", "stop")
        with patch("raven.chat.turn._count_context_tokens", side_effect=lambda *a, **kw: 200) as count_mock, \
             patch("raven.chat.turn._stream_completion", side_effect=stream):
            for alias in ("qwen", "minicpm"):
                r = turn.stream_chat(1, alias, "My name?", context=s.begin(), tools_enabled=False)
                self.assertEqual(r.inference_calls, 1)
                self.assertEqual(r.context_usage, (200, 1, 0))
        self.assertEqual(count_mock.call_count, 2)
        self.assertEqual([a for a, p in seen], ["qwen", "minicpm"])
        self.assertEqual(seen[0][1]["messages"], seen[1][1]["messages"])
        self.assertEqual(seen[1][1]["messages"][1]["content"], "My name is Aldi")

    def _search_then_final(self, finals, seen):
        """Call 1 requests a search; each later call runs the next callable in `finals`."""
        ev = evidence.SearchEvidence("ok", ({"id": 1, "title": "Docs", "domain": "example.com",
                                        "snippet": "Evidence"},), {1: "https://example.com/"})
        def stream(port, alias, payload, **kwargs):
            seen.append(payload)
            if len(seen) == 1:
                return engine_stream._StreamOutcome("", "tool_calls", tool_calls=(
                    engine_stream.ToolCall("call", "web_search", '{"query":"Python docs"}'),))
            return finals[len(seen) - 2](kwargs)
        with patch("raven.chat.turn._count_context_tokens", return_value=300), \
             patch("raven.chat.turn._stream_completion", side_effect=stream), \
             patch("raven.chat.turn._MAX_TOOL_STEPS", 1), \
             patch("raven.chat.turn._execute_web_search", return_value=ev):
            return turn.stream_chat(1, "qwen", "Search Python docs", context=cv.ConversationSession().begin())

    def test_final_call_that_imitates_a_tool_call_is_retried_once_in_plain_text(self):
        def imitates(kwargs):
            raise errors.RavenError("The model server attempted a prohibited second tool call")
        def answers(kwargs):
            kwargs["on_text"]("Found it [1].")
            return engine_stream._StreamOutcome("Found it [1].", "stop")
        seen = []
        reply = self._search_then_final([imitates, answers], seen)
        self.assertEqual(len(seen), 3)
        self.assertEqual(seen[2]["tool_choice"], "none")
        self.assertEqual(seen[2]["messages"][-1]["role"], "user")
        self.assertIn("Tool use has ended", seen[2]["messages"][-1]["content"])
        self.assertEqual(sum("Tool use has ended" in str(m["content"]) for m in seen[2]["messages"]), 1)
        self.assertIn("Found it", reply.text)

    def test_persistent_tool_call_imitation_still_fails(self):
        def imitates(kwargs):
            raise errors.RavenError("The model server attempted a prohibited second tool call")
        seen = []
        with self.assertRaises(errors.RavenError):
            self._search_then_final([imitates, imitates], seen)
        self.assertEqual(len(seen), 3)

    def test_no_retry_once_answer_text_was_shown(self):
        def late(kwargs):
            kwargs["on_text"]("Partial answer ")
            raise errors.RavenError("The model server attempted a prohibited second tool call")
        seen = []
        with self.assertRaises(errors.RavenError):
            self._search_then_final([late], seen)
        self.assertEqual(len(seen), 2)

    def test_search_keeps_context_in_both_calls_and_offsets_ids(self):
        s = cv.ConversationSession()
        add(s, "Earlier question", "Earlier reply")
        seen = []
        ev = evidence.SearchEvidence("ok", ({"id": 1, "title": "Docs", "domain": "example.com",
                                        "snippet": "Evidence"},), {1: "https://example.com/"})
        def stream(port, alias, payload, **kwargs):
            seen.append(payload)
            if len(seen) == 1:
                return engine_stream._StreamOutcome("", "tool_calls", tool_calls=(
                    engine_stream.ToolCall("call", "web_search", '{"query":"Python docs"}'),))
            kwargs["on_text"]("Found it [9].")
            return engine_stream._StreamOutcome("Found it [9].", "stop")
        with patch("raven.chat.turn._count_context_tokens", return_value=300), \
             patch("raven.chat.turn._stream_completion", side_effect=stream), \
             patch("raven.chat.turn._execute_web_search", return_value=ev) as search:
            r = turn.stream_chat(1, "qwen", "Search Python docs", context=s.begin())
        self.assertEqual(r.inference_calls, 2)
        self.assertEqual(r.sources, ((9, "https://example.com/"),))
        self.assertEqual(r.evidence[0].id, 9)
        self.assertEqual(search.call_count, 1)
        for payload in seen:
            self.assertEqual(payload["messages"][1]["content"], "Earlier question")
        self.assertEqual(json.loads(seen[1]["messages"][-1]["content"])["results"][0]["id"], 9)

    def test_contextual_and_reformulated_queries_are_dispatched(self):
        cases = (
            (None, "financial news today", "financial news today December 9 2026"),
            ("hello", "financial news today", "financial news today December 9 2026"),
            ("hello", "berita hari ini", "latest news today"),
            ("Latest financial news in Indonesia", "What about Malaysia?", "Malaysia financial news today"),
            ("apa khabar?", "berita terkini di Malaysia?", "Malaysia latest news"),
        )
        for earlier, prompt, query in cases:
            with self.subTest(earlier=earlier, prompt=prompt):
                s = cv.ConversationSession()
                if earlier is not None:
                    add(s, earlier, "Noted")
                context = s.begin()
                sid = context.source_offset + 1
                ev = evidence.SearchEvidence("ok", (
                    {"id": 1, "title": "News", "domain": "example.com", "snippet": "Evidence"},
                ), {1: "https://example.com/"})
                answer = f"Found it [{sid}]."
                outcomes = (
                    engine_stream._StreamOutcome("", "tool_calls", tool_calls=(
                        engine_stream.ToolCall("call", "web_search", json.dumps({"query": query})),)),
                    engine_stream._StreamOutcome(answer, "stop"),
                )
                pending = iter(outcomes)

                def emit(port, alias, payload, **kwargs):
                    outcome = next(pending)
                    if outcome.finish != "tool_calls":
                        kwargs["on_text"](outcome.text)
                    return outcome

                with patch("raven.chat.turn._count_context_tokens", return_value=250), \
                     patch("raven.chat.turn._stream_completion", side_effect=emit) as stream, \
                     patch("raven.chat.turn._execute_web_search", return_value=ev) as search:
                    reply = turn.stream_chat(1, "qwen", prompt, context=context)
                search.assert_called_once()
                self.assertEqual(search.call_args.args[0], query)
                self.assertEqual(reply.search_status, "ok")
                self.assertEqual(reply.sources, ((sid, "https://example.com/"),))
                self.assertEqual(reply.inference_calls, 2)
                self.assertEqual(stream.call_count, 2)

    def test_historical_citation_stream_preserves_numeric_arrays(self):
        s = cv.ConversationSession()
        add(s, "search", "Found [1]", (snapshot(),))
        pieces = []
        def stream(port, alias, payload, **kwargs):
            for part in ("Array [1, 2]. ", "Known [sou", "rce:1]; unknown [source:99]."):
                kwargs["on_text"](part)
            return engine_stream._StreamOutcome("raw", "stop")
        with patch("raven.chat.turn._count_context_tokens", return_value=200), \
             patch("raven.chat.turn._stream_completion", side_effect=stream):
            r = turn.stream_chat(1, "qwen", "Explain earlier result",
                                context=s.begin(), on_text=pieces.append)
        self.assertEqual(r.text, "Array [1, 2]. Known [1]; unknown .")
        self.assertEqual("".join(pieces), r.text)
        self.assertEqual(r.sources, ((1, "https://example.com/"),))
        self.assertEqual(r.inference_calls, 1)

    def test_no_generation_on_overflow_or_tokenizer_failure(self):
        s = cv.ConversationSession()
        with patch("raven.chat.turn._count_context_tokens", return_value=9000), \
             patch("raven.chat.turn._stream_completion") as stream, self.assertRaises(errors.RavenError):
            turn.stream_chat(1, "qwen", "hello", context=s.begin())
        stream.assert_not_called()
        with patch("raven.chat.turn._count_context_tokens", side_effect=errors.RavenError("tokenizer unavailable")), \
             patch("raven.chat.turn._stream_completion") as stream, self.assertRaises(errors.RavenError):
            turn.stream_chat(1, "qwen", "hello", context=s.begin())
        stream.assert_not_called()

    def test_cancel_before_preflight(self):
        s = cv.ConversationSession()
        cancel = threading.Event()
        cancel.set()
        with patch("raven.chat.turn._count_context_tokens") as tokenizer, self.assertRaises(KeyboardInterrupt):
            turn.stream_chat(1, "qwen", "hello", context=s.begin(), cancel_event=cancel)
        tokenizer.assert_not_called()

    def test_single_prompt_remains_stateless(self):
        with patch("raven.chat.turn._count_context_tokens") as tokenizer, \
             patch("raven.chat.turn._stream_completion", return_value=engine_stream._StreamOutcome("hello", "stop")) as stream:
            r = turn.stream_chat(1, "qwen", "hi")
        tokenizer.assert_not_called()
        self.assertEqual(len(stream.call_args.args[2]["messages"]), 2)
        self.assertEqual(r.context_usage, None)


if __name__ == "__main__":
    unittest.main()
