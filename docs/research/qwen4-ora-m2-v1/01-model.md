# 01 · Pemilihan model dan jalur Kapitsa

[Indeks](README.md) · [Peta bukti](07-bukti.md)

## Hipotesis awal dan hasil konversi

Audit awal menemukan pemetaan Qwen4 MoE ke jalur Qwen4Exp yang juga dipakai Flash-Next. Expert Store memiliki cache, prefetch dan pemuatan asinkron. Kecocokan dimensi membuka peluang memakai ulang kernel Q2_0. Audit awal melaporkan 57/57 pemeriksaan sintetis dan 7/7 syarat dimensi terpenuhi. Catatan ini berasal dari diskusi awal dan tidak dihitung sebagai verifikasi ulang lokal.

Qwen4 memiliki 40 layer, 256 routed expert per layer, delapan aktif, dimensi input 2.048 dan lebar expert 512. Tiga matriks memberi 3.145.728 parameter per expert. Untuk **Q2_0 Kapitsa**, dua bit kode ditambah skala FP16 per 64 bobot tanpa bias memberi 2,25 bit efektif. Ini menghasilkan 864 KiB per expert, 216 MiB per layer, 8,4375 GiB untuk seluruh routed expert dan 270 MiB per token aktif. Tiga layer penuh setara 648 MiB. **Ora menggunakan campuran IQ2**, dengan 281,25 MiB aktif per langkah pada rekaman yang diuji.

Kapitsa 0.2.45 diuji menggunakan hybrid ArkCompact Q2_0 dan dense Nace AI MLX Q4. Converter memisah kode U32 dan skala F16, mengadaptasi PLE serta menguantisasi ulang shared expert Q8 menjadi Q4 affine grup 64. Sampel 360 pasangan bidang expert identik secara byte dan 1.024 baris PLE cocok. Pemeriksaan ini belum membuktikan kesetaraan logits dengan sumber BF16. Shard dense diperiksa melalui ukuran rentang tanpa checksum penuh. Format GGUF atau MLX berlabel 2-bit saja tidak cukup untuk menyimpulkan kompatibilitas jalur Q2_0.

## Kapitsa dan batas memori

Dua prompt, batas 64 token, tanpa thinking dengan `none`. Pada build ini `off` masih menghasilkan reasoning. Angka memori di bawah adalah *peak physical footprint*, bukan RSS.

| Cache GB | Puncak GB | Indonesia tok/s | Python tok/s |
|---:|---:|---:|---:|
| 0,679 | 3,98 | 5,07 | 6,39 |
| 2,078 | 5,38 | 8,07 | 10,57 |
| 3,499 | 6,80 | 11,14 | 13,59 |

Kapasitas minimum 768 slot. Konfigurasi cache 6 GB dihentikan saat tekanan memori level 2. Pada fase persiapan swap meningkat dari 1.483,06 ke 1.681,50 MiB. Pada rangkaian lanjutan dengan cache 3,5 / 4 / 4,5 GB, decode gabungan 12,17 / 13,03 / 13,84 tok/s. Log rangkaian itu mencatat rentang swap 1.617,5–1.625,5 MiB. Keluaran yang berulang tetap sama pada kapasitas berbeda dan tidak menyelesaikan tugas.

Pada trace cache minimum, waktu tunggu baca 110,07 ms/token, hit langsung 50,98%, LRU mulai kosong 51,79%, dan pembanding teoretis MIN 70,06%. Trace langsung memakai prefill dan prefetch. Pengulangan teks dapat menaikkan pemakaian ulang. Uji SSD sintetis `F_NOCACHE` pada ArkCompact mencatat median 1.605,7 MB/s berurutan, 1.583,8 MB/s acak utuh, dan 1.261,4 MB/s acak enam bagian. Jangan pindahkan angka ini langsung ke jalur Ora.

## Alasan memilih Ora

- **ArkCompact asli** pada llama.cpp CPU menghasilkan 12,61 tok/s gabungan dan RSS 8,92 GB. Teks berulang dan Python tidak valid. Kegagalan juga terjadi di luar Kapitsa. Penyebabnya belum terisolasi dan belum bisa digeneralisasi ke semua model Q2_0.
- **Qwen4 Ora 2.6 bpw** pada CPU menghasilkan 9,34 tok/s dan RSS 9,10 GB. Dua pembukaan jawaban koheren, keduanya terpotong pada 64 token. Uji lebih panjang memberi cukup bukti untuk memilihnya sebagai pembanding utama, dengan keterbatasan pada [kualitas](02-inferensi.md).
- **Muse-Glimmer 1.5 30B Ora 2.5 bpw** mencapai 2,85 tok/s pada 100 token LRU dan 2,71 tok/s pada sampel 466 token. Pengawas berhenti saat termal berubah menjadi *fair* sekitar detik ke-186. RSS 9,21 GB, tambahan wired 5,60 GB, tanpa swapout baru. Tidak ada respons akhir dan Python dilewati. Qwen4 26/14 pada catatan pembanding mencapai 11,68 tok/s pada 512 token LRU. Glimmer memakai 28 layer GPU, KV Q8 dan reasoning rendah. Template, tokenizer, konfigurasi dan waktu pengujian berbeda. Hasil ini mendukung prioritas operasional Qwen4, bukan penilaian kualitas umum kedua model.

Bukti utama ada di `notes.md`, `sweep-4gb/results.txt`, `compare/report.md`, `ora/report.md` dan laporan Glimmer yang dipetakan di [07](07-bukti.md).
