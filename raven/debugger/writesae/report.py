"""Deterministic descriptive summaries. No Qwen instance."""

import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from .runtime import sha, write
from .sae import overlap


def rows(r, name):
    return [json.loads(s) for s in (r / (name + ".jsonl")).read_text().splitlines()]


def median(data, key):
    return float(np.median([x[key] for x in data]))


def dense(x):
    v = np.zeros(2048)
    for i, c in x["coeff"].items():
        v[int(i)] = c
    return v


def assoc(data):
    out = {}
    for name, select in {
        "English": lambda i, x: (i in [2, 3], i in [0, 1]),
        "negation": lambda i, x: (i in [0, 2], i in [1, 3]),
        "first_name": lambda i, x: (i < 4 and x["pos"] == 0, i < 4 and x["pos"] == 1),
        "code": lambda i, x: (i in [4, 5], i < 4),
        "indent": lambda i, x: (i == 4, i == 5),
        "newline": lambda i, x: (
            i in [4, 5, 6] and "\n" in x["piece"],
            i in [4, 5, 6] and "\n" not in x["piece"],
        ),
        "format": lambda i, x: (i == 6, i in [4, 5]),
    }.items():
        diffs = []
        for split in [0, 1]:
            subset = [x for x in data if x["prompt"] // 8 == split]
            means = [
                np.mean(
                    [dense(x) for x in subset if select(x["prompt"] % 8, x)[k]], axis=0
                )
                for k in [0, 1]
            ]
            diffs.append(means[0] - means[1])
        f = int(diffs[0].argmax())
        out[name] = {"feature": f, "dev": diffs[0][f], "test": diffs[1][f]}
    return out


def tetra(data, candidates):
    out = {}
    for n in [0, 1, 4, 8]:
        group = [x for x in data if x["n"] == n]
        out[n] = {}
        for mode in ["native", "zero", "trained", "random"]:
            selected = [x for x in group if x["mode"] == mode]
            out[n][mode] = {
                k: median(selected, k)
                for k in [
                    "distance",
                    "overlap",
                    "concentration",
                    "persistence",
                    "relative",
                    "mse",
                    "kl",
                    "max_logit",
                ]
            }
        relevant = sorted({v["feature"] for v in candidates.values()})
        mats = np.stack([dense(x) for x in group]).reshape(12, 6, -1)
        d = mats[:, 2] - mats[:, 0]
        rnd = mats[:, 3:] - mats[:, :1]
        out[n]["candidate_shifts"] = {
            str(f): [float(np.mean(d[:, f])), float(np.mean(rnd[:, :, f]))]
            for f in relevant
        }
        out[n]["random_seed_distances"] = {
            str(seed): median(
                [x for x in group if x["mode"] == "random" and x["seed"] == seed],
                "distance",
            )
            for seed in (42, 43, 44)
        }
        if n == 0:
            threshold = np.max(abs(rnd), axis=1)
            gate = []
            for sign in [-1, 1]:
                hit = sign * d > threshold
                for f in np.flatnonzero(hit[:6].sum(0) >= 5):
                    gate.append(
                        [int(f), sign, int(hit[:6, f].sum()), int(hit[6:, f].sum())]
                    )
            out["gate"] = gate
            out["examples"] = [
                (x["i"], x["past"], x["distance"], x["overlap"])
                for x in group
                if x["mode"] == "trained"
            ]
    return out


def substitutions(data):
    def paired(group):
        out = {}
        for scale, kl, random in [
            ("atom", "reverse", "random"),
            ("scaled", "kl", "inactive"),
        ]:

            def values(tag, kl=kl):
                return np.array([x["conditions"][tag][kl] for x in group])

            a = values(scale)
            out[scale] = {"n": len(a), "median": float(np.median(a))}
            for tag in ["delete", random]:
                b = values(tag)
                wins = int((a < b).sum())
                n = len(a)
                p = wins / n
                z = 1.96
                mid = (p + z * z / (2 * n)) / (1 + z * z / n)
                half = (
                    z
                    * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
                    / (1 + z * z / n)
                )
                out[scale][tag] = {
                    "wins": wins,
                    "ties": int((a == b).sum()),
                    "rate": p,
                    "interval": [mid - half, mid + half],
                    "median": float(np.median(b)),
                    "delta": float(np.median(a - b)),
                }
        return out

    return dict(
        all=paired(data),
        dev=paired(data[:16]),
        evaluation=paired(data[16:]),
        **{
            key: {
                str(i): paired([x for x in data if x[key] == i])
                for i in sorted({x[key] for x in data})
            }
            for key in ["feature", "prompt"]
        },
    )


def report(r):
    result = {}
    for stage in ["probe", "capture", "intervene", "compare_s0", "substitute"]:
        manifest = json.loads((r / (stage + ".json")).read_text())
        result[stage + "_s"] = manifest["seconds"]
    for name in ["checkpoint", "validated", "train"]:
        result[name] = json.loads((r / (name + ".json")).read_text())
    data = rows(r, "features")
    cand = assoc(data)
    end = {x["prompt"]: x for x in data}
    freq = Counter(f for x in data for f in x["coeff"])
    write(r / "frequency.json", freq)
    result["capture"] = dict(
        n=len(data),
        features=len(freq),
        common=freq.most_common(8),
        candidates=cand,
        overlap={
            str(i): overlap(end[i]["coeff"], end[i + 1]["coeff"])
            for i in range(0, 16, 2)
        },
        **{
            k: median(data, k)
            for k in ["mse", "relative", "explained", "concentration", "seconds"]
        },
    )
    edits = rows(r, "edits")
    base = {x["i"]: x for x in edits if x["mode"] == "native"}
    result["edits"] = {}
    for tag in sorted({x["mode"] for x in edits}):
        group = [x for x in edits if x["mode"] == tag]
        result["edits"][tag] = dict(
            changed=sum(x["changed"] for x in group),
            correct=sum(x["correct"] for x in group),
            recover=sum(x["correct"] and not base[x["i"]]["correct"] for x in group),
            loss=sum(not x["correct"] and base[x["i"]]["correct"] for x in group),
            max_delta=max(x["max_logit"] for x in group),
            **{k: median(group, k) for k in ["kl", "perturb", "dp", "seconds"]},
        )
    result["persistence"] = [
        {
            k: x[k]
            for k in [
                "i",
                "mode",
                "n",
                "state",
                "coeff",
                "overlap",
                "kl",
                "max_logit",
                "changed",
            ]
        }
        for x in rows(r, "persistence")
    ]
    result["s0"] = tetra(rows(r, "s0"), cand)
    if (r / "mediation.json").exists():
        g = rows(r, "mediation")
        assert len(g) == 45
        result["mediation_s"] = json.loads((r / "mediation.json").read_text())[
            "seconds"
        ]
        result["mediation"] = [
            {
                k: x[k]
                for k in [
                    "i",
                    "mode",
                    "tag",
                    "strict",
                    "repaired",
                    "truncated",
                    "sequence_change",
                    "kl",
                    "norm",
                ]
            }
            for x in g
        ]
        result["mediation_rollback"] = json.loads((r / "mediation.json").read_text())[
            "rollback"
        ]
    data = rows(r, "writes")
    assert len(data) == 32 and len(edits) == 80 and len(rows(r, "s0")) == 288
    result["replay"] = {
        k: max(x[k] for x in data) for k in ["state_error", "read_error"]
    }
    subs = substitutions(data)
    write(r / "paired.json", subs)
    result["writes"] = {k: subs[k] for k in ("all", "dev", "evaluation")}
    h = rows(r, "health")
    result["health"] = {
        k: max(x[k] for x in h)
        for k in ["rss_kib", "peak", "thermal", "pressure", "swap_mib"]
    }
    result["health"]["initial_swap"] = h[0]["swap_mib"]
    result["health"]["min_free_pct"] = min(
        x["system_free_pct"] for x in rows(r, "memory") if "system_free_pct" in x
    )
    write(r / "summary.json", result)
    (r / "SHA256SUMS").write_text(
        "".join(
            f"{sha(p)}  {p.name}\n"
            for p in sorted(r.iterdir())
            if p.is_file() and p.name != "SHA256SUMS"
        )
    )


if __name__ == "__main__":
    report(Path(sys.argv[1]))
