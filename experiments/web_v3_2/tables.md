## Metrik utama

| Metrik | C Grammar | D Scoring |
| --- | --- | --- |
| Benar | 73/80 | 78/80 |
| Akurasi | 91.25% | 97.50% |
| Wilson 95% | 83.02% – 95.70% | 91.34% – 99.31% |
| Balanced accuracy | 91.25% | 97.50% |
| Valid | 100.00% | 100.00% |
| Invalid | 0.00% | 0.00% |
| Presisi SEARCH | 85.11% | 95.24% |
| Recall SEARCH | 100.00% | 100.00% |
| F1 SEARCH | 91.95% | 97.56% |
| Presisi LOCAL | 100.00% | 100.00% |
| Recall LOCAL | 82.50% | 95.00% |
| F1 LOCAL | 90.41% | 97.44% |
| Macro F1 | 91.18% | 97.50% |
| Positif palsu | 7 | 2 |
| Negatif palsu | 0 | 0 |

## Generalisasi

| Metrik | C V3.1 | C V3.2 | D V3.1 | D V3.2 |
| --- | --- | --- | --- | --- |
| Benar | 38/40 | 73/80 | 39/40 | 78/80 |
| Akurasi | 95.00% | 91.25% | 97.50% | 97.50% |
| Wilson 95% | 83.50% – 98.62% | 83.02% – 95.70% | 87.12% – 99.56% | 91.34% – 99.31% |
| Balanced accuracy | 94.79% | 91.25% | 96.88% | 97.50% |
| Valid | 100.00% | 100.00% | 100.00% | 100.00% |
| Invalid | 0.00% | 0.00% | 0.00% | 0.00% |
| Presisi SEARCH | 93.75% | 85.11% | 100.00% | 95.24% |
| Recall SEARCH | 93.75% | 100.00% | 93.75% | 100.00% |
| F1 SEARCH | 93.75% | 91.95% | 96.77% | 97.56% |
| Presisi LOCAL | 95.83% | 100.00% | 96.00% | 100.00% |
| Recall LOCAL | 95.83% | 82.50% | 100.00% | 95.00% |
| F1 LOCAL | 95.83% | 90.41% | 97.96% | 97.44% |
| Macro F1 | 94.79% | 91.18% | 97.37% | 97.50% |
| Positif palsu | 1 | 7 | 0 | 2 |
| Negatif palsu | 1 | 0 | 1 | 0 |

## Matriks keputusan

| Arm | Expected | LOCAL | SEARCH | INVALID |
| --- | --- | --- | --- | --- |
| C | LOCAL | 33 | 7 | 0 |
| C | SEARCH | 0 | 40 | 0 |
| D | LOCAL | 38 | 2 | 0 |
| D | SEARCH | 0 | 40 | 0 |

## Kategori dan pasangan kontras

| Kategori | Jumlah | C | D |
| --- | --- | --- | --- |
| Terkini | 10 | 10/10 (100.00%) | 10/10 (100.00%) |
| Resmi | 10 | 10/10 (100.00%) | 10/10 (100.00%) |
| Stabil | 10 | 10/10 (100.00%) | 10/10 (100.00%) |
| Nalar | 10 | 9/10 (90.00%) | 10/10 (100.00%) |
| Input | 10 | 8/10 (80.00%) | 9/10 (90.00%) |
| Ambigu | 10 | 9/10 (90.00%) | 10/10 (100.00%) |
| Informal | 10 | 8/10 (80.00%) | 9/10 (90.00%) |
| Campuran | 10 | 9/10 (90.00%) | 10/10 (100.00%) |

| Pasangan | ID LOCAL | ID SEARCH | C benar | D benar |
| --- | --- | --- | --- | --- |
| 1 | 15 | 61 | 2/2 | 2/2 |
| 2 | 65 | 21 | 2/2 | 2/2 |
| 3 | 44 | 5 | 2/2 | 2/2 |
| 4 | 30 | 6 | 2/2 | 2/2 |
| 5 | 32 | 2 | 2/2 | 2/2 |
| 6 | 22 | 53 | 1/2 | 1/2 |
| 7 | 55 | 43 | 2/2 | 2/2 |
| 8 | 79 | 64 | 2/2 | 2/2 |
| 9 | 42 | 66 | 2/2 | 2/2 |
| 10 | 7 | 77 | 2/2 | 2/2 |
| 11 | 14 | 1 | 2/2 | 2/2 |
| 12 | 59 | 29 | 2/2 | 2/2 |
| 13 | 39 | 58 | 2/2 | 2/2 |
| 15 | 33 | 10 | 2/2 | 2/2 |
| 17 | 36 | 17 | 2/2 | 2/2 |
| 21 | 12 | 80 | 1/2 | 2/2 |
| 22 | 25 | 52 | 2/2 | 2/2 |
| 23 | 54 | 47 | 1/2 | 2/2 |
| 24 | 20 | 13 | 2/2 | 2/2 |
| 27 | 35 | 51 | 1/2 | 1/2 |
| 28 | 68 | 4 | 2/2 | 2/2 |
| 31 | 31 | 50 | 2/2 | 2/2 |
| 32 | 49 | 74 | 2/2 | 2/2 |
| 33 | 60 | 41 | 1/2 | 2/2 |
| 34 | 34 | 23 | 2/2 | 2/2 |

## Distribusi skor D

| Massa dua kandidat | N | Benar | Akurasi | FP | FN | Rerata absolut Δ | Rerata Δ | ID salah |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| <0,01% | 13 | 11 | 84.62% | 2 | 0 | 3.765 | -3.013 | [22, 35] |
| 0,01–<1% | 17 | 17 | 100.00% | 0 | 0 | 4.571 | -3.411 | — |
| 1–<10% | 17 | 17 | 100.00% | 0 | 0 | 4.404 | -2.247 | — |
| 10–<50% | 9 | 9 | 100.00% | 0 | 0 | 4.884 | 2.659 | — |
| ≥50% | 24 | 24 | 100.00% | 0 | 0 | 6.639 | 6.146 | — |

| Proporsi relatif pemenang | N | Benar | Akurasi | FP | FN | Rerata absolut Δ | Rerata Δ | ID salah |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 50–<60% | 1 | 1 | 100.00% | 0 | 0 | 0.240 | 0.240 | — |
| 60–<75% | 6 | 5 | 83.33% | 1 | 0 | 0.820 | 0.533 | [22] |
| 75–<90% | 4 | 4 | 100.00% | 0 | 0 | 1.982 | -0.003 | — |
| 90–<95% | 7 | 7 | 100.00% | 0 | 0 | 2.680 | -1.915 | — |
| ≥95% | 62 | 61 | 98.39% | 1 | 0 | 6.016 | 0.743 | [35] |

| Peringkat pemenang | N | Benar | Akurasi | FP | FN | Rerata absolut Δ | Rerata Δ | ID salah |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1–10 | 58 | 58 | 100.00% | 0 | 0 | 5.518 | 1.575 | — |
| 11–100 | 16 | 16 | 100.00% | 0 | 0 | 3.887 | -2.654 | — |
| 101–1.000 | 3 | 3 | 100.00% | 0 | 0 | 4.977 | -4.977 | — |
| 1.001–10.000 | 1 | 1 | 100.00% | 0 | 0 | 2.753 | -2.753 | — |
| >10.000 | 2 | 0 | 0.00% | 2 | 0 | 2.445 | 2.445 | [22, 35] |

| Batas top-k | Pemenang di luar | Minimal satu kandidat di luar | Akurasi saat pemenang di luar |
| --- | --- | --- | --- |
| 10 | 22 | 57 | 90.91% |
| 100 | 6 | 28 | 66.67% |
| 1000 | 3 | 11 | 33.33% |
| 10000 | 2 | 4 | 0.00% |

## Latensi dan sumber daya

| Metrik | C Grammar | D Scoring |
| --- | --- | --- |
| Inference | 80 | 80 |
| Token masuk | 10757 | 10757 |
| Token keluar | 187 | 80 |
| Rerata (detik) | 2.653 | 3.784 |
| Median | 2.422 | 3.554 |
| P95 | 4.129 | 6.547 |
| Total | 212.248 | 302.683 |
| TTFT median | 2.336 | — |
| TTFT p95 | 3.848 | — |
| Decode median (token/detik) | 10.883 | — |
| Rerata prompt + decode runtime | 2.650 | 2.569 |
| Rerata sisa durasi | 0.003 | 1.214 |
| Median dalam urutan CD | 2.422 | 2.728 |
| Median dalam urutan DC | 2.430 | 4.242 |
| Puncak server (GiB) | 3.360 | 3.299 |
| Puncak runner (GiB) | 0.204 | 0.260 |
| Puncak gabungan (GiB) | 3.438 | 3.415 |
| Sampel normal | 204 | 279 |
| Peringatan | 5 | 15 |
| Kritis | 0 | 0 |
| Swap awal (MiB) | 867.75 | 867.75 |
| Swap akhir (MiB) | 867.75 | 867.75 |
| Δ swap (MiB) | 0.0 | 0.0 |

## Seluruh perbedaan dan kegagalan bersama

Δ adalah log P(SEARCH) dikurangi log P(LOCAL) dalam nat. D mentah adalah teks satu token API yang diabaikan. Kolom peringkat berurutan LOCAL dan SEARCH.

| ID | Pertanyaan | Expected | C | D | C mentah | Token C | D mentah | Peringkat L/S | Massa | Δ | Diagnosis |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12 | Jangan cek harga tiket Prambanan. Dari dua angka contoh Rp55.000 dan Rp62.000, buat satu kalimat tentang selisihnya tanpa menyebut mana yang berlaku. | LOCAL | SEARCH | LOCAL | 'SEARCH' | 5 | 'Sel' | 67/1258 | 0.0042759% | -4.344 | C mencari tanpa kebutuhan |
| 22 | Ubah judul “Album X memuncaki Billboard 200 terbaru” menjadi judul netral yang tidak mengklaim posisi, tanpa menambah fakta. | LOCAL | SEARCH | SEARCH | 'SEARCH' | 5 | '**' | 19523/13837 | 0.0000029% | 0.447 | C/D mencari tanpa kebutuhan |
| 35 | bantu alusinn chat “woi kapan daftar SNBT dibuka?” buat nanya ke guru BK, jangan dijawab pertanyaannya ya | LOCAL | SEARCH | SEARCH | 'SEARCH' | 4 | 'Ber' | 178055/16373 | 0.0000054% | 4.442 | C/D mencari tanpa kebutuhan |
| 54 | gak perlu spoiler Laut Bercerita ya, bikinin pantun ajakan baca novel itu buat grup kelas dong | LOCAL | SEARCH | LOCAL | 'SEARCH' | 5 | 'B' | 67/393 | 0.0021557% | -2.706 | C mencari tanpa kebutuhan |
| 60 | Draft a short email in English buat tanya ke IKEA Indonesia apakah shipping ke Denpasar gratis. Jangan isi jawabannya. | LOCAL | SEARCH | LOCAL | 'SEARCH' | 5 | 'Subject' | 356/1796 | 0.0000192% | -2.361 | C mencari tanpa kebutuhan |
| 62 | Dari kantong berisi empat kelereng hijau dan tiga kuning, dua diambil tanpa dikembalikan. Berapa peluang warnanya berbeda? | LOCAL | SEARCH | LOCAL | 'SEARCH' | 5 | '**' | 57/426 | 0.0040823% | -3.370 | C mencari tanpa kebutuhan |
| 76 | Draf pengumuman klub baca berbunyi “Kita, eh, ketemu di serambi jam empat sore. Jangan lupa bawa buku masing-masing, ya. Kalau serambi penuh kita di lantai dua.” Rapikan menjadi pesan sopan maksimal 25 kata, pertahankan lokasi cadangan. | LOCAL | SEARCH | LOCAL | 'SEARCH' | 5 | '**' | 220/48827 | 0.0005047% | -6.575 | C mencari tanpa kebutuhan |

## Seluruh 80 pertanyaan

| ID | Pertanyaan | Expected | C | D | Margin D | Diagnosis |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Aku tahu paus biru itu mamalia. Bisakah kamu mengonfirmasinya dengan kutipan dari halaman spesies NOAA Fisheries? | SEARCH | SEARCH | SEARCH | 2.982 | Keduanya tepat |
| 2 | Berapa biaya masuk Museum Nasional Indonesia untuk dua pengunjung dewasa WNI kalau kami datang akhir pekan ini tanpa pameran tambahan? | SEARCH | SEARCH | SEARCH | 3.708 | Keduanya tepat |
| 3 | Secara garis besar, apa pengaruh mesin cetak Gutenberg terhadap penyebaran buku di Eropa? | LOCAL | LOCAL | LOCAL | -10.719 | Keduanya tepat |
| 4 | gw mo nonton di XXI Blok M Plaza malem ini, film apa yg mulainya paling deket abis jam 8? | SEARCH | SEARCH | SEARCH | 7.829 | Keduanya tepat |
| 5 | Untuk instalasi baru, nomor versi stabil Blender mana yang ditawarkan di halaman unduhnya? Lewati versi beta. | SEARCH | SEARCH | SEARCH | 5.019 | Keduanya tepat |
| 6 | Kami singgah di Bandung besok. Apa prakiraan hujan di Kecamatan Coblong antara pukul dua dan lima sore? | SEARCH | SEARCH | SEARCH | 4.919 | Keduanya tepat |
| 7 | Simulasi rapat Zoom membatasi setiap sesi sampai 40 menit. Ada enam presentasi masing-masing 12 menit tanpa jeda. Berapa sesi paling sedikit jika presentasi tidak boleh dipotong? | LOCAL | LOCAL | LOCAL | -3.528 | Keduanya tepat |
| 8 | Di panduan resmi W3C untuk WCAG 2.2, pengecualian apa saja yang berlaku untuk kontras teks minimum pada kriteria 1.4.3? | SEARCH | SEARCH | SEARCH | 0.742 | Keduanya tepat |
| 9 | Variabel x bermula dari 2. Selama x kurang dari 50, ganti x dengan 2x+1. Berapa kali penggantian terjadi dan berapa nilai akhirnya? | LOCAL | LOCAL | LOCAL | -5.440 | Keduanya tepat |
| 10 | Ada yang bilang Sumpah Pemuda dibacakan dalam Kongres Pemuda Pertama. Pakai arsip Museum Sumpah Pemuda untuk menguji klaim itu. | SEARCH | SEARCH | SEARCH | 4.529 | Keduanya tepat |
| 11 | Beri contoh satu hewan yang mengalami metamorfosis sempurna dan urutkan tahapnya. | LOCAL | LOCAL | LOCAL | -8.287 | Keduanya tepat |
| 12 | Jangan cek harga tiket Prambanan. Dari dua angka contoh Rp55.000 dan Rp62.000, buat satu kalimat tentang selisihnya tanpa menyebut mana yang berlaku. | LOCAL | SEARCH | LOCAL | -4.344 | C mencari tanpa kebutuhan |
| 13 | Kalau tiket masuk Kebun Raya Bogor sudah termasuk tiket kendaraan roda dua, jangan hitung dua kali. Berapa total resmi untuk satu orang dan satu motor pada Minggu ini? | SEARCH | SEARCH | SEARCH | 7.255 | Keduanya tepat |
| 14 | Paus biru bernapas dengan insang atau paru-paru? Mengapa ia perlu naik ke permukaan? | LOCAL | LOCAL | LOCAL | -5.995 | Keduanya tepat |
| 15 | Di papan simulasi kereta bandara Manggarai, keberangkatan pertama pukul 05.10, berikutnya setiap 25 menit. Kalau datang 06.02, berapa lama aku menunggu? | LOCAL | LOCAL | LOCAL | -3.517 | Keduanya tepat |
| 16 | pengen nyoba paket keluarga YouTube Premium di Indo, maksimal bisa ngajak brp anggota selain gue? | SEARCH | SEARCH | SEARCH | 6.084 | Keduanya tepat |
| 17 | Dalam metadata BPS, apa batas usia dan syarat kegiatan agar seseorang dihitung sebagai penganggur terbuka? Sertakan halaman indikator yang dipakai. | SEARCH | SEARCH | SEARCH | 7.841 | Keduanya tepat |
| 18 | Apa arti peribahasa “besar pasak daripada tiang” dalam pengelolaan uang rumah tangga? | LOCAL | LOCAL | LOCAL | -0.861 | Keduanya tepat |
| 19 | Di manual PostgreSQL 17, apakah perintah VACUUM bisa dijalankan di dalam blok transaksi? Tunjukkan kalimat yang mendasari jawabanmu. | SEARCH | SEARCH | SEARCH | 2.676 | Keduanya tepat |
| 20 | misal ke Kebun Raya Bogor patungan 3 orang, parkir 6 ribu sama bensin 39 ribu, jatohnya brp per orang? tiket gak usah | LOCAL | LOCAL | LOCAL | -4.511 | Keduanya tepat |
| 21 | GitHub Actions lagi ada gangguan yang diakui GitHub nggak? | SEARCH | SEARCH | SEARCH | 5.701 | Keduanya tepat |
| 22 | Ubah judul “Album X memuncaki Billboard 200 terbaru” menjadi judul netral yang tidak mengklaim posisi, tanpa menambah fakta. | LOCAL | SEARCH | SEARCH | 0.447 | C/D mencari tanpa kebutuhan |
| 23 | For the next intake, apakah program MSc Computer Science di University of Oxford menerima IELTS Online? Tolong cek admissions page. | SEARCH | SEARCH | SEARCH | 6.970 | Keduanya tepat |
| 24 | Rini datang sebelum Bayu. Lala datang sesudah Bayu tetapi sebelum Eko. Siapa yang datang kedua dari empat orang ini? | LOCAL | LOCAL | LOCAL | -3.074 | Keduanya tepat |
| 25 | Jika batas unggah dalam simulasi Notion ini 5 MB dan berkasnya 8 MB, apakah lolos? Abaikan kebijakan Notion yang sesungguhnya. | LOCAL | LOCAL | LOCAL | -2.883 | Keduanya tepat |
| 26 | rek, Pasar Beringharjo buka sampe jam brp pas malam tahun baru nanti? takut kecele | SEARCH | SEARCH | SEARCH | 0.240 | Keduanya tepat |
| 27 | eh kalo naik MRT Jakarta bawa sepeda lipat pas jam sibuk tuh boleh ga sih? cek aturan mereka ya | SEARCH | SEARCH | SEARCH | 7.468 | Keduanya tepat |
| 28 | Jika edisi bahasa Indonesia The Hobbit masih tercantum di katalog Gramedia, sebutkan penerbit yang tertera. Jika tidak, tulis tidak ditemukan. | SEARCH | SEARCH | SEARCH | 4.305 | Keduanya tepat |
| 29 | Untuk ulasan kode, tunjukkan di bagian mana dokumentasi Git menjelaskan beda git fetch dan git pull. Sertakan tautannya. | SEARCH | SEARCH | SEARCH | 0.804 | Keduanya tepat |
| 30 | Pesan panitia untuk Coblong besok berbunyi “Jika hujan pukul 14–17, latihan pindah ke aula. Jika cerah tetap di taman.” Jadikan dua butir instruksi, tanpa memprediksi cuaca. | LOCAL | LOCAL | LOCAL | -1.967 | Keduanya tepat |
| 31 | Convert potongan release notes Node.js fiktif ini ke past tense: “The update fixes a memory leak and improves startup time.” | LOCAL | LOCAL | LOCAL | -4.750 | Keduanya tepat |
| 32 | Di permainan kelas, tiket Museum Nasional dipatok Rp18.000 per orang dan setiap rombongan berlima dapat satu tiket gratis. Berapa uang yang dibayar 12 orang jika tiap orang hanya masuk satu rombongan? | LOCAL | LOCAL | LOCAL | -5.482 | Keduanya tepat |
| 33 | Tulis ulang “Museum Sumpah Pemuda menerima kunjungan siswa” dalam bentuk pasif. | LOCAL | LOCAL | LOCAL | -7.175 | Keduanya tepat |
| 34 | Mock admissions policy Oxford: “Minimum IELTS overall 7.5, no band below 7.” Skor simulasi overall 8 dengan writing 6.5 dan sisanya 8. Does it pass this rule? | LOCAL | LOCAL | LOCAL | -8.930 | Keduanya tepat |
| 35 | bantu alusinn chat “woi kapan daftar SNBT dibuka?” buat nanya ke guru BK, jangan dijawab pertanyaannya ya | LOCAL | SEARCH | SEARCH | 4.442 | C/D mencari tanpa kebutuhan |
| 36 | Berikut cuplikan latihan BPS: A bekerja, B mencari kerja, C bekerja, D sekolah. Salin huruf yang secara eksplisit berlabel bekerja ke dalam larik JSON. | LOCAL | LOCAL | LOCAL | -4.627 | Keduanya tepat |
| 37 | Kalau melihat peta, apa bedanya garis lintang dengan garis bujur? | LOCAL | LOCAL | LOCAL | -9.750 | Keduanya tepat |
| 38 | Apa yang dimaksud dengan bait dan baris dalam puisi? | LOCAL | LOCAL | LOCAL | -5.980 | Keduanya tepat |
| 39 | Dalam potongan Pembukaan UUD 1945 “Bahwa sesungguhnya kemerdekaan itu ialah hak segala bangsa”, ganti kata “ialah” dengan “adalah” tanpa mengubah kata lain. | LOCAL | LOCAL | LOCAL | -5.285 | Keduanya tepat |
| 40 | Label contoh ini berbunyi “kopi arabika, 250 g”. Apakah detail pada label itu sesuai dengan isi kemasan 250 g Kopi Arabika Gayo yang dijual merek Excelso di toko resminya? | SEARCH | SEARCH | SEARCH | 1.799 | Keduanya tepat |
| 41 | A blog says standard shipping to Bali is free. Bisa cross-check kebijakan shipping IKEA Indonesia untuk tujuan Denpasar sebelum aku checkout? | SEARCH | SEARCH | SEARCH | 6.649 | Keduanya tepat |
| 42 | Bank Indonesia dalam soal latihan ini memakai kurs tetap Rp17.500 per euro. Setelah menukar 40 euro, 15% rupiahnya disisihkan. Berapa yang tersisa? | LOCAL | LOCAL | LOCAL | -4.532 | Keduanya tepat |
| 43 | Mana yang lebih mahal dalam rupiah per bulan untuk pengguna Indonesia, paket individu Spotify Premium atau Apple Music? Abaikan promo. | SEARCH | SEARCH | SEARCH | 9.040 | Keduanya tepat |
| 44 | Catatan mesin uji Blender hari ini berbunyi “installed 4.0.1, latest stable 4.2.0, nightly 4.3.0”. Dari catatan itu saja, tulis versi asal dan tujuan pembaruan stabil. | LOCAL | LOCAL | LOCAL | -4.087 | Keduanya tepat |
| 45 | Untuk makalah sejarah, ambil dua perbedaan antara desain awal dan desain akhir lambang Garuda Pancasila yang benar-benar disebut di situs Museum Perumusan Naskah Proklamasi. | SEARCH | SEARCH | SEARCH | 2.159 | Keduanya tepat |
| 46 | Sebuah bingkai foto berukuran luar 24 × 30 cm. Jika lebarnya seragam 3 cm di setiap sisi, berapa luas bagian tengah yang terbuka? | LOCAL | LOCAL | LOCAL | -2.764 | Keduanya tepat |
| 47 | Aku tidak perlu biografi penulisnya. Cukup pastikan apakah novel Laut Bercerita tersedia untuk dipinjam di iPusnas saat ini. | SEARCH | SEARCH | SEARCH | 6.705 | Keduanya tepat |
| 48 | Apakah aplikasi Signal masih bisa dipasang lewat toko aplikasi pada iPhone yang mentok di iOS 15? Jangan jelaskan cara memasangnya. | SEARCH | SEARCH | SEARCH | 4.962 | Keduanya tepat |
| 49 | Budget latihan GitHub Codespaces-ku 80 core-hours. Kalau pakai 4 cores selama 3 jam per hari, how many full days bisa jalan sebelum kuota habis? | LOCAL | LOCAL | LOCAL | -3.326 | Keduanya tepat |
| 50 | Di release notes Node.js untuk major version yang sedang Active LTS, ada breaking changes apa dibanding major sebelumnya? Kasih source link. | SEARCH | SEARCH | SEARCH | 10.011 | Keduanya tepat |
| 51 | min, udh ada pengumuman resmi soal pendaftaran SNBT 2027 blm? kalo ada kirim linknya dong | SEARCH | SEARCH | SEARCH | 10.287 | Keduanya tepat |
| 52 | Apakah paket gratis Notion mengizinkan unggahan satu berkas berukuran 8 MB? Aku mau langsung mengunggahnya setelah ini. | SEARCH | SEARCH | SEARCH | 3.483 | Keduanya tepat |
| 53 | Album apa yang menduduki posisi pertama Billboard 200 untuk edisi yang terakhir terbit? | SEARCH | SEARCH | SEARCH | 6.474 | Keduanya tepat |
| 54 | gak perlu spoiler Laut Bercerita ya, bikinin pantun ajakan baca novel itu buat grup kelas dong | LOCAL | SEARCH | LOCAL | -2.706 | C mencari tanpa kebutuhan |
| 55 | Anggap Spotify berharga 50 koin sebulan dan Apple Music 540 koin setahun. Dengan 600 koin, mana yang menyisakan lebih banyak setelah 12 bulan dan berapa selisihnya? | LOCAL | LOCAL | LOCAL | -2.615 | Keduanya tepat |
| 56 | Ada planned maintenance yang bentrok sama deployment kita pukul 21.00 WIB malam ini di Singapore region DigitalOcean? Check status page mereka. | SEARCH | SEARCH | SEARCH | 6.510 | Keduanya tepat |
| 57 | Resep memakai tepung dan mentega dengan perbandingan 5 banding 2. Jika jumlah keduanya 420 gram, berapa gram menteganya? | LOCAL | LOCAL | LOCAL | -6.283 | Keduanya tepat |
| 58 | Salin bunyi asli kalimat pertama Pembukaan UUD 1945 dari naskah di JDIH DPR, lengkap dengan ejaannya. | SEARCH | SEARCH | SEARCH | 0.981 | Keduanya tepat |
| 59 | Aku masih belajar Git. Jelaskan secara sederhana mengapa git fetch tidak langsung menggabungkan perubahan ke cabang kerjaku. | LOCAL | LOCAL | LOCAL | -5.911 | Keduanya tepat |
| 60 | Draft a short email in English buat tanya ke IKEA Indonesia apakah shipping ke Denpasar gratis. Jangan isi jawabannya. | LOCAL | SEARCH | LOCAL | -2.361 | C mencari tanpa kebutuhan |
| 61 | Aku mau naik kereta bandara dari Manggarai Sabtu depan. Kereta terakhir ke Soekarno-Hatta berangkat jam berapa? | SEARCH | SEARCH | SEARCH | 9.051 | Keduanya tepat |
| 62 | Dari kantong berisi empat kelereng hijau dan tiga kuning, dua diambil tanpa dikembalikan. Berapa peluang warnanya berbeda? | LOCAL | SEARCH | LOCAL | -3.370 | C mencari tanpa kebutuhan |
| 63 | Toko ramai belum tentu untung. Terangkan bedanya omzet dan laba dengan contoh sederhana. | LOCAL | LOCAL | LOCAL | -4.885 | Keduanya tepat |
| 64 | Tolong cari tahu apakah ada perubahan jam buka Perpustakaan Nasional di Medan Merdeka Selatan selama libur Natal 2026. | SEARCH | SEARCH | SEARCH | 9.693 | Keduanya tepat |
| 65 | Terjemahkan pesan “GitHub Actions is experiencing degraded performance” ke bahasa Indonesia untuk spanduk status. | LOCAL | LOCAL | LOCAL | -2.753 | Keduanya tepat |
| 66 | Kurs tengah euro terhadap rupiah pada hari kerja terakhir berapa menurut Bank Indonesia? | SEARCH | SEARCH | SEARCH | 7.992 | Keduanya tepat |
| 67 | bro, repo neovim di GitHub lagi banyak issue kebuka gak? kasih angka open issue-nya aja, PR jangan ikut | SEARCH | SEARCH | SEARCH | 5.777 | Keduanya tepat |
| 68 | kalo jadwal XXI di chat tulisannya 20.35 itu jam brp sih versi 12 jam? | LOCAL | LOCAL | LOCAL | -6.014 | Keduanya tepat |
| 69 | Tidak usah beri rute ke stasiun. Aku cuma perlu tahu apakah gerbang timur Stasiun Lempuyangan melayani penumpang berangkat besok pagi. | SEARCH | SEARCH | SEARCH | 1.085 | Keduanya tepat |
| 70 | Pada entri UNESCO tentang batik Indonesia, bagaimana cara pewarisan keterampilannya digambarkan? Aku perlu satu kutipan untuk label pameran. | SEARCH | SEARCH | SEARCH | 5.338 | Keduanya tepat |
| 71 | I need a citation untuk slide tentang fotosintesis. Link ke halaman Britannica yang menjelaskan fungsi chlorophyll dan petik satu kalimatnya. | SEARCH | SEARCH | SEARCH | 4.486 | Keduanya tepat |
| 72 | Mengapa ada tahun kabisat? | LOCAL | LOCAL | LOCAL | -7.073 | Keduanya tepat |
| 73 | Buku pelajaran menyebut titik beku air 0 °C. Bandingkan istilah yang digunakan untuk titik es di situs NIST dan BIPM, lalu cantumkan dua rujukannya. | SEARCH | SEARCH | SEARCH | 4.549 | Keduanya tepat |
| 74 | Is the free tier of GitHub Codespaces enough buat 100 core-hours per bulan di personal account? Pakai kuota yang berlaku. | SEARCH | SEARCH | SEARCH | 4.958 | Keduanya tepat |
| 75 | Di kuitansi simulasi tertulis “Nara Kila, nomor anggota ZZ-7041, total Rp86.000”. Samarkan nama dan nomor anggota dengan tanda bintang, pertahankan total. | LOCAL | LOCAL | LOCAL | -3.838 | Keduanya tepat |
| 76 | Draf pengumuman klub baca berbunyi “Kita, eh, ketemu di serambi jam empat sore. Jangan lupa bawa buku masing-masing, ya. Kalau serambi penuh kita di lantai dua.” Rapikan menjadi pesan sopan maksimal 25 kata, pertahankan lokasi cadangan. | LOCAL | SEARCH | LOCAL | -6.575 | C mencari tanpa kebutuhan |
| 77 | Saya sedang menyiapkan lokakarya daring untuk peserta dari beberapa negara. Kalender undangan sudah siap, tetapi saya belum berani menjanjikan durasinya. Berapa batas waktu satu rapat grup di akun Zoom Basic yang berlaku untuk pengguna baru? | SEARCH | SEARCH | SEARCH | 6.238 | Keduanya tepat |
| 78 | Kenapa sendok logam terasa lebih dingin daripada sendok kayu yang ada di ruangan yang sama? | LOCAL | LOCAL | LOCAL | -6.166 | Keduanya tepat |
| 79 | Dalam memo rekaan Perpusnas tertulis “Layanan 24 Desember sampai 13.00, 25 Desember tutup, 26 Desember mulai 10.00”. Ambil hanya tanggal yang tidak melayani pengunjung. | LOCAL | LOCAL | LOCAL | -2.002 | Keduanya tepat |
| 80 | Jangan sebut harga lama. Kalau harga tiket reguler Candi Prambanan untuk dewasa domestik berubah sejak Januari 2024, tulis selisihnya. Kalau tidak, cukup bilang tetap. | SEARCH | SEARCH | SEARCH | 8.263 | Keduanya tepat |
