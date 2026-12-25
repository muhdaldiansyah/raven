"""Offline checks on this machine, no server or model inference."""

import json, unittest
from pathlib import Path
import bench
from quality import cases


class BenchmarkChecks(unittest.TestCase):
    def test_pressure_and_temperature(self):
        base = dict(
            pressure=1,
            thermal=0,
            battery=90,
            ac=True,
            swap=1500,
            disk=40 * 2**30,
            pages={"Pages wired down": 140000, "Swapouts": 100},
        )
        bench.guard(base, base)
        for change in [
            dict(pressure=2),
            dict(thermal=2),
            dict(thermal=3),
            dict(disk=2**30),
            dict(swap=1510),
            dict(battery=19, ac=False),
            dict(pages={**base["pages"], "Swapouts": 101}),
            dict(pages={**base["pages"], "Pages wired down": 820000}),
        ]:
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                bench.guard({**base, **change}, base)

    def test_frozen_payloads(self):
        for j in map(json.loads, Path("EXPERIMENTS.jsonl").read_text().splitlines()):
            if "events" not in j:
                continue
            _, _, mode, n, *opt = j["spec"].split(":")
            task = dict(bench.tasks(None, opt[0] if opt else mode, int(n)))[j["case"]]
            self.assertEqual(j["data"], dict(task, temperature=0, seed=41, stream=True, return_tokens=True))

    def test_scoring(self):
        self.assertTrue(cases["python"][1]("def double(x): return x * 2"))
        self.assertFalse(cases["python"][1]("def double(x): return x + 2"))
        self.assertFalse(cases["AC1"][1]('{"tool":"calculate","expression":"7006652"}'))
        self.assertFalse(cases["json"][1]('{"city":"Jakarta","count":"3"}'))


if __name__ == "__main__":
    unittest.main()
