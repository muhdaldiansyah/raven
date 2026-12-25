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

    def test_empty_and_partial_final_block(self):
        for data in (b"", self.data):
            self.path.write_bytes(data)
            for event in (None, threading.Event()):
                self.assertEqual(runtime._sha256_file(self.path, cancel_event=event),
                                 hashlib.sha256(data).hexdigest())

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

    def test_identical_payload_across_reset_restart_and_cancellation(self):
        session = ConversationSession()
        m = manager.ModelManager(Mock(), session=session)
        m.profile = profiles.ORA_M2
        m.runtime = (1, "alias", Mock(), "label")

        def done(worker, body):
            worker.outcome = "done"

        with patch.dict(os.environ, RAVEN_ORA_WARMUP=""), patch.object(manager, "_confirm_idle"), \
                patch.object(manager, "next_prefix_payload", return_value={"model": "alias"}), \
                patch.object(manager.Warmup, "_run", done):
            m.warm()
            first = m.last_warmup
            first.join(2)
            m.reset_context()
            reset = m.last_warmup
            self.assertIsNot(reset, first)
            reset.join(2)
            for field, value in (("runtime", (1, "alias", Mock(), "label")),
                                 ("_generation", m._generation + 1),
                                 ("_context_runtime_identity", "new-server"),
                                 ("settings", manager.ModelSettings("other.gguf"))):
                with self.subTest(field=field):
                    previous = m.last_warmup
                    setattr(m, field, value)
                    m.warm()
                    self.assertIsNot(m.last_warmup, previous)
                    m.last_warmup.join(2)
            restarted = m.last_warmup
            cancel = threading.Event()
            cancel.set()
            m.prepare(session, None, cancel_event=cancel)
            self.assertIsNone(m._warmup)
            m.warm()
            self.assertIsNot(m.last_warmup, restarted)
            m.close()
            self.assertIsNone(m._warmup)
            self.assertIsNone(m.last_warmup)
