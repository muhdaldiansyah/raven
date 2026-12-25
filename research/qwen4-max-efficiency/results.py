"""Publish finite measurements and decision labels, preserving raw run IDs."""

from pathlib import Path
import json


def dump(name, v):
    Path(name).write_text(json.dumps(v, indent=2, ensure_ascii=False) + "\n")


s = json.loads(Path("reports/sessions.json").read_text())
best = dict(
    overall="KEEP_CURRENT_CONFIGURATION",
    quality_preserving="20/20 b13368 F16 no draft",
    daily="Raven ORA_M2, filtered startup, direct prefill, 4 threads, 4 checkpoints",
    thermal_optimum=None,
    physical_minimum=None,
    minimum_wired_short="cpu",
    cached_conversation="app",
    matched_prefix="pfx",
    max_standard_warm=max(
        (
            "a1",
            "a2",
            "b",
            "b2",
            "cpu",
            "mt1",
            "mt3",
            "mt4",
            "comb",
            "s16m",
            "u1",
            "u2",
            "u3",
            "u4",
            "df",
            "eco",
            "adapt",
        ),
        key=lambda k: s[k]["warm"]["client"],
    ),
)
groups = ["la+lf", "lb+le", "lc+ld", "lqa+lqb", "lg+lh"]
best["highest_pair"] = max(groups, key=lambda k: s[k]["client"])
best["highest_session"] = max("la lb lc ld le lf lqa lg lh lqb".split(), key=lambda k: s[k]["client"])
dump("BEST_CONFIGURATIONS.json", best)
decisions = {
    "KEEP_CURRENT_CONFIGURATION": [
        "b13368",
        "20/20",
        "KV F16",
        "lazy PLE",
        "filtered prefetch",
        "direct prefill",
        "prefix reuse",
        "4 checkpoints",
        "4096",
    ],
    "RESEARCH_ONLY": [
        "MTP1",
        "MTP3",
        "KV Q8",
        "per-layer admission",
        "direct pread",
        "26/14",
        "16/24",
        "b13710",
        "larger context",
    ],
    "REJECT": [
        "MTP1 + KV Q8 for production",
        "MTP2 for promotion (count mismatch)",
        "MTP4 on short screen",
        "DFlash2 preset",
        "tested statistical prefetch",
        "512 MiB device cache preset",
        "disable checkpoints",
        "dedicated PLE LRU for this trace",
    ],
    "INCONCLUSIVE": [
        "physical total 4/6/8 GB",
        "MLX alternative",
        "manual host tier PR 33248",
        "ngram speculation",
        "universal thermal optimum",
    ],
}
data = dict(
    machine=json.loads(Path("MACHINE_PROFILE.json").read_text()),
    model="Qwen4-35B-A3B-Ora-2.6bpw",
    decisions=decisions,
    best=best,
    paired={k: s[k] for k in groups},
    sessions=s,
    files=dict(
        events="EXPERIMENTS.jsonl",
        requests="reports/metrics.json",
        agreement="reports/agreement.json",
        quality="reports/quality.txt",
    ),
    units=dict(
        rss="decimal GB",
        phys="process ledger decimal GB",
        wired="system delta decimal GB",
        io="process disk counter decimal GB",
        ttft="s",
        client="observed ID intervals/s",
        wall="received IDs per request second",
        server="llama reported decode intervals/s",
    ),
)
dump("FINAL_RESULTS.json", data)
