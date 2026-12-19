"""Score the separate order and repeated-label contrasts against their original A controls."""
import argparse
import json
from pathlib import Path

import diagnostic
import score
import study
import review


def summarize(folder: Path, grades: Path) -> dict:
    old = diagnostic.controls()
    fresh = review.load(folder / "rows.jsonl")
    extra = {(r["case"], r["wording"]): r for r in fresh}
    key = json.loads((folder / "key.json").read_text())
    primary = score.read_grades(study.BASE / "review.tsv")
    repeat = score.read_grades(grades)
    if (len(fresh) != 9 or set(extra) != set(old) or set(key) != set(repeat) or len(key) != 18
            or set(key.values()) != {r["ticket"] for r in [*old.values(), *fresh]}):
        raise ValueError("Incomplete or mismatched masked grades")
    lookup = {real: repeat[blind] for blind, real in key.items()}
    result = {"additional_generations": len(extra), "control_regrade_changes": {}, "cases": {}}
    for case in diagnostic.CASES:
        sets = [[], []]
        for i in (1, 2, 3):
            a, c = old[case, i], extra[case, i]
            if (a["input_tokens"] != a["token_count"] or c["input_tokens"] != c["token_count"]
                    or c["finish"] not in ("stop", "length")
                    or c["arm"] != ("C-order" if case == "treaty" else "C-repeat")):
                raise ValueError("Unexpected intervention or generation")
            ticket = a["ticket"]
            original = score.grade(a, primary[ticket])
            repeat_grade = score.grade(a, lookup[ticket])
            if original != repeat_grade:
                result["control_regrade_changes"][ticket] = dict(original=primary[ticket]["flags"],
                                                                 repeat=lookup[ticket]["flags"])
            sets[0].append(original)
            sets[1].append(score.grade(c, lookup[c["ticket"]]))
        item = {}
        for arm, rows in zip(("A", c["arm"]), sets):
            item[arm] = {k: round(sum(r[k] for r in rows), 3) for k in rows[0] if k != "distance"}
        for metric in ("strict", "C"):
            paired = score.compare(*[[r[metric] for r in rows] for rows in sets])
            paired[c["arm"]] = paired.pop("B")
            item["paired_" + metric] = paired
        result["cases"][case] = item
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=diagnostic.HERE)
    parser.add_argument("--grades", type=Path, default=diagnostic.HERE / "review.tsv")
    args = parser.parse_args()
    print(json.dumps(summarize(args.folder, args.grades), indent=2))
