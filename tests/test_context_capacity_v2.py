"""Phase 01 capacity contracts, without model downloads or hardware inference."""
import json
import threading
import time
import unittest
from unittest.mock import patch

from raven.chat import session as cv, turn
from raven.chat.context_projection import CompactionRequired
from raven.engine import context as engine_context, profiles, stream
from raven.errors import RavenError


def outcome():
    return stream._StreamOutcome(text="OK", finish="stop", input_tokens=1,
                                 output_tokens=1, decode_tps=None)


class CapacityTests(unittest.TestCase):
    def test_reported_capacity_must_match_verified_default(self):
        for profile in (profiles.DEFAULT_BASE, profiles.DEFAULT_METAL):
            profiles.require_default_capacity(profile, 32768)
            for invalid in (None, 8192, 65536):
                with self.subTest(profile=profile.name, invalid=invalid):
                    with self.assertRaisesRegex(RavenError, "Default requires 32768"):
                        profiles.require_default_capacity(profile, invalid)
        profiles.require_default_capacity(profiles.GENERIC, None)
        profiles.require_default_capacity(profiles.QWEN4_SSD, 8192)

    def test_exact_boundary_stateless_and_interactive(self):
        for stateless in (True, False):
            session = cv.ConversationSession(system_instructions="Use brief answers.")
            session.context_size = 32768
            kwargs = {"context_size": 32768} if stateless else {"context": session.begin()}
            with self.subTest(stateless=stateless), \
                    patch.object(turn, "_count_context_tokens", return_value=30464) as count, \
                    patch.object(turn, "_stream_completion", return_value=outcome()) as send:
                reply = turn.stream_chat(1, "a", "x" * 100000, **kwargs)
                self.assertEqual(send.call_args.kwargs["request_bytes"], 512 * 1024)
                self.assertEqual(count.call_args.kwargs["tokenizer_response_bytes"], 8 * 1024 * 1024)
                self.assertEqual(reply.context_usage, None if stateless else (30464, 0, 0))
                self.assertEqual(len(session.state.turns), 0)
                count.return_value = 30465
                send.reset_mock()
                with self.assertRaisesRegex(RavenError, "reserved output"):
                    turn.stream_chat(1, "a", "hi", **kwargs)
                send.assert_not_called()
                self.assertEqual(count.call_count, 2)  # one per request

    def test_mismatched_snapshot_capacity_rejected_before_tokenization(self):
        ctx = cv.ConversationSession().begin()
        budget = turn.TurnBudget(1, 32768, None, 10)
        with patch.object(budget, "count") as count, self.assertRaisesRegex(RavenError, "capacity"):
            budget.fit(turn.warmup_payload("a"), ctx, 2048)
        count.assert_not_called()

    def test_stateless_exact_fit_honors_bytes_and_invalid_counts(self):
        for capacity in (8192, 32768):
            for invalid in (True, 1.5, -1, None):
                with self.subTest(capacity=capacity, invalid=invalid), \
                        patch.object(turn, "_count_context_tokens", return_value=invalid) as count, \
                        patch.object(turn, "_stream_completion") as send, self.assertRaises(RavenError):
                    turn.stream_chat(1, "a", "hi", context_size=capacity)
                count.assert_called_once()
                send.assert_not_called()
            # JSON escapes each control character to six bytes, exceeding transport
            # even though the unescaped prompt is within the profile's input limit.
            prompt = "\x01" * turn._request_limits(capacity)[0]
            with patch.object(turn, "_count_context_tokens") as count, \
                    patch.object(turn, "_stream_completion") as send, self.assertRaisesRegex(RavenError, "transport"):
                turn.stream_chat(1, "a", prompt, context_size=capacity)
            count.assert_not_called()
            send.assert_not_called()

    def test_generic_and_default_input_byte_limits(self):
        with patch.object(turn, "_count_context_tokens", return_value=100), \
                patch.object(turn, "_stream_completion", return_value=outcome()):
            turn.stream_chat(1, "a", "é" * (96 * 1024), context_size=32768)
            with self.assertRaisesRegex(RavenError, "196608 bytes"):
                turn.stream_chat(1, "a", "é" * (96 * 1024 + 1), context_size=32768)
            with self.assertRaisesRegex(RavenError, "16384 bytes"):
                turn.stream_chat(1, "a", "é" * 8193, context_size=8192)

    def test_large_history_uses_same_budget_in_preparation_and_completion(self):
        session = cv.ConversationSession()
        session.context_size = 32768
        ctx = session.begin()
        self.assertTrue(session.commit(ctx, "abc " * 20000, "OK", finish="stop"))
        def count(port, payload, **kwargs):
            self.assertEqual(kwargs["tokenizer_response_bytes"], 8 * 1024 * 1024)
            return 20000
        with patch.object(turn, "_count_context_tokens", side_effect=count), \
                patch.object(turn, "_stream_completion", return_value=outcome()) as send:
            payload = turn.next_prefix_payload(1, "a", session.state, 2048)
            self.assertEqual(session.state.covered_end, 0)
            self.assertGreater(len(json.dumps(payload).encode()), 65536)
            reply = turn.stream_chat(1, "a", "next", context=session.begin())
            self.assertEqual(reply.context_usage, (20000, 1, 0))
            self.assertEqual(send.call_args.kwargs["request_bytes"], 512 * 1024)

    def test_oversized_history_requires_compaction_without_truncation(self):
        session = cv.ConversationSession()
        session.context_size = 32768
        session.commit(session.begin(), "abc " * 20000, "OK", finish="stop")
        counts = []
        def count(port, payload, **kwargs):
            n = 40000 if len(payload["messages"]) > 2 else 100
            counts.append(n)
            return n
        original = session.state.turns
        with patch.object(turn, "_count_context_tokens", side_effect=count), \
                patch.object(turn, "_stream_completion") as send, self.assertRaises(CompactionRequired):
            turn.stream_chat(1, "a", "keep entire request", context=session.begin())
        self.assertEqual(counts, [40000, 100])
        send.assert_not_called()
        self.assertIs(session.state.turns, original)
        self.assertEqual(session.state.covered_end, 0)

    def test_tokenizer_allowance_only_applies_to_tokenize_response(self):
        with patch.object(engine_context, "_context_post", side_effect=[{"prompt": "x"}, {"tokens": [1, 2]}]) as post:
            n = engine_context._count_context_tokens(1, {"messages": []}, deadline=time.monotonic()+10,
                                                       cancel_event=None, tokenizer_response_bytes=8*1024*1024)
        self.assertEqual(n, 2)
        self.assertNotIn("response_bytes", post.call_args_list[0].kwargs)
        self.assertEqual(post.call_args_list[1].kwargs["response_bytes"], 8*1024*1024)

    def test_large_custom_system_warmup_is_bounded(self):
        session = cv.ConversationSession(system_instructions="x" * (512 * 1024))
        session.context_size = 32768
        with patch.object(turn, "_count_context_tokens") as count:
            with self.assertRaisesRegex(RavenError, "transport"):
                turn.next_prefix_payload(1, "a", session.state, 2048)
            count.assert_not_called()
        session = cv.ConversationSession(system_instructions="short")
        session.context_size = 32768
        with patch.object(turn, "_count_context_tokens", return_value=32512):
            with self.assertRaisesRegex(RavenError, "context"):
                turn.next_prefix_payload(1, "a", session.state, 2048)
        with patch.object(turn, "_count_context_tokens", return_value=100):
            self.assertTrue(turn.next_prefix_payload(1, "a", session.state, 2048)["stream"])

    def test_real_http_transport_above_old_limit(self):
        from test_run import sse_server, _sse_event
        received = []
        def serve(body, path):
            if path == "/apply-template":
                return 200, json.dumps({"prompt": body["messages"][-1]["content"]}).encode()
            if path == "/tokenize":
                return 200, json.dumps({"tokens": [123456] * 20000}).encode()
            received.append(body)
            return 200, [_sse_event([{"index": 0, "delta": {"content": "OK"}}]),
                         _sse_event([{"index": 0, "delta": {}, "finish_reason": "stop"}]),
                         b"data: [DONE]\n\n"]
        with sse_server(serve) as port:
            reply = turn.stream_chat(port, "raven-test", "abc " * 20000,
                                     context_size=32768)
        self.assertEqual(reply.text, "OK")
        self.assertEqual(len(received), 1)
        self.assertGreater(len(json.dumps(received[0]).encode()), 65536)

    def test_tokenizer_reads_response_above_old_stream_limit(self):
        from test_run import sse_server
        tokens = json.dumps({"tokens": [123456] * 150000}).encode()
        self.assertGreater(len(tokens), 1024 * 1024)
        def serve(body, path):
            return 200, b'{"prompt":"x"}' if path == "/apply-template" else tokens
        with sse_server(serve) as port:
            with self.assertRaisesRegex(RavenError, "tokenizer unavailable"):
                engine_context._count_context_tokens(port, {}, deadline=time.monotonic()+10, cancel_event=None)
            self.assertEqual(engine_context._count_context_tokens(
                port, {}, deadline=time.monotonic()+10, cancel_event=None,
                tokenizer_response_bytes=8*1024*1024), 150000)

    def test_cancel_before_admission_does_not_submit(self):
        event = threading.Event()
        event.set()
        with patch.object(turn, "_stream_completion") as send:
            with self.assertRaises(KeyboardInterrupt):
                turn.stream_chat(1, "a", "hello", context_size=32768, cancel_event=event)
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
