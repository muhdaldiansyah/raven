"""Post-hoc counterexamples, never used to rescore published V1."""

import json

from summarize import rows

from .data import tasks
from .evaluator import grade

if __name__ == "__main__":
    db, _ = tasks()
    for r in rows("B") + rows("expand"):
        if r["id"] not in ("90", "125"):
            continue
        p = db[r["id"]].copy()
        p["test"] = "def check(f):\n    assert " + (
            "f([1,1,2])==2" if r["id"] == "90" else 'f("b")==1 and f("aa")==0'
        )
        print(json.dumps(dict(id=r["id"], tag=r["tag"], **grade(p, r["completion"]))))
