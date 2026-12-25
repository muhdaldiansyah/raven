import json
from pathlib import Path

s = json.loads(Path("reports/sessions.json").read_text())
long_ids = ["la", "lb", "lc", "ld", "le", "lf", "lqa", "lg", "lh", "lqb"]
lines = [
    "# Pengukuran sesi kontinu",
    "",
    "Satu proses tiap baris. Setiap sesi memiliki enam permintaan berturut-turut tanpa jeda buatan. Kecepatan decode dibobot waktu interval klien. Kolom dinding termasuk prefill tetapi di luar startup. Thermal menunjukkan awal, maksimum dan akhir. Perubahan RSS dan ledger memakai median tiga sampel pertama sesudah health dan tiga sampel menjelang akhir.",
    "",
    "|ID|Spec|Durasi proses s|Awal 3|Akhir 3|Δ %|Decode|Dinding|Diterima|Δ RSS MB|Δ ledger MB|Thermal|Δ swap MiB|",
    "|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---:|",
]
for k in long_ids:
    if k not in s:
        continue
    r = s[k]
    if r.get("count") != 6:
        continue
    early, late = r["early"]["client"], r["late"]["client"]
    acc = f"{r['accepted']}/{r['draft']}" if r["draft"] else "—"
    lines.append(
        f"|{k}|{r['spec']}|{r['seconds']:.1f}|{early:.2f}|{late:.2f}|{100 * (late / early - 1):+.1f}|{r['client']:.2f}|{r['wall']:.2f}|{acc}|{r['trend_MB']['rss']:.1f}|{r['trend_MB']['footprint']:.1f}|{r['thermal']}|{r['swap_peak_delta_MiB']}|"
    )
lines.extend(
    [
        "",
        "|Pasangan|TPS decode|Δ tok/s|Δ % vs kontrol blok|TPS dinding|Usulan|Diterima|Mismatch jumlah|",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
)
for key in ("la+lf", "lb+le", "lc+ld", "lqa+lqb", "lg+lh"):
    if key not in s or "la+lf" not in s:
        continue
    b = s["lqa+lqb" if key in ("lg+lh", "lqa+lqb") else "la+lf"]["client"]
    r = s[key]
    lines.append(
        f"|{key}|{r['client']:.3f}|{r['client'] - b:+.3f}|{100 * (r['client'] / b - 1):+.2f}|{r['wall']:.3f}|{r['draft']}|{r['accepted']}|{r['mismatch']}|"
    )
lines += [
    "",
    "Enam sesi ABCCBA"
    + " berlangsung berurutan pada mesin fanless, tanpa kegagalan. Masing-masing sesi menggunakan proses baru, enam POST, tiga isi prompt dan 768 ID teramati. Durasi tiap proses 55–94 detik, total waktu proses sekitar 7,6 menit. Keadaan fair sepanjang enam sesi tidak menjamin frekuensi yang identik. Selisih kontrol 15,36 ke 11,51 tok/s pada urutan berlawanan menunjukkan variasi besar. MTP1 pada kedua penempatan kalah dari A dalam kedua arah. Besar efek dipengaruhi urutan. Kenaikan RSS dari awal memuat halaman model sesuai kebutuhan, bukan bukti kebocoran. Tidak ada hasil sesi berbagai jam atau jaminan untuk suhu ruang dan beban lain. Laju dinding tidak menyertakan hash, startup atau jeda antarproses.\n",
]
Path("SUSTAINED_PERFORMANCE.md").write_text("\n".join(lines).rstrip() + "\n")
