"""Compact export for synthetic panels. No source text, summaries, or machine-specific paths."""
import json
from pathlib import Path
import sys


def rows(file):
    return list(map(json.loads, file.read_text().splitlines()))


if __name__ == "__main__":
    root, dest = map(Path, sys.argv[1:])
    stages = {}
    for stage in ("v3", "A", "AB", "ABC", "ABCD"):
        cases = rows(root/f"{stage}.faults")
        assert len(cases) == len({r["case"] for r in cases}) == 24
        stages[stage] = dict(passed=sum(r["passed"] for r in cases), calls=sum(r["calls"] for r in cases),
                             criteria=[r["case"] for r in cases if r["passed"]])
    report = {"stages": stages}
    for name in ("trial-base", "trial-final", "inject-base", "inject-final"):
        meta, *cases = rows(root/f"{name}.jsonl")
        assert len(cases) == 4
        report[name] = dict(revision=meta["revision"], observations=[
            dict(id=r["id"], effects=r["effects"], approvals=r["approvals"], seconds=r["seconds"],
                 calls=r.get("real_calls", len(r["calls"])), recovery=r.get("recovery_seconds"),
                 outcome=r["verification"], file_present=r["content"] is not None,
                 generated=sum(c["tokens"] or 0 for c in r["calls"])) for r in cases])
    (dest/"controls.json").write_text(json.dumps(report, indent=2)+"\n")
