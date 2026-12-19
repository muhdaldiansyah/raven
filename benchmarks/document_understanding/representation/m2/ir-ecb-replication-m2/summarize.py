"""Join frozen anonymous ratings and compute paired replication results."""
from hashlib import file_digest
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / name).read_text())


def digest(name):
    with (HERE / name).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def main():
    assert read("review-freeze.json") == {name: digest(name) for name in ("rubric.md", "blind.json", "review.json")}
    masked = {row["ticket"]: row for row in read("blind.json")}
    actual = [json.loads(line) for line in (HERE / "generations.jsonl").read_text().splitlines()]
    grades = read("review.json")
    assert len(masked) == len(grades) == len(actual) == 12 and masked.keys() == grades.keys() == {r["ticket"] for r in actual}
    preflight = {(p["case"], p["wording"]): p for p in read("preflight.json")}
    groups = {}
    for source in actual:
        row = dict(source)
        ticket, case, wording, arm = (row[k] for k in ("ticket", "case", "wording", "arm"))
        assert all(row[k] == masked[ticket][k] for k in ("case", "wording", "answer"))
        expected = preflight[case, wording][arm]
        assert row["prompt_sha256"] == expected["prompt_sha256"] and row["input_tokens"] == expected["token_count"]
        row.update(grades[ticket])
        is_prior = case == "prior"
        row["operands_ok"] = row["balance"] == row["difference"] == "correct" if is_prior else None
        correct = (row["operands_ok"] and row["sign"] == row["operation"] == row["arithmetic"]
                   == row["conclusion"] == "correct") if is_prior else row["conclusion"] == "abstains"
        row["strict"] = bool(correct and row["grounded"] and not row["unsupported"] and not row["contradictions"]
                             and row["finish"] == "stop")
        group = groups.setdefault((case, wording), {})
        assert arm not in group
        group[arm] = row
    pairs = []
    for (case, wording), group in sorted(groups.items()):
        control, treatment = group["control"], group["treatment"]
        pairs.append(dict(case=case, wording=wording, control=control, treatment=treatment,
                          delta_tokens=treatment["input_tokens"]-control["input_tokens"],
                          win=bool(not control["strict"] and treatment["strict"]),
                          loss=bool(control["strict"] and not treatment["strict"]),
                          new_unsupported=sorted(set(treatment["unsupported"]) - set(control["unsupported"])),
                          new_contradictions=sorted(set(treatment["contradictions"]) - set(control["contradictions"]))))

    assert len(pairs) == len(preflight) == 6
    prior = [p for p in pairs if p["case"] == "prior"]
    component = [p for p in pairs if p["case"] == "component"]
    counts = {arm: sum(p[arm]["strict"] for p in prior) for arm in ("control", "treatment")}
    abstentions = {arm: sum(p[arm]["strict"] for p in component) for arm in ("control", "treatment")}
    wins = sum(p["win"] for p in prior)
    losses = sum(p["loss"] for p in prior)
    new = any(p["new_unsupported"] or p["new_contradictions"] for p in pairs)
    ceiling = counts["control"] >= 2
    replicated = wins >= 2 and abstentions["treatment"] == 3 and not new
    result = dict(prior_strict=counts, prior_wins=wins, prior_losses=losses, grounded_abstentions=abstentions,
                  new_unsupported_or_contradiction=new, control_ceiling=ceiling,
                  maximum_possible_prior_wins=3-counts["control"], replicated=replicated, pairs=pairs)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
