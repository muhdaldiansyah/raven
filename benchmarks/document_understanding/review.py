"""Prepare blinded grading rows or summarize the completed manual review."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import random
from statistics import median

from audit import HERE

GRADE_FIELDS = ("accuracy", "evidence", "unsupported_claims", "abstention", "failures", "notes")


def load(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def read_cases(split):
    with (HERE / f"{split}.tsv").open(newline="") as source:
        return {case["id"]: case for case in csv.DictReader(source, delimiter="\t")}


def prepare(folder, rows, cases):
    order = list(range(len(rows)))
    random.Random(271828).shuffle(order)
    mapping = {}
    with (folder / "review.jsonl").open("x") as handle:
        for number, index in enumerate(order, 1):
            row = rows[index]
            key = f"R{number:04}"
            mapping[key] = index
            reference = cases[row["case"]]
            review = {"review_id": key, **reference, "reply": row["answer"], "finish": row["finish"],
                      **dict.fromkeys(GRADE_FIELDS)}
            print(json.dumps(review, ensure_ascii=False), file=handle)
    (folder / "review-map.json").write_text(json.dumps(mapping, indent=2) + "\n")


def summarize(folder, rows, cases):
    mapping = json.loads((folder / "review-map.json").read_text())
    grouped, by_case, failure_counts = defaultdict(list), defaultdict(dict), defaultdict(int)
    entries = load(folder / "review.jsonl")
    if set(mapping) != {e["review_id"] for e in entries} or len(entries) != len(mapping) or len(entries) != len(rows):
        raise ValueError("Review must contain every row exactly once")
    for entry in entries:
        row = rows[mapping[entry["review_id"]]]
        arm = row["arm"]
        completed = row["finish"] == "stop" and not row["error"] and bool((row["answer"] or "").strip())
        if completed:
            for key, values in (("accuracy", (0, .5, 1)), ("evidence", (0, 1)), ("abstention", (0, 1))):
                if key == "abstention" and cases[row["case"]]["tag"] != "unavailable":
                    continue
                if entry[key] not in values:
                    raise ValueError(f"Missing or invalid {key} for {entry['review_id']}")
            if type(entry["unsupported_claims"]) is not int or entry["unsupported_claims"] < 0:
                raise ValueError(f"Missing or invalid unsupported_claims for {entry['review_id']}")
        if isinstance(entry["failures"], list):
            for label in set(entry["failures"]):
                failure_counts[(arm, label)] += 1
        grade = entry if completed else None
        grouped[arm].append((row, grade))
        if arm in by_case[row["case"]]:
            raise ValueError("Duplicate arm and case")
        by_case[row["case"]][arm] = grade["accuracy"] if grade else 0
    result = {}
    for arm, records in grouped.items():
        graded = [grade for _, grade in records if grade]
        first = [r["seconds"] for r, grade in records if grade and r["turn"] == 1]
        later = [r["seconds"] for r, grade in records if grade and r["turn"] > 1]
        abstention = [grade["abstention"] for r, grade in records if grade
                      and cases[r["case"]]["tag"] == "unavailable"]
        result[arm] = dict(rows=len(records), completed=len(graded),
                           accuracy_all=sum(g["accuracy"] for g in graded) / len(records),
                           evidence_all=sum(g["evidence"] for g in graded) / len(records),
                           unsupported_claims=sum(g["unsupported_claims"] for g in graded),
                           abstention_correct=sum(abstention), abstention_graded=len(abstention),
                           first_median_s=median(first) if first else None,
                           followup_median_s=median(later) if later else None,
                           failures={label: n for (a, label), n in failure_counts.items() if a == arm})
    paired = {}
    for arm in result.keys() - {"A"}:
        differences = [values[arm] - values["A"] for values in by_case.values() if {"A", arm} <= values.keys()]
        if differences:
            paired[arm] = dict(n=len(differences), gained=sum(d > 0 for d in differences),
                               lost=sum(d < 0 for d in differences),
                               mean_delta=sum(differences) / len(differences))
    return {"arms": result, "paired_to_A": paired}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "summarize"))
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    folder = args.run.resolve()
    if not folder.is_relative_to(HERE / "runs"):
        parser.error("Choose a run inside the ignored runs directory")
    rows = load(folder / "rows.jsonl")
    meta = json.loads((folder / "metadata.json").read_text())
    if not meta.get("complete") or not rows:
        parser.error("Choose a completed run")
    cases = read_cases(meta["split"])
    if args.action == "prepare":
        prepare(folder, rows, cases)
    else:
        print(json.dumps(summarize(folder, rows, cases), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
