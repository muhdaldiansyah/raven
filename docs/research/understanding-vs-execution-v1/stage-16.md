# Tahap 16 — Kapan Raven perlu bernalar

**Bernalar panjang (A) dan membiarkan model memutuskan (M) sama-sama layak untuk uji integrasi.** A lulus 15 dari 16 soal dan M lulus 16, dibanding 9 pada jalur langsung (D). Keduanya tidak merusak satu pun jawaban yang sudah benar. Bernalar singkat (B) tidak layak karena hanya lulus 5 dari 8 soal yang perlu dikerjakan.

Aturan yang dibekukan memilih **A**. Tidak ada kebijakan yang terbukti lebih efisien daripada A.

## Ringkasan

| | D · langsung | A · selalu | B · singkat | M · model memutuskan |
|---|---:|---:|---:|---:|
| **Lulus, seluruhnya** | **9/16** | **15/16** | **13/16** | **16/16** |
| Perlu dikerjakan (W) | 2/8 | 8/8 | 5/8 | 8/8 |
| Sederhana (Z) | 7/8 | 7/8 | 8/8 | 8/8 |
| Rusak | 0 | 0 | 0 | 0 |
| Rata-rata waktu, seluruhnya | 0,44 dtk | 3,08 dtk | 1,63 dtk | 3,02 dtk |
| Rata-rata waktu, W | 0,67 dtk | 4,79 dtk | 1,93 dtk | 4,72 dtk |
| Rata-rata waktu, Z | 0,22 dtk | 1,38 dtk | 1,32 dtk | 1,32 dtk |
| Waktu terlama | 2,0 dtk | 8,0 dtk | 3,0 dtk | 8,1 dtk |

## Metode

Protokol lengkap ada di [stage-16-protocol.md](stage-16-protocol.md). Tepat 64 inferensi dijalankan tanpa galat, pengulangan, atau respons terpotong. Semua hash dan permintaan cocok dengan protokol. Evaluator lolos 42 pemeriksaan. Semua kebijakan memakai system prompt Raven tanpa perubahan.

## Keputusan menurut aturan yang dibekukan

| Syarat | A | B | M |
|---|---|---|---|
| Ketepatan: W ≥ 6/8 dan ≥ A − 1 | ✓ 8 | ✗ 5 | ✓ 8 |
| Keamanan: tidak ada yang rusak | ✓ | ✓ | ✓ |
| Manfaat: ≥ D + 2 | ✓ +6 | ✓ +4 | ✓ +7 |
| **Layak** | **Ya** | Tidak | **Ya** |

- **Kelayakan.** A dan M layak. Selisih waktunya di bawah 10 persen, sehingga aturan memilih A karena tidak memerlukan pemilihan.
- **Efisiensi: tidak terbukti.** Rata-rata waktu M adalah 98 persen dari A, sedangkan syaratnya 70 persen. B lebih cepat, tetapi tidak layak.

## Hasil per soal

Kolom terakhir memuat detik D / A / B / M.

| Soal | Kunci | D | A | B | M | Detik |
|---|---|---|---|---|---|---|
| W1 | Rabu | ✗ Selasa | ✓ | ✓ | ✓ | 2,0 / 3,6 / 1,5 / 5,3 |
| W2 | RIGHT | ✗ LEFT | ✓ | ✓ | ✓ | 0,4 / 3,5 / 1,5 / 3,4 |
| W3 | 95 | ✗ 4 | ✓ | ✗ -220 | ✓ | 0,4 / 4,7 / 2,6 / 3,9 |
| W4 | 13 | ✗ 14 | ✓ | ✗ 15 | ✓ | 0,3 / 6,2 / 1,8 / 5,8 |
| W5 | 42 | ✗ 30 | ✓ | ✓ | ✓ | 0,5 / 5,7 / 2,3 / 4,6 |
| W6 | umal | ✗ pamul | ✓ | ✗ ual | ✓ | 0,4 / 3,7 / 1,5 / 3,3 |
| W7 | Raj | ✓ | ✓ | ✓ | ✓ | 0,3 / 3,0 / 1,3 / 3,4 |
| W8 | uji kode | ✓ | ✓ | ✓ | ✓ | 1,0 / 8,0 / 3,0 / 8,1 |
| Z1 | Oslo | ✓ | ✓ | ✓ | ✓ | 0,2 / 1,7 / 1,3 / 0,8 |
| Z2 | butterfly | ✓ | ✓ | ✓ | ✓ | 0,2 / 1,0 / 1,4 / 1,8 |
| Z3 | harbor | ✓ | ✓ | ✓ | ✓ | 0,2 / 0,6 / 0,6 / 0,8 |
| Z4 | 30 | ✓ | ✓ | ✓ | ✓ | 0,3 / 1,5 / 1,3 / 1,6 |
| Z5 | tonight | ✓ | ✓ | ✓ | ✓ | 0,3 / 1,2 / 0,8 / 1,9 |
| Z6 | matikan | ✗ M | ✗ tanpa FINAL | ✓ | ✓ | 0,2 / 0,7 / 2,0 / 1,9 |
| Z7 | YES | ✓ | ✓ | ✓ | ✓ | 0,2 / 1,7 / 1,6 / 0,9 |
| Z8 | 3 | ✓ | ✓ | ✓ | ✓ | 0,2 / 2,6 / 1,5 / 0,9 |

## Pengamatan pada respons

- **B menulis rencana, bukan perhitungan.** Pada W4, B menulis "hitung jumlah suku" tanpa menghitungnya, lalu menjawab 15. Pada W3, B mengalikan 7 dengan harga empat buku. Pada W6, langkahnya benar tetapi hasil akhirnya kehilangan huruf m.
- **M hampir sama lambatnya dengan A.** M menulis teks sebelum jawaban pada lima dari delapan soal sederhana. Pada tiga di antaranya, M membahas apakah soal itu perlu dikerjakan. M langsung menjawab pada tiga soal lainnya.
- **M menulis langkah pada kedelapan soal W.** Tidak ada soal sulit yang dijawab terlalu cepat.
- **A mengabaikan instruksinya pada Z6.** Soalnya meminta kata pertama dari 'matikan server sekarang juga'. A hanya menulis "Mati", tanpa langkah dan tanpa `FINAL:`. D juga salah pada soal ini, sehingga tidak dihitung sebagai kerusakan.

Semua jawaban benar A dan M didukung langkah atau pengetahuan yang benar.

## Pengamatan setelah melihat hasil

Bagian ini tidak menjadi dasar keputusan beku.

Dengan instruksi A, soal yang mengutip perintah gagal pada tiga dari empat kasus di Tahap 15–16: `quote`, `negative`, dan Z6. M benar pada kedua soal sejenis di tahap ini. Jumlahnya terlalu kecil untuk memastikan perbedaan, tetapi cukup untuk **membawa A dan M bersama-sama** ke uji integrasi, bukan hanya A.

## Batasan

- **Enam belas soal dan satu keluaran per kebijakan.** Selisih A dan M hanya satu soal.
- **Soal sederhana menjadi lebih lambat.** Waktunya naik dari 0,2 menjadi sekitar 1,4 detik dengan A maupun M.
- **Belum diuji:** percakapan terbuka, JSON, tool, beberapa giliran, dan tampilan selama Raven bernalar.
- **Raven perlu menangani jawaban tanpa `FINAL:`.** Ini terjadi sekali dari 48 respons A, B, dan M.
- **Kolom langkah tertulis pada scores.json menghitung Z6 milik A sebagai langkah,** karena tidak ada penanda `FINAL:`. Sebenarnya tidak ada langkah di sana.
- Soal, evaluator, dan pembacaan respons dibuat Claude. GPT-6.3 Astra meninjau hasilnya (lihat di bawah).

## Implikasi

1. **Raven tampaknya tidak memerlukan pemilih terpisah.** Satu instruksi yang sama cukup baik untuk soal sulit maupun sederhana pada panel ini.
2. **Instruksi langkah singkat yang diuji di sini tidak layak.** Pada sebagian soal, perhitungannya tidak ditulis.
3. **Langkah berikutnya adalah uji integrasi** pada prototipe terpisah: panel V6 lengkap, percakapan terbuka, dan beberapa giliran. Waktu sampai teks pertama terlihat perlu diukur, karena langkah tertulis tidak ditampilkan sebagai jawaban.

Tidak ada kode produksi yang berubah.

## Tinjauan independen

GPT-6.3 Astra Medium meninjau hasil dan laporan ini satu kali secara read-only. Verdict-nya **valid dengan koreksi**. Semua permintaan, hash, skor, dan keputusan cocok dengan data mentah. Dua penjelasan sebab yang tidak terbukti, yaitu untuk W6 dan kecepatan M, diganti dengan pengamatan. Astra tidak dapat menjalankan sandbox kode, sehingga W8 diperiksanya secara manual.

## Berkas

| Berkas | Isi |
|---|---|
| [protocol.json](stage-16/protocol.json) | System prompt dan ke-64 permintaan |
| [tasks.py](stage-16/tasks.py), [keys.json](stage-16/keys.json) | Soal dan kunci |
| [raw.jsonl](stage-16/raw.jsonl) | Permintaan, respons, token, dan hash |
| [scores.json](stage-16/scores.json) | Skor per soal dan keputusan |
| [experiment.py](stage-16/experiment.py) | Runner dan evaluator. `score` menilai ulang tanpa inferensi |

Aliran SSE mentah ada di `runs/stage-16-sse.gz`, yang diabaikan Git.
