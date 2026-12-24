"""Managed foreground ownership and plain interface regression controls."""
from contextlib import redirect_stdout
from io import StringIO
import unittest
from unittest.mock import Mock, patch

from raven.chat.session import ConversationSession
from raven.chat.turn import Reply
from raven.errors import RavenError, StreamCleanupError
from raven.models.manager import ModelManager
from raven.models.registry import ModelSettings
from raven.tui import plain


class ForegroundLifecycleTests(unittest.TestCase):
    def manager(self):
        m = ModelManager(Mock())
        child = Mock()
        child.poll.return_value = None
        m.runtime = (1234, "alias", child, "test")
        return m

    def test_admission_drains_preparation_before_inference_and_blocks_replacement(self):
        m = self.manager()
        warmup = Mock(done=True, outcome="cancelled")
        m._warmup = warmup
        lease = m.begin_foreground()
        for call in (m.begin_foreground, m.warm, lambda: m.prepare(Mock(), 128),
                     lambda: m.switch(None), lambda: m.start(None)):
            with self.assertRaises(RavenError):
                call()
        events = []
        warmup.cancel.side_effect = lambda: events.append("cancel preparation")
        with patch("raven.models.manager._confirm_idle", side_effect=lambda *a: events.append("idle")):
            m.admit_foreground(lease)
            self.assertIsNone(m._warmup)
            self.assertTrue(m.owns_foreground(lease))
            m.finish_foreground(lease, lambda: events.append("publish"))
        self.assertEqual(events, ["cancel preparation", "idle", "idle", "publish"])
        self.assertFalse(m.owns_foreground(lease))

    def test_admission_reuses_active_startup_prefill_and_cancellation_drains_it(self):
        for cancel in (None, "before", "during"):
            with self.subTest(cancel=cancel):
                m = self.manager()
                warmup = Mock(done=False)
                m._warmup = m._startup_warmup = warmup
                lease = m.begin_foreground()
                if cancel == "before":
                    m.cancel_foreground(lease)

                def join(timeout):
                    self.assertGreater(timeout, 0)
                    self.assertLessEqual(timeout, 0.01)
                    if cancel == "during":
                        m.cancel_foreground(lease)
                    else:
                        warmup.done = True

                warmup.join.side_effect = join
                warmup.cancel.side_effect = lambda: setattr(warmup, "done", True)
                with (patch.object(lease.cancel_event, "wait", side_effect=AssertionError("polling cancellation")),
                      patch("raven.models.manager._confirm_idle") as idle):
                    if cancel:
                        with self.assertRaises(KeyboardInterrupt):
                            m.admit_foreground(lease)
                    else:
                        m.admit_foreground(lease)
                    self.assertEqual(warmup.join.call_count, 0 if cancel == "before" else 1)
                    warmup.cancel.assert_called_once()
                    idle.assert_called_once()
                    self.assertIsNone(m._warmup)
                    m.finish_foreground(lease)

    def test_plain_footer_counts_wait_before_generation_and_uses_visible_text(self):
        output = StringIO()
        with (redirect_stdout(output), patch.object(output, "isatty", return_value=True),
              patch.object(plain, "Foreground") as foreground,
              patch.object(plain.time, "monotonic", side_effect=(103.25, 103.75))):
            turn = foreground.return_value
            turn.storage_notice = ""

            def generate(*args, on_text, **kwargs):
                on_text("\n")
                on_text("Hello!")
                return Reply("Hello!", "stop", 10, 1, 24.0)

            turn.generate.side_effect = generate
            self.assertEqual(plain._run_turn(1, "test", Mock(), "hello", interactive=True, submitted=100), 0)
        self.assertIn("3.75s total | 3.25s TTFT | 24.0 tok/s", output.getvalue())

    def test_replacement_preparation_requires_idle_after_completed_or_stopped_worker(self):
        for stopped_separately in (False, True):
            with self.subTest(stopped_separately=stopped_separately):
                m = self.manager()
                m._warmup = Mock(done=True, outcome="done")
                if stopped_separately:
                    m.stop_warmup()
                with patch("raven.models.manager.Warmup") as new, \
                        patch("raven.models.manager._confirm_idle", side_effect=RavenError("busy")) as idle:
                    for _ in range(2):
                        with self.assertRaisesRegex(RavenError, "busy"):
                            m.warm()
                    self.assertEqual(idle.call_count, 2)
                    new.assert_not_called()

    def test_admission_failure_and_cleanup_failure_retain_owner(self):
        for method in ("admit_foreground", "finish_foreground"):
            with self.subTest(method=method):
                m = self.manager()
                lease = m.begin_foreground()
                with patch("raven.models.manager._confirm_idle", side_effect=RavenError("busy")):
                    with self.assertRaisesRegex(StreamCleanupError, "busy"):
                        getattr(m, method)(lease)
                self.assertTrue(m.owns_foreground(lease))
                with self.assertRaises(RavenError):
                    m.begin_foreground()
                m.close()
                self.assertTrue(lease.cancel_event.is_set())
                self.assertIsNone(m.runtime)
                with self.assertRaises(RavenError):
                    m.start(None)

    def test_intermediate_publication_keeps_same_lease_and_cancellation_blocks_commit(self):
        m = self.manager()
        lease = m.begin_foreground()
        publish = Mock()
        with patch("raven.models.manager._confirm_idle"):
            m.admit_foreground(lease)
            m.confirm_foreground_idle(lease)
            m.publish_foreground(lease, publish)
            self.assertTrue(m.owns_foreground(lease))
            self.assertTrue(m.cancel_foreground(lease))
            with self.assertRaises(RavenError):
                m.publish_foreground(lease, publish)
            m.finish_foreground(lease, publish)
        publish.assert_called_once()
        self.assertFalse(m.owns_foreground(lease))

    def bind_v2(self, m, session):
        # Fake server, real authoritative session/runtime binding and base fitting.
        m.settings = ModelSettings("test.gguf")
        m._context_runtime_identity = "test-runtime"
        m.attach_session(session)

    def test_plain_commits_only_after_idle_confirmation(self):
        m = self.manager()
        session = ConversationSession()
        self.bind_v2(m, session)
        events = []
        def confirm(*args):
            self.assertTrue(m._operations.active is not None)
            self.assertEqual(session.state.commit_id, 0)
            events.append("idle")
        def generate(*args, **kwargs):
            self.assertIs(kwargs["cancel_event"], m._operations.active.cancel_event)
            events.append("generate")
            return Reply("hello", "stop", 10, 1)
        with patch("raven.models.manager._confirm_idle", side_effect=confirm), \
                patch("raven.chat.compaction_runtime._count_context_tokens", autospec=True, return_value=10), \
                patch("raven.agent.loop.stream_chat", side_effect=generate):
            status = plain._run_turn(*m.runtime[:3], "hi", session=session,
                                     interactive=True, manager=m)
        self.assertEqual(status, 0)
        self.assertEqual(events, ["idle", "generate", "idle"])
        self.assertEqual(session.state.commit_id, 1)
        self.assertIsNone(m._operations.active)

    def test_plain_transport_cleanup_error_does_not_commit_or_release(self):
        m = self.manager()
        session = ConversationSession()
        self.bind_v2(m, session)
        with patch("raven.models.manager._confirm_idle") as idle, \
                patch("raven.chat.compaction_runtime._count_context_tokens", autospec=True, return_value=10), \
                patch("raven.agent.loop.stream_chat", side_effect=StreamCleanupError("uncertain")):
            with self.assertRaises(StreamCleanupError):
                plain._run_turn(*m.runtime[:3], "hi", session=session,
                                interactive=True, manager=m)
        idle.assert_called_once()
        self.assertIsNotNone(m._operations.active)
        self.assertEqual(session.state.commit_id, 0)
        self.assertIsNone(session.pending)


    def test_v2_plain_reacquires_pending_after_compaction_under_same_lease(self):
        from test_compaction_dependency_contract import fixture
        m, summarize, send = fixture(self)
        session = m.session
        events, leases, contexts = [], [], []
        def prepare(payload, **kwargs):
            self.assertIs(kwargs["cancel_event"], m._operations.active.cancel_event)
            self.assertNotIn("tools", payload)
            contexts.append(session.pending)
            leases.append(m._operations.active)
            events.append("compaction")
            return summarize.return_value
        def generate(*args, **kwargs):
            self.assertIsNotNone(session.pending)
            self.assertIsNot(session.pending, contexts[0])
            self.assertIs(session.pending.summary, session.state.summary)
            self.assertIs(kwargs["cancel_event"], leases[0].cancel_event)
            self.assertTrue(m.owns_foreground(leases[0]))
            events.append("generate")
            return send.return_value
        summarize.side_effect = prepare
        send.side_effect = generate
        with patch.object(session, "publish_compaction", wraps=session.publish_compaction) as publish:
            status = plain._run_turn(*m.runtime[:3], "hi", session=session, interactive=True, manager=m)
        self.assertEqual(status, 0)
        publish.assert_called_once()
        self.assertEqual(events, ["compaction", "generate"])
        self.assertEqual(session.state.commit_id, 11)
        self.assertIsNone(m._operations.active)

    def test_v2_failed_compaction_does_not_dispatch_user_generation(self):
        from test_compaction_dependency_contract import fixture
        m, summarize, send = fixture(self)
        summarize.side_effect = RavenError("no progress")
        status = plain._run_turn(*m.runtime[:3], "hi", session=m.session, max_tokens=4096,
                                 interactive=True, manager=m)
        self.assertEqual(status, 1)
        summarize.assert_called_once()
        send.assert_not_called()
        self.assertIsNone(m.session.pending)
        self.assertEqual(m.session.state.commit_id, 10)
        self.assertIsNone(m._operations.active)


if __name__ == "__main__":
    unittest.main()
