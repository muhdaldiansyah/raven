# 11 · Status jawaban, prefill dan jeda decode

[Indeks](README.md) · [Rotasi sebelumnya](10-rotasi.md)

## Perilaku terminal

Saat Raven menahan jawaban percakapan untuk memeriksa klaim, terminal interaktif kini menampilkan `Drafting...` begitu potongan konten pertama yang tidak kosong tiba. Hanya status tetap yang dikirim. Teks tetap menunggu pemeriksaan. Status tidak mengubah waktu teks pertama di footer. Percakapan yang sudah bisa mengalir langsung tetap menggunakan jalur semula.

Uji terminal 80×24 menggunakan aliran sintetis dengan jeda 0,35 detik sebelum potongan pertama dan 0,75 detik sebelum potongan terakhir. Baris aktivitas menampilkan status sekitar detik ke-0,37 pada dua kasus. Kasus pertama hanya menampilkan penolakan, kasus kedua menampilkan draf yang diterima setelah pemeriksaan. Pemeriksaan awal berbasis pencarian string pada byte terminal gagal mengenali pembaruan parsial. Pengujian ulang membaca baris hasil render melalui `after_render`. Pengukuran model di bawah mencatat callback, tanpa mengukur waktu gambar terminal.

## Verifikasi berkas

Dua shard diukur bergantian dengan proses baru, SHA-256 lengkap, ukuran serta identitas berkas yang sama, dan event pembatalan. Waktu baca biasa 13,49 dan 13,85 detik. Pembacaan dengan buffer 1 MiB yang digunakan ulang memerlukan 13,52 dan 13,37 detik. Rerata turun 0,22 detik, lebih kecil daripada rentang kontrol. Pertahankan implementasi verifikasi saat ini.

## Uji thread prefill

Apple M2 16 GB, Raven `569cdc6` ditambah perubahan status, Ora 2,6 bpw b13368 20/20. Empat server baru dijalankan satu per satu. Hanya `--threads-batch` yang berubah. Decode selalu empat thread, konteks 4096, warmup penuh, jeda mengetik lima detik, batas 256 token. Urutan 012 adalah sains, email, kereta. Urutan 201 memulai sesi dengan kereta. Syarat awal untuk mempertimbangkan enam thread adalah pengurangan TTFT awal minimal 5% pada kedua pasangan, laju prefill gabungan lebih tinggi, serta tidak ada regresi kualitas, pemotongan, decode atau tekanan memori.

Durasi dalam detik. TTFT teknis dihitung sampai event generasi pertama di klien. Tampil mengacu ke callback berisi teks pertama. Kolom lanjut merata-ratakan kedua giliran berikutnya. Laju prefill dan decode dalam tok/s. RSS server dan wired sistem adalah puncak sampel dalam GB desimal. Baca chat mencakup warmup sampai akhir jawaban ketiga.

| Thread dan urutan | Startup | Warmup | TTFT awal | Tampil awal | TTFT lanjut | Prefill | Decode |
|---|---:|---:|---:|---:|---:|---:|---:|
| 4 · 012 | 20,46 | 9,45 | 7,00 | 7,00 | 2,12 | 36,60 | 16,44 |
| 6 · 012 | 19,08 | 8,59 | 5,96 | 5,96 | 2,15 | 37,34 | 16,46 |
| 6 · 201 | 19,35 | 8,33 | 6,68 | 22,25 | 1,85 | 35,27 | 16,45 |
| 4 · 201 | 19,39 | 8,87 | 7,23 | 22,70 | 1,88 | 34,84 | 16,50 |

| Thread dan urutan | RSS | Wired | Baca induk | Baca muat server | Baca chat |
|---|---:|---:|---:|---:|---:|
| 4 · 012 | 3,72 | 8,78 | 23,39 | 6,87 | 4,49 |
| 6 · 012 | 3,78 | 8,77 | 14,08 | 6,24 | 4,07 |
| 6 · 201 | 3,92 | 8,78 | 13,97 | 6,50 | 4,13 |
| 4 · 201 | 3,86 | 8,78 | 14,08 | 6,36 | 4,31 |

**Enam thread prefill layak diuji lagi. Pertahankan empat thread sebagai default.** Rata-rata TTFT awal turun dari 7,12 ke 6,32 detik. Penghematan pada urutan 012 sebesar 1,04 detik (14,8%) dan pada 201 sebesar 0,56 detik (7,7%). Laju prefill gabungan naik dari 35,70 ke 36,28 tok/s. TTFT lanjutan rata-rata tetap 2,00 detik. Decode gabungan turun tipis dari 16,47 ke 16,45 tok/s. Selisih ini kecil, tetapi syarat awal tanpa penurunan decode belum terpenuhi. Dua pasangan tidak cukup untuk membedakan variasi normal dari efek thread.

Keempat sesi selesai tanpa pengulangan. Keenam pasang jawaban identik. Keempat jawaban kereta terpotong, termasuk jawaban awal pada urutan 201 yang tidak tersimpan. Tidak ada penambahan swap atau swapout, tekanan memori normal, dan tidak ada byte tulis server tercatat selama chat. Pada 6 · 201 kondisi termal sempat naik ke tingkat ringan. Baca induk sesi pertama lebih tinggi sehingga efek cache tidak bisa dipisahkan sepenuhnya. Rata-rata baca chat turun dari 4,40 menjadi 4,10 GB, sedangkan rata-rata RSS puncak naik sekitar 58 MB.

Semua delapan jawaban yang ditahan memberi status sekali. Callback status mendahului callback teks rata-rata 9,63 detik untuk email dan 15,40 detik untuk kereta. Keempat jawaban sains mengalir langsung. Hasil ini mengukur pemberitahuan lebih awal, bukan percepatan munculnya teks.

## Jeda decode

Sebagai pendekatan, hitung jarak antara dua event konten berurutan. Pisahkan dari tok/s server karena satu event bisa mencakup lebih dari satu token. Untuk jawaban selesai, izinkan satu token akhir tanpa teks. Untuk jawaban terpotong, syaratnya jumlah event dan token sama. Keluarkan pasangan kereta pertama dari analisis jeda karena masing-masing berisi tiga event lebih sedikit daripada jumlah token. Seluruh jawaban tetap masuk metrik server.

| Thread prefill | Interval | Median | Persentil 95 | Maksimum | Interval ≤50 ms |
|---|---:|---:|---:|---:|---:|
| 4 | 935 | 59,14 ms | 71,46 ms | 102,93 ms | 0 |
| 6 | 935 | 59,24 ms | 70,04 ms | 99,73 ms | 0 |

Jika semua jeda di atas median per jawaban dipangkas menjadi median itu, hasil simulasi hanya 17,22 dan 17,18 event/detik. Pada tiga sesi kontrol sebelumnya, 1.474 interval yang memenuhi kriteria memiliki median 60,51 ms. Untuk mendekati 20 tok/s, pengujian berikutnya perlu memisahkan biaya komputasi dan sinkronisasi rutin di profil 20/20. Jeda event saja tidak menunjukkan bagian CPU, Metal atau I/O yang dominan.

## Bukti lokal

`~/Qwen4-M2-20261222/ora/improve-UaYZhO/` menyimpan rencana, perubahan aplikasi, skrip uji terminal, hash, keluaran server, rekaman event, CSV, pemeriksaan replay dan hasil tes. Replay kode produksi pada 18 jawaban lama lulus bersama 72 penolakan dan 72 pembatalan sintetis. Tes regresi mencakup pembatalan sebelum teks, sesudah spasi dan sesudah status draf.
