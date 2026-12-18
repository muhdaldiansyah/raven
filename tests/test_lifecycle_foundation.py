"""Deterministic Phase 05A lifecycle regression controls."""
import threading
import unittest
from unittest.mock import Mock, patch

from raven.engine import control, stream, warmup
from raven.errors import RavenError, StreamCleanupError
from raven.models.manager import ModelManager
from raven.chat.session import ConversationSession
from raven.tui import plain


class SlotIdleTests(unittest.TestCase):
    def test_only_explicit_single_slot_idle_is_accepted(self):
        child = Mock()
        child.poll.return_value = None
        for status, doc in (
            (404, {"status": "ok"}),
            (503, None),
            (200, []),
            (200, {}),
            (200, [{}]),
            (200, [{"is_processing": 0}]),
            (200, [{"is_processing": None}]),
            (200, [{"is_processing": True}]),
            (200, [{"is_processing": False}, {"is_processing": False}]),
        ):
            with self.subTest(status=status, doc=doc), \
                    patch.object(control, "_http_get_json", return_value=(status, doc)) as get, \
                    patch.object(control.time, "monotonic", side_effect=[0., 0., 2.]), \
                    patch.object(control.time, "sleep"):
                with self.assertRaisesRegex(RavenError, "did not release"):
                    control._confirm_idle(1234, child, timeout=1.)
                get.assert_called_once_with(1234, "/slots", 0.5)

    def test_explicit_idle_and_live_child_are_required(self):
        child = Mock()
        child.poll.return_value = None
        with patch.object(control, "_http_get_json",
                          return_value=(200, [{"id": 0, "is_processing": False}])):
            control._confirm_idle(1234, child, timeout=1.)
            child.poll.side_effect = [None, 1]
            with self.assertRaisesRegex(RavenError, "exited"):
                control._confirm_idle(1234, child, timeout=1.)


class StreamStartupTests(unittest.TestCase):
    def test_cancel_during_connect_never_posts_the_prompt(self):
        cancel = threading.Event()
        with patch.object(stream, "HTTPConnection") as connection:
            conn = connection.return_value
            conn.connect.side_effect = cancel.set
            with self.assertRaises(KeyboardInterrupt):
                stream._stream_completion(1234, "alias", {}, cancel_event=cancel)
            conn.request.assert_not_called()
            conn.close.assert_called_once()

    def test_cancel_during_queue_wait_discards_the_arriving_fragment(self):
        cancel, display = threading.Event(), Mock()

        def receive(timeout):
            cancel.set()
            return "text", "late"

        with (patch.object(stream.queue.Queue, "get", side_effect=receive),
              patch.object(stream.threading, "Thread", return_value=Mock(ident=None))):
            with self.assertRaises(KeyboardInterrupt):
                stream._stream_completion(1234, "alias", {}, cancel_event=cancel, on_text=display)
        display.assert_not_called()

    def test_interrupted_start_invalidates_late_bootstrap(self):
        for ident in (None, 123):
            with self.subTest(ident=ident):
                captured = []
                thread = Mock(ident=ident)
                thread.start.side_effect = KeyboardInterrupt
                thread.is_alive.return_value = False

                def make_thread(*, target, daemon):
                    captured.append(target)
                    return thread

                with patch.object(stream.threading, "Thread", side_effect=make_thread), \
                        patch.object(stream, "HTTPConnection") as connect:
                    with self.assertRaises(KeyboardInterrupt):
                        stream._stream_completion(1234, "alias", {})
                    self.assertEqual(len(captured), 1)
                    captured[0]()  # simulate a delayed bootstrap after interrupted start
                    connect.assert_not_called()
                if ident is None:
                    thread.join.assert_not_called()
                else:
                    thread.join.assert_called_once_with(timeout=1.0)


    def test_unterminated_worker_is_a_fatal_cleanup_error(self):
        thread = Mock(ident=123)
        thread.start.side_effect = KeyboardInterrupt
        thread.is_alive.return_value = True
        with patch.object(stream.threading, "Thread", return_value=thread):
            with self.assertRaisesRegex(StreamCleanupError, "runtime reuse is unsafe"):
                stream._stream_completion(1234, "alias", {})
        thread.join.assert_called_once_with(timeout=stream._WORKER_JOIN_SECONDS)

    def test_plain_does_not_reuse_runtime_after_uncertain_cleanup(self):
        session = ConversationSession()
        confirm = Mock()
        with patch("raven.agent.loop.stream_chat", side_effect=StreamCleanupError("not stopped")):
            with self.assertRaises(StreamCleanupError):
                plain._run_turn(1234, "alias", Mock(), "hello",
                                interactive=True, session=session, confirm_idle=confirm)
        self.assertIsNone(session.pending)
        self.assertEqual(session.state.commit_id, 0)
        confirm.assert_not_called()


class WarmupOwnershipTests(unittest.TestCase):
    def test_outcome_does_not_release_a_live_worker(self):
        w = warmup.Warmup(1, {"messages": []}, timeout=1.)
        entered, release = threading.Event(), threading.Event()

        def worker():
            with w._lock:
                w.outcome = "done"
            entered.set()
            release.wait(5.)

        w._thread = threading.Thread(target=worker)
        w.start()
        try:
            self.assertTrue(entered.wait(2.))
            self.assertEqual(w.snapshot()[0], "done")
            self.assertFalse(w.done)
        finally:
            release.set()
            w.join(2.)
        self.assertTrue(w.done)

    def test_starting_worker_is_not_terminal_before_thread_ident(self):
        w = warmup.Warmup(1, {"messages": []}, timeout=1.)
        w._started = True
        w._thread = Mock(ident=None)
        w._thread.is_alive.return_value = False
        w._thread.join.side_effect = RuntimeError("not started")
        self.assertFalse(w.done)
        w.cancel()
        self.assertFalse(w.done)
        self.assertIsNone(w.outcome)

    def test_unresolved_worker_cannot_be_replaced_or_admit_idle_recovery(self):
        m = ModelManager(Mock())
        owned = Mock(done=False)
        m._warmup = owned
        for call in (m.warm, lambda: m.prepare(Mock(), 512),
                     m.confirm_idle, lambda: m.start(None)):
            with self.subTest(call=call), \
                    patch("raven.models.manager.Warmup") as new_worker, \
                    patch.object(m, "_launch") as launch, \
                    patch("raven.models.manager._confirm_idle") as confirm:
                with self.assertRaisesRegex(RavenError, "worker did not stop"):
                    call()
                self.assertIs(m._warmup, owned)
                new_worker.assert_not_called()
                launch.assert_not_called()
                confirm.assert_not_called()
        owned.done = True
        m.stop_warmup()
        self.assertIsNone(m._warmup)


if __name__ == "__main__":
    unittest.main()
