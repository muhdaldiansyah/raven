# 03 · Memori, prefetch dan waktu CPU–Metal

[Indeks](README.md) · [Inferensi](02-inferensi.md) · [Peta bukti](07-bukti.md)

## Diagnosis pemuatan

Pesan `enabling prefetch for 'per_layer_token_embd.weight'` mendaftarkan PLE agar dapat dibaca lebih awal. Pada build `7b923e60a`, `llama-model.cpp` baris 2017–2032 dan `llama-mmap.cpp` baris 741–748 menunjukkan bahwa rentang lazy dikecualikan dari permintaan massal. PLE sekitar 10.986 MiB sudah memakai pembacaan sesuai kebutuhan.

Interposer lokal hanya memengaruhi proses uji dan dua nama shard GGUF. Ia melewati permintaan `WILLNEED` termasuk rentang 11.868.602.656 byte, mempertahankan `RANDOM` pada PLE 11.520.258.240 byte. Uji penjadwalan mencakup `posix_madvise` dan `madvise`. Pemblokiran petunjuk prefetch ini tetap memungkinkan cache sistem dan pembacaan biasa. Tidak ada pemasangan permanen.

| Kondisi | Waktu siap | RSS puncak | Δ wired | Metal |
|---|---:|---:|---:|---:|
| Poll 0 lama | dihentikan | 9,883 GB | belum siap | — |
| Pembatasan, muat pertama | 5,62 dtk | 0,627 GB | 5,521 GB | 5.111 MiB |
| Pembatasan, muat ulang | 0,71 dtk | 0,723 GB | 5,522 GB | 5.111 MiB |

Proses kedua hanya mencatat sekitar 0,41 MB pembacaan disk dibanding 5,235 GB sebelumnya. Kondisi cache dan interval sampling berbeda. Uji ini berhenti dua detik setelah siap. Pada inferensi poll 50, RSS berkembang dari 0,604 ke 3,798 lalu 4,420 dan 4,565 GB. Batas stabil jangka panjang belum diketahui. Mengklaim RAM total turun 51,5% dari perbandingan RSS akan menyesatkan.

Prefetch selektif meneruskan 8.708 permintaan 16 KiB dan 36 permintaan 32 KiB pada satu uji lengkap. macOS menerima petunjuk itu, tanpa bukti bahwa semuanya memicu I/O fisik. Tidak tampak keuntungan TPS yang konsisten.

## Penghentian dan risiko yang perlu diingat

| Peristiwa | Kondisi yang diamati |
|---|---|
| Metal penuh | Tekanan level 2. Setelah proses keluar swap sistem naik 436,44 MiB. Tidak ada TPS. |
| 12/28 | Tekanan level 2. Uji dihentikan dengan tambahan wired 9,48 GB. |
| Poll 0 sebelum pembatasan | RSS melonjak dari 9,31 ke 9,88 GB dalam sekitar 60 ms, melewati batas 9,45 GB sebelum inferensi. Belum terbukti akibat polling. |
| Pengulangan prefetch selektif | Δ wired sistem mencapai 6,007 GB pada prompt ketiga. Pengawas menghentikan server. Nol swapout baru. |
| Glimmer | Termal berubah ke *fair*. Tidak ada respons akhir. |
| Pemetaan ulang GGUF | Batas 35 detik menghentikan [uji akses](05-routing-io.md). Tidak ada lonjakan swap. |

Pengawas bersifat reaktif. Puncak di antara sampel bisa terlewat. Wired meliputi proses lain. Perubahan RSS atau wired saja tidak membuktikan penghematan kapasitas memori seluruh laptop.

## Profil waktu decode

Satu uji 26/14 dengan hook command buffer Metal dan sampling CPU 2 detik pada prompt kedua. `xctrace` tidak tersedia. TPS profil 11,93, kontrol tanpa profiler 13,64. Ada overhead pengukuran dan variasi cache. Dari tiap prompt diambil 94 interval internal setelah dua graf prompt, total 282 interval untuk rincian waktu. TPS keluaran memakai 285 interval.

| Bagian interval | Rata-rata ms |
|---|---:|
| Waktu dinding | 83,96 |
| Rentang eksekusi GPU | 44,85 |
| Host di `waitUntilCompleted` | 51,46 |
| Irisan GPU dan waktu tunggu host | 44,09 |
| Waktu tunggu di luar rentang GPU | 7,36 |
| Di luar kedua rentang | 31,75 |

Hitung gabungan dengan mengurangkan irisan sekali. Ada 27 rentang tunggu per interval decode. Angka 51,46 ms tidak dapat dianggap seluruhnya bisa dihilangkan. Sisa 31,75 ms dapat memuat operasi CPU, baca berkas, submission dan penjadwalan. Penghitung proses sekitar 3,91 MB baca per interval, bukan durasi stall.

Sampling menemukan fungsi `ggml_compute_forward_mul_mat_id` dan leaf IQ2_S, IQ2_XXS, IQ2_XS sebanyak 137, 74, 70 sampel lintas thread. Hitungan tidak dapat langsung dikonversi ke milidetik. Pengaturan `-fa on` tidak menjamin semua jalur Flash Attention aktif. Log memperlihatkan fallback untuk operasi K/V rows.

`--no-op-offload` memberi 54 bagian graf dibanding kontrol 80 pada prefill dan 54 pada decode. Buffer komputasi Metal berubah 172,68 → 126,35 MiB dan CPU 21,19 → 69,69 MiB. Alokasi Metal total 5.111 → 5.064 MiB. Jumlah bagian graf tidak mengukur durasi sinkronisasi secara langsung.

Bukti di `ora/load26/`, `ora/profile26/report.md`, `ora/sched26/report.md` dan log `ora/english-26/base.log`.
