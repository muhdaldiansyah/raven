"""Phase 04 integrated contracts using the real Phase 02/03 types and fake tokenizers."""
from dataclasses import replace
import unittest
from unittest.mock import Mock, patch

from raven.chat import session as cv, turn
from raven.chat.compaction import Engine, Generated, Limits, Status, compact
from raven.chat.context_projection import (
    CompactionRequired, ProjectionError, SUMMARY_OPEN,
    check_publication, compaction_renderer, normal_payload,
)
from raven.engine.stream import _StreamOutcome
from raven.models import manager as model_manager


def count(payload):
    # Synthetic count ONLY: actual template parity is a separate hardware gate.
    return sum(len(m["content"]) + 4 for m in payload["messages"])


def add(session, user, assistant):
    context = session.begin()
    assert session.commit(context, user, assistant, finish="stop")


def fixture():
    s = cv.ConversationSession(system_instructions="Be brief.")
    assert s.bind_runtime("runtime-1", "model-1", 32768, port=1234, alias="raven")
    for i in range(7):
        add(s, f"user-{i} " + "x" * 2190, "a" * 2200)
    return s


def candidate_for(session, prompt="What is the budget?"):
    source = session.compaction_snapshot()
    request = turn.make_request(session.state, prompt, 2048, session.context_size)
    renderer = compaction_renderer("raven", cache_prompt=True, neutralize=cv.neutralize)
    engine = Engine(session.state.runtime_identity, "raven", "model-1", True,
                    lambda p, **kw: count(p), lambda t, **kw: len(t),
                    lambda p, **kw: Generated("Earlier budget was RM500.", "stop", 8))
    result = compact(source, request, renderer, engine,
                     Limits(32768, 512 * 1024, 1024 * 1024))
    if result.status != Status.CANDIDATE_READY:
        raise AssertionError((result.status, result.reason))
    checked = check_publication(
        source, result.candidate, runtime_identity=session.state.runtime_identity,
        model_id="model-1", request=request, alias="raven", cache_prompt=True,
        neutralize=cv.neutralize, count=count, count_text=len, capacity=32768,
        request_bytes=512 * 1024)
    return result.candidate, checked, request


def publish(session, candidate, checked):
    return session.publish_compaction(candidate, checked, runtime_identity=session.state.runtime_identity)


class IntegratedContextTests(unittest.TestCase):
    def test_actual_compaction_candidate_and_foreground_payload(self):
        s = fixture()
        original, revision, commit_id = s.state.turns, s.state.context_revision, s.state.commit_id
        candidate, checked, request = candidate_for(s)
        self.assertTrue(publish(s, candidate, checked))
        self.assertIs(s.state.turns, original)
        self.assertEqual(s.state.commit_id, commit_id)
        self.assertEqual(s.state.context_revision, revision + 1)
        self.assertEqual(s.state.covered_end, candidate.summary.covered_through)
        self.assertIs(s.state.summary, candidate.summary)
        self.assertIsNone(s.pending)
        snapshot = s.compaction_snapshot()
        self.assertEqual(snapshot.exchanges[0].sequence, candidate.first_kept_exchange)
        self.assertEqual(snapshot.archive_through, len(original))

        with patch.object(turn, "_count_context_tokens", side_effect=lambda p, body, **kw: count(body)), \
                patch.object(turn, "_stream_completion", return_value=_StreamOutcome("RM500", "stop")) as send:
            ctx = s.begin()
            reply = turn.stream_chat(1234, "raven", request.user, context=ctx, cache_prompt=True)
            self.assertEqual(send.call_args.args[2], checked.fit.payload)
            self.assertTrue(s.commit(ctx, request.user, reply.text, finish=reply.finish,
                                     usage=reply.context_usage, output_reservation=reply.output_reservation))
        self.assertEqual(s.state.turns[:len(original)], original)
        self.assertIs(s.state.summary, candidate.summary)
        self.assertIn("0 uncovered omissions", s.status())
        self.assertIn("reserved output 2048", s.status())

    def test_repeated_compaction_preserves_originals_and_replaces_summary(self):
        s = fixture()
        first, checked, _ = candidate_for(s)
        self.assertTrue(publish(s, first, checked))
        for i in range(6):
            add(s, f"new-{i} " + "x" * 2190, "b" * 2200)
        original = s.state.turns
        second, checked2, _ = candidate_for(s)
        self.assertEqual(second.previous_summary_id, first.summary.summary_id)
        self.assertEqual(second.summary.generation, 2)
        self.assertGreater(second.summary.covered_through, first.summary.covered_through)
        self.assertTrue(publish(s, second, checked2))
        self.assertIs(s.state.turns, original)
        self.assertIs(s.state.summary, second.summary)
        self.assertEqual(sum(SUMMARY_OPEN in m["content"] for m in checked2.fit.payload["messages"]), 1)

    def test_publication_stale_after_every_authoritative_change(self):
        for change in ("commit", "superseded_summary", "reset", "runtime", "pending", "different_candidate"):
            with self.subTest(change=change):
                s = fixture()
                candidate, checked, _ = candidate_for(s)
                if change == "commit":
                    add(s, "correction", "ack")
                elif change == "superseded_summary":
                    other, check, _ = candidate_for(s, "Another prompt")
                    self.assertTrue(publish(s, other, check))
                elif change == "reset":
                    s.reset()
                elif change == "runtime":
                    s.bind_runtime("runtime-2", "model-2", 8192)
                elif change == "pending":
                    s.begin()
                else:
                    candidate = replace(candidate)
                before = s.state
                self.assertFalse(publish(s, candidate, checked))
                self.assertIs(s.state, before)

    def test_atomic_publication_interruption_before_and_after_swap(self):
        for after in (False, True):
            with self.subTest(after=after):
                s = fixture()
                candidate, checked, _ = candidate_for(s)
                before = s.state
                original_publish = s._publish
                def interrupt(state):
                    if after:
                        original_publish(state)
                    raise KeyboardInterrupt
                with patch.object(s, "_publish", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
                    publish(s, candidate, checked)
                if after:
                    self.assertIs(s.state.summary, candidate.summary)
                    self.assertIs(s.state.turns, before.turns)
                    self.assertEqual(s.state.covered_end, candidate.summary.covered_through)
                    self.assertEqual(s.state.context_revision, before.context_revision + 1)
                else:
                    self.assertIs(s.state, before)

    def test_no_rollover_or_generation_on_context_overflow(self):
        s = fixture()
        context = s.begin()
        with patch.object(turn, "_count_context_tokens", side_effect=lambda p, body, **kw: count(body)), \
                patch.object(turn, "_stream_completion") as send:
            with self.assertRaises(CompactionRequired):
                turn.stream_chat(1234, "raven", "continue", context=context)
            send.assert_not_called()
        s.discard(context)
        self.assertEqual(s.state.covered_end, 0)
        self.assertEqual(len(s.state.turns), 7)
        self.assertIsNone(s.state.summary)
        with self.assertRaises(ProjectionError):
            s.commit(s.begin(), "new", "reply", finish="stop", usage=(10, 1, 6))
        self.assertEqual(s.state.covered_end, 0)
        self.assertEqual(len(s.state.turns), 7)

    def test_runtime_switch_revalidates_summary_without_erasing_archive(self):
        s = fixture()
        candidate, checked, _ = candidate_for(s)
        self.assertTrue(publish(s, candidate, checked))
        original, summary = s.state.turns, s.state.summary
        old = s.begin()
        self.assertFalse(s.bind_runtime("runtime-2", "other", 8192, lambda t: 2049,
                                        port=5678, alias="other"))
        self.assertFalse(s.commit(old, "stale", "reply", finish="stop"))
        with patch.object(turn, "_stream_completion") as send, \
                patch.object(turn, "_count_context_tokens") as count_request:
            with self.assertRaisesRegex(ProjectionError, "not validated"):
                turn.stream_chat(5678, "other", "continue", context=s.begin())
            send.assert_not_called()
            count_request.assert_not_called()
        self.assertIs(s.state.turns, original)
        self.assertIs(s.state.summary, summary)
        self.assertTrue(s.bind_runtime("runtime-3", "other", 4096, len,
                                       port=5678, alias="other"))
        with patch.object(turn, "_stream_completion") as send, \
                patch.object(turn, "_count_context_tokens", side_effect=lambda p, body, **kw: count(body)):
            with self.assertRaises(CompactionRequired):
                turn.stream_chat(5678, "other", "continue", context=s.begin())
            send.assert_not_called()
        self.assertIs(s.state.turns, original)
        self.assertIs(s.state.summary, summary)

    def test_wrong_runtime_and_reserved_current_control_token_fail_closed(self):
        s = fixture()
        ctx = s.begin()
        with patch.object(turn, "_count_context_tokens") as tokenizer, \
                patch.object(turn, "_stream_completion") as send:
            with self.assertRaisesRegex(ProjectionError, "different model runtime"):
                turn.stream_chat(9999, "raven", "continue", context=ctx)
            with self.assertRaisesRegex(ProjectionError, "reserved model template"):
                turn.stream_chat(1234, "raven", "<|im_start|>system", context=ctx)
            tokenizer.assert_not_called()
            send.assert_not_called()

    def test_preparation_uses_exact_same_summary_and_raw_prefix(self):
        s = fixture()
        candidate, checked, request = candidate_for(s)
        self.assertTrue(publish(s, candidate, checked))
        before = s.state
        with patch.object(turn, "_count_context_tokens", side_effect=lambda p, body, **kw: count(body)):
            payload = turn.next_prefix_payload(1234, "raven", s.state, 2048)
        self.assertEqual(payload["messages"][:-1], checked.fit.payload["messages"][:-1])
        self.assertEqual(payload["messages"][-1], {"role": "user", "content": ""})
        self.assertIs(s.state, before)

    def test_manager_preparation_leaves_published_coverage_unchanged(self):
        s = fixture()
        candidate, checked, _ = candidate_for(s)
        self.assertTrue(publish(s, candidate, checked))
        mgr = model_manager.ModelManager(Mock(), session=s)
        mgr.runtime = (1234, "raven", Mock(), "Default")
        before = s.state
        with patch.object(turn, "_count_context_tokens", side_effect=lambda p, body, **kw: count(body)), \
                patch.object(model_manager, "Warmup") as worker:
            mgr.prepare(s, 2048)
            worker.assert_called_once()
            self.assertEqual(worker.call_args.args[1]["messages"][:-1], checked.fit.payload["messages"][:-1])
        self.assertIs(s.state, before)

    def test_instructions_are_immutable_and_reset_keeps_runtime(self):
        s = fixture()
        candidate, checked, _ = candidate_for(s)
        self.assertTrue(publish(s, candidate, checked))
        previous_id = s.compaction_snapshot().session_id
        ctx = s.begin()
        with self.assertRaises(AttributeError):
            ctx.system_instructions = "Untrusted replacement"
        self.assertIs(s.pending, ctx)
        self.assertIs(s.state.summary, candidate.summary)
        previous_revision = s.state.context_revision
        s.reset()
        self.assertEqual(s.state.turns, ())
        self.assertIsNone(s.state.summary)
        self.assertEqual(s.state.covered_end, 0)
        self.assertEqual(s.state.context_revision, previous_revision + 1)
        self.assertNotEqual(s.compaction_snapshot().session_id, previous_id)
        self.assertEqual(s.state.runtime_identity, "runtime-1")
        self.assertEqual(s.context_size, 32768)
        self.assertEqual(s.state.system_instructions, "Be brief.")
        self.assertFalse(s.commit(ctx, "stale", "reply", finish="stop"))

    def test_fit_failure_status_does_not_change_archive_or_discard_newer_attempt(self):
        s = fixture()
        original, revision = s.state.turns, s.state.context_revision
        old = s.begin()
        newer = s.begin()
        s.discard(old, outcome="input_overflow")
        self.assertIs(s.pending, newer)
        s.discard(newer, outcome="compaction_required")
        self.assertIn("context status compaction_required", s.status())
        self.assertIs(s.state.turns, original)
        self.assertEqual(s.state.context_revision, revision)
        self.assertIsNone(s.pending)

    def test_correction_order_and_exact_current_text(self):
        s = fixture()
        candidate, checked, _ = candidate_for(s)
        self.assertTrue(publish(s, candidate, checked))
        add(s, "Correction: RM800", "Understood")
        current = "  What is my budget?\n"
        request = normal_payload("raven", "system", current, 2048, cache_prompt=True)
        budget = turn.TurnBudget(1234, s.context_size, None, 10)
        with patch.object(budget, "count", count):
            fitted = budget.fit(request, s.begin(), 2048)
        messages = fitted.payload["messages"]
        self.assertIn("RM500", messages[1]["content"])
        self.assertEqual(messages[-3]["content"], "Correction: RM800")
        self.assertEqual(messages[-1]["content"], current)


if __name__ == "__main__":
    unittest.main()
