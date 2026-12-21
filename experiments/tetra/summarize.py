"""Aggregate local JSONL without exporting completions."""

import json
import statistics as stats
import argparse
from collections import Counter
from math import comb
from pathlib import Path


ROOT = Path("runs")


def rows(folder):
    return [
        json.loads(s)
        for s in (ROOT / folder / "results.jsonl").read_text().splitlines()
    ]


def compare(data, control, metric):
    pairs = {}
    for r in data:
        pairs.setdefault(r["id"], {})[r["tag"]] = r[metric] == "pass"
    group = {"gain": [], "loss": [], "both": [], "neither": []}
    for tid, c in pairs.items():
        a, b = c[control], c["trained"]
        group[["neither", "gain", "loss", "both"][2 * a + b]].append(tid)
    x, y = len(group["gain"]), len(group["loss"])
    p = min(1, 2 * sum(comb(x + y, k) for k in range(min(x, y) + 1)) / 2 ** (x + y))
    return dict(**group, paired_p=p)


def summary(data):
    result = {}
    for tag in dict.fromkeys(r["tag"] for r in data):
        part = [r for r in data if r["tag"] == tag]
        n = len(part)

        def med(k):
            return round(stats.median(r[k] for r in part if r[k] is not None), 5)

        result[tag] = dict(
            n=n,
            strict=Counter(r["status"] for r in part),
            repair=Counter(r["repaired"] for r in part),
            pass1_pct=round(100 * sum(r["status"] == "pass" for r in part) / n, 2),
            truncated=sum(r["truncated"] for r in part),
            empty=sum(not r["completion"].strip() for r in part),
            tokens=sum(r["tokens"] for r in part),
            seconds=round(sum(r["total_s"] for r in part), 3),
            ttft_s=med("ttft_s"),
            setup_s=med("setup_s"),
            decode_tps=med("decode_tps"),
            max_mlx_mib=round(max(r["peak"] for r in part) / 2**20, 2),
            max_rss_mib=round(max(r["rss_kib"] for r in part) / 1024, 2),
        )
    if "trained" in result:
        result["pairs"] = {
            c + "_" + k: compare(data, c, k)
            for c in ("native", "random")
            for k in ("status", "repaired")
        }
    return result


def combined(stages):
    out = {}
    for stage in stages:
        folder = ROOT / stage
        assert json.loads((folder / "verified.json").read_text())["files_unchanged"]
        health = list(
            map(json.loads, (folder / "health.jsonl").read_text().splitlines())
        )
        out[stage] = {
            "max": {
                k: max(r[k] for r in health)
                for k in [
                    "rss_kib",
                    "swap_mib",
                    "thermal",
                    "pressure",
                    "active",
                    "pool",
                    "peak",
                ]
            },
            "swap_start": health[0]["swap_mib"],
        }
        if stage == "A":
            out[stage]["effects"] = [
                {
                    k: r.get(k)
                    for k in (
                        "mode",
                        "first_delta",
                        "max_delta",
                        "prompt_tokens",
                        "tokens",
                    )
                }
                for r in json.loads((folder / "controls.json").read_text())
            ]
            manifest = json.loads((folder / "manifest.json").read_text())
            out[stage]["files"] = manifest["files"]
        if stage == "profile":
            profile = json.loads((folder / "profile.json").read_text())
            out[stage]["measurements"] = {
                k: v for k, v in profile.items() if k not in ("repeats", "baseline")
            }
            out[stage]["no_checkpoint_peak"] = profile["baseline"]["peak"]
            for mode in ("native", "trained"):
                part = [r for r in profile["repeats"] if r["mode"] == mode]
                out[stage][mode] = {
                    k: stats.median(r[k] for r in part)
                    for k in (
                        "setup_s",
                        "ttft_s",
                        "total_s",
                        "decode_tps",
                        "peak",
                        "rss_kib",
                    )
                }
        if stage == "E":
            out[stage]["smoke"] = json.loads((folder / "gradient.json").read_text())
        if (folder / "results.jsonl").exists():
            data = rows(stage)
            assert len(data) == dict(B=36, expand=36, C=81, D=30)[stage]
            assert len(set((r["id"], r["tag"]) for r in data)) == len(data)
            out[stage]["overall"] = summary(data)
            if stage == "C":
                out[stage]["categories"] = {
                    cat: {
                        tag: [
                            sum(
                                r["category"] == cat
                                and r["tag"] == tag
                                and r[k] == "pass"
                                for r in data
                            )
                            for k in ("status", "repaired")
                        ]
                        for tag in ("native", "trained", "random")
                    }
                    for cat in sorted(set(r["category"] for r in data))
                }
    if "expand" in stages:
        out["pooled"] = summary(rows("B") + rows("expand"))
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("stages", nargs="+")
    args = parser.parse_args()
    ROOT = args.root
    print(json.dumps(combined(args.stages), indent=2))
