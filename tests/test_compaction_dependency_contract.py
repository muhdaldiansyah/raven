"""Actual transaction, gate, session, planner and publication with a synthetic server."""
import unittest
from unittest.mock import Mock, patch

from raven.chat.compaction import Engine, Generated
from raven.chat.session import ConversationSession
from raven.engine.stream import _StreamOutcome
from raven.errors import RavenError
from raven.models.manager import ModelManager
from raven.models.registry import ModelSettings
from raven.tui.foreground import Foreground


def count(payload, **kwargs):
    return 7 + sum(3 + len(m["content"].split()) for m in payload["messages"])


def fixture(test, turns=10, words=1500, counter=count):
    session = ConversationSession()
    manager = ModelManager(Mock(), session=session)
    manager.settings = ModelSettings("test.gguf")
    manager.runtime = (1234, "local", Mock(), "test")
    manager._context_runtime_identity = "runtime"
    session.bind_runtime("runtime", "test.gguf", 32768, port=1234, alias="local")
    for _ in range(turns):
        test.assertTrue(session.commit(session.begin(), "old " * words, "reply " * words, finish="stop"))
    generate = Mock(return_value=Generated("## Facts and decisions\n- budget 8", "stop", 7))
    engine = Engine("runtime", "local", "test.gguf", True, counter,
                    lambda text, **kw: len(text.split()), generate)
    test.enterContext(patch("raven.chat.compaction_runtime.bind_local_engine", return_value=engine))
    test.enterContext(patch("raven.models.manager._confirm_idle"))
    test.enterContext(patch("raven.chat.turn._count_context_tokens", side_effect=lambda p, body, **kw: counter(body)))
    send = test.enterContext(patch("raven.chat.turn._stream_completion", return_value=_StreamOutcome("OK", "stop")))
    return manager, generate, send


def run(turn, **kwargs):
    return turn.generate(*turn.manager.runtime[:3], on_text=None, on_event=None,
                         on_authorize=None, on_notice=Mock(), **kwargs)


class DependencyContractTests(unittest.TestCase):
    def test_real_candidate_publishes_and_archive_is_preserved(self):
        mgr, generate, send = fixture(self)
        session = mgr.session
        originals, commit_id = session.state.turns, session.state.commit_id
        turn = Foreground(mgr, session, None, "Continue.", 2048, True)
        with patch.object(mgr, "confirm_foreground_idle", wraps=mgr.confirm_foreground_idle) as idle:
            reply = run(turn)
        self.assertIs(session.state.turns, originals)
        self.assertEqual(session.state.commit_id, commit_id)
        self.assertGreater(session.state.summary.covered_through, 0)
        self.assertEqual(session.state.summary.covered_through, reply.context_usage[2])
        self.assertIs(mgr._operations.active, turn.lease)
        idle.assert_called_once_with(turn.lease)
        generate.assert_called_once()
        send.assert_called_once()
        turn.finish(reply)
        self.assertEqual(session.state.commit_id, commit_id + 1)

    def test_superseded_source_cannot_publish_or_clear_newer_attempt(self):
        mgr, generate, send = fixture(self)
        session = mgr.session
        original = session.state
        turn = Foreground(mgr, session, None, "Continue.", 2048, True)

        def owner(action):
            session.begin()
            return action()

        with self.assertRaisesRegex(RavenError, "request changed"):
            run(turn, on_owner=owner)
        newer = session.pending
        self.assertIsNotNone(newer)
        self.assertIsNot(newer, turn.context)
        self.assertIs(newer.turns, original.turns)
        self.assertEqual(newer.commit_id, original.commit_id)
        self.assertIsNone(newer.summary)
        self.assertIs(mgr._operations.active, turn.lease)
        generate.assert_called_once()
        send.assert_not_called()
        turn.finish()
        self.assertIs(session.pending, newer)

    def test_live_request_change_rejects_candidate(self):
        mgr, generate, send = fixture(self)
        session = mgr.session
        originals, commit_id = session.state.turns, session.state.commit_id

        def owner(action):
            turn.prompt = "Updated while validating"
            return action()

        turn = Foreground(mgr, session, None, "Continue.", 2048, True)
        with self.assertRaisesRegex(RavenError, "request changed"):
            run(turn, on_owner=owner)
        self.assertIsNone(session.state.summary)
        self.assertIs(session.state.turns, originals)
        self.assertEqual(session.state.commit_id, commit_id)
        self.assertIs(mgr._operations.active, turn.lease)
        generate.assert_called_once()
        send.assert_not_called()
        turn.finish()


if __name__ == "__main__":
    unittest.main()
