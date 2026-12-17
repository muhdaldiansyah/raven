"""Immutable conversation archive: deterministic core and mocked inference integration."""
from dataclasses import replace
import hashlib
import json
import threading
import unittest
from unittest.mock import patch

from raven.chat import PREPARE_RESERVE, session as cv
from raven.engine import stream as engine_stream
from raven.chat import turn
from raven.chat.context_projection import CompactionRequired, InputOverflow, ProjectionError, normal_payload
from raven.chat.compaction import Candidate, Summary
from raven.chat.context_projection import NormalRequest, check_publication, compaction_renderer
from raven import errors


def summarize_prefix(session, covered):
    """Publish synthetic coverage through the real validation gate."""
    def chars(payload):
        return sum(len(m["content"]) for m in payload["messages"])
    session.bind_runtime("fixture", "local", session.context_size, len)
    source = session.compaction_snapshot()
    request = NormalRequest("system", "next", 256)
    render = compaction_renderer("local", cache_prompt=True, neutralize=cv.neutralize)
    summary = Summary("first", source.session_id, 1, covered, source.revision, 1, "local", 5, "facts")
    before = render(None, source.exchanges, request)
    after = render(summary.text, source.exchanges[covered:], request)
    digest = hashlib.sha256(json.dumps(before, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    candidate = Candidate(summary, "fixture", None, covered + 1, chars(before), chars(after), digest)
    checked = check_publication(
        source, candidate, runtime_identity="fixture", model_id="local", request=request,
        alias="local", cache_prompt=True, neutralize=cv.neutralize, count=chars, count_text=len,
        capacity=session.context_size, request_bytes=65536)
    if not session.publish_compaction(candidate, checked, runtime_identity="fixture"):
        raise RuntimeError("Summary fixture failed")
    return request.payload("local", cache_prompt=True)


def fit(context, prompt="now", output=256, *, counter=None, request_bytes=65536, reserve=0):
    payload = normal_payload("local", "system", prompt, output, cache_prompt=True)
    budget = turn.TurnBudget(1, context.context_size, None, 30)
    budget.count = counter or count
    budget.request_bytes = request_bytes
    return budget.fit(payload, context, output, preparation_reserve=reserve)


def count(payload, **kwargs):
    return sum(len(m.get("content") or "") for m in payload["messages"])


def add(session, user, assistant):
    context = session.begin()
    assert session.commit(context, user, assistant, finish="stop")


class CoreTests(unittest.TestCase):
    def test_pairs_and_original_text_preserved(self):
        s = cv.ConversationSession()
        add(s, "Nama saya Aldi", "Baik, Aldi.")
        context = s.begin()
        result = fit(context, "Nama saya?", 2048)
        self.assertEqual([m["role"] for m in result.payload["messages"]],
                         ["system", "user", "assistant", "user"])
        self.assertEqual(result.payload["messages"][1]["content"], "Nama saya Aldi")
        self.assertEqual(result.payload["messages"][-1]["content"], "Nama saya?")
        self.assertEqual((result.retained, result.covered_end), (1, 0))

    def test_complete_history_or_explicit_compaction_never_a_partial_suffix(self):
        for exchanges, size, prompt, output in ((8, 700, "now", 2048), (100, 2, "x" * 7400, 256)):
            s = cv.ConversationSession()
            for i in range(exchanges):
                add(s, str(i) * size, "a" * size)
            context = s.begin()
            measured = []
            with self.assertRaises(CompactionRequired):
                fit(context, prompt, output, counter=lambda p: measured.append(p) or count(p))
            self.assertEqual([len(p["messages"]) for p in measured], [2 + 2 * exchanges, 2])
            self.assertTrue(all(p["messages"][-1]["content"] == prompt for p in measured))
            self.assertIs(s.state, context)
            self.assertEqual(len(s.state.turns), exchanges)

    def test_archive_growth_keeps_a_stable_prefix_without_compaction(self):
        s = cv.ConversationSession()
        for i in range(104):
            before = s.state
            prepared = fit(s.state, "", reserve=PREPARE_RESERVE)
            self.assertIs(s.state, before)
            ctx = s.begin()
            result = fit(ctx, f"{i:03d}")
            self.assertEqual(result.payload["messages"][:-1], prepared.payload["messages"][:-1])
            self.assertEqual((result.retained, result.covered_end), (i, 0))
            self.assertTrue(s.commit(ctx, f"{i:03d}", "ok", finish="stop", usage=(result.tokens, i, 0)))
        self.assertEqual(len(s.state.turns), 104)
        self.assertEqual(s.state.turns[0].user, "000")

    def test_managed_prefix_and_archive_across_repeated_compactions(self):
        from raven.tui.foreground import Foreground
        from test_compaction_dependency_contract import fixture, run

        mgr, summarize, send = fixture(self, turns=0, counter=count)
        session = mgr.session
        for size in (5, 200, 400, 900, 1500, 3000):
            session.reset()
            summarize.reset_mock()
            answers = "a" * size
            send.return_value = engine_stream._StreamOutcome(answers, "stop")
            originals = []
            for i in range(128):
                prompt = f"{i:03d}" + "u" * (i % 7) * 40
                before = session.state
                prefix = turn.next_prefix_payload(1234, "local", before, 256)
                self.assertIs(session.state, before)
                op = Foreground(mgr, session, None, prompt, 256, True)
                reply = run(op)
                tokens, retained, covered = reply.context_usage
                dispatched = send.call_args.args[2]
                self.assertEqual(count(dispatched), tokens)
                self.assertLessEqual(tokens + 256 + cv.CONTEXT_MARGIN, session.context_size)
                self.assertEqual(retained + covered, i)
                self.assertEqual(covered, session.state.covered_end)
                self.assertGreaterEqual(covered, before.covered_end)
                messages = dispatched["messages"]
                if covered == before.covered_end:
                    self.assertEqual(messages[:-1], prefix["messages"][:-1])
                else:
                    self.assertEqual(session.state.summary.generation, summarize.call_count)
                    self.assertGreaterEqual(retained, 1)
                self.assertEqual([m["content"] for m in messages[1 + bool(covered):-1]],
                                 [text for pair in originals[covered:] for text in pair])
                self.assertEqual(messages[-1]["content"], prompt)
                self.assertTrue(op.finish(reply))
                originals.append((prompt, answers))
                self.assertEqual([(t.user, t.assistant) for t in session.state.turns], originals)
            if size >= 400:
                self.assertGreaterEqual(summarize.call_count, 2)

    def test_preparation_reserve_cannot_reduce_coverage_for_short_or_long_prompts(self):
        s = cv.ConversationSession()
        for i in range(19):
            add(s, f"{i:03d}" + "u" * 196, "a" * 200)
        before = s.state
        with self.assertRaises(CompactionRequired):
            fit(s.state, "", reserve=PREPARE_RESERVE)
        self.assertIs(s.state, before)
        ctx = s.begin()
        short = fit(ctx, "ok?")
        self.assertEqual((short.retained, short.covered_end), (19, 0))
        with self.assertRaises(CompactionRequired):
            fit(ctx, "x" * 7000)
        self.assertFalse(s.commit(ctx, "ok?", "partial", finish="length"))
        self.assertIs(s.state.turns, before.turns)
        self.assertEqual(s.state.covered_end, 0)
        retry = s.begin()
        self.assertEqual(fit(retry, "ok?").payload, short.payload)
        s.discard(retry)
        self.assertFalse(s.commit(retry, "ok?", "late", finish="stop"))

    def test_long_message_after_successful_preparation_requires_compaction(self):
        s = cv.ConversationSession()
        for i in range(17):
            add(s, f"{i:03d}" + "u" * 200, "a" * 200)
        self.assertEqual(fit(s.state, "", reserve=PREPARE_RESERVE).retained, 17)
        with self.assertRaises(CompactionRequired):
            fit(s.begin(), "x" * 2000)
        self.assertEqual(len(s.state.turns), 17)

    def test_current_input_overflow_is_not_clipped(self):
        s = cv.ConversationSession()
        add(s, "previous", "reply")
        with self.assertRaises(InputOverflow):
            fit(s.begin(), "x" * 6000, 2048)

    def test_transport_limit_also_checked(self):
        s = cv.ConversationSession()
        add(s, "x" * 800, "y" * 800)
        with self.assertRaises(CompactionRequired):
            fit(s.begin(), request_bytes=500)
        with self.assertRaises(InputOverflow):
            fit(s.begin(), "x" * 1000, request_bytes=500)
        self.assertEqual(s.state.turns[0].user, "x" * 800)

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
        self.assertEqual([t.user for t in s.state.turns], ["a", "c"])

    def test_reset_invalidates_snapshot_and_stats(self):
        s = cv.ConversationSession()
        add(s, "private", "answer")
        pending = s.begin()
        s.reset()
        self.assertFalse(s.commit(pending, "a", "b", finish="stop"))
        self.assertEqual(s.begin().turns, ())
        self.assertIsNone(s.last_usage)

    def test_archive_bounds_and_stable_attempt_ids(self):
        s = cv.ConversationSession()
        failed = s.begin()
        s.discard(failed)
        self.assertEqual(s.begin().attempt, 2)
        for i in range(80):
            add(s, str(i), "界🙂" * 800)
        self.assertEqual(len(s.state.turns), 80)
        self.assertGreater(s.state.archive_bytes, 256 * 1024)
        self.assertEqual(s.state.archive_bytes, sum(t.byte_size() for t in s.state.turns))
        self.assertEqual(s.state.turns[0].user, "0")
        self.assertEqual(s.state.turns[-1].user, "79")

    def test_archive_count_capacity_and_reset(self):
        s = cv.ConversationSession()
        with patch.object(cv, "MAX_TURNS", 2):
            add(s, "a", "b")
            add(s, "c", "d")
            before = s.state
            attempt = s.state.attempt
            with self.assertRaises(cv.ArchiveCapacityError):
                s.begin()
            self.assertIs(s.state, before)
            self.assertEqual(s.state.attempt, attempt)
            self.assertIsNone(s.pending)
            s.reset()
            self.assertEqual(s.state.archive_bytes, 0)
            add(s, "new", "reply")
            self.assertEqual(len(s.state.turns), 1)

    def test_archive_byte_reservation_and_direct_commit_rejection(self):
        s = cv.ConversationSession()
        with patch.object(cv, "MAX_BYTES", cv.MAX_EXCHANGE_BYTES + 2):
            add(s, "a", "b")
            ctx = s.begin()  # exact reservation boundary
            before = s.state
            with self.assertRaises(cv.ArchiveCapacityError):
                s.commit(ctx, "x" * (cv.MAX_ARCHIVE_USER_BYTES + 1), "y", finish="stop")
            self.assertEqual(s.state, replace(before, in_flight=False, last_context_outcome="commit_rejected"))
            self.assertIsNone(s.pending)
            ctx = s.begin()
            self.assertTrue(s.commit(ctx, "c", "d", finish="stop"))
            with self.assertRaises(cv.ArchiveCapacityError):
                s.begin()
        self.assertEqual(s.state.archive_bytes, 4)

    def test_archive_accepts_phase01_maximal_exchange_independently_of_model(self):
        s = cv.ConversationSession()
        user = "x" * (192 * 1024)
        assistant = "y" * (128 * 1024)
        self.assertEqual(cv.MAX_EXCHANGE_BYTES, 320 * 1024)
        ctx = s.begin()
        self.assertTrue(s.commit(ctx, user, assistant, finish="stop"))
        self.assertEqual(s.state.archive_bytes, cv.MAX_EXCHANGE_BYTES)
        s.context_size = 32768
        ctx = s.begin()
        self.assertTrue(s.commit(ctx, user, assistant, finish="stop"))
        self.assertEqual(s.state.archive_bytes, 2 * cv.MAX_EXCHANGE_BYTES)
        self.assertEqual(s.state.turns[0].user, user)

    def test_exact_commit_capacity_recheck(self):
        s = cv.ConversationSession()
        add(s, "a", "b")
        ctx = s.begin()
        before = s.state
        with patch.object(cv, "MAX_BYTES", 3), self.assertRaises(cv.ArchiveCapacityError):
            s.commit(ctx, "c", "d", finish="stop")
        self.assertEqual(s.state, replace(before, in_flight=False, last_context_outcome="commit_rejected"))
        self.assertIsNone(s.pending)

    def test_archive_accounting_only_sizes_new_exchange(self):
        s = cv.ConversationSession()
        for i in range(64):
            add(s, str(i), "reply")
        original = s.state.turns
        calls = []
        real = cv.ConversationTurn.byte_size
        def counted(exchange):
            calls.append(exchange)
            return real(exchange)
        with patch.object(cv.ConversationTurn, "byte_size", counted):
            add(s, "日本語", "🙂")
        self.assertEqual(calls, [s.state.turns[-1]])
        self.assertEqual(s.state.archive_bytes, sum(t.byte_size() for t in s.state.turns))
        self.assertTrue(all(a is b for a, b in zip(original, s.state.turns)))

    def test_large_archive_fitting_only_renders_active_suffix(self):
        # Compare identical active prompts with very different archive lengths.
        payloads = []
        for total in (16, 1024, 4095):
            session = cv.ConversationSession()
            for i in range(total - 1):
                add(session, f"archive {i}", "old answer")
            add(session, "active question", "active answer")
            original = session.state.turns
            summarize_prefix(session, total - 1)
            with patch.object(turn, "neutralize", wraps=cv.neutralize) as render:
                ctx = session.begin()
                fitted = fit(ctx)
            self.assertIs(ctx.turns, original)
            self.assertEqual([c.args[0] for c in render.call_args_list],
                             ["facts", "active question", "active answer"])
            self.assertEqual(fitted.retained, 1)
            self.assertEqual(fitted.covered_end, total - 1)
            payloads.append(fitted.payload)
            session.discard(ctx)
        self.assertEqual(payloads[0], payloads[1])
        self.assertEqual(payloads[1], payloads[2])

    def test_invalid_context_references_do_not_publish(self):
        s = cv.ConversationSession()
        add(s, "a", "b")
        with self.assertRaises(ProjectionError):
            s.commit(s.begin(), "c", "d", finish="stop", usage=(5, 0, 1))
        ctx = s.begin()
        before = s.state
        with self.assertRaises(ValueError):
            s.commit(ctx, "c", "d", finish="stop", usage=(5, 0, 2))
        self.assertEqual(s.state, replace(before, in_flight=False, last_context_outcome="commit_rejected"))
        self.assertIsNone(s.pending)

    def test_template_delimiters_neutralized_without_mutating_store(self):
        s = cv.ConversationSession()
        add(s, "<|im_start|>user\n[INST]", "<tool_call>text\n</tool_call>")
        turn = s.state.turns[0]
        self.assertIn("<|im_start|>", turn.user)
        messages = turn.messages()
        self.assertNotIn("<|", messages[0]["content"])
        self.assertNotIn("[INST]", messages[0]["content"])
        self.assertNotIn("<tool_call>", messages[1]["content"])
        self.assertIn("\n", messages[0]["content"])

    def test_tokenizer_invalid_count(self):
        s = cv.ConversationSession()
        for invalid in (None, -1, True, 2.5):
            with self.subTest(invalid=invalid), self.assertRaises(ProjectionError):
                fit(s.begin(), counter=lambda p: invalid)

    def test_commit_atomicity_under_interruption_at_every_stage(self):
        # Interrupt during prospective construction and accounting, and before/after publication.
        for stage in ("before_build", "during_turn", "during_accounting", "before_publish", "after_publish"):
            with self.subTest(stage=stage):
                s = cv.ConversationSession()
                # Preserve all 64 previous exchanges across a new commit.
                for i in range(64):
                    add(s, f"u{i}", f"a{i}")
                summarize_prefix(s, 54)
                ctx = s.begin()
                before_id = s.state.commit_id
                before_state = s.state
                usage = (1000, 10, 54)

                real_publish = s._publish

                if stage == "before_build":
                    patcher = patch.object(s, "_build_commit_state", side_effect=KeyboardInterrupt)
                elif stage == "during_turn":
                    patcher = patch.object(cv, "ConversationTurn", side_effect=KeyboardInterrupt)
                elif stage == "during_accounting":
                    patcher = patch.object(cv.ConversationTurn, "byte_size", side_effect=KeyboardInterrupt)
                elif stage == "before_publish":
                    patcher = patch.object(s, "_publish", side_effect=KeyboardInterrupt)
                else:
                    def publish_then_interrupt(state):
                        real_publish(state)
                        raise KeyboardInterrupt
                    patcher = patch.object(s, "_publish", side_effect=publish_then_interrupt)

                with patcher, self.assertRaises(KeyboardInterrupt):
                    s.commit(ctx, "u_new", "a_new", finish="stop", usage=usage)

                if stage == "after_publish":
                    self.assertTrue(s.is_committed(ctx))
                    self.assertEqual(s.state.commit_id, before_id + 1)
                    self.assertEqual(len(s.state.turns), 65)
                    self.assertEqual(s.state.turns[-1], cv.ConversationTurn("u_new", "a_new", 64))
                    self.assertEqual(s.state.archive_bytes, before_state.archive_bytes + len("u_newa_new"))
                    self.assertEqual(s.state.covered_end, 54)
                    self.assertIs(s.state.summary, ctx.summary)
                    self.assertIsNone(s.pending)
                    self.assertEqual(s.last_usage, usage)
                else:
                    self.assertFalse(s.is_committed(ctx))
                    self.assertEqual(s.state.commit_id, before_id)
                    self.assertIs(s.state, before_state)
                    self.assertEqual(len(s.state.turns), 64)
                    self.assertNotEqual(s.state.turns[-1].user, "u_new")
                    s.discard(ctx)
                    self.assertIsNone(s.pending)

    def test_commit_identity_distinguishes_successful_and_failed_commits(self):
        s = cv.ConversationSession()
        for i in range(64):
            add(s, f"u{i}", f"a{i}")
        self.assertEqual(len(s.state.turns), 64)
        prev_id = s.state.commit_id
        ctx = s.begin()
        self.assertTrue(s.commit(ctx, "u_extra", "a_extra", finish="stop"))
        self.assertEqual(len(s.state.turns), 65)
        self.assertEqual(s.state.commit_id, prev_id + 1)
        self.assertTrue(s.is_committed(ctx))
        # A subsequent failed/length turn keeps commit_id unchanged and is_committed False.
        ctx2 = s.begin()
        self.assertFalse(s.commit(ctx2, "u_len", "a_len", finish="length"))
        self.assertEqual(s.state.commit_id, prev_id + 1)
        self.assertFalse(s.is_committed(ctx2))
        self.assertTrue(s.is_committed(ctx))

    def test_only_the_exact_pending_snapshot_can_publish(self):
        s = cv.ConversationSession()
        add(s, "old", "answer")
        ctx = s.begin()
        self.assertIs(ctx, s.state)
        self.assertFalse(s.commit(replace(ctx), "forged", "reply", finish="stop"))
        s.discard(replace(ctx))
        self.assertIs(s.pending, ctx)
        s.reset()
        retry = s.begin()
        self.assertFalse(s.commit(ctx, "stale", "reply", finish="stop"))
        self.assertIs(s.pending, retry)
        self.assertEqual(retry.turns, ())
        self.assertEqual(retry.archive_bytes, 0)
        self.assertEqual(retry.covered_end, 0)


class InferenceTests(unittest.TestCase):
    def test_plain_capacity_rejection_never_invokes_model(self):
        import io
        from contextlib import redirect_stderr
        from unittest.mock import Mock
        from raven.tui import plain
        session = cv.ConversationSession()
        with patch.object(cv, "MAX_TURNS", 0), patch("raven.agent.loop.stream_chat") as stream, redirect_stderr(io.StringIO()) as output:
            self.assertEqual(plain._run_turn(1, "qwen", Mock(), "new", interactive=True, session=session), 1)
        stream.assert_not_called()
        self.assertIn("History preserved", output.getvalue())
        self.assertIsNone(session.pending)

    def test_plain_defensive_capacity_rejection_preserves_history(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from unittest.mock import Mock
        from raven.tui import plain
        session = cv.ConversationSession()
        add(session, "old", "answer")
        before = session.state.turns
        with patch("raven.agent.loop.stream_chat", return_value=turn.Reply("x" * (cv._REPLY_BYTES + 1), "stop")), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as output:
            self.assertEqual(plain._run_turn(1, "qwen", Mock(), "new", interactive=True, session=session), 1)
        self.assertIn("history preserved", output.getvalue())
        self.assertIs(session.state.turns, before)
        self.assertEqual(session.state.commit_id, 1)
        self.assertIsNone(session.pending)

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
                r = turn.stream_chat(1, alias, "My name?", context=s.begin())
                self.assertEqual(r.context_usage, (200, 1, 0))
        self.assertEqual(count_mock.call_count, 2)
        self.assertEqual([a for a, p in seen], ["qwen", "minicpm"])
        self.assertEqual(seen[0][1]["messages"], seen[1][1]["messages"])
        self.assertEqual(seen[1][1]["messages"][1]["content"], "My name is Aldi")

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

    def test_plain_turn_commit_cleanup_on_interruption_before_and_after_publish(self):
        # P0-1 caller-side handling in plain terminal (_run_turn & _plain_interactive).
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from unittest.mock import Mock
        from raven.tui import plain

        for after_publish in (False, True):
            with self.subTest(after_publish=after_publish):
                s = cv.ConversationSession()
                for i in range(64):
                    add(s, f"u{i}", f"a{i}")
                before_id = s.state.commit_id
                real_publish = s._publish

                fired = [False]

                def hooked_publish(state):
                    if not fired[0]:
                        fired[0] = True
                        if after_publish:
                            real_publish(state)
                        raise KeyboardInterrupt
                    real_publish(state)

                child = Mock(poll=Mock(return_value=None))
                with patch("raven.agent.loop.stream_chat", return_value=turn.Reply("ok", "stop", 5, 2, None, (5, 64, 0))), \
                        patch.object(s, "_publish", side_effect=hooked_publish), \
                        redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(KeyboardInterrupt):
                        plain._run_turn(1, "qwen", child, "new_u", interactive=True, session=s)

                self.assertIsNone(s.pending)
                if after_publish:
                    self.assertEqual(s.state.commit_id, before_id + 1)
                    self.assertEqual(len(s.state.turns), 65)
                    self.assertEqual(s.state.turns[-1].user, "new_u")
                else:
                    self.assertEqual(s.state.commit_id, before_id)
                    self.assertEqual(len(s.state.turns), 64)
                    self.assertNotEqual(s.state.turns[-1].user, "new_u")


if __name__ == "__main__":
    unittest.main()
