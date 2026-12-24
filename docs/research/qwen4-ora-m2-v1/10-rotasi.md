# 10 · Warmup penuh dan checkpoint 32 token

[Indeks](README.md) · [Eksperimen awal](09-chat.md)

**Pertahankan warmup penuh pada 20/20 dengan empat thread.** Checkpoint 32 token lalu penuh menambah rata-rata 1,08 detik ke TTFT pertama. Pada jeda mengetik lima detik, menunggu persiapan yang tersisa menyumbang sekitar 0,89 detik dari kenaikan ini. Tidak ada bukti peningkatan decode atau penghematan RAM yang konsisten.

| Rerata atau laju gabungan | Penuh | Bertahap |
|---|---:|---:|
| Sisa warmup ketika pesan pertama dikirim | 3,47 dtk | 4,35 dtk |
| Prefill foreground pertama | 2,68 dtk | 2,87 dtk |
| TTFT pertama | 6,20 dtk | 7,28 dtk |
| Teks pertama tampil | 14,86 dtk | 15,78 dtk |
| TTFT giliran lanjutan | 2,38 dtk | 2,39 dtk |
| Teks tampil pada giliran lanjutan | 10,52 dtk | 10,29 dtk |
| Prefill gabungan | 33,19 tok/s | 32,33 tok/s |
| Decode gabungan | 16,13 tok/s | 16,02 tok/s |
| Baca server selama tiga giliran | 4,33 GB | 4,45 GB |

## Cara membaca hasil

Raven `569cdc6` di MacBook Air M2 16 GB. Satu server baru per sesi. Semua sesi memakai Qwen4 Ora 2,6 bpw, llama.cpp b13368, 20/20, empat thread, konteks 4096, reasoning mati dan batas 256 token jawaban. Urutan 012 berarti sains, email, kereta. Urutan 120 dan 201 memutar pertanyaan pertama. Tabel mengikuti urutan eksekusi.

- **Penuh** memakai warmup dan streaming produksi. **Bertahap** menyiapkan 32 token lewat endpoint completion. Jika selesai sebelum submit, pengukur mengonfirmasi slot kosong lalu mengirim warmup chat penuh. Kedua konfigurasi memakai aturan pemeriksaan klaim produksi. Perbedaan mencakup tokenisasi, permintaan tambahan, sinkronisasi dan segmen prefill.
- Submit dijadwalkan lima detik setelah awal warmup. Startup diukur dari permintaan startup sampai manajer selesai memulai persiapan. Interval ini sedikit tumpang tindih dengan warmup. Jangan menjumlahkannya sebagai waktu dinding yang presisi.
- Waktu dalam detik. TTFT dihitung dari submit ke event generasi pertama di klien. Tampil dihitung sampai callback teks pertama berisi karakter selain spasi. Pengukuran tidak mencakup biaya menggambar terminal. Kolom lanjut merata-ratakan giliran dua dan tiga. Prefill dan decode dalam tok/s dihitung dari total token input baru atau interval antartoken dibagi durasi server masing-masing.
- Ukuran utama adalah TTFT giliran pertama berpasangan. Sebelum inferensi, syarat melanjutkan kandidat adalah menang di ketiga pasangan, hemat rata-rata minimal 0,5 detik, waktu tampil rata-rata tidak memburuk, tanpa regresi kualitas, pemotongan baru atau kenaikan swap. Giliran lanjutan bersifat deskriptif karena riwayat dapat berbeda.

| Sesi | Startup | Warmup | TTFT awal | Tampil awal | TTFT lanjut | Tampil lanjut | Prefill | Decode |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Penuh 012 | 20,20 | 8,32 | 5,71 | 5,71 | 2,44 | 15,04 | 34,21 | 16,18 |
| Bertahap 012 | 19,48 | 9,33 | 7,22 | 7,22 | 2,82 | 15,73 | 29,05 | 15,42 |
| Bertahap 120 | 19,29 | 9,22 | 6,55 | 16,37 | 2,33 | 8,41 | 35,64 | 16,38 |
| Penuh 120 | 19,44 | 9,30 | 6,78 | 16,87 | 2,52 | 9,37 | 32,98 | 16,18 |
| Penuh 201 | 19,65 | 7,79 | 6,10 | 22,00 | 2,18 | 7,14 | 32,44 | 16,05 |
| Bertahap 201 | 19,32 | 9,54 | 8,07 | 23,75 | 2,01 | 6,73 | 32,99 | 16,35 |

## Giliran pertama

Selisih dalam detik dihitung dari hasil bertahap dikurangi penuh. Nilai positif berarti waktu tunggu bertambah. Sisa warmup dihitung dari waktu selesai persiapan dikurangi waktu submit, minimum nol. Prefill memakai penghitung server. Sisa waktu mencakup antrean, komunikasi dan pemrosesan klien.

| Prompt | Sisa warmup | Prefill | Lainnya | TTFT | Tampil |
|---|---:|---:|---:|---:|---:|
| Sains | 1,00 | 0,50 | 0,01 | 1,51 | 1,51 |
| Email | -0,09 | -0,15 | 0,01 | -0,24 | -0,50 |
| Kereta | 1,75 | 0,22 | 0,00 | 1,98 | 1,76 |
| Rerata | 0,89 | 0,19 | 0,01 | 1,08 | 0,92 |

## Memori dan I/O

Satuan GB desimal. RSS server dan wired sistem adalah puncak sampel sekitar tiap 0,2 detik. Keduanya bisa tumpang tindih. Baca saat startup berasal dari proses induk. Baca server dipisahkan sebelum warmup pertama dan sejak awal warmup hingga jawaban ketiga. Cache berkas dan aktivitas sistem juga memengaruhi hasil.

| Sesi | RSS server | Wired sistem | Baca induk | Baca muat server | Baca chat |
|---|---:|---:|---:|---:|---:|
| Penuh 012 | 3,62 | 8,77 | 14,16 | 6,43 | 4,29 |
| Bertahap 012 | 3,37 | 8,78 | 13,91 | 6,29 | 5,00 |
| Bertahap 120 | 3,76 | 8,78 | 14,18 | 6,37 | 3,95 |
| Penuh 120 | 3,57 | 8,79 | 14,10 | 6,29 | 4,44 |
| Penuh 201 | 3,73 | 8,81 | 14,00 | 6,60 | 4,26 |
| Bertahap 201 | 3,70 | 8,88 | 14,06 | 6,38 | 4,40 |

## Konsistensi dan kualitas

Enam sesi selesai tanpa pengulangan. Ketiga checkpoint selesai dalam 3,36–3,53 detik. Setiap permintaan berikutnya menggunakan ulang 32 token dan memproses 208 token. Giliran pertama selalu menggunakan ulang 230 token, sama dengan warmup penuh. Tekanan memori normal. Status termal sempat mencapai tingkat ringan pada penuh 120 dan bertahap 201. Tidak ada pertambahan swap, swapout baru, atau byte tulis server yang tercatat selama chat. Satu pasangan per posisi tidak cukup untuk mengukur variabilitas antarhari.

Semua sembilan pasangan menghasilkan teks berbeda. Jumlah jawaban terpotong turun dari dua menjadi satu. Semuanya pada soal kereta. Hanya membandingkan kecepatan tanpa melihat isi dapat menyesatkan.

| Prompt pertama | Pemeriksaan |
|---|---|
| Sains | Keduanya menjelaskan perpindahan kalor. Kontrol menggunakan air es. Versi bertahap menggunakan air hangat dan tetap memprediksi logam terasa lebih dingin tanpa menetapkan suhu relatif ke kulit. Keduanya melewati 150 kata jika judul dan tanda terpisah ikut dihitung (155 dan 162). |
| Email | Keduanya menyebut perubahan lokasi, perbaikan, pukul 3, pilihan jarak jauh dan batas balasan Kamis, tanpa kontak rekaan. Panjang 133 dan 134 kata dengan pemisah spasi. |
| Kereta | Keduanya memilih B saat normal dan terpotong sebelum menyelesaikan rekomendasi saat terlambat. Hanya A yang memenuhi batas 09.45 setelah terlambat. Kontrol menandai ini dalam perbandingan. Versi bertahap juga menyebut dua angka berbeda untuk sisa waktu B, 13 dan 16 menit. |

Pada urutan 201, kedua jawaban pertama terpotong sehingga tidak disimpan. Pada 012, versi bertahap menyelesaikan soal kereta di giliran ketiga. Pada 120, versi bertahap keliru memilih C dalam kondisi normal. Hasil ini belum menunjukkan perbaikan kualitas yang konsisten.

## Umpan balik saat teks ditahan

Di salinan terpisah, prototipe mengirim status tetap `Drafting...` sekali saat konten pertama tiba untuk percakapan yang menunggu pemeriksaan penuh. Status tidak memuat teks model. Verifikasi klaim, izin alat dan keputusan penyimpanan tetap sama. Versi awal dapat memicu status terlambat ketika penolakan dikirim. Reproduksi dengan marker sejak potongan pertama mengonfirmasi masalah. Versi perbaikan mengamati potongan saat generasi berlangsung.

Replay offline memakai 18 rekaman event pada sesi satu giliran terpisah. Seluruh jawaban dan keputusan penyimpanan cocok. Pada enam email, status bisa dipicu rata-rata 9,81 detik sebelum callback teks asli. Pada enam soal kereta selisihnya 14,81 detik. Keenam jawaban sains tetap mengalir seperti semula. Ini perkiraan waktu sinyal aktivitas. Kecepatan generasi dan waktu tampil jawaban tidak dipercepat. Tampilan terminal langsung belum diukur.

Kedua versi melewati masing-masing 72 skenario penolakan dan 72 interupsi sintetis tanpa menampilkan draf, ditambah 92 tes terfokus yang lulus dari 93. Satu tes peer Iroh dilewati per versi karena dependensi opsional tidak terpasang. Jam simulasi memverifikasi bahwa pembaruan status tidak menghitung teks pertama atau menimpa pembatalan. Review kedua menemukan masalah status terlambat sebelum perbaikan. Perbaikan terakhir diperiksa dengan tes, tanpa putaran review tambahan.

## Bukti dan batas keputusan

Direktori lokal `~/Qwen4-M2-20261222/ora/paired-45mfPI/` menyimpan `plan.md`, checksum, manifest, event, jawaban, `sessions.csv`, `matched.csv`, `feedback.patch`, skrip replay dan hasil tes. Cek offline memverifikasi urutan persiapan, kesamaan payload penuh dan penolakan sesi tanpa checkpoint dari agregat dua tahap. Waktu startup dan TTFT dilaporkan terpisah sesuai hasil review. Tidak ada perubahan perilaku produksi.
