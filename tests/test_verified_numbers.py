import unittest

from raven.agent.calculations import unsupported_numbers
from raven.agent.registry import Evidence


class VerifiedNumbers(unittest.TestCase):
    def test_audit(self):
        sales = [Evidence("150", label="Januari"), Evidence("200", label="Februari")]
        growth = [Evidence("0.333333333333", label="pertumbuhan")]
        for text, evidence, reject in [
            ("Januari 150, Februari 200.", sales, False),
            ("Januari 200, Februari 150.", sales, True),
            ("Januari 150, Februari 999.", sales, True),
            ("Pertumbuhan 33.33%.", growth, False),
            ("Pertumbuhan 33,33%.", growth, False),
            ("Januari 15000 juta, pertumbuhan 33.33%.", sales + growth, True),
        ]:
            with self.subTest(text=text):
                self.assertEqual(bool(unsupported_numbers(text, evidence, (), None)), reject)
