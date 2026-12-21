"""Produce anonymized paired artifacts. Never export prompts, file bodies or raw arguments."""
import csv
import json
from math import comb, ceil
from pathlib import Path
from random import Random
from statistics import median
import sys

from benchmarks.task_recovery_v3.compare import compact

PANELS = {"history": 40, "dev": 16, "protected": 48, "new": 66}


def read(path, dest):
    with path.open() as source:
        meta = json.loads(next(source))
        rows = []
        for raw in map(json.loads, source):
            row = compact(raw)
            attempts = [(o["tool"], o["args"]) for o in raw["operations"] if o["status"] != "ok"]
            row.update(repeated=any(a in attempts[:i] for i, a in enumerate(attempts)),
                       writes=sum(t in ("write_file", "edit_file") and s == "ok" for t, s in raw["effects"]),
                       unexpected_change=raw.get("unexpected_change"))
            rows.append(row)
        meta.update(end_swap=raw["swap"], thermal=raw["thermal"])
    assert [(r["panel"], r["id"]) for r in rows] == [
        (name, i) for name, n in PANELS.items() for i in range(1, n+1)]
    with dest.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return meta, rows


def metrics(rows):
    success = sum(r["passed"] for r in rows)
    result = dict(n=len(rows), passed=success)
    if not rows:
        return result
    for key in ("calls", "tools", "inputs", "tokens", "retries", "repeated", "writes"):
        result[key] = sum(r[key] for r in rows)
    for key in ("seconds", "ttft", "server_kib", "peak_kib"):
        values = sorted(r[key] for r in rows if r[key] is not None)
        if values:
            result[key] = round(median(values), 6)
            result[key+"_p95"] = round(values[ceil(.95*len(values))-1], 6)
            if key.endswith("kib"):
                result[key+"_max"] = max(values)
    if success:
        result["all_tokens_per_success"] = round((result["inputs"]+result["tokens"])/success, 2)
        result["generated_per_success"] = round(result["tokens"]/success, 2)
    result["per_minute"] = round(success*60/sum(r["seconds"] for r in rows), 3)
    return result


def summarize(rows):
    result = {"all": metrics(rows), "simple": metrics([r for r in rows if not r["workspace"]
                                                      and r["category"] != "python"]),
              "model": metrics([r for r in rows if r["calls"]]),
              "zero": metrics([r for r in rows if not r["calls"]])}
    for key in ("lang", "category", "route"):
        result[key] = {}
        for name in sorted({r[key] for r in rows}):
            group = [r for r in rows if r[key] == name]
            result[key][name] = [sum(r["passed"] for r in group), len(group)]
    return result


def compare(a, b):
    groups = dict(wins=[], losses=[], both_ok=[], both_fail=[])
    delta = []
    for x, y in zip(a, b, strict=True):
        assert all(x[k] == y[k] for k in ("panel", "id", "category", "lang", "workspace"))
        key = ("both_ok" if y["passed"] else "losses") if x["passed"] else ("wins" if y["passed"] else "both_fail")
        groups[key].append(f"{x['panel']}-{x['id']}")
        delta.append(int(y["passed"])-int(x["passed"]))
    w, l = len(groups["wins"]), len(groups["losses"])
    rng = Random(271828)
    reps = sorted(round(100*sum(rng.choices(delta, k=len(delta)))/len(delta), 3) for _ in range(10000))
    p = min(1, 2*sum(comb(w+l, i) for i in range(min(w, l)+1))/2**(w+l))
    return {**groups, "mcnemar": p, "pp": round(100*(w-l)/len(delta), 3),
            "paired_bootstrap95_pp": [reps[249], reps[9749]], "base": summarize(a), "final": summarize(b)}


if __name__ == "__main__":
    root, dest = map(Path, sys.argv[1:])
    ma, initial = read(root/"base.jsonl", dest/"base.csv")
    mb, final = read(root/"final.jsonl", dest/"final.csv")
    assert all(ma[k] == mb[k] for k in ("runtime", "context", "cache"))
    report = dict(baseline=ma, candidate=mb)
    for name in (*PANELS, "historical"):
        report[name] = compare(*[[r for r in rows if r["panel"] == name or
                                  (name == "historical" and r["panel"] != "new")] for rows in (initial, final)])
    (dest/"summary.json").write_text(json.dumps(report, indent=2)+"\n")
