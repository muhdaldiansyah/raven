"""Join frozen blind grades to the twelve archived generations."""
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
    blind = {r["ticket"]: r for r in read("blind.json")}
    grades = read("review.json")
    responses = [json.loads(line) for line in (HERE / "generations.jsonl").read_text().splitlines()]
    assert len(responses) == len(blind) == len(grades) == 12
    assert {r["ticket"] for r in responses} == blind.keys() == grades.keys()
    by_pair = {}
    for response in responses:
        row = dict(response)
        ticket, case, wording, arm = (row[k] for k in ("ticket", "case", "wording", "arm"))
        assert all(row[k] == blind[ticket][k] for k in ("case", "wording", "answer"))
        row.update(grades[ticket])
        assert row["direction"] in {"correct", "wrong", "mixed", "unobserved", "n/a"}
        assert row["inverse"] in {"correct", "wrong", "mixed", "unobserved", "n/a"}
        row["operands_ok"] = row["average"] == row["change"] == "correct" if case == "prior" else None
        row["strict"] = bool(row["finish"] == "stop" and row["grounded"] and not row["unsupported"]
                             and not row["contradictions"] and (
                                 row["operands_ok"] and row["inverse"] == row["conclusion"] == "correct"
                                 if case == "prior" else row["conclusion"] == "abstains"))
        by_pair.setdefault((case, wording), {})[arm] = row

    pairs = []
    regressed = False
    wins = 0
    for (case, wording), arms in sorted(by_pair.items()):
        a, b = arms["control"], arms["treatment"]
        new_unsupported = sorted(set(b["unsupported"]) - set(a["unsupported"]))
        new_contradictions = sorted(set(b["contradictions"]) - set(a["contradictions"]))
        regressed |= bool(new_unsupported or new_contradictions)
        win = bool(case == "prior" and not a["strict"] and b["strict"] and a["operands_ok"] and b["operands_ok"])
        wins += win
        pairs.append(dict(case=case, wording=wording, control=a, treatment=b,
                          prompt_delta=b["input_tokens"] - a["input_tokens"], qualifying_win=win,
                          new_unsupported=new_unsupported, new_contradictions=new_contradictions))
    bonds_ok = all(p[arm]["strict"] for p in pairs if p["case"] == "bonds" for arm in ("control", "treatment"))
    results = dict(qualifying_prior_wins=wins, all_bonds_strict=bonds_ok, new_errors=regressed,
                   promising=wins >= 2 and bonds_ok and not regressed, pairs=pairs)
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
