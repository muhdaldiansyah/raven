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

    def test_local_display(self):
        for text, value in [
            ("Rp1.500.000", "1500000"), ("1.500,25", "1500.25"), ("1500,25", "1500.25"),
            ("$1,500.00", "1500"), ("1,500.25", "1500.25"), ("(12,75)", "-12.75"),
            ("-12,75%", "-0.1275"), ("+1.5e3", "1500"), ("0.25", "0.25"),
            ("33%", "0.333333333333"), ("33,3%", "0.333333333333"),
        ]:
            with self.subTest(text=text):
                self.assertFalse(unsupported_numbers(text, [Evidence(value)], (), None))
        for text in ["1.234", "1,234", "10.000", "12,34,56", "25%", "25 percentage points"]:
            self.assertTrue(unsupported_numbers(text, [Evidence(x) for x in ("1234", "1.234", "10000", "25")],
                                                (), None), text)

    def test_schema(self):
        rows = [Evidence(n, group=(("month", month),), metric="sales", operation="SUM",
                         currency="IDR", scale="million") for month, n in [("Jan", "150"), ("Jan East", "200")]]
        for text in ["Jan sales 150 million IDR", "Jan East sales Rp 200 juta", "Jan East > Jan",
                     "Jan East is higher than Jan", "Jan East tertinggi"]:
            self.assertFalse(unsupported_numbers(text, rows, (), None), text)
        for text in ["Jan sales 200", "Jan East sales 150", "Jan expenses 150", "Jan sales 150 billion",
                     "Jan sales USD 150 million", "Jan average sales 150", "Jan > Jan East",
                     "Jan is higher than Jan East", "Jan tertinggi", "Jan East terendah"]:
            self.assertTrue(unsupported_numbers(text, rows, (), None), text)

    def test_non_claims(self):
        text = "1. Qwen3.5-4B v2.1.0, port 8080, 2026-01-01, E123, data2.csv, `x=9`."
        self.assertFalse(unsupported_numbers(text, [Evidence("1")], (), None))

    def test_percent_direction_and_points(self):
        for text in ["growth 25%", "increase 25%", "naik 25%"]:
            self.assertFalse(unsupported_numbers(text, [Evidence("0.25", label="growth")], (), None))
        for text in ["decreased by 25%", "turun 25%", "25 percentage points"]:
            self.assertTrue(unsupported_numbers(text, [Evidence("0.25", label="growth")], (), None))

    def test_scales_and_grouping(self):
        for text, value in [("Rp 1,5 juta", "1500000"), ("2,5 miliar", "2500000000"),
                            ("$1.5 million", "1500000"), ("2.5 billion", "2500000000"),
                            ("Rp1.500", "1500"), ("$1,500", "1500")]:
            self.assertFalse(unsupported_numbers(text, [Evidence(value, scale="base")], (), None), text)

    def test_equal_values_and_conflict(self):
        jan = Evidence("150", label="January")
        feb = Evidence("150", label="February")
        self.assertFalse(unsupported_numbers("January 150", [jan, jan, feb], (), None))
        self.assertTrue(unsupported_numbers("January 150", [jan, Evidence("200", label="January")], (), None))
        self.assertTrue(unsupported_numbers("January > February", [jan, feb], (), None))
        self.assertFalse(unsupported_numbers("January = February", [jan, feb], (), None))

    def test_explicit_change(self):
        rates = [Evidence("0.20", label="A", unit="ratio"), Evidence("0.25", label="B", unit="ratio")]
        for text in ("From A to B increase 25%", "From A to B increase 5 percentage points",
                     "Dari A ke B naik 5 poin persentase", "From B to A decrease 20%"):
            self.assertFalse(unsupported_numbers(text, rates, (), None), text)
        for text in ("From A to B increase 5%", "From A to B decrease 25%", "From B to A increase 20%"):
            self.assertTrue(unsupported_numbers(text, rates, (), None), text)
        self.assertTrue(unsupported_numbers("From A to B increase 25%", [Evidence("0", label="A"),
                                            Evidence("25", label="B")], (), None))

    def test_python_diagnostic(self):
        from raven.agent.python_checks import check_python
        for code, detail in [(b"```python\nx=1\n```", "Markdown"), (b"def f():\nx=1", "IndentationError")]:
            report = check_python("a.py", code)
            self.assertEqual(report.syntax, "FAIL")
            self.assertIn(detail, report.findings[0].message)

    def test_local_arithmetic_uses_only_the_named_group(self):
        rows = [Evidence("2", label="A"), Evidence("3", label="A"), Evidence("7", label="B")]
        self.assertFalse(unsupported_numbers("A 5 (2 + 3), B 7", rows, (), None))
        self.assertTrue(unsupported_numbers("A 9 (2 + 7), B 7", rows, (), None))
        self.assertTrue(unsupported_numbers("2 / 3 = 66.67%, extra 66.67", rows, (), None))

    def test_parenthesis_in_prose_and_equals(self):
        rows = [Evidence("45", label="A"), Evidence("30", label="B")]
        self.assertFalse(unsupported_numbers("A = 45", rows, (), None))
        self.assertFalse(unsupported_numbers("A (45) was recorded.", rows, (), None))
        self.assertTrue(unsupported_numbers("A = 30", rows, (), None))
        self.assertTrue(unsupported_numbers("A and B 30", rows, (), None))

    def test_unknown_groups_and_untyped_large_ratios(self):
        rows = [Evidence("150", label="Jan"), Evidence("200", label="Feb")]
        for text in ("Mar 150", "Jan 15000%", "Jan greater than Feb", "Jan expenses 150"):
            self.assertTrue(unsupported_numbers(text, rows, (), None), text)
        self.assertFalse(unsupported_numbers("Jan 150 in 2026", rows, (), None))
        self.assertFalse(unsupported_numbers("Jan less than Feb", rows, (), None))
        self.assertFalse(unsupported_numbers("250%", [Evidence("2.5", unit="ratio")], (), None))
