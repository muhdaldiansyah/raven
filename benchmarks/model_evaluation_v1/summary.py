"""Export scores and timings only. Never include prompts, replies, session IDs or trace data."""

import csv
import json
import re
import sys
from pathlib import Path
from statistics import median

from .tasks import CASES, THINK, grade


def read(root, name):
    return [json.loads(line) for line in (root / (name + ".jsonl")).read_text().splitlines()]


def resources(log):
    h = log[-1]["health"]
    return dict(
        load_s=log[0]["load_s"],
        rss_mib=max(x["rss_kib"] + x.get("server_kib", 0) for x in h) / 1024,
        mlx_mib=max(x["peak"] for x in h) / 2**20 if log[0]["model"] != "k" else None,
        swap_start=h[0]["swap_mib"],
        swap_end=h[-1]["swap_mib"],
        swap_max=max(x["swap_mib"] for x in h),
        swapout_pages=h[-1]["swapout_pages"] - h[0]["swapout_pages"],
        pressure=max(x["pressure"] for x in h),
        thermal=max(x["thermal"] for x in h),
    )


def totals(rows):
    seconds = sum(r["seconds"] + r.get("grade_s", 0) for r in rows)
    passed = sum(r["verdict"] == "pass" for r in rows)
    out = dict(count=len(rows), passed=passed, seconds=seconds, correct_min=60 * passed / seconds)
    if "case" in rows[0]:
        out.update(
            calls=len(rows),
            truncated=sum(r["finish"] == "length" for r in rows),
            input=sum(r["input"] for r in rows),
            output=sum(r["output"] for r in rows),
            median_ttft=median(r["ttft"] for r in rows),
            median_s=median(r["seconds"] for r in rows),
            median_prefill=median(r["input"] / r["ttft"] for r in rows),
        )
        long = [r for r in rows if r["output"] >= 16]
        if long:
            out["decode_tps"] = sum(r["output"] - 1 for r in long) / sum(
                r["seconds"] - r["ttft"] for r in long
            )
    elif "assisted" in rows[0]:
        calls = [c for row in rows for c in row["calls"]]
        out.update(calls=len(calls), input=sum(c[0] for c in calls), output=sum(c[1] for c in calls))
    return out


def unwrapped_tools(rows):
    # Secondary sensitivity check only. Leave the original strict verdict unchanged.
    keys = {k: expected for k, _, expected, _ in CASES if k.startswith("tool")}
    passed = 0
    for row in rows:
        key = row["case"]
        if key in keys:
            text = row["text"].strip()
            block = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", text, re.DOTALL | re.IGNORECASE)
            passed += grade(key, block[1] if block else text, keys[key]) == "pass"
    return passed


def export(root, dest):
    stats, scores = {}, []
    for arm in ("q", "k", "n"):
        log = read(root, arm)
        raw = [r for r in log if r.get("thinking") is False]
        if [r["case"] for r in raw] != [c[0] for c in CASES]:
            raise ValueError("Incomplete raw panel")
        stats[arm] = dict(**resources(log), **totals(raw), unwrapped_tool_passes=unwrapped_tools(raw))
        for row in log:
            if "case" in row:
                scores.append(
                    [
                        arm,
                        "think" if row["thinking"] else "raw",
                        row["case"],
                        row["verdict"],
                        row["input"],
                        row["output"],
                        row["finish"],
                        row["ttft"],
                        row["seconds"],
                    ]
                )
        if arm == "n":
            selected = [r for r in log if r.get("thinking")]
            if {r["case"] for r in selected} != THINK:
                raise ValueError("Incomplete thinking subset")
            stats["n-think"] = totals(selected)
            stats["n-matched"] = totals([r for r in raw if r["case"] in THINK])
        assisted = read(root, arm + "-assisted")
        for field, count in (("assisted", 8), ("native", 4)):
            panel = [r for r in assisted if field in r]
            if len(panel) != count:
                raise ValueError("Incomplete " + field)
            stats[arm + "-" + field] = totals(panel)
            if field == "assisted":
                stats[arm + "-" + field].update(resources(assisted))
            for row in panel:
                status = "pass" if row["verdict"] == "pass" else "fail"
                scores.append([arm, field, row[field], status, "", "", "", "", row["seconds"]])
    with (dest / "scores.csv").open("x") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["arm", "panel", "task", "verdict", "input", "output", "finish", "ttft_s", "seconds"])
        writer.writerows(scores)
    with (dest / "metrics.json").open("x") as f:
        json.dump(stats, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    export(Path(sys.argv[1]), Path(sys.argv[2]))
