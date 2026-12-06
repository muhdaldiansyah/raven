import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('admission', Path(__file__).with_name('admission.py'))
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


def window():
    return [dict(elapsed_seconds=i, pressure=1, model_processes=[], model_ports_open=[],
                 swap_mib=0, swapouts=0, compressor_bytes=0, native_bytes=7*a.GIB)
            for i in range(61)]


class AdmissionTests(unittest.TestCase):
    def test_admits_evidence_backed_budget(self):
        self.assertTrue(a.evaluate(window(), 'kapitsa')['memory_check_passed'])
        self.assertFalse(a.evaluate(window(), 'bigmoe')['memory_check_passed'])

    def test_incomplete_and_missing_telemetry_block(self):
        rows = window()
        self.assertFalse(a.evaluate(rows[:-1], 'kapitsa')['memory_check_passed'])
        del rows[30:33]
        self.assertFalse(a.evaluate(rows, 'kapitsa')['memory_check_passed'])
        self.assertFalse(a.evaluate(window(), 'unknown')['memory_check_passed'])

    def test_swap_pressure_and_compressor_block(self):
        for field, value in [('swapouts', 1), ('pressure', 2), ('compressor_bytes', 64*a.MIB)]:
            rows = window()
            rows[-1][field] = value
            self.assertFalse(a.evaluate(rows, 'kapitsa')['memory_check_passed'])


if __name__ == '__main__':
    unittest.main()
