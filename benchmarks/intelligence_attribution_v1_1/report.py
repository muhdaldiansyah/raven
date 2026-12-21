"""Reduce the private run to public, prompt-free observations and paired contrasts."""

import csv
import json
import sys
from collections import Counter
from itertools import pairwise
from math import comb
from pathlib import Path
from statistics import median

from .score import score


def paired(before, after, metric="passed"):
    left = {r["key"]: r[metric] for r in before}
    right = {r["key"]: r[metric] for r in after}
    if (
        left.keys() != right.keys()
        or len(left) != len(before)
        or len(right) != len(after)
    ):
        raise ValueError("unpaired tasks")
    n = len(left)
    diff = Counter(int(right[k]) - int(left[k]) for k in left)
    w, l = diff[1], diff[-1]
    p = min(1, 2 * sum(comb(w + l, i) for i in range(min(w, l) + 1)) / 2 ** (w + l))
    # Exact distribution of resampling n observed pairs with replacement.
    mass = Counter({0: 1})
    for _ in range(n):
        updated = Counter()
        for a, count in mass.items():
            for b, freq in diff.items():
                updated[a + b] += count * freq
        mass = updated

    def quantile(percent):
        total = 0
        for value, count in sorted(mass.items()):
            total += count
            if 100 * total >= percent * n**n:
                return value / n

    return {
        "n": n,
        "wins": w,
        "losses": l,
        "ties": n - w - l,
        "delta": (w - l) / n,
        "ci95": [quantile(2.5), quantile(97.5)],
        "mcnemar": p,
    }


def reduce(row):
    calls = row["calls"]
    if any(c.get("output") is None or c.get("input") is None for c in calls):
        raise ValueError("missing usage")
    long = [c for c in calls if c["output"] >= 16 and "first" in c]
    last = calls[-1] if calls else None
    draft = None
    if (
        last
        and last["draft"]
        and not last["proposals"]
        and last["draft"] != row["text"]
    ):
        draft = score({**row, "text": last["draft"], "finish": last["finish"]})
    return dict(
        changed_draft=draft is not None,
        prior_passed=draft["passed"] if draft else None,
        prior_semantic=draft["semantic"] if draft else None,
        panel=row["panel"],
        arm=row["arm"],
        key=row["key"],
        limit=row["limit"],
        **score(row),
        status=row["status"],
        finish=row["finish"],
        seconds=row["seconds"],
        ttft=calls[0].get("first") if calls else None,
        visible=row["visible"],
        calls=len(calls),
        input=sum(c["input"] for c in calls),
        output=sum(c["output"] for c in calls),
        decode_tokens=sum(c["output"] - 1 for c in long),
        decode_seconds=sum(c["end"] - c["first"] for c in long),
        limited=sum(c["finish"] == "length" for c in calls),
        tools=len(row["effects"]),
        effects=" ".join(name + "/" + status for name, status in row["effects"]),
        repairs=sum(event == "recovery_started" for event, _ in row["events"]),
        numeric=" ".join(
            reason for event, reason in row["events"] if event == "numeric_check"
        ),
        blocked_claim=any(event == "claim_rejected" for event, _ in row["events"]),
    )


def total(rows):
    def add(field):
        return sum(r[field] for r in rows)

    passed, seconds = add("passed"), add("seconds")
    zero = [r for r in rows if not r["calls"]]
    # Proxy for permissive delivery. Absence of a warning is not a verification certificate.
    flagged = [r for r in rows if r["status"] not in ("", "passed")]
    return dict(
        n=len(rows),
        **{
            k: add(k)
            for k in (
                "passed",
                "semantic",
                "shape",
                "input",
                "output",
                "calls",
                "tools",
                "limited",
                "seconds",
                "repairs",
            )
        },
        strict_success=sum(r["passed"] and r["shape"] for r in rows),
        solved_direct=sum(r["passed"] for r in zero),
        zero_calls=len(zero),
        flagged=len(flagged),
        correct_flagged=sum(r["passed"] for r in flagged),
        wrong_unflagged=sum(not r["passed"] and r not in flagged for r in rows),
        certified=sum(r["status"] == "passed" for r in rows),
        correct_min=60 * passed / seconds,
        tokens_per_success=(add("input") + add("output")) / passed if passed else None,
        median_s=median(r["seconds"] for r in rows),
        median_ttft=median([r["ttft"] for r in rows if r["ttft"]] or [None]),
        decode_tps=add("decode_tokens") / add("decode_seconds")
        if add("decode_seconds")
        else None,
    )


def report(source, dest, followup):
    from .run import plan, targeted

    data = [json.loads(line) for line in source.read_text().splitlines()]
    raw = [r for r in data if "key" in r]
    if [(r["panel"], r["arm"], r["key"], r["limit"]) for r in raw] != [
        (p, a, k, l) for p, a, k, _, l in plan()
    ]:
        raise ValueError("unexpected or incomplete panel")
    extra = [json.loads(line) for line in followup.read_text().splitlines()]
    added = [r for r in extra if "key" in r]
    if [(r["panel"], r["arm"], r["key"], r["limit"]) for r in added] != [
        (p, a, k, l) for p, a, k, _, l in targeted()
    ]:
        raise ValueError("incomplete followup")
    rows = [reduce(r) for r in raw + added]
    stats = {}
    for panel, arms in [("history", "ABCDEF"), ("transfer", "AF")]:
        groups = {
            a: [r for r in rows if r["arm"] == a and r["panel"] == panel] for a in arms
        }
        stats[panel] = {a: total(items) for a, items in groups.items()}
        stats[panel]["pairs"] = {
            a + b: {
                k: paired(groups[a], groups[b], k)
                for k in ("passed", "semantic", "shape")
            }
            for a, b in sorted(set(pairwise(arms)) | {("A", "F")})
        }
    stats["followup_drops"] = extra[-2]["drops"]
    h = data[-1]["health"]
    stats["session"] = dict(
        **data[0],
        **data[-2],
        peak_rss_mib=max(m["rss_kib"] + m.get("server_kib", 0) for m in h) / 1024,
        pressure=max(m["pressure"] for m in h),
        thermal=max(m["thermal"] for m in h),
        swap_mib=[h[0]["swap_mib"], h[-1]["swap_mib"]],
        swapout_pages=h[-1]["swapout_pages"] - h[0]["swapout_pages"],
    )
    with (dest / "scores.csv").open("x") as f:
        out = csv.DictWriter(
            f,
            fieldnames=list(dict.fromkeys(k for r in rows for k in r)),
            lineterminator="\n",
        )
        out.writeheader()
        out.writerows(rows)
    with (dest / "metrics.json").open("x") as f:
        json.dump(stats, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    report(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
