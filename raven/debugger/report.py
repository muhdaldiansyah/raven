"""Indonesian pilot report with explicit denominators and direction counts."""


def markdown(report, result):
    groups = report["groups"]
    lines = [
        "# E1 · Bahasa dan kode tiket",
        "",
        f"Run `{report['run_id']}` memakai Qwen3.5 lokal melalui MLX dengan pemrosesan satu token per langkah. Batas jawaban {report['max_tokens']} token.",
        "",
        f"Sebanyak **{result['baseline_pass']}/{result['baseline_total']} baseline** lolos. Seluruh {result['checks']} kontrol penerima dan donor penuh cocok persis dengan baseline. Ada {len(result['details'])} keluaran cabang, termasuk kontrol.",
        "",
        f"Total waktu pengujian kelompok {sum(g['seconds'] for g in groups):.1f} detik. Puncak alokasi MLX {max(g['peak_bytes'] for g in groups) / 2**30:.2f} GiB.",
        "",
        "Tiga digit menunjukkan sumber KV, S dan C secara berurutan. Angka 1 memilih donor. Kolom bahasa dan kode menghitung keluaran yang mengikuti donor saat target berbeda. Tanda — berarti target sama atau data tidak tersedia. Kolom selektif mensyaratkan atribut lain tetap benar untuk penerima.",
        "",
    ]
    for mode, title in (
        ("language", "Bahasa saja"),
        ("code", "Kode saja"),
        ("combined", "Bahasa dan kode"),
    ):
        data = result["modes"][mode]
        lines.extend(
            [
                f"## {title}",
                "",
                f"{data['eligible_pairs']}/8 pasangan memiliki dua baseline valid. Setiap pasangan diuji dua arah.",
                "",
                "| KV S C | Bahasa donor | Kode donor | Hanya bahasa berpindah | Hanya kode berpindah | Invalid |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for mask, row in data["masks"].items():
            n = row["n"]

            def frac(k, x, n=n, mode=mode):
                return f"{x}/{n}" if n and mode in (k, "combined") else "—"

            parts = [
                mask,
                frac("language", row["language"].get("donor", 0)),
                frac("code", row["code"].get("donor", 0)),
                frac("language", row["selective_s"]),
                frac("code", row["selective_kv"]),
                str(row["language"].get("invalid", 0)),
            ]
            lines.append("| " + " | ".join(parts) + " |")
        lines.append("")
        for key, contrast in data["vs_c"].items():
            if contrast:
                name = "Bahasa (010 − 001)" if key == "language" else "Kode (100 − 001)"
                lo, hi = contrast["bootstrap95"]
                lines.append(
                    f"- {name} sebesar {contrast['mean'] * 100:+.1f} poin persentase. Interval bootstrap 95% [{lo * 100:.1f}, {hi * 100:.1f}]."
                )
        lines.append("")
    lines.extend(
        [
            "## Batas interpretasi",
            "",
            "Satu templat dengan delapan kelompok nama menguji alat pada data sintetis. Interval memakai 5.000 sampel ulang kelompok dan mempertahankan kedua arah bersama. Interval dapat menyempit menjadi satu titik jika semua kelompok sama. Ketidakpastian pada templat baru tetap belum terukur.",
            "",
            "Bahasa dinilai dengan penanda kata dan kode dengan kecocokan persis. Jawaban kosong, terpotong, ambigu, menyebut nama pengalih, atau memuat jumlah kode yang salah masuk kategori invalid. Keluaran invalid dari pasangan yang memenuhi syarat tetap masuk penyebut.",
            "",
            "## Pemeriksaan baseline",
            "",
            "| Kelompok | Nama | Posisi target | Valid |",
            "|---|---|---:|---:|",
        ]
    )
    for g in groups:
        item = g["inputs"][0]
        valid = sum(x["valid"] for x in result["baselines"] if x["group"] == g["id"])
        pos = (
            1
            if item["prompt"].index(item["name"]) < item["prompt"].index(item["other"])
            else 2
        )
        lines.append(f"| {g['id']} | {item['name']} | {pos} | {valid}/4 |")
    return "\n".join(lines) + "\n"
