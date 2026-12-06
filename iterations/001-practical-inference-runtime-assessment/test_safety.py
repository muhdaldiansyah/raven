import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("safety", Path(__file__).with_name("safety.py"))
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)


def sample(**changes):
    row = {"pressure": 1, "native_bytes": 10*s.GIB, "process_footprint_bytes": 3*s.GIB,
           "compressor_bytes": 100*s.MIB, "swapouts": 42}
    row.update(changes)
    return row


class GuardTests(unittest.TestCase):
    def test_hard_limits_and_missing_telemetry(self):
        for changes in ({"pressure": 2}, {"native_bytes": 13*s.GIB+1},
                        {"process_footprint_bytes": 6.5*s.GIB+1}, {"swapouts": 43},
                        {"native_bytes": None}, {"process_footprint_bytes": 0}):
            with self.subTest(changes=changes):
                self.assertIsNotNone(s.Guard(100*s.MIB, 42).sample(sample(**changes)))
        self.assertIsNone(s.Guard(100*s.MIB, 42).sample(sample(native_bytes=13*s.GIB, process_footprint_bytes=6.5*s.GIB)))

    def test_compressor_requires_consecutive_samples(self):
        g = s.Guard(100*s.MIB, 42)
        self.assertIsNone(g.sample(sample(compressor_bytes=613*s.MIB)))
        self.assertIsNone(g.sample(sample(compressor_bytes=612*s.MIB)))
        self.assertIsNone(g.sample(sample(compressor_bytes=613*s.MIB)))
        self.assertIsNotNone(g.sample(sample(compressor_bytes=613*s.MIB)))


if __name__ == "__main__":
    unittest.main()
