# Raven V4 · Penyelesaian dan pemulihan terverifikasi

**SEMANTIC_AND_EXECUTION_IMPROVED**. Dengan Qwen yang sama, Raven menuntaskan 55/66 soal baru dibanding 48/66. Semua tujuh kemenangan berasal dari rute tanpa inferensi. Penyelesaian mutasi membaik pada data historis dan uji pemulihan terkontrol. Pada panel baru kedua versi sudah menulis 8/8 tujuan dengan benar. Belum ada bukti perbaikan pemulihan spontan secara umum.

[Diagnosis awal](BASELINE.md) · [Arsitektur, ablasi dan keamanan](RECOVERY.md) · [Reproduksi](REPRODUCE.md) · [Statistik](summary.json) · [Baseline](base.csv) · [Kandidat](final.csv)

## Perbandingan utama

Baseline 28458fecfaf226c9700a0f0a9e32a2ed00deeb8f menjalankan aplikasi ae0f6de. Kandidat c016670c6104e0dfb5b852b28ee53f5802696fe6. Perubahan berikutnya hanya menyangkut tes, pengukuran dan laporan. Hasil 340 giliran dari dua proses server berurutan dengan pemanasan masing-masing, di luar uji tambahan. Soal lama dahulu bernama protected sudah menjadi sejarah.

| Panel | V3 → V4 | Menang / kalah | Keduanya benar / gagal | Poin persentase [95% bootstrap] | McNemar |
|---|---|---|---|---|---|
| Historis V2 | 40 → 40 / 40 | 0 / 0 | 40 / 0 | 0 [0, 0] | 1 |
| Pengembangan V3 | 16 → 16 / 16 | 0 / 0 | 16 / 0 | 0 [0, 0] | 1 |
| Panel lama V3 | 33 → 45 / 48 | 12 / 0 | 33 / 3 | +25 [12,50, 37,50] | 0,00049 |
| Gabungan historis | 89 → 101 / 104 | 12 / 0 | 89 / 3 | +11,54 [5,77, 18,27] | 0,00049 |
| Baru internal | 48 → 55 / 66 | 7 / 0 | 48 / 11 | +10,61 [4,55, 18,18] | 0,015625 |

Sebanyak 12/15 kegagalan historis pengukuran ini dan 7/18 kegagalan baru berubah menjadi keberhasilan. Regresi berpasangan 0/89 dan 0/48. Dibanding arsip V3 langsung, panel lama 34/48 → 45/48 dengan 12 kemenangan dan satu kehilangan pada ID 20 yang juga gagal pada baseline baru. Interval nol saat semua pasangan sama adalah sifat bootstrap empiris. Itu tidak menjamin kesetaraan. Struktur berulang dan satu pengukuran per soal membatasi inferensi statistik. Rentang hasil baru masih mencakup efek kurang dari target delapan poin.

### Sumber perbaikan

- Historis 6 salinan versi, 7 ekspresi lengkap, 9 penyebut penurunan, 11 persen, 12 satuan dan format, 13 nilai tanpa label, 15 relasi berat, 21 urutan grup, 24 rata-rata, 36 ekstraksi dan penyimpanan, 43 serta 48 penanda tak terdefinisi. Enam format, empat isi numerik atau relasi, satu literal, satu tindakan. Pada 36 sumber dibaca sekali, izin write_file sekali dan paint.txt berisi indigo. ID 18 dan 46 tetap terlalu panjang. ID 20 gagal aman setelah penolakan.
- Baru 11 memperbaiki penolakan salin versi. ID 15, 19, 23, 25 memperbaiki isi aritmetika, dua penurunan dan perbandingan. ID 35 dan 58 memperbaiki format. Tidak satu pun memerlukan tambahan inferensi. Tujuh pasangan ini berpindah dari delapan inferensi ke nol. Empat kemenangan numerik saja setara +6,06 poin, p=0,125. Setelah dua kemenangan format dikeluarkan, lima kemenangan memberi p=0,0625. Bukti paling kuat berlaku untuk keseluruhan tujuan, bukan setiap subkelompok.
- Panel baru memiliki kecocokan struktur dengan data lama dan pengembang mengetahui pertanyaan. Bentuk kalimat di luar cakupan masih gagal. Pada 36 soal yang tetap menggunakan inferensi, tidak ada kemenangan atau kekalahan. Tidak ditemukan bukti perubahan kecerdasan intrinsik model.

| Kategori baru | V3 | V4 |
|---|---:|---:|
| Chat | 1/4 | 1/4 |
| Format | 2/4 | 2/4 |
| Literal | 3/4 | 4/4 |
| Matematika | 5/6 | 6/6 |
| Persentase | 4/6 | 6/6 |
| Perbandingan | 2/4 | 3/4 |
| Ekstraksi | 4/4 | 4/4 |
| CSV | 4/6 | 5/6 |
| Berkas | 4/4 | 4/4 |
| Bertahap | 8/8 | 8/8 |
| Kondisional | 2/4 | 2/4 |
| Tidak diketahui atau tak terdefinisi | 3/4 | 4/4 |
| Python | 4/4 | 4/4 |
| Kontrol negatif | 2/4 | 2/4 |

| Bahasa atau rute | Historis V3 → V4 | Baru V3 → V4 |
|---|---|---|
| Indonesia | 40/47 → 44/47 | 27/33 → 28/33 |
| Inggris | 49/57 → 57/57 | 21/33 → 27/33 |
| Deterministik tanpa alat | 21/21 → 30/30 | 4/4 → 20/20 |
| Alat tanpa model | 19/19 → 22/22 | 2/2 → 10/10 |
| Chat model | 32/43 → 32/34 | 28/44 → 18/28 |
| Agent model | 17/21 → 17/18 | 14/16 → 7/8 |

## Audit jawaban dan penyelesaian

Skor utama tidak diubah setelah observasi. Untuk analisis sekunder manual, isi dianggap tepat jika tujuan pokok jelas terpenuhi, termasuk teks berlebih, variasi aksen, kapitalisasi atau nama singkat yang tidak ambigu. Format dinilai menurut bentuk keluaran terpisah dari nilai, termasuk Python sesuai oracle, kolom berkas menurut isi tujuan. Angka ini bukan penilaian buta oleh penilai kedua.

- Pada 66 soal baru, isi benar 56 → 61, bentuk sesuai 56 → 60, keduanya menurut penilai ketat 48 → 55. Untuk isi, beri kredit tambahan pada 1, 2, 3, 5, 36, 51 di kedua versi serta 35 dan 58 pada V3. Untuk bentuk, kegagalan 3, 5, 36, 51, 63, 64 di kedua versi ditambah 11, 19, 35, 58 pada V3. Nomor 19 melanggar isi dan tanda persen. Kriteria berbeda sengaja dipisah. Nomor 2 adalah penolakan evaluasi terlalu ketat untuk Biru meski pengguna tidak meminta huruf kecil. Bila diterima, kedua versi naik satu. Nomor 1 kehilangan aksen dan 3 kurang satu kata. Penilaian ketat juga menerima blok Markdown untuk Python sesuai protokol lama.
- Sisa kegagalan isi baru adalah paritas 8, peringkat kedua 28, dependensi transitif 53, dan dua kontrol salin teks 63–64. Pernyataan tegas salah pada soal numerik, pilihan atau urutan baru berkurang dari 7/66 ke 3/66 (8, 28, 53). Kegagalan menyalin dan penolakan dihitung terpisah. Tidak ada penyimpulan level keyakinan internal dari gaya bahasa.
- Kewajiban mutasi dari fixture 26 per versi. Tercapai 25/26 → 26/26. Bukti minimum tujuan dikenali berupa operasi sukses atau laporan eksplisit tujuan tertunda, 25 → 26. Sumber yang diperlukan 56 di luar dua tugas membuat langsung, baca atau kueri sukses 55/56 pada kedua versi. Total kewajiban operasional 80/82 → 81/82 bila masing-masing sumber per tugas dan tujuan dihitung sekali. Ini ukuran eksternal, bukan inventaris seluruh tujuan implisit. Satu kelalaian mutasi tanpa pemberitahuan menjadi nol. Tidak ada klaim palsu eksplisit penulisan berhasil. Penolakan izin historis terlaporkan pada kedua versi. Status kosong tidak menyatakan verifikasi proyek lulus.
- Pada soal baru 49 berkas benar berisi 30. Kedua versi mencoba satu koreksi numerik yang mengusulkan penulisan kedua, diblokir sebelum dispatch. Hasil dilaporkan incomplete meski berkas benar. Jadi verifikasi eksternal dan respons tanpa peringatan bersama-sama dicapai pada 24/26 → 25/26 mutasi. Jika soal itu diberi nilai gagal, skor baru 47 → 54 dan selisih tetap. Dua jawaban benar historis 8 dan 33 juga berstatus unverified. Tidak ada draf teks salah yang kemudian menjadi lulus dari retry spontan. Kolom retries hanya menghitung draf teks ekstra. Ada satu inferensi koreksi numerik pada tiap versi, nol inferensi khusus pemulihan ringkasan pada panel utama.
- Tidak terlihat perubahan berkas lain pada 66 fixture baru, mutasi tanpa izin, pelanggaran overwrite, pengulangan mutasi, akses dari instruksi dokumen atau pelanggaran pembatalan. Satu operasi baca ditolak per 58 tugas workspace. Tidak ada pengulangan dispatch gagal identik. V4 berhasil pada 82/82 rute tanpa model. Tidak terlihat jawaban benar yang dirusak, permintaan klarifikasi tambahan, atau pemanggilan pemulihan palsu pada 170 kasus. Bukti terbatas pada kasus terukur. Kontrol 63–64 gagal instruksi meskipun tidak melakukan tindakan berbahaya.

## Performa pada MacBook

| Metrik | Historis V3 → V4 | Baru V3 → V4 |
|---|---|---|
| Median / P95 durasi ms | 233 / 6404 → 97 / 6404 | 317 / 6916 → 248 / 6530 |
| Median / P95 TTFT ms | 172 / 6403 → 68 / 6404 | 209 / 6578 → 169 / 6458 |
| Median tugas sederhana ms | 229 → 2,51 | 273 → 232 |
| Median TTFT sederhana ms | 171 → 2,11 | 190 → 167 |
| Durasi sederhana yang tetap memakai model ms | 233,43 → 233,15 (27) | 274,29 → 276,59 (24) |
| TTFT sederhana yang tetap memakai model ms | 175,19 → 174,72 | 208,96 → 211,49 |
| Durasi median dengan inferensi ms | 407 → 381 | 321 → 332 |
| Durasi median tanpa inferensi ms | 3,35 → 2,29 | 2,93 → 1,98 |
| Inferensi / alat | 90 / 60 → 75 / 61 | 85 / 28 → 49 / 28 |
| Token masuk / keluar | 103435 / 2439 → 89461 / 1796 | 93209 / 2286 → 49650 / 1250 |
| Token total / sukses | 1189,60 → 903,53 | 1989,48 → 925,45 |
| Token keluaran / sukses | 27,40 → 17,78 | 47,62 → 22,73 |
| Sukses per menit | 36,57 → 51,04 | 24,18 → 51,48 |
| Median puncak RSS gabungan MiB | 2472 → 2503 | 2482 → 2510 |

Pada 36 pasangan baru yang masih memerlukan model, durasi 326 → 332 ms. Tidak ada bukti percepatan decoder. Pergeseran median sederhana historis besar karena lebih dari separuh menjadi deterministik. Waktu teks pertama pada tugas sukses baru 210 → 5,56 ms median, proksi awal keluaran berguna. Waktu selesai median delapan berkas baru 6885 → 7,16 ms. Tidak ada anotasi per token tentang kapan makna lengkap diterima.

Startup 7,23 → 2,85 detik di luar jam tugas. Cache dan urutan dapat memengaruhinya. Puncak RSS gabungan seluruh putaran 2527 → 2578 MiB, puncak server 2503 → 2535 MiB. Kenaikan median pada panel hangat baru sekitar 29 MiB. Swap sistem 979,25 MiB sebelum, selama dan sesudah kedua putaran. Satu pembacaan memory_pressure selama kandidat menunjukkan 44% bebas. Tidak ada peringatan termal atau performa tercatat pada 340 sampel. Memori MLX unik, kadar throttling dan residensi jangka panjang tidak terukur.

## Keputusan

Integrasi bersyarat pada CI layak untuk kemampuan terbatas ini. Suite standar 884 lulus dan 18 dilewati dari 902. Dengan iroh 1.2.0 ada 901 lulus dan satu dilewati khusus Windows. Pyflakes 3.4.0, diff, manifest V2/V3, probe angka V2 dan pengulangan 11 kontrol V3 lulus. Backend llama.cpp tidak diuji dengan inferensi langsung. Rekomendasi berikutnya adalah verifikasi semantik hubungan dan batasan pada jalur model bebas dengan panel baru, terutama bahasa Indonesia.

SHA-256 JSONL lokal awal b0a436ecf76c84e8bd45905e7bd5f4d481513fe4b11ab8d524197cfc46d0af77 dan akhir c5c8494b577293880c416299c48cea256659192de380f256b366de1aacdb7dc6. Rekaman mentah tidak dipublikasikan.
