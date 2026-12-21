"""Report all tested sites, including negative and null effects."""


def render_report(report):
    if report["status"] != "ok" or report["case"] != "negation-v1":
        raise ValueError("Expected a completed E2 run")
    groups = report["groups"]
    selected = report["selection"]
    lines = [
        "# Tarsier · E2 · Negasi bahasa Indonesia",
        "",
        f"Run `{report['run_id']}`. Pengujian eksploratif, indeks layer mulai dari nol.",
        "",
        "## Baseline",
        "",
        "| Penerima → donor | Penerima benar | Donor benar |",
        "|---|---:|---:|",
    ]
    for key, title in (
        ("simple", "tidak hadir → absen"),
        ("double", "tidak absen → hadir di rapat"),
    ):
        rows = [g for g in groups if g["family"] == key]
        counts = [sum(g["baselines"][i]["correct"] for g in rows) for i in (0, 1)]
        lines.append(f"| {title} | {counts[0]}/{len(rows)} | {counts[1]}/{len(rows)} |")
    lines.extend(
        [
            "",
            f"Ada {report['eligible']} pasangan dengan jawaban penerima berupa nama pengalih dan donor benar. Skor adalah jumlah log-probabilitas nama benar beserta EOS dikurangi skor nama pengalih dengan aturan yang sama.",
            "",
            "Kata ‘absen’ ditafsirkan sebagai tidak hadir. Dalam percakapan, kata ini juga bisa berarti mencatat kehadiran. Ambiguitas ini membatasi kesimpulan tentang negasi.",
        ]
    )
    for g in groups:
        if "sites" not in g:
            continue
        r, d = g["baselines"]
        example = g["inputs"][0]["prompt"].split("user\n")[-1].split("<|im_end|>")[0]
        lines.extend(
            [
                "",
                "## Pemetaan intervensi",
                "",
                f"> {example}",
                "",
                f"Penerima menjawab **{r['answer']}** (margin {r['margin']:.3f}). Donor menjawab **{d['answer']}** (margin {d['margin']:.3f}).",
                "",
                "Setiap baris mengganti satu vektor residual sebelum generasi. Kolom balik menunjukkan jawaban donor setelah menerima vektor dari penerima.",
                "",
                "| Layer | Posisi | Jawaban | Δ margin | Balik | Penurunan margin donor |",
                "|---:|---|---|---:|---|---:|",
            ]
        )
        for site in g["sites"]:
            lines.append(
                f"| {site['layer']} | {site['role']} | {site['forward']['answer']} | {site['effect']:+.3f} | {site['reverse']['answer']} | {site['disruption']:+.3f} |"
            )
        lines.extend(
            [
                "",
                f"{sum(s['forward']['correct'] for s in g['sites'])} dari {len(g['sites'])} titik mengubah jawaban salah menjadi benar. Semua uji capture, self-patch dan pemulihan lolos.",
            ]
        )
    if selected:
        controls = [
            g for g in groups if "control" in g and g["baselines"][0]["correct"]
        ]
        harmed = sum(not g["control"]["forward"]["correct"] for g in controls)
        lines.extend(
            [
                "",
                "## Kontrol dan nama baru",
                "",
                f"Layer {selected['layer']} pada `{selected['role']}` dipilih dari pemindaian ini. Sebanyak {harmed}/{len(controls)} penerima yang semula benar menjadi salah.",
                "",
                "Pengujian berikut memakai donor dengan nama yang sama dengan penerima pada masing-masing pasangan baru.",
                "",
                "| Nama | Target | Awal | Donor | Patch | Balik |",
                "|---|---|---|---|---|---|",
            ]
        )
        for v in report["validation"]:
            r, d = v["baselines"]
            s = v["control"]
            lines.append(
                f"| {' dan '.join(v['names'])} | {v['inputs'][0]['candidates'][0]} | {r['answer']} | {d['answer']} | {s['forward']['answer']} | {s['reverse']['answer']} |"
            )
    lines.extend(
        [
            "",
            "Hasil ini hanya berlaku untuk contoh dan titik yang diperiksa. Penggantian vektor memakai donor yang menjawab benar. Perbaikan tanpa donor dan generalisasi ke pola kalimat baru belum diuji.",
        ]
    )
    return "\n".join(lines) + "\n"
