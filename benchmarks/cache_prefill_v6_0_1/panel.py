"""Keep private V6 logs locally. Add engine timings without changing tasks or grades."""

import csv
import json
import sys
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import patch

from benchmarks.adaptive_routing_v6 import report, run
from tests.acceptance import KapitsaObserver

from .probe import counters


def collect(path):
    original = run.trial
    observer = None

    def trial(manager, arm, case, root):
        nonlocal observer
        if observer is None:
            observer = KapitsaObserver(Path.cwd())
            sleep(0.5)
        start = monotonic()
        row = original(manager, arm, case, root)
        row["engine"] = counters(observer, start, row)
        return row

    with patch.object(run, "trial", trial):
        run.main(path, "D")


def export(path, dest):
    log = report.read(path)
    health = log[-1]["health"]
    assert log[-2]["drops"] == 0
    results = []
    for raw in log[:-2]:
        score = report.reduce(raw)
        events = raw["engine"]
        assert len(events) == score["calls"]
        for metric in ("cached_tokens", "prefill_ms", "queue_ms", "decode_ms"):
            score[metric] = sum(e[metric] for e in events)
        score["uncached"] = score["input"] - score["cached_tokens"]
        results.append(score)
    assert [(r["panel"], r["key"]) for r in results] == [c[:2] for c in run.cases()]
    stats = {}
    for panel in ("history", "transfer", "new"):
        rows = [r for r in results if r["panel"] == panel]
        stats[panel] = report.totals(rows)
        for k in ("cached_tokens", "uncached", "prefill_ms", "queue_ms", "decode_ms"):
            stats[panel][k] = sum(r[k] for r in rows)
    stats["health"] = {
        "thermal": max(x["thermal"] for x in health),
        "pressure": max(x["pressure"] for x in health),
        "swapouts": health[-1]["swapout_pages"] - health[0]["swapout_pages"],
        "swap_delta_mib": health[-1]["swap_mib"] - health[0]["swap_mib"],
        "peak_rss_mib": max(x["rss_kib"] + x.get("server_kib", 0) for x in health)
        / 1024,
    }
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / "scores.csv").open("x") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    with (dest / "metrics.json").open("x") as f:
        json.dump(stats, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        collect(Path(sys.argv[1]))
    else:
        export(Path(sys.argv[1]), Path(sys.argv[2]))
