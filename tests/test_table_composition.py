"""Verify complete CSV results and the bounds independent of model decoding."""
from decimal import Decimal
from functools import partial
import json
import random
import unittest

from raven.chat.table import project, read_table
from raven.errors import RavenError


calculate = partial(project, calculate=True)


class ComposedViews(unittest.TestCase):
    def setUp(self):
        self.table = read_table(b"town,kind,units,rate\n"
                                b"Port,A,3,2.25\nHill,A,2,4.5\nHill,B,9,-1\n"
                                b"Port,A,1,2.25\nLake,B,4,2.25\nLake,A,3,1\n")

    def test_filter_rows_compute_per_row_then_filter_rank_and_limit_groups(self):
        view = ("SELECT kind, town, SUM(units * rate) FROM data WHERE rate > 0 "
                "GROUP BY town, kind HAVING SUM(units * rate) >= 9 "
                "ORDER BY SUM(units * rate) DESC LIMIT 2")
        answer = calculate(self.table, "above 0, totals at least 9, top 2", view)
        self.assertEqual(answer.matched, 5)
        # Three tied totals of 9. Keep the first two groups by original order.
        self.assertEqual(json.loads(answer.json()), [
            {"kind": "A", "town": "Port", "SUM(units * rate)": "9.00"},
            {"kind": "A", "town": "Hill", "SUM(units * rate)": "9.0"},
        ])

    def test_hidden_group_filter_is_checked_and_never_projected(self):
        view = "SELECT town FROM data GROUP BY town HAVING COUNT(DISTINCT kind) > 1 ORDER BY town ASC"
        self.assertEqual(calculate(self.table, "more than 1 kind", view).records,
                         [{"town": "Hill"}, {"town": "Lake"}])
        view = ("SELECT town, MIN(rate - units), MAX(units - rate), MEDIAN(units + rate), AVG(rate * units) "
                "FROM data GROUP BY town HAVING SUM(rate) < 4")
        self.assertEqual(json.loads(calculate(self.table, "below 4", view).json()), [
            {"town": "Hill", "MIN(rate - units)": "-10", "MAX(units - rate)": "10",
             "MEDIAN(units + rate)": "7.25", "AVG(rate * units)": "0.0"},
            {"town": "Lake", "MIN(rate - units)": "-2", "MAX(units - rate)": "2",
             "MEDIAN(units + rate)": "5.125", "AVG(rate * units)": "6.00"}])

    def test_exact_large_products_and_small_differences(self):
        data = read_table(("x,y\n" + "999999999999999999999999.999999999999,999999999999999999999999.999999999998\n"*37).encode())
        view = "SELECT SUM(x * y), MIN(y - x) FROM data"
        result = json.loads(calculate(data, "total and minimum", view).json())[0]
        scaled = (10**36 - 1) * (10**36 - 2) * 37
        self.assertEqual(result["SUM(x * y)"], f"{scaled // 10**24}.{scaled % 10**24:024d}")
        self.assertEqual(result["MIN(y - x)"], "-0.000000000001")
        empty = calculate(data, "below 0", "SELECT SUM(x * y) FROM data WHERE x < 0")
        self.assertEqual(empty.records, [{"SUM(x * y)": None}])

    def test_validate_even_when_no_rows_match(self):
        for fields, clause in (
            ("town", "GROUP BY town HAVING SUM(kind) > 2"),
            ("town", "GROUP BY town HAVING COUNT(DISTINCT missing) > 2"),
            ("town", "GROUP BY town HAVING SUM(rate) > 3"),
            ("town", "GROUP BY town HAVING COUNT(*) > 2 OR COUNT(*) = 0"),
            ("town", "GROUP BY town HAVING COUNT(*) > units"),
            ("town", "GROUP BY town HAVING COUNT(*) > 2; SELECT town FROM data"),
            ("town, SUM(units)", "GROUP BY town, town HAVING COUNT(*) > 2"),
            ("town, SUM(units)", "GROUP BY town, kind HAVING COUNT(*) > 2"),
            ("town, kind, SUM(units)", "GROUP BY town, kind, rate HAVING COUNT(*) > 2"),
            ("SUM(units)", "HAVING COUNT(*) >= 2"),
            ("SUM(units)", "GROUP BY town HAVING SUM(rate) >= 2"),
            ("town, COUNT(*)", "GROUP BY town HAVING SUM(units * kind) > 2"),
        ):
            with self.subTest(clause=clause), self.assertRaises(RavenError):
                calculate(self.table, "above 100, cutoff 2", f"SELECT {fields} FROM data WHERE units > 100 {clause}")
        for expr in ("SUM(rate * missing)", "MAX(town - units)", "MIN(rate + kind)", "SUM(rate / units)",
                     "SUM(rate + rate + rate)", "SUM(rate * 4)", "SUM(SUM(rate))", "COUNT(DISTINCT rate * units)"):
            with self.subTest(expr=expr), self.assertRaises(RavenError):
                calculate(self.table, "above 100", f"SELECT {expr} FROM data WHERE units > 100")

    def test_group_threshold_grounding_and_empty_groups(self):
        view = "SELECT town, COUNT(*) FROM data GROUP BY town HAVING AVG(rate) <= -2.5"
        self.assertEqual(calculate(self.table, "at most -2.5", view).records, [])
        for q in ("at most 2.5", "below -2.55", "at most -2.5 and over 3", "all towns"):
            with self.subTest(q=q), self.assertRaisesRegex(RavenError, "Numbers"):
                calculate(self.table, q, view)

    def test_result_limit_applies_after_having(self):
        table = read_table(("name\n" + "".join(f"A{i}\n" for i in range(1001)) + "A1000\n").encode())
        view = "SELECT name FROM data GROUP BY name HAVING COUNT(*) > "
        with self.assertRaisesRegex(RavenError, "1,000"):
            calculate(table, "over 0", view + "0")
        self.assertEqual(calculate(table, "more than 1", view + "1").records, [{"name": "A1000"}])

    def test_two_key_totals_against_integer_cents(self):
        rng = random.Random(27409)
        for _ in range(75):
            lines, totals = ["site,item,units,cost"], {}
            for _ in range(rng.randint(8, 120)):
                key = (rng.choice("ABC"), rng.choice("jk"))
                units, cents = rng.randint(-4, 11), rng.randint(1, 90)
                lines.append(f"{key[0]},{key[1]},{units},0.{cents:02}")
                totals[key] = totals.get(key, 0) + cents*units
            top = sorted((k for k in totals if totals[k] > 200), key=totals.get, reverse=True)[:3]
            view = ("SELECT site, item, SUM(units * cost) FROM data GROUP BY site, item "
                    "HAVING SUM(units * cost) > 2 ORDER BY SUM(units * cost) DESC LIMIT 3")
            answer = calculate(read_table("\n".join(lines).encode()), "top 3 totals over 2", view)
            self.assertEqual([tuple(row.values()) for row in answer.records],
                             [(*k, Decimal(totals[k])/100) for k in top])
