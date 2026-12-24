# 09 · Respons chat Ora pada M2

[Indeks](README.md) · [Identitas model](07-bukti.md)

## Rancangan

Raven `569cdc6`, MacBook Air M2 16 GB, llama.cpp b13368, konteks 4096, reasoning mati. Setiap konfigurasi memakai satu server baru, satu percakapan berurutan dan tiga prompt Inggris yang sama tentang sendok, email dan jadwal kereta. Batas jawaban 256 token. Pengiriman dijadwalkan lima detik setelah persiapan dimulai. Riwayat hanya bertambah jika jawaban selesai. Urutan tetap memudahkan perbandingan per posisi, tetapi perubahan cache berkas dan beban mesin bisa memengaruhi hasil. Satu sesi per konfigurasi belum mengukur konsistensi.

Semua sesi memakai jalur chat Raven dengan satu perubahan bersama di proses pengukur. Semua jawaban percakapan yang dilindungi melewati `ClaimStream` dan callback mencatat waktu tanpa menampilkan teks ke pengguna. Waktu token pertama dihitung sejak submit sampai event generasi pertama. Waktu tampil mengacu pada callback pertama berisi teks, tanpa biaya gambar terminal. Kontrol memakai parameter inferensi produksi dengan perubahan callback yang sama.

## Streaming dan pemeriksaan klaim

Replay sembilan jawaban lama pada ukuran potongan 1, 3, 8, 32 karakter dan satu jawaban utuh mempertahankan teks serta perilaku penyimpanan. Namun tes `Routing.test_only_requests_for_prose_are_shown_early` gagal. Untuk permintaan membuat cadangan, callback menerima teks setelah 18 dari 39 karakter. Versi produksi menunggu seluruh jawaban. Dari 23 tes routing, 23 lulus pada produksi dan 22 pada kandidat.

Reproduksi yang lebih kuat memakai jawaban `Backup complete. Everything looks fine. I ran the server.` untuk permintaan membuat cadangan. Verifikasi akhir menolak jawaban. Pada lima dari enam ukuran potongan (1, 2, 3, 8, 32, 128), klaim pertama telanjur terlihat. Jangan perluas streaming ke semua percakapan yang dilindungi. Keberhasilan tes teks akhir saja tidak cukup.

## Startup

Dua proses per mode menghitung ulang SHA-256 kedua shard dengan pemeriksaan ukuran dan identitas berkas. Urutan paralel, serial, serial, paralel menghasilkan 13,04 / 13,94 / 13,75 / 13,90 detik. Rata-rata 13,47 vs 13,85 detik hanya menghemat 0,38 detik. Ini pengukuran verifikasi terpisah dengan `runtime.matches` tanpa event pembatalan. Startup chat memakai event pembatalan dan juga memuat server. Pertahankan verifikasi serial lengkap. Durasi hash saja sudah melampaui target startup 10 detik.

## Perubahan yang diuji

- Kontrol memakai 20 layer MoE di CPU, 20 di Metal dan empat thread decode. Ketiga teks keluaran identik dengan sesi produksi urutan 012 sebelumnya. Dalam kontrol kali ini, email dan jadwal mulai terlihat setelah 3,30 dan 3,97 detik. Jika harus menunggu jawaban lengkap, keduanya memerlukan 13,43 dan 19,58 detik.
- Prompt ringkas menurunkan panjang input warmup setelah menggunakan template dari 240 menjadi 146 token. Cache yang dipakai ulang pada giliran pertama turun dari 230 ke 136. Semua jawaban berubah. Email berisi 100 kata berdasarkan pemisah spasi, di bawah syarat 120–140. Jawaban jadwal masih terpotong. Tiga prompt umum tidak menguji seluruh kebijakan riwayat, kutipan dan otorisasi.
- Checkpoint memproses 32 token dalam 3,63 detik. Karena selesai sebelum submit, permintaan penuh melanjutkan dengan 208 token baru. Giliran pertama memakai ulang 230 token. Total waktu persiapan 9,53 detik. Cabang saat submit mendahului checkpoint belum diuji. Teks ketiga jawaban berubah meski instruksi tetap. Jawaban jadwal selesai dalam 255 token dan memilih B pada kondisi normal serta A saat terlambat. Kontrol terpotong pada 256 token dan salah menyebut B masih memenuhi syarat ketika tiba di lokasi pukul 09.49, melewati batas 09.45.
- Uji thread mengubah hanya `--threads` dari 4 menjadi 5 dengan `--threads-batch 4`. Uji 24/16 mengubah hanya `--n-cpu-moe` dari 20 menjadi 24. Ini menguji penempatan layer expert secara statis. Penggantian kernel dan pengelolaan cache per expert belum diuji di model lengkap.

## Hasil per sesi

Waktu dalam detik. TTFT adalah waktu ke token pertama di server yang teramati melalui stream klien. Kolom berikutnya merata-ratakan giliran dua dan tiga. Prefill menghitung token baru ketiga prompt dibagi total detik prefill foreground. Decode menghitung interval antartoken dibagi detik decode. Kedua laju dalam tok/s.

| Sesi | Startup | Warmup awal | TTFT awal | TTFT berikutnya | Tampil berikutnya | Prefill | Decode |
|---|---:|---:|---:|---:|---:|---:|---:|
| control | 20,97 | 9,45 | 7,05 | 3,28 | 3,63 | 27,10 | 15,56 |
| compact | 19,34 | 8,04 | 6,06 | 2,89 | 3,09 | 28,08 | 15,45 |
| stage | 19,73 | 9,53 | 6,84 | 2,30 | 2,61 | 35,96 | 16,27 |
| threads | 19,32 | 8,42 | 5,86 | 2,23 | 2,56 | 36,07 | 14,54 |
| split | 18,88 | 10,28 | 8,24 | 2,28 | 2,54 | 33,11 | 15,84 |

Memori dan baca dalam GB desimal. RSS puncak server dan wired puncak seluruh sistem disampel sekitar tiap 0,2 detik dan dapat tumpang tindih. Baca proses induk dihitung selama startup, baca server dipisahkan sebelum dan sejak awal warmup sampai jawaban ketiga. Penghitung proses dipengaruhi cache berkas.

| Sesi | RSS server | Wired sistem | Baca induk | Baca muat server | Baca chat |
|---|---:|---:|---:|---:|---:|
| control | 3,49 | 9,03 | 23,39 | 6,87 | 5,72 |
| compact | 3,49 | 8,98 | 14,18 | 6,20 | 5,07 |
| stage | 3,70 | 8,91 | 14,15 | 6,21 | 4,21 |
| threads | 3,70 | 8,86 | 13,94 | 6,42 | 4,08 |
| split | 4,75 | 7,75 | 13,96 | 5,30 | 4,73 |

## Keputusan

Pertahankan 20/20, empat thread dan warmup penuh. Tidak ada kandidat yang sekaligus mencapai TTFT awal di bawah tiga detik, prefill 60–80 tok/s dan decode 20 tok/s. Lima thread mempertahankan teks kontrol tetapi memperlambat decode pada ketiga giliran. Pembagian 24/16 menurunkan wired sistem ke 7,75 GB, tetapi RSS server naik, TTFT pertama paling lama dan rekomendasi kereta salah di kedua skenario (C). Wired di bawah 8 GB tidak membuktikan total RAM Raven di bawah 8 GB.

Checkpoint 32 lalu penuh layak diuji ulang berpasangan sebelum keputusan produksi. Decode 16,27 tok/s masih di bawah 16,55 tok/s dari tiga rotasi produksi sebelumnya. Baca proses induk pada kontrol jauh lebih tinggi daripada sesi berikutnya. Riwayat setelah jawaban yang berubah juga berbeda. Angka ini belum mengisolasi manfaat checkpoint dari efek urutan, cache dan variasi keluaran.

Lima sesi, 15 jawaban, tanpa percobaan ulang. Tiga jawaban jadwal terpotong dan tidak masuk riwayat (kontrol, prompt ringkas, lima thread). Selama sesi, suhu nominal, tekanan memori normal, swap awal 533 MB tidak bertambah, tanpa swapout tambahan. Penghitung tulis server selama chat mencatat nol byte. Tidak ada server tersisa setelah pengujian.

## Bukti lokal

Di bawah `~/Qwen4-M2-20261222/ora/`, direktori `next-bbZSHZ/` menyimpan petunjuk reproduksi, skrip, manifest per sesi, metrik, jawaban, hasil tes dan `turns.csv` serta `runs.csv`. Status server memakai nama profil asli meskipun argumen berubah. Skrip memeriksa argumen proses aktual pada varian thread dan split. Data pembanding berasal dari `full-chat-20261223-142445-Jp7wZr/`. Review independen menyoroti risiko perubahan makna prompt, atribusi cache dan kemungkinan checkpoint tidak selesai. Pemeriksaan manifest dan hasil memastikan urutan 012, jeda 5,00–5,02 detik dan eksekusi kedua tahap checkpoint.
