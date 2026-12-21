"""Validation and frozen, paired Python benchmark."""

import json
import statistics as st
import sys
from pathlib import Path

from .analysis import grouped, passes
from .data import tasks
from .evaluator import grade
from .lab import PROMPTS, dump, generate, read, require, setup, sha
from .sensitivity import SUB, style
from .train import evaluate


def checkpoints(root):
    return {
        p.stem: p.parent
        for s in ["H1", "H2", "H3", "J"]
        if (root / s / "verified.json").exists()
        for p in sorted((root / s).glob("*.safetensors"))
    }


def validation():
    env = setup("V")
    root, path, db, split, m, t, w, guard, end = env
    fmt = style(root)
    models = checkpoints(root)
    for key in split["val"]:
        generate(env, key, fmt)
    for tag, folder in models.items():
        evaluate(env, fmt, folder, tag, split["val"])
    data = grouped(read(path / "rows.jsonl"))

    def criterion(tag):
        info = json.loads((models[tag] / (tag + ".json")).read_text())
        return -len(passes(data[tag])), st.mean(info["post"]["validation"]), tag

    ordered = sorted([k for k in models if k != "lora"], key=criterion)
    dump(
        path / "selection.json",
        dict(ordered=ordered, criteria={k: criterion(k) for k in models}),
    )
    for tag in [ordered[0], "lora"]:
        if tag in models:
            evaluate(env, fmt, models[tag], tag, SUB)
    end()


def lock(root):
    require(
        (root / "V/verified.json").exists() and not (root / "lock.json").exists(),
        "check validation",
    )
    best = json.loads((root / "V/selection.json").read_text())["ordered"][0]
    ranking = json.loads((root / "FG/selected.json").read_text())["ranking"]
    sensitivity = next(tag for tag in ranking if tag != "published")
    models = checkpoints(root)
    local = [best] + (["lora"] if "lora" in models else [])
    tags = ["native", "published", "rand42", sensitivity, "historical"] + local
    _, splits = tasks()
    fmt = style(root)
    manifest = json.loads((root / "E/manifest.json").read_text())
    plan = dict(
        model=manifest["files"],
        s0=sha(Path("artifacts/s0/states.safetensors")),
        code={p.name: sha(p) for p in Path("pyv2").glob("*.py")},
        style=fmt,
        prompt=PROMPTS[fmt],
        historical=PROMPTS["body"],
        layers="24 except selected masks in lab.py and local specs",
        alpha=0.07,
        temperature=0,
        seed=42,
        max_tokens=160,
        chunk=64,
        tags=tags,
        ranking=ranking,
        adapters={
            k: json.loads((models[k] / (k + ".json")).read_text()) for k in local
        },
        pilot=splits["reserved"][:8] + splits["repair"],
        extension=splits["reserved"][8:16],
    )
    dump(root / "lock.json", plan)
    print(tags, fmt, sha(root / "lock.json"))


def test(stage):
    root = Path(sys.argv[1])
    plan = json.loads((root / "lock.json").read_text())
    require(
        all(sha(Path("pyv2") / k) == v for k, v in plan["code"].items()),
        "frozen source",
    )
    if stage == "K2":
        require(expand(root), "stopping rule")
    env = setup(stage)
    root, path, db, split, m, t, w, guard, end = env
    keys = plan["pilot" if stage == "K" else "extension"]
    require(
        json.loads((path / "manifest.json").read_text())["files"] == plan["model"],
        "model changed",
    )
    for k in keys:
        ref = grade(db[k], db[k]["canonical_solution"])
        require(ref["normalized"] == "pass", f"canonical {k}: {ref}")
    tags = plan["tags"]
    for j, k in enumerate(keys):
        hashes = set()
        for tag in tags[j % len(tags) :] + tags[: j % len(tags)]:
            if tag == "historical":
                generate(env, k, "body", tag, m.make_cache)
                continue
            if tag in plan["adapters"]:
                folder = checkpoints(root)[tag]
                require(
                    sha(folder / (tag + ".safetensors"))
                    == plan["adapters"][tag]["sha"],
                    "adapter changed",
                )
                row = evaluate(env, plan["style"], folder, tag, [k])[0]
            else:
                row = generate(env, k, plan["style"], tag)
            hashes.add(row["input_hash"])
            require(len(hashes) == 1, "mismatched prompts")
    end()


def expand(root):
    data = grouped(read(root / "K/rows.jsonl"))
    base = passes(data["native"])
    floor = max(len(base), len(passes(data["rand42"]))) + 2
    return any(
        len(passes(rr)) >= floor and len(base - passes(rr)) <= 1
        for tag, rr in data.items()
        if tag not in ["native", "rand42", "historical"]
    )


if __name__ == "__main__":
    stage = sys.argv.pop(2)
    if stage == "V":
        validation()
    elif stage == "lock":
        lock(Path(sys.argv[1]))
    elif stage in ("K", "K2"):
        test(stage)
    else:
        raise ValueError(stage)
