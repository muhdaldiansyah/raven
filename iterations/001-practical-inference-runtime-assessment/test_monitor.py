import json
from pathlib import Path
import tempfile
import time
import unittest

from monitor import Monitor
from safety import GIB, MIB


class FakeProcess:
    pid = 100
    def poll(self):
        return None


class MonitorTests(unittest.TestCase):
    def test_violation_stops_owned_process_and_preserves_sample(self):
        stopped = []
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'monitor.jsonl'
            m = Monitor(FakeProcess(), lambda pid: dict(pressure=1, native_bytes=14*GIB,
                        process_footprint_bytes=GIB, compressor_bytes=100*MIB, swapouts=5),
                        lambda p: stopped.append(p.pid), path, 100*MIB, 5)
            m.start()
            m.thread.join(2)
            self.assertEqual(stopped, [100])
            self.assertEqual(json.loads(path.read_text())['native_bytes'], 14*GIB)
            with self.assertRaises(RuntimeError):
                m.check()
            m.close()

    def test_sampler_failure_terminates(self):
        stopped = []
        def fail(pid):
            raise OSError('sample unavailable')
        with tempfile.TemporaryDirectory() as d:
            m = Monitor(FakeProcess(), fail, lambda p: stopped.append(p.pid), Path(d)/'m', 0, 0)
            m.start(); m.thread.join(2)
            self.assertEqual(stopped, [100])
            self.assertIn('monitoring failed', m.reason)
            m.close()


if __name__ == '__main__':
    unittest.main()
