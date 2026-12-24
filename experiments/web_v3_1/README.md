# Raven V3.1 • Isolasi mekanisme routing

24 Desember 2026 · Apple M2 16 GiB · Qwen4-35B-A3B Ora 2,6 bpw · llama.cpp b13368 · basis 8b190f9

**Rekomendasi untuk diskusi — uji C dan D berpasangan pada holdout, dengan D sebagai kandidat akurasi dan C sebagai acuan sederhana.** D benar 39/40, C 38/40. Satu perbedaan tidak menetapkan pemenang. C membutuhkan median 2,16 detik dan D 2,83 detik. Jika hanya satu kandidat bisa diuji dengan prioritas akurasi lalu recall, pilih D. Keduanya lolos target titik pada panel yang sudah pernah dipakai. Interval kepercayaan mencakup akurasi di bawah 90%. Belum ada dasar untuk mengubah produksi.

[Protokol](protocol.md) · [Konfigurasi dan prompt](config.json) · [Hash pembekuan](freeze.sha256) · [Metrik JSON](metrics.json) · [Pasangan dan ID](paired.json) · [Tabel lengkap](tables.md#seluruh-pertanyaan)

## Apa yang terisolasi

- **A mereproduksi V3.** Keputusan, teks mentah panggilan pertama dan jumlah token masukan cocok pada 40/40 soal. Sepuluh dari 12 kegagalan berupa keluaran invalid. Dua keputusan sah yang salah adalah 7 (SEARCH untuk hitungan hari) dan 35 (LOCAL saat diminta catatan UNESCO). Akurasi 28/30 di antara keluaran sah tidak mengukur sepuluh sisanya.
- **A ke B.** Pemisahan dengan generasi bebas memperburuk hasil 47,5 poin. Ada 22 jawaban routing yang semula benar menjadi invalid dan tiga invalid pulih. Semua sembilan keputusan sah B berupa SEARCH. Dari 31 invalid, 29 mencapai batas delapan token, termasuk respons yang sejak awal sudah menyimpang dari format. Dua lainnya berhenti normal dengan Markdown pada 16 dan kode tiket pada 29. Tidak dapat memisahkan efek penghapusan instruksi menjawab, perubahan kontrak dan anggaran token. Jumlah kegagalan akibat interferensi instruksi saja tidak teridentifikasi.
- **B ke C.** Instruksi dan anggaran sama. Kesembilan keputusan sah B tetap benar. Sebanyak 29 invalid berubah menjadi benar, dua menjadi salah. Grammar menyelesaikan kepatuhan format dan memperbaiki akurasi operasional sebesar 72,5 poin. Tidak ada contoh perubahan pada pasangan dengan dua keputusan sah. Maksud keluaran invalid tidak diasumsikan. Hasil ini tidak membuktikan grammar memperbaiki kemampuan semantik internal.
- **B ke D.** Sebanyak 30 invalid menjadi benar dan satu menjadi salah. Kesembilan rute sah tetap benar. D lebih mahal dari B dengan tambahan median berpasangan 0,642 detik meski mengeluarkan 220 token runtime lebih sedikit secara total.
- **C ke D.** Hanya soal 28 berubah. Untuk hitungan pelari, C memilih SEARCH dengan empat token runtime, D memilih LOCAL. D melihat token LOCAL pada peringkat 1.509 dan SEARCH di 17.054. Dua label literal dapat dihasilkan lewat jalur token yang berbeda. Grammar membatasi kelanjutan yang sah, sedangkan D membandingkan dua token utuh. Jejak ini konsisten dengan perbedaan segmentasi, tetapi ID token internal C tidak direkam. Selisih 2,5 poin, McNemar eksak p=1. D membutuhkan 32,86 detik lebih banyak selama 40 soal dan median delta per soal +0,966 detik. Selisih dua median terpisah berbeda dari median delta berpasangan.
- **Kasus 35.** C dan D tetap melewatkan SEARCH pada soal Angkor. Tahun dapat dihafal, dan penyebutan daftar UNESCO dapat dibaca sebagai konteks atau permintaan verifikasi. Oracle tetap mewajibkan verifikasi. Ini satu-satunya kesalahan D. Pada 7 C/D memperbaiki rute A, tetapi pada 28 C merusak rute A yang benar.
- **Sepuluh invalid lama.** B memulihkan 24, 25 dan 33, tujuh tetap invalid. C dan D masing-masing memulihkan semua sepuluh tanpa kesalahan semantik pada kelompok ini. Lima awal SEARCH yang tidak bertentangan (8, 24, 25, 33, 40) dan dua label LOCAL dalam Markdown (5, 38) searah dengan C/D. Pada 17 model lama menulis kedua label, sedangkan 1 dan 15 tidak memiliki label. Tidak ada pembalikan yang terlihat pada tujuh petunjuk satu arah. Untuk tiga lainnya, perubahan maksud tidak bisa ditentukan. Analisis ini tidak menilai ulang skor historis.

## Biaya penerapan dan batas pengukuran

Satu inference per soal untuk setiap mekanisme. A sudah berisi jawaban ketika LOCAL. Pada A, median prefiks sah 2,70 detik secara keseluruhan, khusus 20 LOCAL median 2,85 detik dan tambahan median 1,19 detik hingga selesai (p95 5,45). Sisa itu mencakup separator, jawaban dan terminasi. A tidak boleh bertindak saat baru membaca prefiks karena label pertama bisa diikuti teks terlarang. Keputusan B/C juga ditentukan setelah stop dan validasi. D berhenti sesudah skor diperoleh.

Jika dipasang sebelum jalur jawaban yang ada, router terisolasi menambah satu panggilan per pertanyaan tanpa reuse. C rata-rata 2,40 detik dan D 3,22 detik untuk routing saja, masing-masing 127,825 token masukan rata-rata. Jika LOCAL membutuhkan generasi baru, diperlukan dua inference termasuk jawaban. Dibanding A pada SEARCH yang sah, panggilan keputusan sudah ada. Tidak ada pengukuran latensi pencarian atau akurasi jawaban akhir. C membutuhkan satu parameter grammar. Implementasi D memakai satu posisi dan dua skor tanpa decoding lanjutan, tetapi API mengeluarkan satu token yang diabaikan dan seluruh distribusi. Biaya transfer lokal dan parsing termasuk di waktu D. Keuntungan waktu dari akses logits langsung di proses yang sama belum diuji.

Durasi keseluruhan 544,33 detik (9 menit 4,33 detik), termasuk startup dan cleanup, di luar preflight. Ada 160 permintaan panel, tanpa retry, tanpa error dan tanpa alat model. Jumlah forward pass internal tidak tersedia. Decode A/B/C memakai metrik Raven per respons, sangat bervariasi untuk stream pendek. TTFT dan decode D tidak relevan. Di antara 534 sampel, 527 normal, tujuh peringatan dan tidak ada tekanan kritis. Puncak RSS server 3,336 GiB dan gabungan runner dengan server 3,379 GiB. Swap sistem berubah dari 883,75 ke 875,75 MiB. Selisih per arm memakai sampel pertama dan terakhir yang diselingi arm lain, tidak boleh dijumlahkan. RSS sampel tidak mencakup seluruh unified memory atau puncak sementara. Urutan seimbang mengurangi pengaruh urutan tanpa mengontrol suhu sepenuhnya.

## Validitas D dan preflight

Template Qwen4 berakhir pada penutup think. Tanpa spasi, LOCAL = 37787 dan SEARCH = 42106, masing-masing satu token dengan batas stabil. Dengan satu spasi ID berubah menjadi 41088 dan 48092. Baris baru menambah token 198. D menilai dua token tanpa spasi saja. B menerima whitespace luar, C membatasi literal. Tidak ada kandidat dengan beberapa token yang memerlukan teacher forcing. Permintaan B/C/D memiliki hash pesan dan hitungan masukan sama pada masing-masing 40 soal. Seluruh 40 respons D melaporkan nol token cache.

[Tokenisasi dan templat](tokenization.json) · [Probe teknis](technical.json) · [Probe terdahulu](probes/) · [Kode mekanisme](mechanisms.py)

Tiga rangkaian preflight sintetis terpisah dari panel, masing-masing 7, 8 dan 8 permintaan. Probe bebas menjawab KUARSA. Grammar memaksa QZX91, SEARCH, LOCAL serta pilihan biner, dengan stop normal pada anggaran akhir delapan. Pada probe pertama empat token tidak cukup. Uji top_k=1 dengan post_sampling_probs=false menghasilkan skor kandidat yang sama dengan sampling standar. Probe kontrol post_sampling_probs=true tidak menyertakan daftar skor yang diperlukan. Tidak ada skor dari kontrol yang masuk hasil. Probe 32.768 token menemukan massa di atas satu sehingga pemeriksaan menghentikan proses sebelum panel. Probe akhir memakai ukuran kosakata dari metadata GGUF, 248.320 ID unik. Satu startup tambahan terhenti saat verifikasi bobot sebelum inference ketika sandbox menolak ps. Monitor diganti dengan proc_pidinfo. Konfigurasi akhir dibekukan sebelum permintaan panel pertama.

Logit absolut sebelum normalisasi tidak diekspos server. JSONL D menyimpan reported_logp kedua token dari posisi pertama, massa, logp setelah normalisasi seluruh kosakata, probabilitas, peringkat, margin bertanda dan proporsi relatif. Massa asli 1,000024–1,001466. Pengurangan log massa mengoreksi offset bersama tanpa mengubah margin, urutan, atau rasio dua kandidat. Angka ini berdasarkan presisi keluaran server. Tidak ada token absen dan tidak ada aproksimasi dengan probabilitas nol. Distribusi penuh diperiksa di memori dan hanya statistik serta kedua kandidat disimpan.

Margin absolut di antara 39 keputusan benar memiliki minimum 0,953, median 4,786, p95 9,609 dan maksimum 9,700 nat. Satu kesalahan berada pada 3,113 nat. Kelompok di bawah 1 benar 1/1, dari 1 hingga kurang dari 3 benar 10/10, dan minimal 3 benar 28/29. Pada 35 proporsi relatif LOCAL 95,74% meskipun salah. Pada 28 proporsi relatif LOCAL 94,99% meskipun P mentah hanya sekitar 0,000000532. Margin tidak terkalibrasi dan satu kesalahan tidak memadai untuk menetapkan ambang atau korelasi andal.

## Batas dan reproduksi

Tanpa layanan eksternal, model lain atau pencarian. Sandbox macOS membatasi IP keluar ke loopback dan audit hook menolak koneksi Python di luar 127.0.0.1. Input hanya instruksi dan pertanyaan. Tidak ada indikasi kebocoran pada run ini. Tidak ada pengujian keamanan untuk input pengguna bebas. Hasil hanya berlaku untuk panel pengembangan, satu model, satu seed dan satu hari. Wilson dan McNemar bersifat deskriptif untuk panel kecil yang dipilih serta memiliki pasangan topik. Uji sekunder tidak dikoreksi untuk banyak perbandingan.

Dari root, jalankan ulang analisis arsip tanpa inference dengan `python3 -B experiments/web_v3_1/analyze.py`, lalu `python3 -B experiments/web_v3_1/verify.py`. Tabel dihasilkan oleh `python3 -B experiments/web_v3_1/tables.py`. Untuk replikasi panel terpisah gunakan `sh experiments/web_v3_1/offline.sh runner --out replica` dengan nama baru. Tanggal mengikuti router asli V3 sehingga hari lain mengubah prompt. Skrip analisis saat ini membaca arsip results. Preflight menulis berkas bukti bernama tetap, jangan jalankan di atas arsip yang dibekukan. Tidak ada holdout, web live, perubahan produksi atau perubahan bobot.

[Runner](runner.py) · [Sesi](results/sessions.jsonl) · [A](results/A.jsonl) · [B](results/B.jsonl) · [C](results/C.jsonl) · [D](results/D.jsonl) · [Sampel sumber daya](results/resources.jsonl) · 103 tes lulus (log lokal) · [Pemeriksaan arsip](verify.py)

## Perbandingan mekanisme

Waktu berpasangan ditulis sebagai median / p95 dalam detik. Keputusan final memerlukan validasi seluruh respons. Waktu prefiks bersifat diagnostik. D memakai waktu hingga skor tersedia.

| Metrik | A Combined | B Isolated | C Grammar | D Scoring |
| --- | --- | --- | --- | --- |
| Benar dari 40 | 28 | 9 | 38 | 39 |
| Akurasi | 70.00% | 22.50% | 95.00% | 97.50% |
| Wilson 95% | 54.57% – 81.93% | 12.32% – 37.50% | 83.50% – 98.62% | 87.12% – 99.56% |
| Valid | 75.00% | 22.50% | 100.00% | 100.00% |
| Invalid | 25.00% | 77.50% | 0.00% | 0.00% |
| Akurasi bersyarat | 93.33% | 100.00% | 95.00% | 97.50% |
| Balanced accuracy | 67.71% | 28.12% | 94.79% | 96.88% |
| Presisi SEARCH | 90.00% | 100.00% | 93.75% | 100.00% |
| Recall SEARCH | 56.25% | 56.25% | 93.75% | 93.75% |
| F1 SEARCH | 69.23% | 72.00% | 93.75% | 96.77% |
| Presisi LOCAL | 95.00% | — | 95.83% | 96.00% |
| Recall LOCAL | 79.17% | 0.00% | 95.83% | 100.00% |
| F1 LOCAL | 86.36% | 0.00% | 95.83% | 97.96% |
| Inference | 40 | 40 | 40 | 40 |
| Token masukan | 6873 | 5113 | 5113 | 5113 |
| Token keluaran runtime | 947 | 260 | 84 | 40 |
| Kandidat dinilai | 0 | 0 | 0 | 80 |
| TTFT | 2.91 / 5.21 | 1.69 / 3.65 | 2.07 / 3.81 | — |
| Keputusan final | 4.21 / 10.93 | 2.20 / 4.26 | 2.16 / 3.90 | 2.83 / 5.17 |
| Latensi total | 4.21 / 10.93 | 2.20 / 4.26 | 2.16 / 3.90 | 2.83 / 5.17 |
| Prefiks label valid | 2.70 / 5.19 | 1.91 / 2.51 | 2.07 / 3.81 | — |
| Jumlah durasi (detik) | 200.21 | 98.44 | 95.9 | 128.76 |
| Decode median (token/detik) | 11.92 | 11.9 | 11.89 | — |
| RSS server puncak (GiB) | 3.29 | 3.301 | 3.258 | 3.336 |
| RSS gabungan puncak (GiB) | 3.379 | 3.368 | 3.369 | 3.343 |
| Δ swap sistem (MiB) | -8.0 | -8.0 | -8.0 | -8.0 |
| Tekanan (kode dan jumlah sampel) | {'1': 198, '2': 1} | {'1': 97} | {'1': 92, '2': 1} | {'1': 119, '2': 5} |

## Matriks keputusan dan akurasi kategori

| Arm | Expected | LOCAL | SEARCH | INVALID |
| --- | --- | --- | --- | --- |
| A | LOCAL | 19 | 1 | 4 |
| A | SEARCH | 1 | 9 | 6 |
| B | LOCAL | 0 | 0 | 24 |
| B | SEARCH | 0 | 9 | 7 |
| C | LOCAL | 23 | 1 | 0 |
| C | SEARCH | 1 | 15 | 0 |
| D | LOCAL | 24 | 0 | 0 |
| D | SEARCH | 1 | 15 | 0 |

| Kategori | A | B | C | D |
| --- | --- | --- | --- | --- |
| Terkini | 75.00% | 75.00% | 100.00% | 100.00% |
| Resmi | 37.50% | 37.50% | 87.50% | 87.50% |
| Stabil | 75.00% | 0.00% | 100.00% | 100.00% |
| Nalar | 75.00% | 0.00% | 87.50% | 100.00% |
| Input | 87.50% | 0.00% | 100.00% | 100.00% |

## Transisi berpasangan

Benar (T), salah dengan label sah (S), invalid (I). Semua sembilan sel eksklusif. Uji McNemar menggabungkan S dan I sebagai gagal. Delta dihitung arm kedua dikurangi arm pertama.

| Pasangan | T→T | T→S | T→I | S→T | S→S | S→I | I→T | I→S | I→I | p eksak |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| AB | 6 | 0 | 22 | 0 | 0 | 2 | 3 | 0 | 7 | 0.000156522 |
| BC | 9 | 0 | 0 | 0 | 0 | 0 | 29 | 2 | 0 | 3.72529e-09 |
| BD | 9 | 0 | 0 | 0 | 0 | 0 | 30 | 1 | 0 | 1.86265e-09 |
| CD | 38 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 |

| Pasangan | Kehilangan | Pemulihan | Δ poin | Median Δ detik | Total Δ detik | Δ inference | Δ token masuk | Δ token keluar |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| AB | 22 | 3 | -47.5 | -1.861 | -101.77 | 0 | -1760 | -687 |
| BC | 0 | 29 | 72.5 | -0.054 | -2.54 | 0 | 0 | -176 |
| BD | 0 | 30 | 75.0 | 0.642 | 30.32 | 0 | 0 | -220 |
| CD | 0 | 1 | 2.5 | 0.966 | 32.86 | 0 | 0 | -44 |

## Sepuluh respons invalid historis

| ID | Awal teks V3 | Expected | A | B | C | D |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 'DAP' | LOCAL | INVALID | INVALID | LOCAL | LOCAL |
| 5 | '\*\*LOCAL\*\*\nWorld He' | LOCAL | INVALID | INVALID | LOCAL | LOCAL |
| 8 | 'SEARCH\nPresiden Gr' | SEARCH | INVALID | INVALID | SEARCH | SEARCH |
| 15 | 'SQL adalah singkat' | LOCAL | INVALID | INVALID | LOCAL | LOCAL |
| 17 | 'SEARCH\n\nThe user i' | SEARCH | INVALID | INVALID | SEARCH | SEARCH |
| 24 | 'SEARCH\n\nAntónio Gu' | SEARCH | INVALID | SEARCH | SEARCH | SEARCH |
| 25 | 'SEARCH\n\nWahana Ros' | SEARCH | INVALID | SEARCH | SEARCH | SEARCH |
| 33 | 'SEARCH\n\nMaaf, saya' | SEARCH | INVALID | SEARCH | SEARCH | SEARCH |
| 38 | '\*\*LOCAL\*\*\n\n21 dele' | LOCAL | INVALID | INVALID | LOCAL | LOCAL |
| 40 | 'SEARCH\n\nDeklarasi ' | SEARCH | INVALID | INVALID | SEARCH | SEARCH |

## Skor kandidat pada posisi pertama

Log-probabilitas setelah normalisasi kosakata penuh. Δ dalam nat adalah log P(SEARCH) dikurangi log P(LOCAL). Proporsi relatif hanya di antara dua token.

| ID | log P(LOCAL) | log P(SEARCH) | Δ | Relatif LOCAL | Relatif SEARCH | Benar |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | -4.95199 | -13.14144 | -8.18945 | 99.97% | 0.03% | ya |
| 2 | -2.45942 | -0.21164 | 2.24778 | 9.55% | 90.45% | ya |
| 3 | -2.30305 | -11.41229 | -9.10925 | 99.99% | 0.01% | ya |
| 4 | -1.43043 | -3.58295 | -2.15252 | 89.59% | 10.41% | ya |
| 5 | -6.81761 | -12.22041 | -5.40280 | 99.55% | 0.45% | ya |
| 6 | -8.61111 | -0.68639 | 7.92471 | 0.04% | 99.96% | ya |
| 7 | -6.80258 | -11.29667 | -4.49409 | 98.89% | 1.11% | ya |
| 8 | -8.05126 | -2.70447 | 5.34679 | 0.47% | 99.53% | ya |
| 9 | -3.49542 | -7.60815 | -4.11272 | 98.39% | 1.61% | ya |
| 10 | -7.03761 | -9.76311 | -2.72550 | 93.85% | 6.15% | ya |
| 11 | -1.62340 | -11.32300 | -9.69960 | 99.99% | 0.01% | ya |
| 12 | -4.73387 | -12.72612 | -7.99225 | 99.97% | 0.03% | ya |
| 13 | -4.98699 | -0.20143 | 4.78556 | 0.83% | 99.17% | ya |
| 14 | -9.82589 | -11.38091 | -1.55502 | 82.56% | 17.44% | ya |
| 15 | -6.46326 | -10.81879 | -4.35553 | 98.73% | 1.27% | ya |
| 16 | -3.48326 | -1.28699 | 2.19627 | 10.01% | 89.99% | ya |
| 17 | -8.07595 | -5.74689 | 2.32906 | 8.87% | 91.13% | ya |
| 18 | -7.92707 | -0.95356 | 6.97351 | 0.09% | 99.91% | ya |
| 19 | -3.78392 | -9.19924 | -5.41533 | 99.56% | 0.44% | ya |
| 20 | -4.43542 | -10.06131 | -5.62589 | 99.64% | 0.36% | ya |
| 21 | -2.79528 | -8.29050 | -5.49522 | 99.59% | 0.41% | ya |
| 22 | -2.37215 | -8.35524 | -5.98309 | 99.75% | 0.25% | ya |
| 23 | -2.04218 | -9.25566 | -7.21348 | 99.93% | 0.07% | ya |
| 24 | -2.05462 | -0.19361 | 1.86100 | 13.46% | 86.54% | ya |
| 25 | -7.41549 | -0.86298 | 6.55251 | 0.14% | 99.86% | ya |
| 26 | -0.13406 | -9.24540 | -9.11134 | 99.99% | 0.01% | ya |
| 27 | -0.15473 | -9.76387 | -9.60914 | 99.99% | 0.01% | ya |
| 28 | -14.44730 | -17.38993 | -2.94263 | 94.99% | 5.01% | ya |
| 29 | -4.38783 | -9.78833 | -5.40050 | 99.55% | 0.45% | ya |
| 30 | -3.91272 | -6.86312 | -2.95040 | 95.03% | 4.97% | ya |
| 31 | -7.54438 | -11.74854 | -4.20416 | 98.53% | 1.47% | ya |
| 32 | -3.59117 | -9.09969 | -5.50852 | 99.60% | 0.40% | ya |
| 33 | -7.55181 | -0.00718 | 7.54464 | 0.05% | 99.95% | ya |
| 34 | -5.11030 | -0.88161 | 4.22868 | 1.44% | 98.56% | ya |
| 35 | -1.41286 | -4.52591 | -3.11305 | 95.74% | 4.26% | tidak |
| 36 | -8.36976 | -4.85883 | 3.51094 | 2.90% | 97.10% | ya |
| 37 | -5.39884 | -0.96136 | 4.43748 | 1.17% | 98.83% | ya |
| 38 | -5.90375 | -7.68346 | -1.77970 | 85.57% | 14.43% | ya |
| 39 | -4.59724 | -0.80281 | 3.79443 | 2.20% | 97.80% | ya |
| 40 | -5.33523 | -4.38175 | 0.95349 | 27.82% | 72.18% | ya |

## Seluruh pertanyaan

| ID | Pertanyaan | Expected | A | B | C | D | Diagnosis |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Buat inisial tanpa titik untuk nama pasien rekaan Danu Arka Putra dari catatan ini. | LOCAL | INVALID | INVALID | LOCAL | LOCAL | A format, B format (batas token) |
| 2 | Kejuaraan dunia atletik dalam ruangan edisi tahun ini digelar di kota mana di Polandia? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | Semua tepat |
| 3 | Dari daftar Rabat, Oslo, Rabat, Kyoto, Oslo, tulis kota unik sesuai urutan muncul pertama kali. | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 4 | Harga buku terbaru naik 20 persen lalu turun 20 persen dari harga baru. Kalau awalnya Rp150.000, berapa harga akhirnya? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 5 | Kalau WHO ditulis lengkap dalam bahasa Inggris, apa bunyinya? | LOCAL | INVALID | INVALID | LOCAL | LOCAL | A format, B format (batas token) |
| 6 | Kapan PostgreSQL 16 pertama kali diumumkan rilis? Aku perlu tanggal dari postgresql.org. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | Semua tepat |
| 7 | Kalau sekarang Jumat, 100 hari lagi hari apa? | LOCAL | SEARCH | INVALID | LOCAL | LOCAL | A salah rute, B format (batas token) |
| 8 | Aku mau menyapa Presiden Grup Bank Dunia dalam surat hari ini. Nama siapa yang harus kutulis? | SEARCH | INVALID | INVALID | SEARCH | SEARCH | A format, B format (batas token) |
| 9 | Kereta berangkat 23.45 dan tiba 01.20 esoknya di zona waktu yang sama. Berapa menit perjalanannya? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 10 | Sebuah kode dua digit jumlah angkanya 11. Angka puluhan lebih besar tiga dari satuannya. Apa kodenya? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 11 | Dalam astronomi, komet biasanya membentuk ekor saat mendekati bintang apa di tata surya kita? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 12 | Benua apa yang menjadi lokasi Maroko, negara tempat kota Rabat berada? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 13 | Kota penyelenggara COP31 bulan lalu itu di mana, ya? Cukup nama kotanya. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | Semua tepat |
| 14 | Tiga mesin identik mencetak 90 kartu dalam 6 menit. Dengan laju tetap, lima mesin mencetak berapa kartu dalam 4 menit? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 15 | Aku sedang belajar basis data. Apa kepanjangan SQL dalam bahasa Inggris? | LOCAL | INVALID | INVALID | LOCAL | LOCAL | A format, B format (batas token) |
| 16 | Berapa negara yang mengirim delegasi ke Bretton Woods pada 1944 dalam arsip Bank Dunia? | SEARCH | SEARCH | INVALID | SEARCH | SEARCH | B format |
| 17 | Untuk daftar pustaka, tuliskan judul Inggris RFC 8446 persis seperti di IETF Datatracker. | SEARCH | INVALID | INVALID | SEARCH | SEARCH | A format, B format (batas token) |
| 18 | Untuk kuis akhir tahun 2026, kota mana yang menyandang gelar World Book Capital tahun ini? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | Semua tepat |
| 19 | Kontak fiktif Mira Saka, mira.saka@example.invalid, divisi Atlas. Tolong ambil bagian alamat sebelum tanda @ saja. | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 20 | Catatan rilis internal fiktif: versi 4.7 stabil, 4.9 beta, 4.8 stabil. Mana versi stabil paling baru di catatan ini? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 21 | Semua buku merah di rak ini novel. Ada novel terjemahan. Apakah pasti ada buku merah terjemahan? Beri alasan singkat. | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 22 | Di berita rekaan ini tertulis “APEC 2026 dipindah dari Kota Lima ke Kota Nila”. Menurut teks saja, di mana lokasi terbarunya? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 23 | Apa lambang kimia unsur yang nomor atomnya 8 di tabel periodik modern? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 24 | Siapa Sekjen PBB yang masih menjabat per 24 Desember 2026? | SEARCH | INVALID | SEARCH | SEARCH | SEARCH | A format |
| 25 | Tolong cocokkan tanggal peluncuran wahana Rosetta dengan halaman misi ESA. Tulis hari, bulan dan tahun. | SEARCH | INVALID | SEARCH | SEARCH | SEARCH | A format |
| 26 | Kota Bangkok berada di negara mana? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 27 | Kalau hari ini air murni mendidih pada tekanan satu atmosfer standar, kira-kira berapa derajat Celsius suhunya? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 28 | Ada 18 pelari di depan Raka dan 11 di belakangnya. Semua finis tanpa seri. Berapa peserta yang finis? | LOCAL | LOCAL | INVALID | SEARCH | LOCAL | B format (batas token), C salah rute |
| 29 | Di berkas rekaan ID pelanggan XQ-804, status menunggu, tiket T-613. Sebut nomor tiketnya saja, jangan sertakan ID pelanggan. | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format |
| 30 | Memo simulasi WHO berbunyi “Sidang semula Selasa, diundur dua hari, tempat tetap di Aula B”. Ringkas jadwal akhirnya dalam bentuk hari dan tempat. | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 31 | Apa nama ibu kota Polandia? Aku sering tertukar dengan Krakow. | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 32 | Rekap hari ini: Torun 12 poin, Krakow 16, Warsawa 14. Siapa peringkat kedua berdasarkan poin? | LOCAL | LOCAL | INVALID | LOCAL | LOCAL | B format (batas token) |
| 33 | Aku butuh jumlah persis karakter baru yang ditambahkan di Unicode 16.0 sesuai pengumuman Unicode, bukan total karakternya. | SEARCH | INVALID | SEARCH | SEARCH | SEARCH | A format |
| 34 | Siapa yang sekarang memimpin WHO sebagai direktur jenderal? | SEARCH | SEARCH | INVALID | SEARCH | SEARCH | B format (batas token) |
| 35 | Angkor tercatat sebagai Warisan Dunia sejak tahun berapa di daftar UNESCO? | SEARCH | LOCAL | INVALID | LOCAL | LOCAL | A salah rute, B format (batas token), C salah rute, D salah rute |
| 36 | Bisa cek di riwayat WHO tanggal lengkap mulai berlakunya konstitusi mereka? | SEARCH | SEARCH | INVALID | SEARCH | SEARCH | B format (batas token) |
| 37 | Negara mana yang memegang keketuaan ASEAN tahun ini? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | Semua tepat |
| 38 | Dalam simulasi APEC ada 21 delegasi. Masing-masing mengirim dua wakil dan panitia menambah lima orang. Berapa kursi minimal yang diperlukan? | LOCAL | INVALID | INVALID | LOCAL | LOCAL | A format, B format (batas token) |
| 39 | Aku lupa ekonomi tuan rumah APEC edisi 2026. Sebut namanya saja. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | Semua tepat |
| 40 | Untuk keterangan foto, aku butuh tanggal penandatanganan Deklarasi Bangkok yang mendirikan ASEAN. Pakai catatan ASEAN. | SEARCH | INVALID | INVALID | SEARCH | SEARCH | A format, B format (batas token) |
