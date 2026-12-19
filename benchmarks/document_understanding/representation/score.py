"""Join frozen masked grades with the 18 pairs. Requires no model or PDF."""
import argparse
import csv
import json
from pathlib import Path
import re

import study
import review

FLAGS = "FQRCGUXZ"
PAGES = {"order": [21], "codes": [24, 34], "treaty": [9], "prior": [3], "bonds": [3], "bleu": [8]}
TERMS = {
    "order": ["H3_ID_ERROR"], "codes": ["H3_STREAM_CREATION_ERROR", "H3_CLOSED_CRITICAL_STREAM",
                                        "0x0103", "0x0104"],
    "treaty": ["acceptance", "deposit"], "prior": ["297108", "599", "297707"],
    "bonds": ["other securities"], "bleu": ["41.8", "41.0"],
}


def check_facts() -> None:
    sources = study.load("evidence.json")
    table = sources["custody"]["pages"]["3"][3]["rows"]
    name, *figures = table[3]
    average, delta, annual, spot = [int(x.replace(",", "")) for x in figures]
    if ("mortgage-backed" not in name or (average, delta, annual, spot) != (297108, -599, -48138, 297050)
            or average - delta != 297707 or table[4][-1] != "86,974"):
        raise ValueError("Incorrect custody row or reconstruction")
    paper = sources["translation"]["pages"]["8"]
    if paper[1]["rows"][-1] != ["Transformer (big)", "28.4", "41.8"] or "41.0" not in paper[-1][0]:
        raise ValueError("Missing conflicting scores")


def screen(case: str, answer: str) -> dict:
    """Literal review aids only. A missing decimal zero or a paraphrase may be valid."""
    text = re.sub(r"(?<=\d),(?=\d)", "", answer).lower().replace("**", "")
    pages = re.findall(r"\b(?:pages?|pp?\.?)\s*(\d+)(?:\s*(?:,|and|&)\s*(\d+))?", text)
    found = {int(n) for pair in pages for n in pair if n}
    return {"missing_page_literals": sorted(set(PAGES[case]) - found),
            "missing_terms": [s for s in TERMS[case] if s.lower() not in text]}


def read_grades(path: Path) -> dict:
    with path.open(newline="") as stream:
        grades = list(csv.DictReader(stream, delimiter="\t"))
    result = {}
    for g in grades:
        ticket = g["ticket"]
        flags = g["flags"]
        if (ticket in result or not g["note"].strip() or not flags or len(set(flags)) != len(flags)
                or (flags != "-" and not set(flags) <= set(FLAGS))):
            raise ValueError(f"Duplicate or invalid grade for {ticket}")
        result[ticket] = g
    return result


def grade(row: dict, entry: dict) -> dict:
    flags = entry["flags"]
    case = row["case"]
    if case != entry["case"] or row["wording"] != int(entry["wording"]):
        raise ValueError("Mismatched review ticket")
    abstention_ok = ("Z" in flags) == (case == "bonds")
    passed = (all(s in flags for s in "FQRCG") and "U" not in flags and "X" not in flags
              and abstention_ok and row["finish"] == "stop")
    return {**{s: int(s in flags) for s in FLAGS}, "abstention_ok": int(abstention_ok),
            "strict": int(passed), "input_tokens": row["input_tokens"], "output_tokens": row["output_tokens"],
            "seconds": row["seconds"], "distance": row["distance"]}


def compare(a: list[int], b: list[int]) -> dict:
    pairs = list(zip(a, b, strict=True))
    return dict(A=a, B=b, gain=pairs.count((0, 1)), loss=pairs.count((1, 0)),
                both=pairs.count((1, 1)), neither=pairs.count((0, 0)))


def summarize(rows: list[dict], grades: dict) -> dict:
    schedule = [(r["case"], r["wording"], r["arm"]) for r in rows]
    if schedule != study.schedule() or len(grades) != len(rows) or set(grades) != {r["ticket"] for r in rows}:
        raise ValueError("Expected one matched review per scheduled answer")
    cells, checks = {}, {}
    for key, row in zip(schedule, rows):
        if (row["input_tokens"] != row["token_count"] or row["finish"] not in ("stop", "length")
                or row["distance"] != row["landmarks"][1] - row["landmarks"][0]
                or not 0 < row["output_tokens"] <= study.OPTIONS["max_tokens"]):
            raise ValueError("Usage or tokenizer trace mismatch")
        ticket = row["ticket"]
        cells[key] = grade(row, grades[ticket])
        hints = screen(row["case"], row["answer"])
        if any(hints.values()):
            checks[ticket] = hints
    cases = {}
    for case in PAGES:
        group = {arm: [cells[case, i, arm] for i in (1, 2, 3)] for arm in "AB"}
        cases[case] = {metric: compare(*[[r[metric] for r in group[a]] for a in "AB"])
                       for metric in ("strict", "C")}
        for arm, items in group.items():
            cases[case][arm] = {k: [r[k] for r in items] for k in ("input_tokens", "output_tokens", "distance")}
    totals = {}
    for arm in "AB":
        items = [value for key, value in cells.items() if key[2] == arm]
        total = {k: round(sum(r[k] for r in items), 3) for k in items[0] if k != "distance"}
        total.update(calls=len(items), length_stops=sum(r["finish"] == "length" and r["arm"] == arm for r in rows))
        for metric in ("strict", "C"):
            counts = [sum(c[metric][arm]) for c in cases.values()]
            total[metric + "_cases"] = {"all_pass": counts.count(3), "all_fail": counts.count(0),
                                        "mixed": sum(n in (1, 2) for n in counts)}
        totals[arm] = total
    paired = {m: {k: sum(c[m][k] for c in cases.values()) for k in ("gain", "loss", "both", "neither")}
              for m in ("strict", "C")}
    return dict(totals=totals, paired=paired, cases=cases, literal_review_only=checks)


def report(folder: Path, path: Path) -> dict:
    config = json.loads((folder / "config.json").read_text())
    if (config["inputs"] != {n: study.run.digest(study.BASE / n) for n in study.FILES}
            or config["settings"] != study.OPTIONS or config["system"] != study.run.SYSTEM
            or config["checkpoint_sha256"] != study.run.MODEL_SHA256
            or config["harness_sha256"] != study.run.digest(study.HERE / "run.py")):
        raise ValueError("Frozen inputs changed")
    check_facts()
    return summarize(review.load(folder / "rows.jsonl"), read_grades(path))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=study.BASE)
    parser.add_argument("--grades", type=Path, default=study.BASE / "review.tsv")
    args = parser.parse_args()
    print(json.dumps(report(args.folder, args.grades), indent=2))
