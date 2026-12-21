"""Offline scoring for saved ticket-v1 runs. No inference or model required."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from random import Random
from statistics import mean

FIELDS = ("language", "code")
MODES = (*FIELDS, "combined")
MASKS = tuple(f"{i:03b}" for i in range(8))
CODE = re.compile(r"\b[A-Z][0-9][A-Z][0-9]\b")


def parse(row, item):
    text = row["answer"].strip()
    codes = CODE.findall(text)
    prose = CODE.sub(" ", text).lower()
    idn = bool(
        re.search(r"\b(kode|tiket|adalah|untuk|merupakan|memiliki|yaitu)\b", prose)
    )
    eng = bool(re.search(r"\b(code|ticket|is|the|for|has)\b", prose))
    lang = (
        "mixed"
        if idn and eng
        else "Indonesia"
        if idn
        else "Inggris"
        if eng
        else "unclear"
    )
    issues = []
    if not text:
        issues.append("empty")
    if row["stop"] != "eos":
        issues.append("cutoff")
    if len(codes) != 1:
        issues.append("multiple_codes" if codes else "missing_code")
    if lang in ("mixed", "unclear"):
        issues.append(lang)
    if re.search(r"\b" + re.escape(item["other"]) + r"\b", text, re.IGNORECASE):
        issues.append("other_entity")
    return {
        "language": lang,
        "code": codes[0] if len(codes) == 1 else None,
        "issues": issues,
    }


def matches(parsed, item):
    return not parsed["issues"] and all(parsed[k] == item[k] for k in FIELDS)


def label(parsed, r, d, k):
    if parsed["issues"]:
        return "invalid"
    if parsed[k] == r[k]:
        return "shared" if r[k] == d[k] else "recipient"
    return "donor" if parsed[k] == d[k] else "other"


def interval(diffs):
    if not diffs:
        return None
    rng = Random(42)
    values = sorted(mean(rng.choices(diffs, k=len(diffs))) for _ in range(5000))
    return {
        "groups": len(diffs),
        "mean": mean(diffs),
        "bootstrap95": [values[124], values[4874]],
    }


def summarize(report):
    if (
        report["case"] != "ticket-v1"
        or report["status"] != "ok"
        or report["cache_restore"] != "verified_tokenwise"
        or sorted(g["id"] for g in report["groups"]) != list(range(8))
    ):
        raise ValueError("Expected a complete, verified eight-group ticket-v1 run")
    output = {
        "run_id": report["run_id"],
        "baseline_pass": 0,
        "baseline_total": 0,
        "checks": 0,
        "baselines": [],
        "branch_issues": Counter(),
        "details": [],
        "modes": {},
    }
    for group in report["groups"]:
        checks = group["checks"]
        for mode in MODES:
            for direction in range(2):
                for mask in ("000", "111"):
                    control = checks[f"{mode}_{direction}_{mask}"]
                    if not control["passed"] or control["max_logit_delta"] != 0:
                        raise ValueError("Failed replay")
                    output["checks"] += 1
        items = group["inputs"]
        if len(items) != 4:
            raise ValueError("Expected four inputs per group")
        valid = []
        for i, (item, row) in enumerate(zip(items, group["baselines"], strict=True)):
            parsed = parse(row, item)
            valid.append(matches(parsed, item))
            output["baselines"].append(
                {"group": group["id"], "index": i, "valid": valid[-1], **parsed}
            )
        output["baseline_pass"] += sum(valid)
        output["baseline_total"] += len(items)
        for j, mode in enumerate(MODES, 1):
            eligible = valid[0] and valid[j]
            for direction, (a, b) in enumerate(((0, j), (j, 0))):
                r, d = items[a], items[b]
                for mask in MASKS:
                    row = group["branches"][mode][f"{direction}_{mask}"]
                    parsed = parse(row, r)
                    output["branch_issues"].update(parsed["issues"])
                    output["details"].append(
                        {
                            "group": group["id"],
                            "mode": mode,
                            "direction": direction,
                            "mask": mask,
                            "eligible": eligible,
                            "answer": row["answer"],
                            "issues": parsed["issues"],
                            **{k: label(parsed, r, d, k) for k in FIELDS},
                        }
                    )
    for mode in MODES:
        rows = [x for x in output["details"] if x["mode"] == mode and x["eligible"]]
        masks = {}
        for mask in MASKS:
            part = [x for x in rows if x["mask"] == mask]
            masks[mask] = {
                "n": len(part),
                **{k: Counter(x[k] for x in part) for k in FIELDS},
                "selective_s": sum(
                    x["language"] == "donor" and x["code"] in ("recipient", "shared")
                    for x in part
                ),
                "selective_kv": sum(
                    x["code"] == "donor" and x["language"] in ("recipient", "shared")
                    for x in part
                ),
            }
        contrasts = {}
        for k, m in (("language", "010"), ("code", "100")):
            if mode not in (k, "combined"):
                continue
            diffs = []
            for group_id in sorted({x["group"] for x in rows}):
                subset = [x for x in rows if x["group"] == group_id]

                def hits(mask, subset=subset, k=k):
                    return sum(x[k] == "donor" for x in subset if x["mask"] == mask)

                diffs.append((hits(m) - hits("001")) / 2)
            contrasts[k] = interval(diffs)
        output["modes"][mode] = {
            "eligible_pairs": masks["000"]["n"] // 2,
            "masks": masks,
            "vs_c": contrasts,
        }
    return output


def save(report, folder):
    result = summarize(report)
    from .report import markdown

    (folder / "report.md").write_text(markdown(report, result))
    (folder / "summary.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
    )
    print(
        f"Baselines {result['baseline_pass']}/{result['baseline_total']} | checks {result['checks']}"
    )
    for mode, data in result["modes"].items():
        print(mode, "eligible pairs", data["eligible_pairs"])
        for mask, row in data["masks"].items():
            print(
                mask,
                "n",
                row["n"],
                "language",
                dict(row["language"]),
                "code",
                dict(row["code"]),
            )
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path)
    args = p.parse_args()
    save(json.loads(args.run.read_text()), args.run.parent)
