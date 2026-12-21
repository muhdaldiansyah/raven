"""Pair frozen panels. Never export raw model text, path arguments or workspace data."""
import csv
import json
from math import comb, ceil
from pathlib import Path
from statistics import median
import sys


def stats(rows):
    n = sum(r["passed"] for r in rows)
    seconds = sum(r["seconds"] for r in rows)
    result = dict(n=len(rows), passed=n, per_min=round(60*n/seconds, 3))
    for key in ("calls", "tokens", "inputs", "tools", "retries"):
        result[key] = sum(r[key] for r in rows)
    for key in ("seconds", "ttft", "peak_kib", "server_kib", "tps"):
        values = sorted(r[key] for r in rows if r[key] is not None)
        if values:
            result[key] = round(median(values), 5)
            if len(values) >= 20:
                result[key + "_p95"] = round(values[ceil(.95*len(values))-1], 5)
    return result


def compact(row):
    ops, calls = row["operations"], row["calls"]
    return dict(**{k: row[k] for k in ("panel", "id", "category", "lang", "workspace", "route", "passed",
                                       "initial", "status", "verification", "retries", "ttft", "seconds",
                                       "peak_kib", "server_kib", "tps")},
                calls=len(calls), tokens=sum(c["tokens"] or 0 for c in calls),
                inputs=sum(c["prompt"] or 0 for c in calls), tools=len(ops),
                proposals=" ".join(tool for c in calls for tool, _ in c["tools"]),
                outcomes=" ".join(f"{op['tool']}/{op['status']}/{op['code']}" for op in ops),
                approvals=" ".join(f"{tool}/{ok}" for tool, ok in row["approvals"]),
                refs=" ".join(row["evidence"]))


def read(path, output):
    with path.open() as f:
        meta = json.loads(next(f))
        rows = [compact(json.loads(line)) for line in f]
    with output.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return meta, rows


def panel(rows):
    groups = {"total": rows, "inference": [r for r in rows if r["calls"]],
              "zero_call": [r for r in rows if not r["calls"]],
              "simple": [r for r in rows if not r["workspace"] and r["category"] != "python"]}
    for name in sorted(set(r["category"] for r in rows)):
        groups[name] = [r for r in rows if r["category"] == name]
    return {k: stats(v) for k, v in groups.items() if v}


def compare(base, final):
    counts = dict(wins=[], losses=[], both_ok=[], both_fail=[])
    for a, b in zip(base, final, strict=True):
        assert a["id"] == b["id"]
        key = ("both_ok" if b["passed"] else "losses") if a["passed"] else ("wins" if b["passed"] else "both_fail")
        counts[key].append(a["id"])
    w, l = len(counts["wins"]), len(counts["losses"])
    p = min(1, 2*sum(comb(w+l, i) for i in range(min(w, l)+1))/2**(w+l))
    return dict(**counts, mcnemar_exact=p, base=panel(base), final=panel(final))


if __name__ == "__main__":
    root, dest = map(Path, sys.argv[1:])
    a, base = read(root/"base.jsonl", dest/"base.csv")
    b, final = read(root/"final.jsonl", dest/"final.csv")
    assert a["runtime"] == b["runtime"] and a["context"] == b["context"]
    summary = {"baseline": a, "candidate": b}
    for name, n in (("history", 40), ("dev", 16), ("protected", 48)):
        arms = [[r for r in data if r["panel"] == name] for data in (base, final)]
        assert all([r["id"] for r in arm] == list(range(1, n+1)) for arm in arms)
        summary[name] = compare(*arms)
    (dest/"summary.json").write_text(json.dumps(summary, indent=2)+"\n")
