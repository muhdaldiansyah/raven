"""Emit compact paired summaries. Keep answers, machine paths and traces local."""
import json
from pathlib import Path
import statistics
import sys


def load(prefix):
    rows, runs = {}, []
    for suffix in ("", "write"):
        with Path(prefix + suffix + ".jsonl").open() as f:
            runs.append(json.loads(next(f)))
            for row in map(json.loads, f):
                calls = row["calls"]
                rows[row["id"]] = dict(
                    **{k: row[k] for k in ("id", "category", "lang", "initial", "passed", "status", "verification",
                                          "retries", "peak_kib", "server_kib", "approvals", "effects", "tps")},
                    ttft=round(row["ttft"], 4) if row["ttft"] is not None else None,
                    seconds=round(row["seconds"], 4), calls=len(calls),
                    tokens=sum(c["tokens"] or 0 for c in calls), prompt=sum(c["prompt"] or 0 for c in calls))
    assert set(rows) == set(range(1, 41))
    return runs, [rows[i] for i in sorted(rows)]


def stats(rows):
    n = sum(r["passed"] for r in rows)
    time = sum(r["seconds"] for r in rows)
    result = dict(tasks=len(rows), passed=n, per_min=round(n*60/time, 2))
    for key in ("ttft", "seconds", "peak_kib", "server_kib", "tps"):
        values = sorted(r[key] for r in rows if r[key] is not None)
        if values:
            result[key] = round(statistics.median(values), 4)
            if len(values) >= 20:
                result[key+"_p95"] = values[(95*len(values)-1)//100]
    for key in ("tokens", "prompt", "calls", "retries"):
        result[key] = sum(r[key] for r in rows)
    result["tools"] = sum(len(r["effects"]) for r in rows)
    return result


if __name__ == "__main__":
    output = {}
    for prefix in sys.argv[1:]:
        runs, rows = load(prefix)
        groups = {cat: stats([r for r in rows if r["category"] == cat]) for cat in sorted({r["category"] for r in rows})}
        output[Path(prefix).name] = dict(runs=runs, total=stats(rows), protected=stats(rows[12:]),
                                         groups=groups, tasks=rows)
    print(json.dumps(output, indent=2))
