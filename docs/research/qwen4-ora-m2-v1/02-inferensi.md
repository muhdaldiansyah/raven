# 02 · Inferensi model lengkap

[Indeks](README.md) · [Memori dan profiling](03-memori-profil.md) · [Peta bukti](07-bukti.md)

## Pembagian layer

Pada llama.cpp b13368, `-ncmoe 26` menempatkan expert dari 26 layer pertama di CPU. Perbandingan ini menggunakan dua prompt lama tentang LRU dan penggabungan interval, greedy, konteks 4.096, batas 512 token dan satu slot.

| CPU / Metal | Indonesia | Python | Gabungan tok/s | RSS GB | Δ wired GB | Metal MiB |
|---|---:|---:|---:|---:|---:|---:|
| 28 / 12 | 10,60 | 13,60 | 11,92 | 9,15 | 4,93 | 4.619 |
| 26 / 14 | 11,68 | 13,22 | 12,40 | 8,69 | 5,54 | 5.111 |
| 24 / 16 | 12,49 | 12,61 | 12,55 | 10,25 | 6,10 | 5.603 |
| 20 / 20 | 14,32 | 15,85 | 15,05 | 10,09 | 7,31 | 6.587 |
| 16 / 24 | 15,34 | 15,24 | 15,29 | 10,48 | 8,25 | 7.539 |
| 12 / 28 | — | — | dihentikan | 10,49 | 9,48 | — |

Pada rangkaian ini 26/14 mencatat RSS minimum, 28/12 mencatat tambahan wired minimum, dan 16/24 mencatat TPS tertinggi. Uji terpisah 20/20 sebelumnya menghasilkan **15,62 tok/s** gabungan (14,76 dan 16,57), RSS 10,71 GB. Kedua angka 20/20 valid untuk sesi masing-masing. Tekanan memori naik pada 12/28 dan Metal penuh. Rincian penghentian di [03](03-memori-profil.md).

Pada contoh 512 token, model menerapkan urutan pengusiran cache LRU dengan benar tetapi istilah “paling jarang” rancu. LRU memilih item yang paling lama tidak diakses. Fungsi Python lolos pemeriksaan sintaks dan inspeksi manual, mengurutkan input di tempat, dan tidak dijalankan. Jawaban yang terpotong tidak membuktikan penyelesaian tugas.

## Jumlah thread

Uji 26/14, `-tb 4` tetap, 128 token per prompt. Urutan 4, 3, 6, 2. Empat thread decode unggul pada kedua prompt. Semua keluaran per prompt identik dalam batas 128 token.

| Thread decode | Gabungan tok/s | RSS GB |
|---:|---:|---:|
| 2 | 8,45 | 9,87 |
| 3 | 9,91 | 9,69 |
| 4 | 10,59 | 9,04 |
| 6 | 9,52 | 9,87 |

## Prompt Inggris

Fokus lanjutan memakai sains, email, dan jadwal kereta. Dengan batas 256 token, nilai masing-masing 11,62 / 14,73 / 14,65 tok/s, gabungan 13,62 tok/s. RSS 9,53 GB dan tambahan wired 5,57 GB. Sains dan email berhenti alami. Penjelasan konduksi masuk akal, tetapi percobaan sendok tidak mengontrol suhu. Email tidak merinci cara hadir jarak jauh. Jawaban kereta memilih B lalu A dengan benar tetapi memberi batas kedatangan 09.48, seharusnya 09.33, dan mencapai batas token.

Uji berikut memakai 96 token per prompt dengan `--poll-batch 0`. Ini tes kecepatan pendek. Tabel merangkum sesi dengan kontrol berbeda. Kolom terakhir menunjukkan pembanding yang relevan.

| Kondisi | Gabungan tok/s | RSS GB | Δ wired GB | Interpretasi |
|---|---:|---:|---:|---|
| Poll 50 sebelum pembatasan | 13,00 | 9,416 | 5,585 | Kontrol historis |
| Poll 0, prefetch dibatasi | 11,77 | 4,712 | 5,569 | Dijalankan pertama |
| Poll 50, prefetch dibatasi | 13,81 | 4,565 | 5,595 | Data disk lebih sedikit, cache mungkin lebih hangat |
| Prefetch kecil diizinkan | 13,33 | 4,651 | 5,661 | Kontrol satu sesi 13,56 |
| Kontrol tanpa prefetch GGUF | 13,56 | 4,658 | 5,661 | Pengulangan selektif dihentikan |
| `--no-op-offload` | 13,37 | 4,760 | 5,483 | Tiga jawaban berbeda dari kontrol |
| `--op-offload` | 13,64 | 4,730 | 5,580 | Kontrol penjadwalan yang dipertahankan |

Menonaktifkan op offload menurunkan TPS gabungan 1,96% dalam satu pasangan. Perbedaan token mulai posisi 3, 6, dan 3 meskipun greedy. Kualitas kedua jalur belum dibandingkan secara menyeluruh. Tidak ada dasar kuat untuk memilih poll 100 karena uji itu dilewati ketika guard aktif. Angka tertinggi untuk satu prompt tidak mewakili TPS gabungan atau performa berkelanjutan.

Bukti utama di bawah `ora/` berupa `metal-report.md`, `split-sweep/runs.csv`, `thread-tuning/runs.csv` serta laporan `english-26`, `poll26`, `infer26`, `selective26` dan `sched26`.
