# 12 · Waktu decode CPU–Metal pada 20/20

[Indeks](README.md) · [Uji prefill sebelumnya](11-prefill.md)

**Pertahankan empat thread decode, empat thread prefill dan warmup penuh.** Profil menunjukkan sekitar 38 ms per interval ketika CPU menunggu perintah Metal yang masih dikerjakan GPU. Hanya sekitar 5 ms waktu tunggu berada di luar rentang aktivitas GPU yang terukur.

## Perbandingan chat

Raven `569cdc6` dengan perubahan status draf, Apple M2 16 GB, Ora 2,6 bpw b13368 20/20. Tiga proses serial memakai urutan email, kereta dan sains, warmup penuh, jeda lima detik dan batas 256 token. Konteks 4096, reasoning mati. Urutan ini melengkapi dua posisi awal yang diuji sebelumnya. Satu sesi per konfigurasi. Pengukuran ini mendahului perubahan cara menunggu worker.

| Thread prefill | TTFT awal | Tampil awal | TTFT lanjut | Prefill tok/s | Decode tok/s | RSS GB | Wired GB | Baca chat GB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 6 | 3,23 | 12,46 | 2,88 | 32,25 | 15,57 | 3,73 | 8,79 | 3,84 |
| 4 | 5,62 | 15,25 | 2,18 | 37,35 | 16,58 | 3,77 | 8,78 | 3,83 |
| 4 dengan profiler | 6,59 | 16,32 | 2,25 | 36,05 | 16,54 | 3,75 | 8,78 | 4,20 |

Waktu dalam detik sejak submit. TTFT menggunakan event generasi pertama dan tampil menggunakan callback teks pertama. Lanjut adalah rerata giliran dua dan tiga. RSS server dan wired sistem adalah puncak sampel yang bisa tumpang tindih. Baca chat meliputi warmup sampai akhir jawaban ketiga.

Enam thread mempercepat TTFT awal pada ketiga posisi yang pernah diuji. Namun, di urutan ini throughput prefill turun 13,7% dan decode turun 6,1%. Kondisi cache bisa berpengaruh. Baca induk saat startup mencapai 20,15 GB pada enam thread dan 14,52 GB pada empat thread. Semua jawaban identik antarversi dan selesai tanpa pemotongan. Jawaban kereta sama-sama salah memilih A pada kondisi normal karena keliru menghitung sisa waktu B. Setelah berjalan kaki, B tiba pukul 09.44 dan masih memenuhi syarat. Ketiga sesi selesai tanpa retry, suhu nominal, tekanan normal, tanpa kenaikan swap dan tanpa swapout baru.

## Profil waktu

Profiler lokal mencatat awal graf, waktu aktivitas GPU dan panggilan tunggu command buffer pada proses uji saja. Instalasi Raven dan verifikasi model tetap utuh. Laju decode saat profiler aktif berbeda sekitar 0,2% dari kontrol, tetapi TTFT dan I/O berbeda. Jangan memakai profil ini untuk menaksir biaya startup normal.

Analisis mencakup 539 interval antarmulainya graf sesudah token pertama, terdiri dari 158 interval email, 223 kereta dan 158 sains. Hitung gabungan rentang waktu GPU dan gabungan rentang tunggu secara terpisah, lalu iris keduanya. Variasi selisih jam graf dan jam dinding 0,185 ms selama pengukuran. Setiap interval memiliki 21 panggilan tunggu.

| Bagian yang saling terpisah | Rerata ms |
|---|---:|
| GPU aktif dan CPU menunggu | 38,119 |
| GPU aktif tanpa panggilan tunggu terukur | 1,100 |
| Menunggu di luar aktivitas GPU terukur | 5,184 |
| Di luar kedua rentang | 16,023 |
| Total | 60,426 |

Rentang sampai tunggu ke-20 selesai rata-rata 33,97 ms. Rentang sesudahnya sampai tunggu ke-21 selesai memakan 26,08 ms, termasuk 24,62 ms aktivitas GPU. Selanjutnya tersisa 0,38 ms sampai graf berikutnya. Batas waktu ini tidak mengidentifikasi operator atau jenis komputasi secara langsung.

Target 20 tok/s memerlukan 50 ms per token. Bahkan jika seluruh 5,18 ms tunggu di luar aktivitas GPU bisa dihapus dan semua durasi lain tetap, hitungannya sekitar 18,1 tok/s. Ini simulasi. Rentang 16,02 ms juga bisa meliputi penjadwalan, akses memori, I/O atau sampling. Prioritas pengukuran berikutnya adalah mengaitkan operator dengan rentang terakhir yang padat GPU dan mencari pekerjaan independen yang dapat dijalankan bersamaan.

## Perubahan cara menunggu warmup

Saat pengguna mengirim pesan ketika warmup penuh masih aktif, Raven menunggu thread selesai dengan batas 10 ms per pemanggilan. Pemeriksaan pembatalan tetap berlangsung di antara pemanggilan. Jalur prefix opsional tetap mengalah, dan server tetap harus mengonfirmasi slot kosong.

Simulasi memakai worker nyata dengan waktu penyelesaian terkontrol dan pemeriksaan server tiruan. Pada 24 kasus per versi, median jeda dari penyelesaian worker ke selesainya proses penerimaan giliran turun dari 27,26 ke 0,17 ms. Pada 15 pembatalan per versi median naik dari 0,14 ke 7,64 ms dan maksimum terukur 15,15 ms. Penjadwalan sistem bisa melampaui batas waktu tunggu. Loop dapat bangun lebih sering selama pengguna menunggu. Hasil ini tidak mengukur pengurangan beberapa detik yang dibutuhkan model untuk memproses prompt.

Satu uji langsung setelah perubahan memakai profil produksi dan prompt email yang sama. Warmup memproses 240 token dan chat memakai ulang 230. Status generasi tercatat 4,00 ms sesudah akhir warmup, termasuk konfirmasi slot dan persiapan giliran. TTFT teknis 5,47 detik, teks tampil pada 15,13 detik dan decode 16,47 tok/s. Jawaban sama dengan kontrol. Uji ini memeriksa fungsi. Satu sampel tidak cukup untuk mengatribusi selisih TTFT ke perubahan kode.

Bukti lokal berada di `~/Qwen4-M2-20261222/ora/profile20-MtC5ix/`. Berkas `plan.md`, `frozen`, `trace_report.py`, `intervals.csv`, `sessions.csv`, `wait.py` dan `wait.log` menyimpan rancangan, analisis serta pengukuran terpisah.
