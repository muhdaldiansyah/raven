"""Aggregate by paired task ID. Do not pool candidate draws as new tasks."""

import ast
import math
import statistics as st
from collections import Counter
from itertools import combinations

import numpy as np

from .data import tasks
from .evaluator import prepare
from .lab import read
from .sensitivity import grid


def grouped(data, by="tag"):
    return {
        tag: [x for x in data if x[by] == tag] for tag in sorted({x[by] for x in data})
    }


def passes(r, key="normalized"):
    return {x["id"] for x in r if x[key] == "pass"}


def metric(rows):
    n = len(rows)
    sec = sum(x["seconds"] for x in rows)

    def med(k):
        return round(st.median(x[k] for x in rows), 5)

    cnt = len(passes(rows))
    oksecs = [x["seconds"] for x in rows if x["normalized"] == "pass"]
    return dict(
        n=n,
        raw=len(passes(rows, "raw")),
        passed=cnt,
        pass1=cnt / n,
        solved=sorted(passes(rows)),
        seconds=round(sec, 3),
        correct_min=60 * cnt / sec,
        median_success_s=st.median(oksecs) if oksecs else None,
        median_s=med("seconds"),
        mean_tokens=st.mean(x["tokens"] for x in rows),
        median_tokens=med("tokens"),
        total_tokens=sum(x["tokens"] for x in rows),
        median_ttft=med("ttft"),
        median_tps=med("tps"),
        peak_mib=max(x["peak"] for x in rows) / 2**20,
        rss_mib=max(x["rss_kib"] for x in rows) / 1024,
        truncated=sum(x["truncated"] for x in rows),
        status=Counter(x["normalized"] for x in rows),
    )


def paired(data, base):
    assert sorted(x["id"] for x in data) == sorted(x["id"] for x in base)
    ids = sorted(x["id"] for x in base)
    a, b = passes(base), passes(data)
    gain, loss = b - a, a - b
    n = len(gain) + len(loss)
    d = np.array([int(i in b) - int(i in a) for i in ids])
    ci = np.percentile(
        np.random.default_rng(42).choice(d, (10000, len(ids))).mean(1), [2.5, 97.5]
    )
    return dict(
        gain=sorted(gain),
        loss=sorted(loss),
        both=sorted(a & b),
        neither=sorted(set(ids) - a - b),
        delta=d.mean(),
        ci=ci.tolist(),
        exact=min(
            1.0,
            2
            * sum(math.comb(n, i) for i in range(min(len(gain), len(loss)) + 1))
            / 2**n,
        ),
    )


def summarize(data, by="tag", control="native"):
    groups = grouped(data, by)
    return {key: metric(r) | paired(r, groups[control]) for key, r in groups.items()}


def signature(p, text):
    status, code = prepare(p, text, True)
    if status != "ok":
        return ""
    tree = ast.parse(code)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.FunctionDef)
            and ast.get_docstring(node)
            and len(node.body) > 1
        ):
            node.body = node.body[1:]
    return ast.dump(tree)


def multi(data):
    db, _ = tasks()
    groups = grouped(data)
    plans = dict(
        sampling=["sample42", "sample43", "sample44"],
        random=["rand42", "rand43", "rand44"],
        layers=["early", "middle", "late"],
        mixed=["native", "published", "early"],
    )
    out = {}
    for name, tags in plans.items():
        selected = [x for x in data if x["tag"] in tags]
        solved = [passes(groups[k]) for k in tags]
        each = {}
        for key, rr in grouped(selected, "id").items():
            good = [r for r in rr if r["normalized"] == "pass"]
            each[key] = dict(
                correct=len(good),
                ast_variants=len({signature(db[key], x["completion"]) for x in good}),
                tokens=sum(x["tokens"] for x in rr),
                seconds=sum(x["seconds"] for x in rr),
            )
        out[name] = dict(
            tasks=each,
            oracle=sorted(set.union(*solved)),
            added=sorted(set.union(*solved) - passes(groups["native"])),
            overlap=[len(a & b) for a, b in combinations(solved, 2)],
            tags=tags,
            hits_per_min=sum(x["normalized"] == "pass" for x in selected)
            * 60
            / sum(x["seconds"] for x in selected),
        )
    for budget in ["tokens", "seconds"]:
        for name, tags in plans.items():
            covered = []
            for i in out[name]["tasks"]:
                cap = min(v["tasks"][i][budget] for v in out.values())
                spent = 0
                for tag in tags:
                    x = next(x for x in groups[tag] if x["id"] == i)
                    spent += x[budget]
                    if spent > cap + 1e-7:
                        break
                    if x["normalized"] == "pass":
                        covered.append(i)
                        break
            out[name]["oracle_at_common_" + budget] = covered
    return out


def sensitivity(root):
    rows = grid(root)
    prior = grouped(rows)["native"]
    db, _ = tasks()
    s = summarize(rows)
    for k, group in grouped(rows).items():
        pairs = [(x, next(b for b in prior if b["id"] == x["id"])) for x in group]
        s[k]["first_changes"] = sum(x["first"] != b["first"] for x, b in pairs)
        s[k]["ast_changes"] = sum(
            signature(db[x["id"]], x["completion"])
            != signature(db[b["id"]], b["completion"])
            for x, b in pairs
        )
        s[k]["fenced"] = sum("```" in x["completion"] for x in group)
    return dict(
        states=s,
        diversity=multi(rows),
        alpha={
            x["tag"]: x["normalized"]
            for x in read(root / "FG/rows.jsonl")
            if x["id"] == "115"
            and x["tag"]
            in ["zero", "published", "@0.0175", "@0.035", "@0.105", "@0.14"]
        },
    )
