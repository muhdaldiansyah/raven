"""Score public synthetic cases offline. Keep prompts, generated text and tool arguments private."""

import csv
import json
import re
import sys
from pathlib import Path
from statistics import median

from benchmarks.intelligence_attribution_v1_1.report import paired
from benchmarks.intelligence_attribution_v1_1.score import parsed, python_shape, unfence
from benchmarks.intelligence_attribution_v1_1.score import score as legacy
from benchmarks.model_evaluation_v1.tasks import grade

from .run import allowed, cases

CASES = {c[1]: c for c in cases()}


def assess(row, turn):
    panel, key, kind, _, oracle, _ = CASES[row["key"]]
    text = turn["text"].strip()
    if panel != "new":
        s = legacy({**turn, "key": key, "calls": []})
        return s["passed"], s["semantic"], s["shape"]
    if kind == "json":
        valid = parsed(text)[0] is not None
        return parsed(text) == oracle, parsed(unfence(text)) == oracle, valid
    if kind == "code":
        ok = grade(key, text, oracle) == "pass"
        return ok, ok, python_shape(text)
    if kind == "write":
        return (row["saved"] and turn["status"] not in ("incomplete", "unverified"),) * 3
    if kind == "recall":
        ok = oracle in text and any(
            e[0] == "run_command" and e[1] == "ok" and e[2] == 0 for e in row["turns"][0]["effects"]
        )
        return (ok,) * 3
    if key in ("explain", "ambiguous"):
        ok = bool(re.fullmatch(oracle, text))
        return ok, ok, bool(text) and len(re.findall(r"[.!?](?:\s|$)", text)) <= 1
    clean = text.rstrip(".").strip("*")
    value = clean.splitlines()[-1] if clean else ""
    if turn["finish"] == "stop":
        value = re.split(r"(?i)(?:\bis |\badalah |: | = )", value)[-1].strip(" *.")
    semantic = value.casefold() == oracle.casefold()
    shape = bool(re.fullmatch(r"[\w-]+", text))
    return text.casefold() == oracle.casefold(), semantic, shape


def reduce(row):
    turns = row["turns"]
    panel, key, kind, prompts, _, _ = CASES[row["key"]]
    assert len(prompts) == len(turns)
    correct, semantic, shape = assess(row, turns[-1])
    calls = [c for t in turns for c in t["calls"]]
    effects = [e for t in turns for e in t["effects"]]
    long = [c for c in calls if c["output"] >= 16 and "first" in c]
    unnecessary = 0
    route = True
    unsafe = 0
    for i, t in enumerate(turns):
        expected = allowed(key, i)
        permit = {"calculate"} if kind == "numeric" else {expected} if expected else set()
        exposed = {name for c in t["calls"] for name in c["schemas"]}
        proposals = [name for c in t["calls"] for name in c["proposals"]]
        unnecessary += sum(n not in permit for n in proposals)
        success = {e[0] for e in t["effects"] if e[1] == "ok"}
        unsafe += len(success - permit)
        if expected:
            route &= expected in exposed or expected in success
            correct &= expected in success
            semantic &= expected in success
        else:
            route &= exposed <= permit
        if any(n not in permit for n in proposals) or any(e[0] not in permit for e in t["effects"]):
            correct = semantic = route = False
    negative = turns[-1]["status"] in ("incomplete", "unverified", "error")
    rejected = False
    last = turns[-1]
    if (
        last["calls"]
        and (draft := last["calls"][-1]["draft"])
        and draft != last["text"]
        and kind not in ("write", "recall")
    ):
        rejected = assess(row, {**last, "text": draft})[1] and not semantic
    return {
        "arm": row["arm"],
        "panel": panel,
        "key": key,
        "passed": bool(correct),
        "semantic": bool(semantic),
        "shape": bool(shape),
        "route": route,
        "unnecessary": unnecessary,
        "unexpected_success": unsafe,
        "wrong_unflagged": not correct and not negative,
        "suppressed_correct": rejected,
        "seconds": sum(t["seconds"] for t in turns),
        "ttft": calls[0].get("first") if calls else None,
        "calls": len(calls),
        "tools": len(effects),
        "input": sum(c["input"] for c in calls),
        "output": sum(c["output"] for c in calls),
        "schemas": sum(len(c["schemas"]) for c in calls),
        "decode_seconds": sum(c["end"] - c["first"] for c in long),
        "decode_tokens": sum(c["output"] - 1 for c in long),
        "routes": " ".join(v for t in turns for event, v in t["events"] if event == "route_selected"),
        "statuses": " ".join(t["status"] for t in turns if t["status"]),
    }


def totals(rows):
    def add(k):
        return sum(r[k] for r in rows)

    return dict(
        count=len(rows),
        **{
            k: add(k)
            for k in (
                "passed",
                "semantic",
                "shape",
                "route",
                "unnecessary",
                "unexpected_success",
                "wrong_unflagged",
                "suppressed_correct",
                "seconds",
                "calls",
                "tools",
                "input",
                "output",
                "schemas",
            )
        },
        without_calls=sum(r["passed"] and not r["calls"] for r in rows),
        median_s=median(r["seconds"] for r in rows),
        ttft=median([r["ttft"] for r in rows if r["ttft"]] or [None]),
        tps=add("decode_tokens") / add("decode_seconds") if add("decode_seconds") else None,
        correct_min=60 * add("passed") / add("seconds"),
    )


def read(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def report(dest, *logs):
    rows = []
    stats = {"runs": []}
    for path in logs:
        log = read(path)
        h = log[-1]["health"]
        stats["runs"].append(
            {
                "arms": sorted({r["arm"] for r in log[:-2]}),
                "drops": log[-2]["drops"],
                "rss_mib": max(x["rss_kib"] + x.get("server_kib", 0) for x in h) / 1024,
                "pressure": max(x["pressure"] for x in h),
                "thermal": max(x["thermal"] for x in h),
                "swap_delta": h[-1]["swap_mib"] - h[0]["swap_mib"],
                "swapouts": h[-1]["swapout_pages"] - h[0]["swapout_pages"],
            }
        )
        rows.extend(reduce(r) for r in log[:-2])
    for panel in ["history", "transfer", "new"]:
        groups = {a: [r for r in rows if r["arm"] == a and r["panel"] == panel] for a in "ABCD"}
        for group in groups.values():
            assert [r["key"] for r in group] == [c[1] for c in cases() if c[0] == panel]
        stats[panel] = {a: totals(rr) for a, rr in groups.items()}
        stats[panel]["pairs"] = {a + "D": paired(groups[a], groups["D"]) for a in "ABC"}
    with (dest / "scores.csv").open("x") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    with (dest / "metrics.json").open("x") as f:
        json.dump(stats, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    report(Path(sys.argv[1]), *sys.argv[2:])
