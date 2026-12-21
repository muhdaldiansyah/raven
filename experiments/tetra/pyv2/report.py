import json
import statistics as st
import sys
from pathlib import Path

from .analysis import sensitivity, summarize
from .benchmark import checkpoints, expand
from .lab import dump, read, sha


def build(root):
    summary = {
        "prompt": summarize(read(root / "E/rows.jsonl"), "style", "body"),
        **sensitivity(root),
    }
    summary["feedback"] = json.loads((root / "feedback/assisted.json").read_text())
    summary["lock_sha256"] = sha(root / "lock.json")
    summary["training"] = {}
    for label, path in checkpoints(root).items():
        info = json.loads((path / (label + ".json")).read_text())
        curve = [x for x in read(path / "curves.jsonl") if x["label"] == label]
        summary["training"][label] = (
            {
                k: info[k]
                for k in (
                    "parameters",
                    "spec",
                    "lr",
                    "steps",
                    "sha",
                    "seconds",
                    "initial",
                )
            }
            | {s: {k: st.mean(v) for k, v in info[s].items()} for s in ("pre", "post")}
            | dict(
                peak=info["health"]["peak"] / 2**20,
                grad_range=[
                    min(x["grad"] for x in curve),
                    max(x["grad"] for x in curve),
                ],
                median_step=st.median(x["seconds"] for x in curve),
                head_gradients=curve[0]["by_head"],
            )
        )
    valid = read(root / "V/rows.jsonl")
    summary["validation"] = summarize([x for x in valid if x["id"].startswith("val")])
    from .sensitivity import grid

    summary["development"] = summarize(
        [x for x in valid if not x["id"].startswith("val")]
        + [x for x in grid(root) if x["tag"] in ("native", "published", "rand42")]
    )
    pilot = read(root / "K/rows.jsonl")
    summary["pilot"] = summarize(pilot)
    final = pilot + (read(root / "K2/rows.jsonl") if expand(root) else [])
    plan = json.loads((root / "lock.json").read_text())
    assert (
        len(final)
        == len({(r["id"], r["tag"]) for r in final})
        == len(plan["tags"])
        * (len(plan["pilot"]) + (len(plan["extension"]) if expand(root) else 0))
    )
    summary["final"] = summarize(final)
    summary["humaneval"] = summarize([x for x in final if x["id"].isdigit()])
    summary["repair"] = summarize([x for x in final if not x["id"].isdigit()])
    summary["final_vs_random"] = summarize(final, control="rand42")
    summary["matrix"] = [
        {
            k: r[k]
            for k in (
                "id",
                "tag",
                "raw",
                "normalized",
                "truncated",
                "tokens",
                "seconds",
                "first",
            )
        }
        for r in final
    ]
    summary["resources"] = {}
    for f in sorted(root.glob("*/verified.json")):
        item = json.loads(f.read_text())
        health = read(f.parent / "health.jsonl")
        item.pop("health")
        summary["resources"][f.parent.name] = item | dict(
            swap_start=health[0]["swap_mib"],
            **{
                k: max(h[k] for h in health)
                for k in (
                    "peak",
                    "active",
                    "rss_kib",
                    "pressure",
                    "swap_mib",
                    "thermal",
                )
            },
        )
    return summary


if __name__ == "__main__":
    r = Path(sys.argv[1])
    dump(r / "summary.json", build(r))
    (r / "SHA256SUMS").write_text(
        "".join(
            f"{sha(p)}  {p.relative_to(r)}\n"
            for p in sorted(r.rglob("*"))
            if p.is_file() and p.name != "SHA256SUMS"
        )
    )
