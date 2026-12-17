"""Deterministic controls for exclusive operation ownership."""
import threading
import unittest
from unittest.mock import Mock

from raven.chat.lifecycle import OperationGate, call_on_owner
from raven.errors import RavenError


class OperationGateTests(unittest.TestCase):
    def test_single_owner_and_monotonic_identity(self):
        gate = OperationGate()
        first = gate.acquire("user", 7)
        self.assertIs(gate.active, first)
        with self.assertRaises(RavenError):
            gate.acquire("compaction", 7)
        gate.finish(first, lambda: None)
        second = gate.acquire("compaction", 8)
        self.assertGreater(second.operation_id, first.operation_id)
        self.assertEqual(second.runtime_generation, 8)
        self.assertFalse(gate.cancel(first))
        with self.assertRaises(RavenError):
            gate.finish(first, lambda: None)
        self.assertIs(gate.active, second)
        gate.finish(second, lambda: None)
        self.assertIsNone(gate.active)

    def test_failed_cleanup_retains_owner_and_disables_publication(self):
        gate = OperationGate()
        lease = gate.acquire("compaction", 1)
        publish = Mock()
        for error in (RavenError("busy"), KeyboardInterrupt()):
            with self.subTest(error=type(error)):
                with self.assertRaises(type(error)):
                    gate.finish(lease, Mock(side_effect=error))
                self.assertIs(gate.active, lease)
                with self.assertRaises(RavenError):
                    gate.acquire("user", 1)
                with self.assertRaises(RavenError):
                    gate.publish(lease, publish)
        publish.assert_not_called()
        gate.finish(lease, lambda: None)
        self.assertIsNone(gate.active)

    def test_inflight_cleanup_blocks_admission_and_duplicate_finish(self):
        gate = OperationGate()
        lease = gate.acquire("preparation", 1)
        entered = threading.Event()
        release = threading.Event()
        errors = []

        def cleanup():
            entered.set()
            if not release.wait(3):
                raise RuntimeError("test cleanup barrier timed out")

        def finish():
            try:
                gate.finish(lease, cleanup)
            except BaseException as error:
                errors.append(error)

        worker = threading.Thread(target=finish)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertIs(gate.active, lease)
            with self.assertRaises(RavenError):
                gate.acquire("user", 1)
            with self.assertRaises(RavenError):
                gate.finish(lease, lambda: None)
            with self.assertRaises(RavenError):
                gate.publish(lease, lambda: None)
            self.assertTrue(gate.cancel(lease))
        finally:
            release.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertIsNone(gate.active)

    def test_cancel_and_stale_lease_cannot_publish(self):
        gate = OperationGate()
        lease = gate.acquire("compaction", 2)
        publish = Mock(return_value="committed")
        self.assertEqual(gate.publish(lease, publish), "committed")
        self.assertTrue(gate.cancel(lease))
        self.assertTrue(lease.cancel_event.is_set())
        with self.assertRaises(RavenError):
            gate.publish(lease, publish)
        gate.finish(lease, lambda: None)
        successor = gate.acquire("user", 2)
        with self.assertRaises(RavenError):
            gate.publish(lease, publish)
        publish.assert_called_once()
        gate.finish(successor, lambda: None)

    def test_shutdown_invalidates_publication_and_admission(self):
        gate = OperationGate()
        lease = gate.acquire("compaction", 3)
        self.assertIs(gate.close_admission(), lease)
        self.assertTrue(lease.cancel_event.is_set())
        with self.assertRaises(RavenError):
            gate.publish(lease, lambda: None)
        gate.finish(lease, lambda: None)
        with self.assertRaises(RavenError):
            gate.acquire("user", 4)
        self.assertIsNone(gate.active)


class OwnerHandoffTests(unittest.TestCase):
    def test_callback_runs_on_owner_and_returns_to_worker(self):
        owner_id = threading.get_ident()
        cancel, posted = threading.Event(), threading.Event()
        callbacks, results = [], []
        def post(callback):
            callbacks.append(callback)
            posted.set()
        worker = threading.Thread(target=lambda: results.append(
            call_on_owner(post, threading.get_ident, cancel)))
        worker.start()
        try:
            self.assertTrue(posted.wait(2))
            callbacks[0]()
        finally:
            cancel.set() if not callbacks else None
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results, [owner_id])

    def test_shutdown_unblocks_waiting_worker_and_invalidates_late_callback(self):
        cancel, posted = threading.Event(), threading.Event()
        callbacks, errors = [], []
        action = Mock()
        def post(callback):
            callbacks.append(callback)
            posted.set()
        def run():
            try:
                call_on_owner(post, action, cancel)
            except BaseException as exc:
                errors.append(exc)
        worker = threading.Thread(target=run)
        worker.start()
        try:
            self.assertTrue(posted.wait(2))
        finally:
            cancel.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], KeyboardInterrupt)
        callbacks[0]()  # callback delivered after UI shutdown/cancellation
        action.assert_not_called()


if __name__ == "__main__":
    unittest.main()
