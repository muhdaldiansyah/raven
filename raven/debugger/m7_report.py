"""Validate the locked manifest, then compute paired M7 results offline."""

import argparse
import json
from hashlib import sha256
from math import ceil
from pathlib import Path
from random import Random
from statistics import mean, median

from .m7 import ARMS, grade

LABELS = {
    "direct": "Langsung",
    "instruction": "Instruksi format",
    "structured": "Kolom + instruksi",
    "reader": "Aturan lokal",
}


def compare(data, arm, ref):
    diffs = [int(x["arms"][arm]["ok"]) - int(x["arms"][ref]["ok"]) for x in data]
    rng = Random(2718)
    samples = sorted(
        sum(rng.choices(diffs, k=len(diffs))) / len(diffs) for _ in range(5000)
    )
    return {
        "gain": mean(diffs),
        "fixed": diffs.count(1),
        "lost": diffs.count(-1),
        "both_correct": sum(
            x["arms"][arm]["ok"] and x["arms"][ref]["ok"] for x in data
        ),
        "both_wrong": sum(
            not x["arms"][arm]["ok"] and not x["arms"][ref]["ok"] for x in data
        ),
        "interval": [samples[124], samples[4874]],
    }


def stats(items, arm):
    rows = [x["arms"][arm] for x in items]
    times = sorted(r["elapsed_ms"] for r in rows)
    return {
        "passed": sum(r["ok"] for r in rows),
        "cutoffs": sum(r["stop"] == "limit" for r in rows),
        "mean_ms": mean(times),
        "p95_ms": times[ceil(0.95 * len(times)) - 1],
        "median_ms": median(times),
        "first_ms": median(r["first_ms"] for r in rows),
        "output_tokens": sum(len(r["tokens"]) for r in rows),
        "peak_mlx_bytes": max(r["peak_mlx_bytes"] for r in rows),
    }


def verify(report, lock):
    if (
        report["status"] != "ok"
        or report["case"] != "revisions-id-v1"
        or sha256(lock).hexdigest() != report["plan_sha256"]
    ):
        raise ValueError("Incomplete run or changed plan")
    plan = json.loads(lock)
    for k in ("policy", "files", "code"):
        if plan[k] != report[k]:
            raise ValueError(f"Manifest mismatch: {k}")
    if len(plan["cases"]) != 22 or report["max_tokens"] != plan["policy"]["limit"]:
        raise ValueError("Budget/count mismatch")
    for x, case, order in zip(
        report["items"], plan["cases"], plan["order"], strict=True
    ):
        if any(x[k] != v for k, v in case.items()) or list(x["arms"]) != order:
            raise ValueError("Changed item or order")
        for row in x["arms"].values():
            if grade(row, case["target"]) != row["ok"]:
                raise ValueError("Grade mismatch")
        checks = [x["replay"]]
        if case["family"] == "protected":
            checks.extend(x["arms"].values())
        if (
            not x["unchanged"]
            or not x["rollback"]
            or any(
                row[k] != x["arms"]["direct"][k]
                for row in checks
                for k in ("tokens", "answer", "stop", "input")
            )
        ):
            raise ValueError("Replay mismatch")


def summarize(report, lock):
    verify(report, lock)
    data = [x for x in report["items"] if x["family"] != "protected"]
    outside = [x for x in report["items"] if x["family"] == "protected"]
    if len(data) != 16 or len(outside) != 6:
        raise ValueError("Missing evaluation records")
    metrics = {a: stats(data, a) for a in ARMS}
    p = report["policy"]
    comparisons = {
        arm: {base: compare(data, arm, base) for base in ("direct", "instruction")}
        for arm in ("structured", "reader")
    }
    for arm in ("structured", "reader"):
        c = comparisons[arm]
        m = metrics[arm]
        c["cost_ratios"] = {
            k: m[k] / metrics["direct"][k] for k in ("mean_ms", "first_ms", "p95_ms")
        }
        c["checks"] = {
            "accuracy": c["direct"]["gain"] >= p["min_gain_direct"]
            and c["instruction"]["gain"] >= p["min_gain_simple"],
            "regressions": max(c[b]["lost"] for b in ("direct", "instruction"))
            <= p["max_regressions"],
            **{
                k: c["cost_ratios"][k] <= p[t]
                for k, t in (
                    ("mean_ms", "mean_limit"),
                    ("first_ms", "median_first_limit"),
                    ("p95_ms", "p95_limit"),
                )
            },
        }
    return {
        "metrics": metrics,
        "comparisons": comparisons,
        "outside_correct": stats(outside, "direct")["passed"],
        "scope_preserved": len(outside),
        "rollback": len(report["items"]),
        "by_family": {
            f: {
                arm: stats([x for x in data if x["family"] == f], arm)["passed"]
                for arm in ARMS
            }
            for f in ("ledger", "prose")
        },
        "run_id": report["run_id"],
        "production": False,
    }


def markdown(s):
    lines = [
        "# Tarsier M7 · Ekstraksi revisi tanpa donor",
        "",
        "Uji lokal Qwen3.5-4B MLX 4-bit. Enam belas catatan baru dibagi menjadi dua pola kalimat. Delapan pertanyaan meminta entitas yang direvisi dan delapan meminta entitas lain. Enam tugas tambahan menguji batas penerapan.",
        "",
        "## Hasil pada catatan revisi",
        "",
        "| Metode | Catatan | Prosa | Total benar | Terpotong | Token keluar | Rerata (ms) | Median awal (ms) | P95 (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, m in s["metrics"].items():
        lines.append(
            f"| {LABELS[arm]} | {s['by_family']['ledger'][arm]}/8 | {s['by_family']['prose'][arm]}/8 | {m['passed']}/16 | {m['cutoffs']} | {m['output_tokens']} | {m['mean_ms']:.3f} | {m['first_ms']:.3f} | {m['p95_ms']:.3f} |"
        )
    lines.extend(
        [
            "",
            "Semua metode mendapat informasi awal yang sama. Kontrol instruksi memperjelas format. Kandidat menyusun ulang seluruh catatan ke kolom berlabel sebelum menambahkan instruksi yang sama. Pembaca aturan mengambil baris terakhir untuk kode yang diminta dan menyusun JSON secara lokal tanpa memanggil model.",
            "",
            "Durasi mencakup persiapan input sampai jawaban tersedia setelah pemanasan. Median awal diukur hingga token pertama atau objek lengkap untuk aturan lokal. P95 adalah observasi maksimum pada 16 contoh. Batas generasi 40 token. JSON harus cocok persis sebagai objek, termasuk tipe bilangan bulat.",
            "",
            "## Perubahan berpasangan",
            "",
            "| Metode | Acuan | Salah → benar | Benar → salah | Δ poin persentase | Interval 95% |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for arm, c in s["comparisons"].items():
        for base in ("direct", "instruction"):
            x = c[base]
            lo, hi = x["interval"]
            lines.append(
                f"| {LABELS[arm]} | {LABELS[base]} | {x['fixed']} | {x['lost']} | {100 * x['gain']:+.2f} | [{100 * lo:.2f}, {100 * hi:.2f}] |"
            )
    lines.extend(
        [
            "",
            "Interval deskriptif memakai 5.000 sampel ulang kasus berpasangan. Dua pola kalimat membatasi generalisasi dan interval ini tidak disesuaikan untuk beberapa perbandingan.",
            "",
            "## Pemeriksaan sebelum penerapan",
            "",
            f"Rollback cocok {s['rollback']}/22. Pada {s['scope_preserved']}/6 tugas di luar cakupan, masukan dan token keluaran identik dengan mode langsung. Akurasi awal pada tugas tersebut {s['outside_correct']}/6.",
            "",
            "Target eksploratif mencakup peningkatan minimal 3 poin terhadap mode langsung dan 1 poin terhadap instruksi, tanpa regresi. Batas rasio waktu terhadap mode langsung adalah 1,15 untuk rerata, 1,05 untuk median awal dan 1,25 untuk P95.",
        ]
    )
    for arm, c in s["comparisons"].items():
        cost = c["cost_ratios"]
        failed = [k for k, v in c["checks"].items() if not v]
        lines.extend(
            [
                "",
                f"**{LABELS[arm]}** · Rasio rerata {cost['mean_ms']:.4f}×, median awal {cost['first_ms']:.4f}×, P95 {cost['p95_ms']:.4f}×. "
                + (
                    "Semua ambang eksploratif terpenuhi."
                    if not failed
                    else "Belum lolos pada "
                    + ", ".join(
                        {
                            "first_ms": "median waktu ke token pertama",
                            "p95_ms": "latensi P95",
                            "mean_ms": "latensi rata-rata",
                            "regressions": "regresi",
                            "accuracy": "akurasi",
                        }[key]
                        for key in failed
                    )
                    + "."
                ),
            ]
        )
    lines.extend(
        [
            "",
            "Cakupan aturan hanya dua bentuk catatan berurutan dengan satu kode huruf dan satuan ribu atau juta. Uji ini belum mencakup input bebas, replikasi independen, pengujian izin, atau runtime produksi. RAVEN tidak diubah.",
            "",
            f"Run `{s['run_id']}`.",
        ]
    )
    return "\n".join(lines) + "\n"


def save(folder):
    s = summarize(
        json.loads((folder / "run.json").read_text()),
        (folder / "plan.json").read_bytes(),
    )
    (folder / "summary.json").write_text(json.dumps(s, indent=2))
    (folder / "report.md").write_text(markdown(s))
    print(folder / "report.md")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    save(parser.parse_args().folder)
