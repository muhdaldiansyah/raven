"""Derive session-level observables, preserving separate memory ledgers."""

import json, statistics, collections
from pathlib import Path
import recheck as rc
from summarize import rows

g = collections.defaultdict(list)
for j in rows():
    g[j["id"]].append(j)
data = list(map(json.loads, open("EXPERIMENTS.jsonl")))
starts = {j["id"]: j for j in data if "start" in j}
ends = {j["id"]: j for j in data if "exit" in j}
result = {}
for name, run in starts.items():
    if name not in ends:
        continue
    samples = [s for s in map(json.loads, open("raw/" + name + ".vm")) if "rss" in s]
    if not samples:
        continue
    base = run["start"]
    end = ends[name]
    last = max(s["time"] for s in samples)
    rss = [v["rss"] for v in samples]
    ps = [float(v["ps"].split()[0]) for v in samples if v.get("ps")]
    t0 = next((j["time"] for j in data if j["id"] == name and "load" in j), last)
    active = [v for v in samples if v["time"] >= t0]
    median = statistics.median
    trend = None
    if len(active) >= 6:
        trend = {
            key: (median(s[key] for s in active[-4:-1]) - median(s[key] for s in active[:3])) / 1e6
            for key in ("footprint", "rss")
        }
    result[name] = dict(
        spec=run["spec"],
        seconds=end["time"] - run["time"],
        exit=end["exit"],
        errors=end["errors"],
        samples=len(samples),
        pressure=max(s["pressure"] for s in samples),
        thermal=[samples[0]["thermal"], max(s["thermal"] for s in samples), samples[-1]["thermal"]],
        swapouts=max(s["pages"]["Swapouts"] for s in samples) - base["pages"]["Swapouts"],
        swap_peak_delta_MiB=max([base["swap"]] + [s["swap"] for s in samples]) - base["swap"],
        cpu_pct_median=median(ps) if ps else None,
        trend_MB=trend,
    )
    if not g[name]:
        continue
    r = g[name]
    result[name].update({k: r[0][k] for k in ("rss", "phys", "wired", "pageins", "io", "load", "verify")})
    result[name].update(
        first_ttft=r[0]["ttft"],
        second_ttft=r[1]["ttft"] if len(r) > 1 else None,
        prefill=sum(v["prompt_n"] for v in r) * 1000 / sum(v["prompt_ms"] for v in r),
        **rc.out[name],
    )
for ids in (("la", "lf"), ("lb", "le"), ("lc", "ld"), ("lg", "lh"), ("lqa", "lqb")):
    if all(k in result for k in ids):
        joined = sum([rc.d[k] for k in ids], [])
        result["+".join(ids)] = rc.summary(joined)
Path("reports/sessions.json").write_text(json.dumps(result, indent=1))
