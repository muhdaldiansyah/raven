"""Aggregate original and follow-up runs without inference."""

import argparse
import json
from pathlib import Path

from .m6 import correct


def ratio(rows, fn):
    return f"{sum(bool(fn(r)) for r in rows)}/{len(rows)}" if rows else "—"


def score(rows, key, form=None):
    return ratio(
        [x for x in rows if x["task"] == key and (form is None or x["form"] == form)],
        lambda x: x["correct"],
    )


def render(main, receiver, follow):
    for run, case in zip(
        (main, receiver, follow),
        ("m6-v1", "receiver-v1", "m6-controls-v1"),
        strict=True,
    ):
        if (
            run["case"] != case
            or run["status"] != "ok"
            or run["files"] != main["files"]
            or run["backend"] != main["backend"]
        ):
            raise ValueError("Expected completed runs on the same model and backend")
    if main["max_tokens"] != follow["max_tokens"]:
        raise ValueError("Output budgets differ")
    e3, e4, e5 = main["e3"], main["e4"], main["e5"]
    controls = follow["controls"]
    original, *new = receiver["groups"]
    if (len(e3), len(e4), len(e5), len(controls), len(new)) != (64, 16, 56, 72, 8):
        raise ValueError("Incomplete M6 inputs")
    lines = [
        "# Tarsier M6 · Pengujian eksploratif",
        "",
        f"Qwen3.5-4B MLX 4-bit. Jawaban greedy, thinking nonaktif. Batas {main['max_tokens']} token untuk E3–E5 dan {receiver['max_tokens']} token untuk uji negasi. Jawaban terpotong tetap masuk penyebut.",
        "",
        "## Negasi · Uji layer 14 dan 18",
        "",
        "Pada soal Tina/Budi, vektor donor layer 14 mengganti vektor di titik akhir klausa. Untuk memeriksa peran layer 18, aktivasi di posisi tertentu dikembalikan ke nilai penerima sambil mempertahankan patch layer 14.",
        "",
        "| Kondisi | Jawaban | Margin Budi terhadap Tina |",
        "|---|---|---:|",
    ]
    for name, row in [
        ("Awal", original["base"]),
        ("Donor", original["donor"]),
        ("Layer 14", original["sender"]),
        (
            "Layer 14 + kembalikan akhir klausa di 18",
            original["receivers"]["clause_end"]["blocked"],
        ),
        (
            "Layer 14 + kembalikan akhir pertanyaan di 18",
            original["receivers"]["question_end"]["blocked"],
        ),
    ]:
        lines.append(f"| {name} | {row['answer']} | {row['margin']:+.3f} |")
    valid = [
        g
        for g in new
        if not g["base"]["correct"]
        and g["donor"]["correct"]
        and g["base"]["stop"] == "eos"
        and g["base"]["answer"] == g["inputs"][0]["candidates"][1]
    ]
    good = [g for g in new if g["base"]["correct"]]
    lines.extend(
        [
            "",
            "### Dua templat baru",
            "",
            "| Konteks | Target | Awal | Donor | Layer 14 | Kembalikan klausa di 18 | Kembalikan pertanyaan di 18 |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for g in new:
        title = "Diskusi" if g["template"] == "discussion" else "Kelas"
        lines.append(
            f"| {title} | {g['inputs'][0]['candidates'][0]} | {g['base']['answer']} | {g['donor']['answer']} | {g['sender']['answer']} | {g['receivers']['clause_end']['blocked']['answer']} | {g['receivers']['question_end']['blocked']['answer']} |"
        )
    lines.extend(
        [
            "",
            f"Awal benar {ratio(new, lambda g: g['base']['correct'])}. Sesudah patch {ratio(new, lambda g: g['sender']['correct'])}. Pemulihan pada kesalahan dengan donor valid {ratio(valid, lambda g: g['sender']['correct'])}. Regresi {ratio(good, lambda g: not g['sender']['correct'])}. Tanda — berarti penyebut kosong.",
            "",
            "Kontrol ini mengukur ketergantungan pada intervensi yang diuji. Jalur lain masih dapat membawa informasi. Kata ‘absen’ dipakai dengan makna tidak hadir.",
            "",
            "## E3 · Koreksi nilai",
            "",
            "| Tugas | Teks biasa | Kolom berlabel |",
            "|---|---:|---:|",
        ]
    )
    for name, task in [
        ("Nilai terkoreksi", "updated"),
        ("Entitas lain", "unchanged"),
        ("Satuan", "unit"),
        ("JSON ketat", "json"),
        ("JSON dengan petunjuk format tambahan", "schema"),
    ]:
        rows = controls if task == "schema" else e3
        lines.append(
            f"| {name} | {score(rows, task, 'raw')} | {score(rows, task, 'fields')} |"
        )
    lines.extend(
        [
            "",
            "JSON harus berisi kode entitas satu huruf, bilangan bulat, dan satuan yang sama dengan data. Instruksi awal tidak menjelaskan semua syarat tersebut. Sebutan seperti “Total A” gagal dalam penilaian persis walaupun merujuk pada entitas A. Tidak ada pemanggilan alat eksternal.",
            "",
            "## E4 · Penjumlahan",
            "",
            "| Tugas | Benar | Terpotong |",
            "|---|---:|---:|",
        ]
    )
    for name, key in [
        ("Hasil awal", "baseline"),
        ("Operand kedua", "operand"),
        ("Jumlah digit satuan", "units"),
        ("Simpanan", "carry"),
        ("Jumlah digit dengan instruksi baru", "units_short"),
        ("Simpanan dengan label 0/1", "carry_short"),
        ("Patch donor sejenis", "same"),
        ("Patch donor berbeda", "opposite"),
    ]:
        if key.endswith("_short"):
            pairs = [(r, r["target"]) for r in controls if r["task"] == key]
        elif key in ("baseline", "same", "opposite"):
            pairs = [(r[key], r["target"]) for r in e4]
        else:
            pairs = [
                (r["diagnostics"][key], r["diagnostics"][key]["target"]) for r in e4
            ]
        lines.append(
            f"| {name} | {ratio(pairs, lambda p: correct(*p))} | {ratio(pairs, lambda p: p[0]['stop'] == 'limit')} |"
        )
    copies = sum(row[k]["copied"] for row in e4 for k in ("same", "opposite"))
    lines.extend(
        [
            "",
            f"Patch seluruh residual layer 14 di akhir operand kedua menghasilkan jawaban donor pada {copies}/32 cabang. Setiap pasangan soal memiliki hasil akhir sama, sementara donor berasal dari pasangan dengan hasil berbeda. Operand pertama selalu berakhir nol untuk soal tanpa simpanan. Efek simpanan belum terisolasi.",
            "",
            "## E5 · Komposisi aturan",
            "",
            "| Tugas | Benar |",
            "|---|---:|",
        ]
    )
    for name, key in [
        ("Premis A → B", "premise_ab"),
        ("Premis B → C", "premise_bc"),
        ("Satu langkah", "one"),
        ("Dua langkah", "two"),
        ("Tiga langkah", "three"),
        ("Tiga langkah dengan fakta bantuan", "assisted"),
        ("Bukti tidak cukup", "unknown"),
        ("Bukti tidak cukup, urutan dibalik", "reversed"),
        ("Bukti tidak cukup, instruksi diperjelas", "explicit_unknown"),
        ("Tiga langkah, instruksi diperjelas", "explicit_three"),
    ]:
        lines.append(
            f"| {name} | {score(controls if key.startswith('explicit') or key == 'reversed' else e5, key)} |"
        )
    lines.extend(
        [
            "",
            "Aturan memakai asumsi dunia terbuka. Ketika informasi tidak cukup, jawaban yang dinilai benar adalah “tidak diketahui”. Perubahan urutan dan petunjuk dibuat setelah hasil awal dilihat. Seluruh pengujian ini memakai kelompok sintetis kecil dan belum mengukur efektivitas produksi.",
            "",
            "## Identitas rekaman",
            "",
        ]
    )
    for run in (main, receiver, follow):
        lines.append(f"- {run['case']} · `{run['run_id']}`")
    return "\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser()
    for key in ("study", "receiver", "controls"):
        p.add_argument(key, type=Path)
    args = p.parse_args()
    report = render(
        *(
            json.loads(path.read_text())
            for path in (args.study, args.receiver, args.controls)
        )
    )
    out = args.study.with_name("m6-report.md")
    out.write_text(report)
    print(out)
