import sys
from pathlib import Path

from .lab import dump, generate, read, setup

SUB = ["101", "115", "146"]
TAGS = [
    "published",
    "rand42",
    "rand43",
    "rand44",
    "negative",
    "shuffle",
    "early",
    "middle",
    "late",
    "head0",
    "sample42",
    "sample43",
    "sample44",
]


def rank(rows):
    def score(tag):
        group = [x for x in rows if x["tag"] == tag]
        return (
            -sum(x["normalized"] == "pass" for x in group),
            -sum(x["raw"] == "pass" for x in group),
            sum(x["tokens"] for x in group),
            tag,
        )

    return sorted({r["tag"] for r in rows}, key=score)


def style(root):
    data = read(root / "E/rows.jsonl")
    assert len(data) == 30 and (root / "E/verified.json").exists()
    return rank([r | {"tag": r["style"]} for r in data])[0]


def grid(root):
    fmt = style(root)
    baseline = [
        x for x in read(root / "E/rows.jsonl") if x["style"] == fmt and x["id"] in SUB
    ]
    return baseline + [x for x in read(root / "FG/rows.jsonl") if x["tag"] in TAGS]


def main():
    fmt = style(Path(sys.argv[1]))
    env = setup("FG")
    root, path = env[:2]
    dump(path / "plan.json", dict(style=fmt, subset=SUB, tags=TAGS, alpha_task="115"))
    for i, key in enumerate(SUB):
        ordered = TAGS[i:] + TAGS[:i]
        if key == "115":
            ordered = ordered + ["zero", "@0.0175", "@0.035", "@0.105", "@0.14"]
        for tag in ordered:
            generate(env, key, fmt, tag)
    ranking = rank(
        [
            x
            for x in grid(root)
            if x["tag"]
            in ["early", "middle", "late", "shuffle", "negative", "head0", "published"]
        ]
    )
    dump(path / "selected.json", dict(style=fmt, ranking=ranking))
    env[-1]()


if __name__ == "__main__":
    main()
