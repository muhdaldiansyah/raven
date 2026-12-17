"""Exercise lifecycle policy through real foreground admission and publication."""
import unittest
from unittest.mock import patch

from raven.chat import compaction_runtime, turn as chat
from raven.chat.compaction import Generated
from raven.chat.context_projection import InputOverflow
from raven.errors import RavenError, StreamCleanupError
from raven.tui.foreground import Foreground
from test_compaction_dependency_contract import fixture, run


class CompactionLifecycleTests(unittest.TestCase):
    def begin(self, *, required=False, due=True):
        mgr, generate, send = fixture(self, turns=10 if due else 1)
        turn = Foreground(mgr, mgr.session, None, "Summarize budget.", 4096 if required else 2048, True)
        return turn, generate, send

    def test_normal_fit_skips_compaction(self):
        turn, generate, send = self.begin(due=False)
        with patch.object(turn.session, "compaction_snapshot") as snapshot:
            reply = run(turn)
        snapshot.assert_not_called()
        generate.assert_not_called()
        send.assert_called_once()
        self.assertEqual(turn.session.state.attempt, 2)  # one seed and one user attempt
        turn.finish(reply)

    def test_soft_and_hard_compaction_share_one_attempt(self):
        for required in (False, True):
            with self.subTest(required=required):
                turn, generate, send = self.begin(required=required)
                mgr = turn.manager
                events = []
                def trace(label, function):
                    def call(*args, **kwargs):
                        events.append(label)
                        return function(*args, **kwargs)
                    return call
                generate.side_effect = trace("compact", lambda *a, **kw: generate.return_value)
                with patch("raven.chat.turn._count_context_tokens", trace("fit", chat._count_context_tokens)), \
                        patch.object(mgr, "confirm_foreground_idle", trace("idle", mgr.confirm_foreground_idle)), \
                        patch.object(compaction_runtime, "check_publication",
                                     trace("validate", compaction_runtime.check_publication)), \
                        patch.object(mgr, "publish_foreground", trace("publish", mgr.publish_foreground)):
                    reply = run(turn)
                self.assertEqual(events, ["fit"] * (2 if required else 1) +
                                 ["compact", "idle", "validate", "publish"])
                generate.assert_called_once()
                send.assert_called_once()
                turn.finish(reply)

    def test_soft_failure_retains_exact_original_fit_hard_failure_is_explicit(self):
        for required in (False, True):
            turn, generate, send = self.begin(required=required)
            generate.return_value = Generated("incomplete", "length")
            if required:
                with self.assertRaisesRegex(RavenError, "history preserved"):
                    run(turn)
                send.assert_not_called()
            else:
                reply = run(turn)
                self.assertIs(send.call_args.args[2], chat._count_context_tokens.call_args.args[1])
                self.assertEqual(reply.context_usage[1:], (10, 0))
            self.assertIsNone(turn.session.state.summary)
            generate.assert_called_once()
            turn.finish()

    def test_input_only_overflow_never_generates_summary(self):
        turn, generate, send = self.begin()
        with patch("raven.chat.turn._count_context_tokens", return_value=50000), self.assertRaises(InputOverflow):
            run(turn)
        generate.assert_not_called()
        send.assert_not_called()

    def test_cancelled_generation_never_publishes(self):
        turn, generate, send = self.begin()
        generate.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            run(turn)
        self.assertIsNone(turn.session.state.summary)
        send.assert_not_called()

    def test_cancellation_during_validation_never_publishes(self):
        turn, generate, send = self.begin()
        original = compaction_runtime.check_publication
        def cancel(*args, **kwargs):
            check = original(*args, **kwargs)
            turn.cancel()
            return check
        with patch.object(compaction_runtime, "check_publication", cancel), self.assertRaises(KeyboardInterrupt):
            run(turn)
        self.assertIsNone(turn.session.state.summary)
        send.assert_not_called()

    def test_failed_idle_proof_never_publishes_or_reuses_original_fit(self):
        turn, generate, send = self.begin()
        with patch.object(turn.manager, "confirm_foreground_idle", side_effect=StreamCleanupError("uncertain")), \
                self.assertRaises(StreamCleanupError):
            run(turn)
        self.assertIsNone(turn.session.state.summary)
        self.assertTrue(turn.manager.owns_foreground(turn.lease))
        send.assert_not_called()

    def test_failed_publication_is_not_retried_or_hidden(self):
        turn, generate, send = self.begin()
        with patch.object(turn.session, "publish_compaction", side_effect=RavenError("stale")) as publish, \
                self.assertRaisesRegex(RavenError, "stale"):
            run(turn)
        generate.assert_called_once()
        publish.assert_called_once()
        send.assert_not_called()

    def test_transport_failure_cannot_be_swallowed_by_phase03(self):
        turn, generate, send = self.begin()
        def fail(*args, **kwargs):
            turn.cancel()
            raise StreamCleanupError("uncertain")
        generate.side_effect = fail
        with self.assertRaisesRegex(StreamCleanupError, "uncertain"):
            run(turn)
        generate.assert_called_once()
        send.assert_not_called()

    def test_fatal_generation_error_skips_idle_poll_and_retains_ownership(self):
        turn, generate, send = self.begin()
        generate.side_effect = StreamCleanupError("uncertain")
        with patch.object(turn.manager, "confirm_foreground_idle") as idle, self.assertRaises(StreamCleanupError):
            run(turn)
        idle.assert_not_called()
        self.assertTrue(turn.manager.owns_foreground(turn.lease))
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
