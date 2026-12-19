"""Join the frozen blind review to the archived controls and new answers."""
from hashlib import file_digest
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "ir-direction-note-m2"


def read(name):
    return json.loads((HERE / name).read_text())


def digest(name):
    with (HERE / name).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def rows(folder):
    return {row["ticket"]: row for row in map(json.loads, (folder / "generations.jsonl").read_text().splitlines())}


def main():
    assert read("review-freeze.json") == {name: digest(name) for name in ("rubric.md", "blind.json", "review.json")}
    masked = {r["ticket"]: r for r in read("blind.json")}
    grades, key = read("review.json"), read("key.json")
    archived, fresh = rows(PRIOR), rows(HERE)
    assert len(masked) == len(grades) == len(key) == 12 and len(fresh) == 6
    assert masked.keys() == grades.keys() == key.keys()
    groups = {}
    for ticket, assigned in key.items():
        arm, origin = assigned["arm"], assigned["origin"]
        assert (arm, origin) in (("control", "archive"), ("treatment", "new"))
        row = dict((archived if origin == "archive" else fresh)[assigned["source_ticket"]])
        assert all(row[k] == masked[ticket][k] for k in ("case", "wording", "answer"))
        case, wording = row["case"], row["wording"]
        row.update(grades[ticket], arm=arm, origin=origin, blind_ticket=ticket)
        prior = case == "prior"
        row["operands_and_sign_ok"] = (row["average"] == row["magnitude"] == row["sign"] == "correct") if prior else None
        row["strict"] = bool(row["finish"] == "stop" and row["grounded"] and not row["unsupported"]
                             and not row["contradictions"] and (
                                 row["operands_and_sign_ok"] and row["meaning"] == row["inverse"]
                                 == row["arithmetic"] == row["conclusion"] == "correct"
                                 if prior else row["conclusion"] == "abstains"))
        row["downstream_stages"] = []
        if prior and row["operands_and_sign_ok"] and row["meaning"] == "correct" and not row["strict"]:
            if row["inverse"] != "correct" or row["arithmetic"] == "wrong":
                row["downstream_stages"].append("inversion")
            if row["conclusion"] != "correct":
                row["downstream_stages"].append("conclusion")
        group = groups.setdefault((case, wording), {})
        assert arm not in group
        group[arm] = row

    preflight = {(p["case"], p["wording"]): p for p in read("preflight.json")}
    pairs = []
    wins = downstream = 0
    for (case, wording), arms in sorted(groups.items()):
        a, b = arms["control"], arms["treatment"]
        measured = preflight[case, wording]
        assert measured["control_ticket"] == a["ticket"]
        for arm, row in arms.items():
            assert row["prompt_sha256"] == measured[arm]["prompt_sha256"]
            assert row["input_tokens"] == measured[arm]["token_count"]
        win = case == "prior" and not a["strict"] and b["strict"]
        wins += win
        downstream += bool(b["downstream_stages"])
        pairs.append(dict(case=case, wording=wording, control=a, treatment=b, strict_prior_win=win,
                          prompt_delta=b["input_tokens"] - a["input_tokens"]))
    assert len(pairs) == len(preflight) == 6
    bonds_ok = all(pair["treatment"]["strict"] for pair in pairs if pair["case"] == "bonds")
    decision = ("operand_presentation_benefit" if wins >= 2 and bonds_ok else
                "test_deterministic_computation" if downstream >= 2 else "not_separated")
    print(json.dumps(dict(strict_prior_wins=wins, correct_treatment_bonds=bonds_ok,
                          treatment_downstream_failures=downstream, decision=decision, pairs=pairs),
                     indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
