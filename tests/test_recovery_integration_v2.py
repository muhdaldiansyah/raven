"""Managed Phase 06 dispatch with actual Phase 02–05 types and synthetic tokenizer."""
import unittest
from unittest.mock import Mock, patch

from raven.chat import turn
from raven.chat.context_projection import ProjectionError
from raven.chat.compaction import Engine, Generated
from raven.tui.plain import _run_turn
from io import StringIO
from contextlib import redirect_stdout, redirect_stderr
from raven.chat.recovery import EVIDENCE_OPEN, RECOVERY_POLICY
from raven.engine.stream import _StreamOutcome
from raven.models.manager import ModelManager
from raven.models.registry import ModelSettings
from test_context_integration_v2 import fixture, candidate_for, publish, count


class ManagedRecoveryTests(unittest.TestCase):
    def setup_managed(self):
        session = fixture()
        candidate, checked, _ = candidate_for(session)
        self.assertTrue(publish(session, candidate, checked))
        manager = ModelManager(Mock(), session=session)
        manager.settings = ModelSettings("model-1.gguf")
        manager._context_runtime_identity = session.state.runtime_identity
        manager.runtime = (1234, "raven", Mock(), "model-1")
        lease = manager.begin_foreground()
        context = manager.publish_foreground(lease, session.begin)
        return manager, lease, session, context

    def test_original_exchange_recovered_without_changing_archive(self):
        manager, lease, session, context = self.setup_managed()
        originals, summary, revision = session.state.turns, session.state.summary, session.state.context_revision
        self.assertGreater(summary.covered_through, 0)
        prompt = "Show exchange #0"
        notice = Mock()
        with patch.object(turn, "_count_context_tokens", side_effect=lambda p, body, **kw: count(body)), \
                patch.object(turn, "_stream_completion", return_value=_StreamOutcome("Evidence", "stop")) as send:
            reply = turn.stream_chat(1234, "raven", prompt, context=context, cache_prompt=True,
                                     cancel_event=lease.cancel_event, on_notice=notice,
                                     recovery_current=lambda: manager.foreground_current(lease, session, context))
        payload = send.call_args.args[2]
        self.assertIn(EVIDENCE_OPEN, payload["messages"][-1]["content"])
        self.assertIn('"exchange_id": 0', payload["messages"][-1]["content"])
        self.assertTrue(payload["messages"][-1]["content"].endswith(prompt))
        self.assertEqual(reply.context_usage[0], count(payload))
        self.assertEqual(reply.context_usage[2], summary.covered_through)
        self.assertIs(session.state.turns, originals)
        self.assertEqual(session.state.context_revision, revision)
        self.assertIn(RECOVERY_POLICY, payload["messages"][0]["content"])
        self.assertEqual(payload["messages"][0], turn.warmup_payload("raven", system_instructions=session.state.system_instructions)["messages"][0])
        notice.assert_called_once()
        with patch("raven.models.manager._confirm_idle"):
            manager.finish_foreground(lease, lambda: session.commit(context, prompt, reply.text,
                finish=reply.finish, usage=reply.context_usage, output_reservation=reply.output_reservation))
        self.assertEqual(session.state.turns[:-1], originals)
        self.assertEqual(session.state.turns[-1].user, prompt)
        self.assertIs(session.state.summary, summary)
        self.assertNotIn(EVIDENCE_OPEN, session.state.turns[-1].user)
        self.assertFalse(manager.owns_foreground(lease))

    def test_real_plain_entrypoint_compacts_and_recovers(self):
        session = fixture()
        session.bind_runtime("runtime-1", "model-1.gguf", 32768, port=1234, alias="raven")
        manager = ModelManager(Mock(), session=session)
        manager.settings = ModelSettings("model-1.gguf")
        manager._context_runtime_identity = session.state.runtime_identity
        child = Mock()
        child.poll.return_value = None
        manager.runtime = (1234, "raven", child, "model-1")
        original = session.state.turns
        generate = Mock(return_value=Generated("Earlier budget RM500.", "stop", 8))
        engine = Engine("runtime-1", "raven", "model-1.gguf", True,
                        lambda p, **kw: count(p), lambda t, **kw: len(t), generate)
        with patch("raven.models.manager._confirm_idle"), \
                patch("raven.chat.compaction_runtime.bind_local_engine", return_value=engine), \
                patch.object(turn, "_count_context_tokens", side_effect=lambda p, body, **kw: count(body)), \
                patch.object(turn, "_stream_completion", return_value=_StreamOutcome("Evidence", "stop")) as send, \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(_run_turn(1234, "raven", child, "Show exchange #0",
                             session=session, manager=manager, max_tokens=2048, cache_prompt=True), 0)
        generate.assert_called_once()
        self.assertGreater(session.state.summary.covered_through, 0)
        self.assertEqual(session.state.turns[:-1], original)
        self.assertEqual(session.state.turns[-1].user, "Show exchange #0")
        self.assertIn(EVIDENCE_OPEN, send.call_args.args[2]["messages"][-1]["content"])
        self.assertIsNone(manager._operations.active)

    def test_unavailable_explicit_reference_never_dispatches(self):
        manager, lease, session, context = self.setup_managed()
        with patch.object(turn, "_count_context_tokens", side_effect=lambda p, body, **kw: count(body)), \
                patch.object(turn, "_stream_completion") as send, self.assertRaisesRegex(ProjectionError, "unavailable"):
            turn.stream_chat(1234, "raven", "Show exchange #999", context=context,
                             cancel_event=lease.cancel_event,
                             recovery_current=lambda: manager.foreground_current(lease, session, context))
        send.assert_not_called()
        self.assertIs(session.pending, context)

    def test_stale_or_cancelled_recovery_never_dispatches(self):
        for cancelled in (True, False):
            with self.subTest(cancelled=cancelled):
                manager, lease, session, context = self.setup_managed()
                calls = []
                def measure(p, body, **kw):
                    calls.append(body)
                    if len(calls) == 2:
                        if cancelled:
                            manager.cancel_foreground(lease)
                        else:
                            session.reset()
                    return count(body)
                with patch.object(turn, "_count_context_tokens", side_effect=measure), \
                        patch.object(turn, "_stream_completion") as send, \
                        self.assertRaises(KeyboardInterrupt if cancelled else ProjectionError):
                    turn.stream_chat(1234, "raven", "Show exchange #0", context=context,
                                     cancel_event=lease.cancel_event, on_notice=Mock(),
                                     recovery_current=lambda: manager.foreground_current(lease, session, context))
                self.assertGreaterEqual(len(calls), 2)
                send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
