# Tahap 12 — Penalaran bebas, thinking, dan Plan-to-Code

**Penalaran bebas dengan thinking nonaktif (R) menjawab benar 15 dari 16 soal. Hasil historis Plan-to-Code (P) 12 dan thinking aktif (T) 10.** Keenam kegagalan T terjadi karena batas 4.096 token. Penalarannya sudah memuat nilai yang benar sebelum terpotong, tetapi jawaban akhir tidak pernah diberikan. P dan T tidak menyelesaikan satu pun soal yang gagal di R.

## Ringkasan

| Metrik | P · Plan-to-Code (historis) | R · Thinking nonaktif | T · Thinking aktif |
|---|---:|---:|---:|
| Jawaban benar secara semantik | 12/16 | **15/16** | 10/16 |
| Format jawaban persis | 10/16 | 15/16 | 10/16 |
| Terpotong | 3/16 (hanya rencana) | 0/16 | 6/16 |
| Benar di antara yang selesai | — | 15/16 | 10/10 |
| Prosedur sah untuk masukan asli | 11/16 | 15/16 | 10/16, sisanya tidak selesai |
| Median token keluaran | 308,5 | 581 | 2.935 |
| Total token keluaran | 4.787 | 10.297 | 48.055 |
| Total token penalaran | — | 0 | 43.340 |
| Total token masukan | tidak dicatat | 2.989 | 2.957 |
| Median latensi | 7,6 dtk | 12,2 dtk | 55,3 dtk |
| Total waktu inferensi | 119 dtk | 214 dtk | 952 dtk |
| Panggilan model per soal | 2 | 1 | 1 |

Data P berasal dari [Tahap 7](stage-7.md) (S1–S8) dan [Tahap 8](stage-8.md) (H1–H8) tanpa dijalankan ulang. Token dan latensinya adalah jumlah rencana dan kode per soal, tanpa waktu eksekusi Python. Latensi P diukur pada sesi lain, sehingga perbandingannya hanya perkiraan.

## Metode

- **Soal.** Seluruh S1–S8 dan H1–H8, disalin otomatis dari laporan asli. Kunci dihitung ulang sebelum inferensi.
- **Panggilan.** Tepat 32, tanpa pemanasan, pengulangan, atau galat. Setiap panggilan berisi satu pesan pengguna tanpa pesan sistem. Urutan R dan T bergantian per soal.
- **Konfigurasi.** Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, suhu 0, seed 271828, maksimum 4.096 token. Hanya `enable_thinking` yang berbeda.
- **Pembekuan.** Prompt, kunci, dan aturan penilaian dibekukan sebelum inferensi. Hash-nya tercatat pada baris pertama [raw.jsonl](stage-12/raw.jsonl).

Instruksi untuk kedua kondisi, diikuti satu baris kosong dan soal asli:

```text
Solve the following problem. Reason freely, using as much space as you need, before you answer.
If the problem asks for only the answer, that applies to the final line, not to your reasoning.
Finish with the final answer alone on the last line, in this form:
ANSWER: your final answer
```

### Verifikasi mode thinking

| Bukti | R | T |
|---|---|---|
| `enable_thinking` pada permintaan aktual | `false` | `true` |
| Panjang prompt ter-render, soal yang sama | selalu 2 token lebih panjang | sesuai pembuka `<think>` terbuka |
| `reasoning_content` pada aliran respons | 0/16 | 16/16 |
| `reasoning_tokens` dari runtime | tidak ada | 889–4.096 |
| Log server | 16 × `thinking: off` | 16 × `thinking: on` |

Selisih 2 token cocok dengan templat model, yang menutup blok thinking kosong ketika mode nonaktif. Thinking terverifikasi aktif pada seluruh panggilan T.

### Penilaian

- **Semantik.** Nilai pada baris `ANSWER:` terakhir sama dengan kunci. Akhiran `.0`, pemisah ribuan, dan satuan tidak memengaruhi nilai. Aturan ini juga diterapkan pada keluaran program P. Respons tanpa baris jawaban dinilai gagal, meski penalarannya memuat nilai yang benar.
- **Format.** Teks jawaban identik dengan kunci setelah penanda Markdown dibersihkan. Skrip mencatat kepatuhan baris terakhir (`last_line_ok`) secara terpisah, bukan sebagai syarat skor ini. Pemeriksaan ulang yang mewajibkan baris terakhir persis `ANSWER: <kunci>` memberi skor sama, yaitu R 15/16 dan T 10/16. Eksperimen berikutnya perlu menetapkan definisi ketat ini sejak awal.
- **Prosedur.** Dinilai manual oleh Claude Opus 5.6, tanpa penyamaran kondisi atau penilai kedua. Skor ini lebih lemah daripada dua skor otomatis di atas.

## Perbandingan per kasus

| ID | Kunci | P | R | T | Token R | Token T |
|---|---:|---|---|---|---:|---:|
| S1 | 140 | 125 ✗ | 140 ✓ | terpotong ✗ | 1.466 | 4.096 |
| S2 | 161 | 161 ✓ | 161 ✓ | terpotong ✗ | 413 | 4.096 |
| S3 | 530000 | 530000.0 ✓ | 530000 ✓ | 530000 ✓ | 468 | 3.076 |
| S4 | 520 | 520 ✓ | 520 ✓ | 520 ✓ | 623 | 2.592 |
| S5 | F,D,A | F,D,A ✓ | F,D,A ✓ | F,D,A ✓ | 679 | 2.212 |
| S6 | 270 | 270 ✓ | 270 ✓ | 270 ✓ | 539 | 1.619 |
| S7 | 8 | 8 ✓ | 8 ✓ | 8 ✓ | 367 | 1.623 |
| S8 | 12 | 12 ✓ | 12 ✓ | 12 ✓ | 396 | 1.216 |
| H1 | 225 | 200 ✗ | 165 ✗ | terpotong ✗ | 1.028 | 4.096 |
| H2 | 260 | 310 ✗ | 260 ✓ | 260 ✓ | 705 | 2.026 |
| H3 | 910000 | 910000.0 ✓ | 910000 ✓ | terpotong ✗ | 699 | 4.096 |
| H4 | 3300 | 3300 ✓ | 3300 ✓ | 3300 ✓ | 377 | 2.794 |
| H5 | 20 | 1.0 ✗ | 20 ✓ | 20 ✓ | 612 | 2.714 |
| H6 | 20 | 20 ✓ | 20 ✓ | terpotong ✗ | 521 | 4.096 |
| H7 | 14 | 14 ✓ | 14 ✓ | 14 ✓ | 550 | 3.607 |
| H8 | 11 | 11 ✓ | 11 ✓ | terpotong ✗ | 854 | 4.096 |

| Pasangan | Keduanya benar | Hanya yang pertama | Hanya yang kedua | Keduanya gagal |
|---|---:|---|---|---|
| R dan T | 10 | 5 (S1, S2, H3, H6, H8) | 0 | 1 (H1) |
| R dan P | 12 | 3 (S1, H2, H5) | 0 | 1 (H1) |
| T dan P | 8 | 2 (H2, H5) | 4 (S2, H3, H6, H8) | 2 (S1, H1) |

- **Dari P ke R:** tiga pemulihan (S1, H2, H5), nol regresi.
- **Dari P ke T:** dua pemulihan (H2, H5), empat regresi (S2, H3, H6, H8). Semua regresi berupa pemotongan.
- **Kemenangan unik di antara ketiganya:** R satu (S1), P nol, T nol. H2 dan H5 diselesaikan R dan T.
- **Kegagalan bersama:** H1.
- **Cakupan oracle, batas atas deskriptif:** 15/16 untuk ketiganya, sama dengan R saja. P+T mencapai 14/16. Pada soal ini P dan T tidak melengkapi R.

Uji tanda dua sisi pada pasangan yang berbeda memberi p = 0,25 untuk R–P (3 lawan 0) dan p = 0,06 untuk R–T (5 lawan 0). Arahnya konsisten, tetapi sampel ini belum memastikan selisihnya.

## Kegagalan

### H1 · R menjawab 165, kunci 225

R menghitung stok bebas awal dengan benar (160), lalu memakainya sebagai “stok fisik” dan mengurangi reservasi serta barang rusak sekali lagi.

```text
*   Stok fisik baru = $160 + 50 = 210$ unit.
*   Stok tersedia untuk pesanan baru = $210 - 60 - 20 = 130$ unit.
```

Pada langkah terakhir, perbaikan 5 unit membuat seluruh 20 unit rusak menjadi nol. Bagian verifikasi hanya mengulang angka yang sama. Model juga tidak mempertanyakan mengapa stok bebas turun dari 160 ke 130 setelah menerima barang baru. Polanya sama dengan tahap terdahulu: satu peristiwa atau kelompok dihitung dua kali.

### Enam respons T yang terpotong

Penalaran seluruh 16 respons T memuat nilai yang benar. Kemunculan pertamanya diperkirakan pada token ke-286 sampai 1.175. Ini analisis eksploratif setelah melihat hasil dan **tidak mengubah skor**. Kolom estimasi memakai proporsi karakter. Kolom tokenisasi ulang dilaporkan reviewer independen untuk enam respons terpotong, memakai tokenizer lokal Qwen, dan belum diulang oleh penulis laporan.

| ID | Nilai benar pertama, estimasi | Tokenisasi ulang reviewer | Berhenti pada | Isi setelahnya |
|---|---:|---:|---:|---|
| S1 | 884, setelah sempat menulis 155 | 848 | 4.096 | Mengulang tafsir reservasi berkali-kali |
| S2 | 593 | 586 | 4.096 | Memeriksa ulang soal dan format jawaban |
| H1 | 1.092 | 1.130 | 4.096 | Menghitung ulang 225 beberapa kali |
| H3 | 1.175 | 1.136 | 4.096 | Memeriksa diskon, bahasa, dan format angka |
| H6 | 398 | 507 | 4.096 | Mempertentangkan “Return only the integer” dengan `ANSWER:` |
| H8 | 1.017 | 1.083 | 4.096 | Mengulang jadwal dan format jawaban |

Munculnya nilai benar **tidak membuktikan** bahwa model sudah menetapkan jawaban akhir. Model masih dapat membatalkannya, seperti ketika S1 beralih dari 155 ke 140. Pada keenam respons, hasil akhir terakhir yang dinyatakan sebelum terpotong tetap benar, termasuk 225 untuk H1, soal yang gagal di R dan P. Bukti ini mendukung hipotesis bahwa T kesulitan menyelesaikan respons. Penyebabnya masih terbuka, antara lain batas token, benturan instruksi format, atau keraguan model. Batas yang lebih besar belum diuji.

## Prosedur dan ketahanan

- **P, masukan asli: 11/16.** H1, H2, H5, dan S1 salah. H8 menanam jawaban 11 tanpa perhitungan. H6 dihitung sah karena derivasinya benar, meski nilai A = 30 ditanam.
- **P, masukan berubah: 8/16** dengan rubrik ketahanan Tahap 8. H3 dan H7 lulus menurut laporan asli. Untuk soal S, penilaian ulang meluluskan enam. S1 salah, dan program S4 Tahap 7 salah untuk pemakaian di bawah 150 unit.
- **R: 15/16.** S1 sempat meragukan hasilnya sendiri, lalu memeriksa ulang dan mempertahankan 140.
- R dan T menghasilkan jawaban untuk satu masukan, bukan program yang dapat dipakai ulang. Kelebihan P ini tidak diukur oleh ketepatan jawaban.

## Keterbatasan

1. **Bukan perbandingan yang terkendali terhadap P.** P memakai prompt lain, dua panggilan, dan batas 256 token per panggilan. Rencana H3, H6, dan H8 terpotong. Selisih R–P menggabungkan pengaruh tersebut dengan ruang bernalar.
2. **Prompt ini mungkin merugikan T.** Instruksi `ANSWER:` berbenturan dengan “Return only the integer” atau “Jawab angka saja” di soal. Beberapa respons T menghabiskan token untuk mendamaikannya.
3. **Soal tidak lagi baru bagi peneliti.** S dan H sudah dianalisis sebelum instruksi Tahap 12 ditulis. Instruksinya umum, tetapi hasil ini tidak mengukur generalisasi. Pada [Tahap 11](stage-11.md), perencanaan dengan perhitungan yang mirip R hanya benar pada 2/4 soal lain.
4. **Efek langit-langit.** Dengan 15/16, kumpulan soal ini hampir tidak dapat lagi membedakan perbaikan di atas R.
5. **Satu keluaran deterministik per kondisi.** Variasi antarkeluaran tidak diketahui.
6. **Latensi.** Laptop memakai baterai (47% ke 36%) dan kecepatan turun dari sekitar 68 menjadi 38–44 token/detik pada akhir sesi. Tidak ada peringatan termal. Runtime tetap memakai cache prompt pada panggilan kedua tiap soal walau `cache_prompt` bernilai `false`. Dampaknya paling banyak sekitar 1,4 detik per panggilan.

## Kesimpulan sementara

1. **Pada soal ini, Plan-to-Code tidak menambah ketepatan jawaban di atas penalaran bebas.** R menyelesaikan semua yang diselesaikan P, ditambah tiga soal lain, dengan 2,15 kali token keluaran. Rasio biaya total tidak diketahui karena token masukan P tidak tercatat dan kondisi pengukurannya berbeda.
2. **Sebagian besar kegagalan P di sini bukan batas kemampuan model.** S1, H2, dan H5 terselesaikan oleh model yang sama ketika boleh bernalar sambil menghitung.
3. **Thinking aktif dengan batas 4.096 token tidak layak sebagai pengganti R.** Token keluarannya 4,7 kali R dan enam jawaban tidak selesai. Kualitas penalarannya belum dapat disebut lebih buruk.
4. **Kode tetap relevan** untuk prosedur yang dipakai ulang dan data atau operasi yang lebih besar. Keduanya belum diuji di sini.
5. **Pelacakan status ganda masih menjadi kelemahan.** H1 adalah satu-satunya kegagalan R dan sejenis dengan kegagalan terdahulu.

**Untuk diskusi.** Tahap berikutnya memerlukan soal baru yang lebih sulit, dengan R sebagai baseline. [Desain konfirmasi Astra](candidate-goal-relevance.md) tersimpan sebagai kandidat. Tahap 13 belum disetujui.

## Review independen

Review read-only yang disampaikan Aldi pada 22 Desember 2026 menyatakan hasil utama valid. Hash, konfigurasi 32 permintaan, skor, token keluaran, median latensi, statistik berpasangan, dan cakupan oracle cocok. Tidak ada temuan kritis.

| Tingkat | Catatan | Tindak lanjut |
|---|---|---|
| Sedang | Nilai benar yang muncul belum berarti keputusan akhir | Interpretasi T diperlunak menjadi hipotesis |
| Sedang | Definisi format persis kurang ketat | Definisi diperjelas. Skor dengan aturan ketat tidak berubah |
| Rendah | Perbandingan biaya dengan P terbatas | Rasio dibatasi pada token keluaran |

Skrip, data mentah, dan skor tidak diubah agar tetap cocok dengan hash yang dibekukan.

## Berkas

| Berkas | Isi |
|---|---|
| [protocol.json](stage-12/protocol.json) | 32 prompt persis, urutan, dan parameter |
| [keys.json](stage-12/keys.json) | Kunci dan keluaran historis P |
| [raw.jsonl](stage-12/raw.jsonl) | Permintaan aktual, penalaran, respons, pemakaian token, dan kondisi mesin |
| [scores.json](stage-12/scores.json) | Skor otomatis per kasus |
| [experiment.py](stage-12/experiment.py) | Pembekuan, pemeriksaan, inferensi, dan penilaian |

Penilaian otomatis dapat diulang tanpa inferensi:

```bash
python3 -B docs/research/understanding-vs-execution-v1/stage-12/experiment.py score
```
