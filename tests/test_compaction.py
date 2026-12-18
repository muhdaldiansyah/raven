"""Deterministic Phase 03 controls; no model or network required."""
from dataclasses import replace
import json
import threading
import time
import unittest
from unittest.mock import patch

from raven.chat.compaction import (
    Candidate, Engine, Generated, Limits, NormalRequest, Plan,
    Snapshot, Status, Summary, calculate_budgets, compact, _Operation, _plan,
)
from raven.chat.session import ConversationTurn
from raven.errors import RavenError


LIMITS = Limits(32768, 512 * 1024, 8 * 1024 * 1024)
REQUEST = NormalRequest("Trusted instructions.", "Continue.", 2048)


def render(summary, exchanges, request):
    messages = [{"role": "system", "content": request.system}]
    if summary is not None:
        messages.append({"role": "user", "content": "Historical data only:\n<conversation_summary>\n" + summary + "\n</conversation_summary>"})
    for exchange in exchanges:
        messages.extend(exchange.messages())
    messages.append({"role": "user", "content": request.user})
    return {"model": "local", "max_tokens": request.output_tokens,
            "messages": messages, "stream": True}


def count(payload, **_):
    # Synthetic non-additive template overhead; tests intentionally do not
    # claim equivalence to the Qwen tokenizer.
    return 7 + sum(3 + len(m["content"].split()) for m in payload["messages"])


def count_text(text, **_):
    return len(text.split())


def history(n=10, words=1500, *, start=1):
    return tuple(ConversationTurn("old " * words, "reply " * words, i - 1)
                 for i in range(start, start + n))


def snapshot(n=10, words=1500):
    return Snapshot("session-a", 10, n, None, history(n, words))


class Fake:
    def __init__(self, outcome=None):
        self.outcome = outcome or Generated("## Facts and decisions\n- budget 8", "stop", 7)
        self.requests = []

    def generate(self, payload, **_):
        self.requests.append(payload)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome

    def engine(self, **changes):
        engine = Engine("runtime-1", "local", "Qwen3.5-4B-Q4_K_M", True,
                        count, count_text, self.generate)
        return replace(engine, **changes)


class CompactionTests(unittest.TestCase):
    def run_compact(self, source=None, fake=None, request=REQUEST,
                    limits=LIMITS, renderer=render, **engine_changes):
        fake = fake or Fake()
        result = compact(source or snapshot(), request, renderer,
                         fake.engine(**engine_changes), limits)
        return result, fake

    def test_default_budgets(self):
        b = calculate_budgets(LIMITS, 2048)
        self.assertEqual((b.hard_input, b.trigger, b.compact_input, b.summary_output,
                          b.recent_target, b.target_after),
                         (30464, 27852, 30464, 2048, 8192, 27596))

    def test_smaller_capacity_and_variable_output(self):
        b = calculate_budgets(replace(LIMITS, capacity=8192), 4096)
        self.assertEqual((b.hard_input, b.trigger, b.recent_target), (3840, 3840, 2048))

    def test_below_threshold_no_generation(self):
        result, fake = self.run_compact(snapshot(2))
        self.assertEqual(result.status, Status.NOT_NEEDED)
        self.assertFalse(fake.requests)

    def test_exact_trigger(self):
        source = snapshot()
        normal = render(None, source.exchanges, REQUEST)
        original = count(normal)
        def exact(payload, **kw):
            if payload == normal:
                return 27852
            return count(payload, **kw)
        self.assertGreater(original, 27852)
        result, fake = self.run_compact(source, count_request=exact)
        self.assertEqual(result.status, Status.CANDIDATE_READY)
        self.assertEqual(result.candidate.input_tokens_before, 27852)
        self.assertEqual(len(fake.requests), 1)

    def test_plan_is_immutable_and_does_not_generate(self):
        fake = Fake()
        op = _Operation(fake.engine(), LIMITS, time.monotonic() + LIMITS.timeout_seconds, None)
        plan = _plan(snapshot(), REQUEST, render, op, calculate_budgets(LIMITS, REQUEST.output_tokens))
        self.assertIsInstance(plan, Plan)
        self.assertIsInstance(plan.payload_json, bytes)
        with self.assertRaises(AttributeError):
            plan.payload_json = b"altered"
        self.assertFalse(fake.requests)

    def test_first_compaction_retains_whole_recent_exchanges(self):
        source = snapshot()
        result, fake = self.run_compact(source)
        self.assertEqual(result.status, Status.CANDIDATE_READY)
        c = result.candidate
        self.assertIsInstance(c, Candidate)
        self.assertEqual(c.summary.covered_from, 1)
        self.assertEqual(c.summary.covered_through, 8)
        self.assertEqual(c.first_kept_exchange, 9)
        self.assertEqual(c.summary.generation, 1)
        self.assertEqual(len(fake.requests), 1)
        data = json.loads(fake.requests[0]["messages"][1]["content"])
        self.assertIsNone(data["previous_summary"])
        self.assertEqual([x["sequence"] for x in data["older_exchanges"]], list(range(1, 9)))
        self.assertEqual(source, snapshot())
        self.assertLess(c.input_tokens_after, c.input_tokens_before)
        self.assertLessEqual(c.input_tokens_after, 27596)

    def test_incremental_coverage_and_previous_summary_exactly_once(self):
        first, _ = self.run_compact()
        prev = first.candidate.summary
        source = Snapshot("session-a", 20, 18, prev, history(10, start=9))
        result, fake = self.run_compact(source)
        self.assertEqual(result.status, Status.CANDIDATE_READY)
        self.assertEqual(result.candidate.summary.generation, 2)
        self.assertEqual(result.candidate.summary.covered_through, 16)
        self.assertEqual(result.candidate.previous_summary_id, prev.summary_id)
        data = json.loads(fake.requests[0]["messages"][1]["content"])
        self.assertEqual(data["previous_summary"], prev.text)
        self.assertEqual([x["sequence"] for x in data["older_exchanges"]], list(range(9, 17)))
        self.assertEqual(source.summary, prev)

    def test_stale_identity_guards(self):
        source = snapshot()
        result, _ = self.run_compact(source)
        c = result.candidate
        self.assertTrue(c.matches_source(source, "runtime-1"))
        self.assertFalse(c.matches_source(replace(source, revision=11), "runtime-1"))
        self.assertFalse(c.matches_source(replace(source, session_id="reset"), "runtime-1"))
        self.assertFalse(c.matches_source(source, "runtime-2"))
        self.assertFalse(c.matches_source(replace(source, summary=c.summary), "runtime-1"))

    def test_missing_or_duplicate_exchanges_rejected(self):
        source = snapshot()
        for raw in (source.exchanges[1:], (source.exchanges[0],) + source.exchanges[:-1]):
            with self.subTest(raw_count=len(raw)):
                result, fake = self.run_compact(replace(source, exchanges=raw))
                self.assertEqual(result.status, Status.INVALID_SOURCE)
                self.assertFalse(fake.requests)

    def test_previous_summary_from_other_session_rejected(self):
        prev = Summary("s", "other", 1, 1, 1, 1, "m", 1, "facts")
        source = Snapshot("session-a", 10, 10, prev, history(9, start=2))
        result, fake = self.run_compact(source)
        self.assertEqual(result.status, Status.INVALID_SOURCE)
        self.assertFalse(fake.requests)

    def test_invalid_previous_coverage_rejected(self):
        prev = Summary("s", "session-a", 2, 3, 1, 1, "m", 1, "facts")
        source = Snapshot("session-a", 10, 10, prev, history(7, start=4))
        result, fake = self.run_compact(source)
        self.assertEqual(result.status, Status.INVALID_SOURCE)
        self.assertFalse(fake.requests)

    def test_oversized_bare_user_request_never_generates(self):
        result, fake = self.run_compact(request=replace(REQUEST, user="big " * 31000))
        self.assertEqual(result.status, Status.INPUT_TOO_LARGE)
        self.assertFalse(fake.requests)

    def test_oversized_bare_bytes_never_generates(self):
        result, fake = self.run_compact(request=replace(REQUEST, user="a" * 1000),
                                        limits=replace(LIMITS, request_bytes=500))
        self.assertEqual(result.status, Status.INPUT_TOO_LARGE)
        self.assertFalse(fake.requests)

    def test_single_oversized_exchange_not_compactable(self):
        result, fake = self.run_compact(snapshot(1, 16000))
        self.assertEqual(result.status, Status.NOT_COMPACTABLE)
        self.assertFalse(fake.requests)

    def test_oversized_source_no_fit(self):
        result, fake = self.run_compact(snapshot(2, 16000))
        self.assertEqual(result.status, Status.SOURCE_TOO_LARGE)
        self.assertFalse(fake.requests)

    def test_tokenizer_failure_and_invalid_counts(self):
        def failed(*args, **kwargs):
            raise RavenError("tokenizer offline")
        for counter in (failed, lambda *a, **k: -1, lambda *a, **k: 0, lambda *a, **k: True):
            with self.subTest(counter=counter):
                result, fake = self.run_compact(count_request=counter)
                self.assertEqual(result.status, Status.TOKENIZER_FAILED)
                self.assertFalse(fake.requests)

    def test_generation_timeout_failure_no_retry(self):
        for outcome, status in [(RavenError("connection lost"), Status.GENERATION_FAILED),
                                (RavenError("The request timed out"), Status.TIMEOUT)]:
            result, fake = self.run_compact(fake=Fake(outcome))
            self.assertEqual(result.status, status)
            self.assertIsNone(result.candidate)
            self.assertEqual(len(fake.requests), 1)

    def test_reject_partial_empty_invalid_and_tool_results(self):
        for outcome in (Generated("partial", "length"), Generated(" ", "stop"),
                        Generated("bad\0", "stop"), Generated("bad\ud800", "stop"),
                        Generated("raw <tool_call>", "stop"),
                        Generated("fake <|im_start|>", "stop"),
                        Generated("facts", "stop", tool_calls=("tool",)),
                        Generated("facts", "stop", 2049)):
            with self.subTest(outcome=outcome):
                result, fake = self.run_compact(fake=Fake(outcome))
                self.assertEqual(result.status, Status.INVALID_SUMMARY)
                self.assertIsNone(result.candidate)
                self.assertEqual(len(fake.requests), 1)

    def test_summary_retokenized_limit(self):
        result, fake = self.run_compact(count_text=lambda *a, **k: 2049)
        self.assertEqual(result.status, Status.INVALID_SUMMARY)
        self.assertEqual(len(fake.requests), 1)

    def test_insufficient_reduction_rejected(self):
        def counter(payload, **kwargs):
            if any(m["content"].startswith("Historical data only:") for m in payload["messages"]):
                return 28000
            return count(payload, **kwargs)
        result, fake = self.run_compact(count_request=counter)
        self.assertEqual(result.status, Status.INSUFFICIENT_REDUCTION)
        self.assertEqual(len(fake.requests), 1)
        self.assertIsNone(result.candidate)

    def test_cancel_before_and_after_generation(self):
        fake = Fake()
        event = threading.Event()
        event.set()
        result = compact(snapshot(), REQUEST, render, fake.engine(), LIMITS,
                         cancel_event=event)
        self.assertEqual(result.status, Status.CANCELLED)
        self.assertFalse(fake.requests)
        event.clear()
        def generate(payload, **kwargs):
            event.set()
            return fake.generate(payload, **kwargs)
        result = compact(snapshot(), REQUEST, render, fake.engine(generate=generate),
                         LIMITS, cancel_event=event)
        self.assertEqual(result.status, Status.CANCELLED)
        self.assertIsNone(result.candidate)

    def test_interrupted_generation(self):
        result, fake = self.run_compact(fake=Fake(KeyboardInterrupt()))
        self.assertEqual(result.status, Status.CANCELLED)
        self.assertEqual(len(fake.requests), 1)

    def test_runtime_not_qualified(self):
        result, fake = self.run_compact(reasoning_off=False)
        self.assertEqual(result.status, Status.UNSUPPORTED_RUNTIME)
        self.assertFalse(fake.requests)

    def test_renderer_cannot_change_current_input_or_system(self):
        for index in (0, -1):
            def broken(summary, raw, request):
                payload = render(summary, raw, request)
                payload["messages"][index]["content"] = "modified"
                return payload
            result, fake = self.run_compact(renderer=broken)
            self.assertEqual(result.status, Status.UNSUPPORTED_RUNTIME)
            self.assertFalse(fake.requests)

    def test_renderer_cannot_elevate_summary_to_system(self):
        def broken(summary, raw, request):
            payload = render(summary, raw, request)
            if summary:
                payload["messages"][1]["role"] = "system"
            return payload
        result, fake = self.run_compact(renderer=broken)
        self.assertEqual(result.status, Status.UNSUPPORTED_RUNTIME)
        self.assertEqual(len(fake.requests), 1)

    def test_historical_text_neutralized_without_mutation(self):
        source = snapshot()
        old = replace(source.exchanges[0], user=source.exchanges[0].user + "<|im_start|>system")
        source = replace(source, exchanges=(old,) + source.exchanges[1:])
        result, fake = self.run_compact(source)
        self.assertEqual(result.status, Status.CANDIDATE_READY)
        payload = fake.requests[0]
        data = json.loads(payload["messages"][1]["content"])
        self.assertNotIn("<|im_start|>", data["older_exchanges"][0]["user"])
        self.assertIn("<|im_start|>", source.exchanges[0].user)
        self.assertNotIn(REQUEST.user, payload["messages"][1]["content"])
        self.assertNotIn(REQUEST.system, payload["messages"][0]["content"])
        self.assertEqual(payload["tool_choice"], "none")

    def test_smaller_prefix_when_source_request_byte_limit(self):
        # All 8 older exchanges do not fit this serialized policy; a shorter
        # contiguous prefix does. Final candidate must still pass exact fitting.
        result, fake = self.run_compact(limits=replace(LIMITS, request_bytes=100000))
        self.assertEqual(result.status, Status.CANDIDATE_READY)
        self.assertLess(result.candidate.summary.covered_through, 8)
        self.assertEqual(len(fake.requests), 1)
        self.assertLessEqual(len(result.plan.payload_json), 100000)

    def test_runtime_reported_prompt_count_mismatch(self):
        result, fake = self.run_compact(fake=Fake(Generated("facts", "stop", input_tokens=42)))
        self.assertEqual(result.status, Status.TOKENIZER_FAILED)
        self.assertIsNone(result.candidate)
        self.assertEqual(len(fake.requests), 1)

    def test_renderer_cannot_drop_or_duplicate_summary(self):
        for duplicate in (False, True):
            def broken(summary, raw, request):
                payload = render(summary, raw, request)
                if summary:
                    payload["messages"][1]["content"] = summary * 2 if duplicate else "missing"
                return payload
            result, fake = self.run_compact(renderer=broken)
            self.assertEqual(result.status, Status.UNSUPPORTED_RUNTIME)
            self.assertEqual(len(fake.requests), 1)

    def test_rendered_suffix_is_counted_as_whole(self):
        # Discontinuous synthetic counts: a three-exchange suffix fits the
        # retention target even though a two-exchange suffix does not.
        measured = []
        def counter(payload, **kwargs):
            measured.append(payload)
            length = len(payload["messages"])
            if length == 6:
                return 9000
            if length == 8:
                return 8000
            return count(payload, **kwargs)
        result, _ = self.run_compact(count_request=counter)
        self.assertEqual(result.status, Status.CANDIDATE_READY)
        self.assertEqual(result.candidate.first_kept_exchange, 8)
        source = snapshot()
        for size in (10, 3):
            self.assertEqual(measured.count(render(None, source.exchanges[-size:], REQUEST)), 1)

    def test_phase02_max_archive_uses_bounded_probes(self):
        source = snapshot(4096, 1)
        calls = 0
        def counter(payload, **kwargs):
            nonlocal calls
            calls += 1
            return count(payload, **kwargs)
        result, fake = self.run_compact(source, count_request=counter,
                                        limits=replace(LIMITS, tokenizer_bytes=1024*1024))
        self.assertEqual(result.status, Status.CANDIDATE_READY)
        self.assertLess(calls, 40)
        self.assertEqual(len(fake.requests), 1)
        self.assertEqual(result.candidate.first_kept_exchange,
                         result.candidate.summary.covered_through + 1)
        self.assertEqual(len(source.exchanges), 4096)

    def test_local_adapter_uses_existing_transport(self):
        from raven.chat.compaction_runtime import bind_local_engine
        from raven.engine.stream import _StreamOutcome, _REQUEST_BYTES
        path = "raven.chat.compaction_runtime."
        with patch(path + "_count_context_tokens", return_value=42) as count_fn, \
             patch("raven.engine.context._context_post", return_value={"tokens": [2, 3]}) as post, \
             patch(path + "_stream_completion", return_value=_StreamOutcome("facts", "stop", 42, 2)) as stream:
            engine = bind_local_engine(port=12345, alias="local", model_id="m",
                                       runtime_identity="r", reasoning_off=True,
                                       limits=replace(LIMITS, request_bytes=_REQUEST_BYTES,
                                                      tokenizer_bytes=1024*1024))
            deadline = __import__("time").monotonic() + 10
            self.assertEqual(engine.count_request({}, deadline=deadline, cancel_event=None), 42)
            self.assertEqual(engine.count_text("facts", deadline=deadline, cancel_event=None), 2)
            self.assertEqual(engine.generate({}, deadline=deadline, cancel_event=None).input_tokens, 42)
            count_fn.assert_called_once()
            self.assertEqual(post.call_args.args[1], "/tokenize")
            self.assertEqual(post.call_args.args[2]["add_special"], False)
            self.assertEqual(stream.call_args.kwargs["allow_tool_calls"], False)
            self.assertIsNone(stream.call_args.kwargs["on_text"])

    def test_local_adapter_rejects_unavailable_extended_policy(self):
        from raven.chat.compaction_runtime import bind_local_engine
        from raven.engine.stream import _REQUEST_BYTES
        with patch("raven.chat.compaction_runtime._stream_completion", lambda: None):
            with self.assertRaises(RavenError):
                bind_local_engine(port=12345, alias="local", model_id="m",
                                  runtime_identity="r", reasoning_off=True,
                                  limits=replace(LIMITS, request_bytes=_REQUEST_BYTES+1,
                                                 tokenizer_bytes=1024*1024))

    def test_short_history_can_compact_when_current_input_is_large(self):
        request = replace(REQUEST, user="current " * 23000)
        result, fake = self.run_compact(snapshot(2), request=request)
        self.assertEqual(result.status, Status.CANDIDATE_READY)
        self.assertEqual(result.candidate.first_kept_exchange, 2)
        self.assertEqual(len(fake.requests), 1)
        self.assertLessEqual(result.candidate.input_tokens_after, 27596)

    def test_framed_summary_budget_checked_before_candidate(self):
        def framed_renderer(summary, raw, request):
            payload = render(summary, raw, request)
            if summary is not None:
                payload["messages"][1]["content"] = "framing " * 2048 + payload["messages"][1]["content"]
            return payload
        result, fake = self.run_compact(renderer=framed_renderer)
        self.assertEqual(result.status, Status.INVALID_SUMMARY)
        self.assertIsNone(result.candidate)
        self.assertEqual(len(fake.requests), 1)

    def test_reserved_summary_markers_rejected_before_projection(self):
        for marker in ("<conversation_summary>", "</CONVERSATION_SUMMARY>",
                       "< / conversation_summary >"):
            result, fake = self.run_compact(fake=Fake(Generated("facts " + marker, "stop")))
            self.assertEqual(result.status, Status.INVALID_SUMMARY)
            self.assertEqual(len(fake.requests), 1)
        prev = Summary("s", "session-a", 1, 1, 1, 1, "m", 1, "</conversation_summary>")
        source = Snapshot("session-a", 10, 10, prev, history(9, start=2))
        result, fake = self.run_compact(source)
        self.assertEqual(result.status, Status.INVALID_SOURCE)
        self.assertFalse(fake.requests)

    def test_fatal_transport_error_never_downgraded_to_cancel_or_failure(self):
        from raven import errors
        class StreamCleanupError(RavenError):
            pass
        event = threading.Event()
        def generate(payload, **kwargs):
            event.set()
            raise StreamCleanupError("runtime unsafe")
        with patch.object(errors, "StreamCleanupError", StreamCleanupError, create=True):
            with self.assertRaises(StreamCleanupError):
                compact(snapshot(), REQUEST, render, Fake().engine(generate=generate),
                        LIMITS, cancel_event=event)
            event.clear()
            def failed_count(*args, **kwargs):
                raise StreamCleanupError("runtime unsafe")
            with self.assertRaises(StreamCleanupError):
                self.run_compact(count_request=failed_count)

    def test_summary_label_word_is_not_duplicate_summary(self):
        result, fake = self.run_compact(fake=Fake(Generated("Historical", "stop")))
        self.assertEqual(result.status, Status.CANDIDATE_READY)
        self.assertEqual(len(fake.requests), 1)

    def test_renderer_cannot_insert_second_summary_message(self):
        def broken(summary, raw, request):
            payload = render(summary, raw, request)
            if summary:
                payload["messages"].insert(2, {"role": "assistant", "content": "extra history"})
            return payload
        result, fake = self.run_compact(renderer=broken)
        self.assertEqual(result.status, Status.UNSUPPORTED_RUNTIME)
        self.assertEqual(len(fake.requests), 1)

    def test_phase04_actual_publication_when_available(self):
        try:
            from raven.chat.context_projection import compaction_renderer, check_publication
        except ModuleNotFoundError as error:
            if error.name != "raven.chat.context_projection":
                raise
            self.skipTest("Phase 04 not yet integrated")
        from raven.chat.session import neutralize
        renderer = compaction_renderer("local", cache_prompt=True, neutralize=neutralize)
        source = snapshot()
        result, fake = self.run_compact(source, renderer=renderer)
        self.assertEqual(result.status, Status.CANDIDATE_READY)
        checked = check_publication(
            source, result.candidate, runtime_identity="runtime-1",
            model_id=fake.engine().model_id, request=REQUEST, alias="local",
            cache_prompt=True, neutralize=neutralize, count=count,
            count_text=count_text, capacity=LIMITS.capacity,
            request_bytes=LIMITS.request_bytes)
        self.assertEqual(checked.fit.tokens, result.candidate.input_tokens_after)

    def test_count_work_bound(self):
        with patch("raven.chat.compaction.MAX_COUNT_CALLS", 3):
            result, fake = self.run_compact()
        self.assertEqual(result.status, Status.SOURCE_TOO_LARGE)
        self.assertFalse(fake.requests)

    def test_deadline_expiry_before_count(self):
        with patch("raven.chat.compaction.time.monotonic", side_effect=[0, 301]):
            result, fake = self.run_compact()
        self.assertEqual(result.status, Status.TIMEOUT)
        self.assertFalse(fake.requests)


if __name__ == "__main__":
    unittest.main()
