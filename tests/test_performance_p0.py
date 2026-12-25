"""Synthetic integrity and slot ownership regressions. No installed assets."""
import hashlib
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from raven.chat.session import ConversationSession
from raven.engine import profiles, runtime
from raven.models import manager
from raven.setup.download import _CHUNK_BYTES


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "asset"
        self.data = b"a" * (_CHUNK_BYTES + 11)
        self.path.write_bytes(self.data)
        self.sha = hashlib.sha256(self.data).hexdigest()
        self.enterContext(patch.object(runtime, "_digests", {}))

    def valid(self):
        return runtime.matches(self.path, self.sha, len(self.data), cancel_event=threading.Event())

    def test_cache_identity_and_untrusted_replacements(self):
        with patch.object(runtime, "_sha256_file", wraps=runtime._sha256_file) as read:
            self.assertTrue(self.valid())
            self.assertTrue(self.valid())
            self.assertEqual(read.call_count, 1)
            old = self.path.stat()
            changed = self.data[:-1] + b"x"
            self.path.write_bytes(changed)
            os.utime(self.path, ns=(old.st_atime_ns, old.st_mtime_ns))
            self.assertFalse(self.valid())
            self.assertEqual(read.call_count, 2)
            replacement = self.path.with_name("new")
            replacement.write_bytes(self.data)
            os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
            replacement.replace(self.path)
            self.assertTrue(self.valid())
            self.assertEqual(read.call_count, 3)
            runtime._digests[runtime._file_key(self.path, len(self.data))] = "invalid"
            self.assertFalse(self.valid())
            self.path.write_bytes(b"a")
            self.assertFalse(self.valid())
            self.path.unlink()
            self.assertFalse(self.valid())

    def test_interrupted_read_never_publishes_a_hash(self):
        cancel = Mock()
        for checks in ([False, False, True], [False, False, False, True]):
            cancel.is_set.side_effect = checks
            with self.assertRaises(KeyboardInterrupt):
                runtime.matches(self.path, self.sha, len(self.data), cancel_event=cancel)
            self.assertFalse(runtime._digests)
        self.assertTrue(self.valid())


class PrefixTests(unittest.TestCase):
    def test_repeat_preparation_and_invalidation(self):
        session = ConversationSession()
        m = manager.ModelManager(Mock(), session=session)
        m.runtime = (1, "alias", Mock(), "label")
        m.profile = profiles.ORA_M2
        def done(worker, body):
            worker.outcome = "done"

        with patch.dict(os.environ, RAVEN_ORA_WARMUP=""), patch.object(manager, "_confirm_idle") as idle, \
                patch.object(manager.Warmup, "_run", done), \
                patch("raven.chat.turn._count_context_tokens", return_value=80) as count:
            m.warm()
            job = m.last_warmup
            job.join(2)
            count.reset_mock()
            idle.side_effect = OSError("slot busy")
            with self.assertRaises(OSError):
                m.warm()
            count.assert_not_called()
            idle.side_effect = None
            m.warm()
            self.assertIs(m.last_warmup, job)
            session.commit(session.begin(), "ask", "reply", finish="stop")
            m.warm()
            self.assertIsNot(m.last_warmup, job)
            changed = m.last_warmup
            changed.join(2)
            count.side_effect = lambda *_a, **_kw: session.reset() or 80
            m.warm()
            self.assertIsNone(m._warmup)
            self.assertIs(m.last_warmup, changed)
            count.side_effect = None
            m.warm()
            self.assertIsNot(m.last_warmup, changed)
            m.confirm_idle()

    def test_startup_only_preserves_turns_and_reset(self):
        s = ConversationSession()
        m = manager.ModelManager(Mock(), session=s)
        m.profile = profiles.ORA_M2
        m.runtime = (1, "alias", Mock(), "label")
        with patch.dict(os.environ, RAVEN_ORA_WARMUP="startup"), \
                patch.object(manager, "next_prefix_payload", return_value={"model": "alias"}) as prepare, \
                patch.object(manager, "Warmup") as create:
            s.commit(s.begin(), "  exact question  ", "answer", finish="stop")
            state = s.state
            m.warm()
            self.assertIs(s.state, state)
            prepare.assert_not_called()
            m.reset_context()
            self.assertFalse(s.state.turns)
            create.assert_called_once()
