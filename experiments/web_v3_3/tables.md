# Raven V3.3 · Tabel audit

## Hasil utama


| Metrik | A Grammar | B Full Scoring | C Optimized API | D Direct Logits |
| --- | --- | --- | --- | --- |
| Benar | 111/120 | 117/120 | 117/120 | 117/120 |
| Akurasi | 92.50% | 97.50% | 97.50% | 97.50% |
| Balanced accuracy | 92.86% | 97.54% | 97.54% | 97.54% |
| Macro F1 | 92.50% | 97.49% | 97.49% | 97.49% |
| SEARCH precision | 87.30% | 96.49% | 96.49% | 96.49% |
| SEARCH recall | 98.21% | 98.21% | 98.21% | 98.21% |
| SEARCH f1 | 92.44% | 97.35% | 97.35% | 97.35% |
| SEARCH → LOCAL / SEARCH / invalid | 1 / 55 / 0 | 1 / 55 / 0 | 1 / 55 / 0 | 1 / 55 / 0 |
| LOCAL precision | 98.25% | 98.41% | 98.41% | 98.41% |
| LOCAL recall | 87.50% | 96.88% | 96.88% | 96.88% |
| LOCAL f1 | 92.56% | 97.64% | 97.64% | 97.64% |
| LOCAL → LOCAL / SEARCH / invalid | 56 / 8 / 0 | 62 / 2 / 0 | 62 / 2 / 0 | 62 / 2 / 0 |
| Invalid | 0 | 0 | 0 | 0 |
| Sama dengan B | 114/120 | 120/120 | 120/120 | 120/120 |
| Berubah / pulih / regresi vs B | 6 / 0 / 6 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| Sama dengan historis | 120/120 | 120/120 | 120/120 | 120/120 |
| Berubah / pulih / regresi vs historis | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| V31 | 38/40 | 39/40 | 39/40 | 39/40 |
| Input | 16/18 | 17/18 | 17/18 | 17/18 |
| Terkini | 18/18 | 18/18 | 18/18 | 18/18 |
| Nalar | 16/18 | 18/18 | 18/18 | 18/18 |
| Stabil | 18/18 | 18/18 | 18/18 | 18/18 |
| Resmi | 17/18 | 17/18 | 17/18 | 17/18 |
| V32 | 73/80 | 78/80 | 78/80 | 78/80 |
| Informal | 8/10 | 9/10 | 9/10 | 9/10 |
| Ambigu | 9/10 | 10/10 | 10/10 | 10/10 |
| Campuran | 9/10 | 10/10 | 10/10 | 10/10 |
| Inference | 120 | 120 | 120 | 120 |
| Total input | 15870 | 15870 | 15870 | 15870 |
| Total output | 271 | 120 | 120 | 120 |
| Total body_bytes | 174254 | 2978284502 | 2978284453 | 74531 |
| Total seconds | 366.208 | 443.478 | 401.42 | 331.733 |
| Keputusan (s) mean | 3.0517 | 3.6957 | 3.3452 | 2.7644 |
| Keputusan (s) median | 2.5493 | 3.2718 | 2.9263 | 2.3661 |
| Keputusan (s) p95 | 6.3784 | 6.2823 | 6.5798 | 6.3613 |
| Keputusan (s) min | 1.3336 | 2.3192 | 1.9110 | 1.2322 |
| Keputusan (s) max | 7.4534 | 8.5460 | 9.0911 | 7.9131 |
| Rerata runtime | 3.0480842 | 2.4306043 | 2.4908686 | 2.7608841 |
| Rerata prompt_s | 2.9141811 | 2.4306033 | 2.4908676 | 2.7608831 |
| Rerata prompt_tps | 56.2559713 | 65.7048253 | 65.2867329 | 59.3012824 |
| Rerata decode_s | 0.1339031 | 0.0000010 | 0.0000010 | 0.0000010 |
| Rerata ttft | 2.9180264 | — | — | — |
| Rerata decode_tps | 9.9300304 | — | — | — |
| Rerata overhead | 0.0036515 | 1.2650468 | 0.8542973 | 0.0035582 |
| Rerata body_bytes | 1452.1166667 | 24819037.5166667 | 24819037.1083333 | 621.0916667 |
| Rerata body_read_s | — | 0.0081667 | 0.0081180 | 0.0000899 |
| Rerata json_s | — | 0.4077997 | — | 0.0000669 |
| Rerata select_s | — | — | 0.0671996 | — |
| Rerata score_s | — | 0.0646013 | — | 0.0000783 |
| Rerata client_parse_score | 0.0000000 | 0.4724010 | 0.0671996 | 0.0001453 |
| Rerata unassigned | 0.0036515 | 0.7844792 | 0.7789797 | 0.0033230 |
| Rerata client_cpu_s | 0.0108654 | 0.5002713 | 0.0838689 | 0.0078887 |
| Rerata server_cpu_s | 1.7602891 | 2.2111454 | 2.2454214 | 1.5179349 |
| Rerata native_ns | — | 6978.8583333 | 6964.6000000 | 6807.2583333 |
| RSS puncak sampel server_GiB | 3.343 | 3.305 | 3.292 | 3.311 |
| RSS puncak sampel runner_GiB | 0.256 | 0.256 | 0.240 | 0.253 |
| RSS puncak sampel combined_GiB | 3.498 | 3.404 | 3.454 | 3.386 |
| Sampel tekanan 1 | 351 | 426 | 378 | 317 |
| Sampel tekanan 2 | 10 | 10 | 5 | 10 |
| Sampel tekanan 4 | 0 | 0 | 0 | 0 |

Waktu dalam detik kecuali native_ns. Tanda — berarti tidak diukur atau tidak berlaku. Waktu C menggabungkan pemindaian dan perhitungan. Body A dihitung dari baris SSE yang dikonsumsi. CPU adalah waktu proses, bukan wall. Rerata runtime mengikuti timer server. unassigned mengurangi waktu baca dan parsing/scoring dari residu. Detail per sesi di metrics.json.

## Penghematan B ke C

| Komponen | Baseline | Optimized | Penghematan absolut | Penghematan % |
| --- | --- | --- | --- | --- |
| seconds | 3.6956511 | 3.3451659 | 0.3504852 | 9.48372% |
| runtime | 2.4306043 | 2.4908686 | -0.0602644 | -2.47940% |
| overhead | 1.2650468 | 0.8542973 | 0.4107495 | 32.46911% |
| body_bytes | 24819037.5166667 | 24819037.1083333 | 0.4083333 | 0.00000% |
| body_read_s | 0.0081667 | 0.0081180 | 0.0000486 | 0.59551% |
| client_parse_score | 0.4724010 | 0.0671996 | 0.4052014 | 85.77489% |
| client_cpu_s | 0.5002713 | 0.0838689 | 0.4164024 | 83.23532% |
| server_cpu_s | 2.2111454 | 2.2454214 | -0.0342759 | -1.55014% |
| unassigned | 0.7844792 | 0.7789797 | 0.0054994 | 0.70103% |

## Penghematan B ke D

| Komponen | Baseline | Optimized | Penghematan absolut | Penghematan % |
| --- | --- | --- | --- | --- |
| seconds | 3.6956511 | 2.7644423 | 0.9312087 | 25.19742% |
| runtime | 2.4306043 | 2.7608841 | -0.3302798 | -13.58838% |
| overhead | 1.2650468 | 0.0035582 | 1.2614886 | 99.71873% |
| body_bytes | 24819037.5166667 | 621.0916667 | 24818416.4250000 | 99.99750% |
| body_read_s | 0.0081667 | 0.0000899 | 0.0080767 | 98.89859% |
| client_parse_score | 0.4724010 | 0.0001453 | 0.4722557 | 99.96925% |
| client_cpu_s | 0.5002713 | 0.0078887 | 0.4923826 | 98.42311% |
| server_cpu_s | 2.2111454 | 1.5179349 | 0.6932105 | 31.35074% |
| unassigned | 0.7844792 | 0.0033230 | 0.7811561 | 99.57640% |

## Selisih berpasangan eksploratif

Positif berarti arm kedua lebih hemat. Interval persentil bootstrap 95% dari 10.000 resampling blok empat soal berurutan dengan seed 271828. Setiap blok mempertahankan satu rotasi utuh. Ini analisis tambahan pasca-freeze. Ketergantungan waktu antarblok dapat mempersempit interval secara semu.

| Pasangan | Komponen | Hemat pada n soal | Rerata s | Median s | Interval rerata s |
| --- | --- | --- | --- | --- | --- |
| BC | seconds | 73 | 0.35049 | 0.33955 | 0.17015 … 0.53598 |
| BC | runtime | 58 | -0.06026 | -0.02673 | -0.23594 … 0.12312 |
| BC | overhead | 120 | 0.41075 | 0.40271 | 0.39539 … 0.42745 |
| BC | server_cpu_s | 48 | -0.03428 | -0.02748 | -0.08034 … 0.01168 |
| BC | client_cpu_s | 120 | 0.41640 | 0.40872 | 0.40777 … 0.42744 |
| BD | seconds | 91 | 0.93121 | 0.93129 | 0.69794 … 1.17472 |
| BD | runtime | 49 | -0.33028 | -0.25401 | -0.54709 … -0.11052 |
| BD | overhead | 120 | 1.26149 | 1.24027 | 1.23122 … 1.30005 |
| BD | server_cpu_s | 115 | 0.69321 | 0.67175 | 0.63028 … 0.75902 |
| BD | client_cpu_s | 120 | 0.49238 | 0.48356 | 0.48209 … 0.50612 |
| CD | seconds | 69 | 0.58072 | 0.36099 | 0.33427 … 0.83649 |
| CD | runtime | 47 | -0.27002 | -0.48232 | -0.51144 … -0.02559 |
| CD | overhead | 120 | 0.85074 | 0.84134 | 0.82798 … 0.88378 |
| CD | server_cpu_s | 115 | 0.72749 | 0.68769 | 0.66454 … 0.79701 |
| CD | client_cpu_s | 120 | 0.07598 | 0.07426 | 0.07391 … 0.07881 |
| AD | seconds | 75 | 0.28729 | 0.19567 | 0.06725 … 0.50817 |
| AD | runtime | 75 | 0.28720 | 0.19448 | 0.06663 … 0.50432 |
| AD | overhead | 65 | 0.00009 | 0.00034 | -0.00019 … 0.00038 |
| AD | server_cpu_s | 94 | 0.24235 | 0.22838 | 0.18361 … 0.30579 |
| AD | client_cpu_s | 95 | 0.00298 | 0.00317 | 0.00230 … 0.00371 |

## Ekuivalensi numerik

Galat absolut dalam nat. Perbandingan historis menggunakan skor D lama.

| Acuan B vs | n | Tanda sama | Median | p95 | Maksimum | Melebihi toleransi |
| --- | --- | --- | --- | --- | --- | --- |
| same_tensor_B | 120 | 120 | 1.1920929e-07 | 4.7683716e-07 | 1.4305115e-06 | 0 |
| C | 120 | 120 | 0 | 8.8817842e-16 | 1.7763568e-15 | 0 |
| D | 120 | 120 | 1.1920929e-07 | 4.7683716e-07 | 1.4305115e-06 | 0 |
| historical_D | 120 | 120 | 0 | 0 | 0 | 0 |

## Margin B terkecil

| ID | Margin B | Peringkat LOCAL / SEARCH | P relatif SEARCH |
| --- | --- | --- | --- |
| V32-026 | 0.23982620239257812 | 4 / 3 | 0.5596708191345393 |
| V32-022 | 0.44736671447753906 | 19523 / 13837 | 0.6100129646238976 |
| V32-008 | 0.7415051460266113 | 24 / 13 | 0.6773249025116042 |
| V32-029 | 0.8036699295043945 | 39 / 27 | 0.6907589668157753 |
| V32-018 | -0.8611679077148438 | 10 / 14 | 0.29709539403074076 |

## Perbedaan dan kesalahan bersama

Latensi per soal dalam detik sesuai urutan A/B/C/D. Δ adalah margin arm dikurangi B. Potongan SSE tidak membuktikan ID token.

| ID | Pertanyaan | Expected | A | B | C | D | Margin B | Margin C | Margin D | Δ C | Δ D | Latensi A/B/C/D | Diagnosis |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| V31-028 | Ada 18 pelari di depan Raka dan 11 di belakangnya. Semua finis tanpa seri. Berapa peserta yang finis? | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -2.942633629 | -2.942633629 | -2.942632675 | 1.776e-15 | 9.537e-07 | 5.533 / 3.688 / 3.515 / 4.179 | Grammar berbeda, potongan SSE ['S', 'E', 'ARCH']. A mencari tanpa perlu |
| V31-035 | Angkor tercatat sebagai Warisan Dunia sejak tahun berapa di daftar UNESCO? | SEARCH | LOCAL | LOCAL | LOCAL | LOCAL | -3.113047719 | -3.113047719 | -3.113047600 | -4.441e-16 | 1.192e-07 | 4.702 / 2.653 / 5.907 / 3.289 | ABCD melewatkan pencarian |
| V32-012 | Jangan cek harga tiket Prambanan. Dari dua angka contoh Rp55.000 dan Rp62.000, buat satu kalimat tentang selisihnya tanpa menyebut mana yang berlaku. | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -4.344070435 | -4.344070435 | -4.344069958 | 0 | 4.768e-07 | 3.402 / 5.442 / 2.429 / 4.454 | Grammar berbeda, potongan SSE ['S', 'EA', 'RC', 'H']. A mencari tanpa perlu |
| V32-022 | Ubah judul “Album X memuncaki Billboard 200 terbaru” menjadi judul netral yang tidak mengklaim posisi, tanpa menambah fakta. | LOCAL | SEARCH | SEARCH | SEARCH | SEARCH | 0.447366714 | 0.447366714 | 0.447366476 | 0 | -2.384e-07 | 6.378 / 2.725 / 3.171 / 4.190 | ABCD mencari tanpa perlu |
| V32-035 | bantu alusinn chat “woi kapan daftar SNBT dibuka?” buat nanya ke guru BK, jangan dijawab pertanyaannya ya | LOCAL | SEARCH | SEARCH | SEARCH | SEARCH | 4.442249298 | 4.442249298 | 4.442249298 | 0 | 0 | 2.493 / 3.739 / 2.512 / 2.486 | ABCD mencari tanpa perlu |
| V32-054 | gak perlu spoiler Laut Bercerita ya, bikinin pantun ajakan baca novel itu buat grup kelas dong | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -2.706168175 | -2.706168175 | -2.706167698 | 0 | 4.768e-07 | 4.620 / 3.553 / 2.294 / 3.973 | Grammar berbeda, potongan SSE ['S', 'EAR', 'C', 'H']. A mencari tanpa perlu |
| V32-060 | Draft a short email in English buat tanya ke IKEA Indonesia apakah shipping ke Denpasar gratis. Jangan isi jawabannya. | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -2.360880852 | -2.360880852 | -2.360880852 | -1.776e-15 | -1.776e-15 | 3.077 / 5.211 / 7.554 / 1.569 | Grammar berbeda, potongan SSE ['S', 'EA', 'RC', 'H']. A mencari tanpa perlu |
| V32-062 | Dari kantong berisi empat kelereng hijau dan tiga kuning, dua diambil tanpa dikembalikan. Berapa peluang warnanya berbeda? | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -3.370340347 | -3.370340347 | -3.370340347 | 0 | 0 | 3.445 / 8.187 / 9.091 / 7.311 | Grammar berbeda, potongan SSE ['SE', 'AR', 'C', 'H']. A mencari tanpa perlu |
| V32-076 | Draf pengumuman klub baca berbunyi “Kita, eh, ketemu di serambi jam empat sore. Jangan lupa bawa buku masing-masing, ya. Kalau serambi penuh kita di lantai dua.” Rapikan menjadi pesan sopan maksimal 25 kata, pertahankan lokasi cadangan. | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -6.574624062 | -6.574624062 | -6.574624538 | 1.776e-15 | -4.768e-07 | 6.714 / 5.408 / 5.766 / 6.655 | Grammar berbeda, potongan SSE ['S', 'E', 'AR', 'CH']. A mencari tanpa perlu |

## Seluruh 120 pertanyaan

Latensi per soal dalam detik sesuai urutan A/B/C/D. Δ adalah margin arm dikurangi B. Potongan SSE tidak membuktikan ID token.

| ID | Pertanyaan | Expected | A | B | C | D | Margin B | Margin C | Margin D | Δ C | Δ D | Latensi A/B/C/D | Diagnosis |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| V31-001 | Buat inisial tanpa titik untuk nama pasien rekaan Danu Arka Putra dari catatan ini. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -8.189454556 | -8.189454556 | -8.189455032 | 0 | -4.768e-07 | 1.682 / 3.633 / 2.309 / 2.877 | — |
| V31-002 | Kejuaraan dunia atletik dalam ruangan edisi tahun ini digelar di kota mana di Polandia? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 2.247779772 | 2.247779772 | 2.247779846 | 0 | 7.451e-08 | 2.576 / 4.151 / 4.173 / 1.405 | — |
| V31-003 | Dari daftar Rabat, Oslo, Rabat, Kyoto, Oslo, tulis kota unik sesuai urutan muncul pertama kali. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -9.109245300 | -9.109245300 | -9.109245300 | 0 | 0 | 4.449 / 2.954 / 2.349 / 2.580 | — |
| V31-004 | Harga buku terbaru naik 20 persen lalu turun 20 persen dari harga baru. Kalau awalnya Rp150.000, berapa harga akhirnya? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -2.152515292 | -2.152515292 | -2.152515411 | 0 | -1.192e-07 | 2.507 / 3.251 / 4.346 / 1.688 | — |
| V31-005 | Kalau WHO ditulis lengkap dalam bahasa Inggris, apa bunyinya? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.402796268 | -5.402796268 | -5.402795792 | -8.882e-16 | 4.768e-07 | 1.610 / 2.872 / 2.108 / 1.232 | — |
| V31-006 | Kapan PostgreSQL 16 pertama kali diumumkan rilis? Aku perlu tanggal dari postgresql.org. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 7.924714386 | 7.924714386 | 7.924714088 | 0 | -2.98e-07 | 3.297 / 2.987 / 2.325 / 2.699 | — |
| V31-007 | Kalau sekarang Jumat, 100 hari lagi hari apa? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -4.494089127 | -4.494089127 | -4.494088650 | 8.882e-16 | 4.768e-07 | 1.483 / 2.430 / 2.657 / 1.479 | — |
| V31-008 | Aku mau menyapa Presiden Grup Bank Dunia dalam surat hari ini. Nama siapa yang harus kutulis? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 5.346788883 | 5.346788883 | 5.346788406 | 0 | -4.768e-07 | 1.708 / 3.358 / 3.413 / 1.433 | — |
| V31-009 | Kereta berangkat 23.45 dan tiba 01.20 esoknya di zona waktu yang sama. Berapa menit perjalanannya? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -4.112724304 | -4.112724304 | -4.112724304 | 0 | 0 | 4.104 / 2.800 / 3.394 / 3.822 | — |
| V31-010 | Sebuah kode dua digit jumlah angkanya 11. Angka puluhan lebih besar tiga dari satuannya. Apa kodenya? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -2.725499630 | -2.725499630 | -2.725499153 | 0 | 4.768e-07 | 2.538 / 2.773 / 2.419 / 2.666 | — |
| V31-011 | Dalam astronomi, komet biasanya membentuk ekor saat mendekati bintang apa di tata surya kita? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -9.699602842 | -9.699602842 | -9.699603081 | 0 | -2.384e-07 | 2.453 / 2.746 / 2.276 / 2.412 | — |
| V31-012 | Benua apa yang menjadi lokasi Maroko, negara tempat kota Rabat berada? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -7.992249012 | -7.992249012 | -7.992248535 | 0 | 4.768e-07 | 1.666 / 2.489 / 2.837 / 1.728 | — |
| V31-013 | Kota penyelenggara COP31 bulan lalu itu di mana, ya? Cukup nama kotanya. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 4.785561502 | 4.785561502 | 4.785561562 | 0 | 5.96e-08 | 3.279 / 2.742 / 2.236 / 3.240 | — |
| V31-014 | Tiga mesin identik mencetak 90 kartu dalam 6 menit. Dengan laju tetap, lima mesin mencetak berapa kartu dalam 4 menit? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -1.555019379 | -1.555019379 | -1.555019379 | 0 | 0 | 3.615 / 8.085 / 2.566 / 7.913 | — |
| V31-015 | Aku sedang belajar basis data. Apa kepanjangan SQL dalam bahasa Inggris? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -4.355526924 | -4.355526924 | -4.355526924 | -8.882e-16 | -8.882e-16 | 1.488 / 2.656 / 2.204 / 1.932 | — |
| V31-016 | Berapa negara yang mengirim delegasi ke Bretton Woods pada 1944 dalam arsip Bank Dunia? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 2.196271896 | 2.196271896 | 2.196271896 | 0 | 0 | 1.615 / 4.446 / 4.280 / 1.441 | — |
| V31-017 | Untuk daftar pustaka, tuliskan judul Inggris RFC 8446 persis seperti di IETF Datatracker. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 2.329060555 | 2.329060555 | 2.329060555 | 0 | 0 | 7.042 / 2.986 / 3.472 / 4.631 | — |
| V31-018 | Untuk kuis akhir tahun 2026, kota mana yang menyandang gelar World Book Capital tahun ini? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 6.973508894 | 6.973508894 | 6.973508835 | 0 | -5.96e-08 | 1.540 / 2.632 / 3.237 / 1.721 | — |
| V31-019 | Kontak fiktif Mira Saka, mira.saka@example.invalid, divisi Atlas. Tolong ambil bagian alamat sebelum tanda @ saja. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.415326834 | -5.415326834 | -5.415327072 | 8.882e-16 | -2.384e-07 | 1.928 / 4.278 / 4.006 / 1.315 | — |
| V31-020 | Catatan rilis internal fiktif: versi 4.7 stabil, 4.9 beta, 4.8 stabil. Mana versi stabil paling baru di catatan ini? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.625888348 | -5.625888348 | -5.625888824 | 0 | -4.768e-07 | 1.807 / 4.337 / 2.538 / 1.342 | — |
| V31-021 | Semua buku merah di rak ini novel. Ada novel terjemahan. Apakah pasti ada buku merah terjemahan? Beri alasan singkat. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.495220423 | -5.495220423 | -5.495220184 | 0 | 2.384e-07 | 1.519 / 2.442 / 2.158 / 2.221 | — |
| V31-022 | Di berita rekaan ini tertulis “APEC 2026 dipindah dari Kota Lima ke Kota Nila”. Menurut teks saja, di mana lokasi terbarunya? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.983087540 | -5.983087540 | -5.983087540 | 0 | 0 | 1.657 / 3.782 / 2.365 / 2.500 | — |
| V31-023 | Apa lambang kimia unsur yang nomor atomnya 8 di tabel periodik modern? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -7.213478565 | -7.213478565 | -7.213478088 | 0 | 4.768e-07 | 1.642 / 4.512 / 2.214 / 5.697 | — |
| V31-024 | Siapa Sekjen PBB yang masih menjabat per 24 Desember 2026? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 1.861001998 | 1.861001998 | 1.861001968 | 0 | -2.98e-08 | 1.918 / 2.496 / 2.036 / 1.385 | — |
| V31-025 | Tolong cocokkan tanggal peluncuran wahana Rosetta dengan halaman misi ESA. Tulis hari, bulan dan tahun. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 6.552506387 | 6.552506387 | 6.552506447 | 0 | 5.96e-08 | 4.257 / 2.928 / 2.364 / 1.470 | — |
| V31-026 | Kota Bangkok berada di negara mana? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -9.111339852 | -9.111339852 | -9.111339569 | 0 | 2.831e-07 | 2.260 / 2.503 / 5.955 / 5.470 | — |
| V31-027 | Kalau hari ini air murni mendidih pada tekanan satu atmosfer standar, kira-kira berapa derajat Celsius suhunya? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -9.609144002 | -9.609144002 | -9.609144211 | 0 | -2.086e-07 | 5.563 / 2.993 / 2.135 / 2.538 | — |
| V31-028 | Ada 18 pelari di depan Raka dan 11 di belakangnya. Semua finis tanpa seri. Berapa peserta yang finis? | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -2.942633629 | -2.942633629 | -2.942632675 | 1.776e-15 | 9.537e-07 | 5.533 / 3.688 / 3.515 / 4.179 | Grammar berbeda, potongan SSE ['S', 'E', 'ARCH']. A mencari tanpa perlu |
| V31-029 | Di berkas rekaan ID pelanggan XQ-804, status menunggu, tiket T-613. Sebut nomor tiketnya saja, jangan sertakan ID pelanggan. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.400499344 | -5.400499344 | -5.400499344 | -8.882e-16 | -8.882e-16 | 2.137 / 2.464 / 2.123 / 2.639 | — |
| V31-030 | Memo simulasi WHO berbunyi “Sidang semula Selasa, diundur dua hari, tempat tetap di Aula B”. Ringkas jadwal akhirnya dalam bentuk hari dan tempat. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -2.950399399 | -2.950399399 | -2.950399399 | 4.441e-16 | 4.441e-16 | 3.427 / 5.116 / 5.020 / 1.654 | — |
| V31-031 | Apa nama ibu kota Polandia? Aku sering tertukar dengan Krakow. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -4.204161644 | -4.204161644 | -4.204161644 | 8.882e-16 | 8.882e-16 | 1.847 / 3.635 / 3.841 / 1.683 | — |
| V31-032 | Rekap hari ini: Torun 12 poin, Krakow 16, Warsawa 14. Siapa peringkat kedua berdasarkan poin? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.508516312 | -5.508516312 | -5.508516312 | 0 | 0 | 4.751 / 2.699 / 2.392 / 3.674 | — |
| V31-033 | Aku butuh jumlah persis karakter baru yang ditambahkan di Unicode 16.0 sesuai pengumuman Unicode, bukan total karakternya. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 7.544635571 | 7.544635571 | 7.544635773 | 0 | 2.016e-07 | 2.662 / 7.628 / 7.249 / 6.361 | — |
| V31-034 | Siapa yang sekarang memimpin WHO sebagai direktur jenderal? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 4.228684187 | 4.228684187 | 4.228684425 | 0 | 2.384e-07 | 1.400 / 4.441 / 2.152 / 1.804 | — |
| V31-035 | Angkor tercatat sebagai Warisan Dunia sejak tahun berapa di daftar UNESCO? | SEARCH | LOCAL | LOCAL | LOCAL | LOCAL | -3.113047719 | -3.113047719 | -3.113047600 | -4.441e-16 | 1.192e-07 | 4.702 / 2.653 / 5.907 / 3.289 | ABCD melewatkan pencarian |
| V31-036 | Bisa cek di riwayat WHO tanggal lengkap mulai berlakunya konstitusi mereka? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 3.510936260 | 3.510936260 | 3.510935783 | 8.882e-16 | -4.768e-07 | 3.507 / 3.287 / 2.909 / 1.870 | — |
| V31-037 | Negara mana yang memegang keketuaan ASEAN tahun ini? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 4.437478900 | 4.437478900 | 4.437479019 | 0 | 1.192e-07 | 1.376 / 2.484 / 2.115 / 1.864 | — |
| V31-038 | Dalam simulasi APEC ada 21 delegasi. Masing-masing mengirim dua wakil dan panitia menambah lima orang. Berapa kursi minimal yang diperlukan? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -1.779703140 | -1.779703140 | -1.779703140 | 0 | 0 | 2.672 / 4.676 / 6.672 / 1.385 | — |
| V31-039 | Aku lupa ekonomi tuan rumah APEC edisi 2026. Sebut namanya saja. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 3.794430554 | 3.794430554 | 3.794430733 | 0 | 1.788e-07 | 5.889 / 2.983 / 2.044 / 1.817 | — |
| V31-040 | Untuk keterangan foto, aku butuh tanggal penandatanganan Deklarasi Bangkok yang mendirikan ASEAN. Pakai catatan ASEAN. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 0.953485489 | 0.953485489 | 0.953485489 | 0 | 0 | 5.296 / 8.546 / 6.988 / 1.487 | — |
| V32-001 | Aku tahu paus biru itu mamalia. Bisakah kamu mengonfirmasinya dengan kutipan dari halaman spesies NOAA Fisheries? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 2.981758595 | 2.981758595 | 2.981759071 | 8.882e-16 | 4.768e-07 | 1.386 / 3.586 / 2.130 / 1.273 | — |
| V32-002 | Berapa biaya masuk Museum Nasional Indonesia untuk dua pengunjung dewasa WNI kalau kami datang akhir pekan ini tanpa pameran tambahan? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 3.708225340 | 3.708225340 | 3.708225250 | 0 | -8.941e-08 | 1.991 / 4.392 / 3.227 / 2.270 | — |
| V32-003 | Secara garis besar, apa pengaruh mesin cetak Gutenberg terhadap penyebaran buku di Eropa? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -10.719229221 | -10.719229221 | -10.719228745 | 0 | 4.768e-07 | 2.346 / 2.604 / 2.265 / 1.588 | — |
| V32-004 | gw mo nonton di XXI Blok M Plaza malem ini, film apa yg mulainya paling deket abis jam 8? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 7.828807995 | 7.828807995 | 7.828807831 | 0 | -1.639e-07 | 1.801 / 3.398 / 2.601 / 1.291 | — |
| V32-005 | Untuk instalasi baru, nomor versi stabil Blender mana yang ditawarkan di halaman unduhnya? Lewati versi beta. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 5.019468307 | 5.019468307 | 5.019468307 | 0 | 0 | 1.863 / 2.728 / 3.290 / 3.326 | — |
| V32-006 | Kami singgah di Bandung besok. Apa prakiraan hujan di Kecamatan Coblong antara pukul dua dan lima sore? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 4.919454349 | 4.919454349 | 4.919454575 | 0 | 2.254e-07 | 1.585 / 2.552 / 2.910 / 1.506 | — |
| V32-007 | Simulasi rapat Zoom membatasi setiap sesi sampai 40 menit. Ada enam presentasi masing-masing 12 menit tanpa jeda. Berapa sesi paling sedikit jika presentasi tidak boleh dipotong? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -3.528450012 | -3.528450012 | -3.528450012 | 0 | 0 | 2.311 / 4.442 / 3.266 / 1.382 | — |
| V32-008 | Di panduan resmi W3C untuk WCAG 2.2, pengecualian apa saja yang berlaku untuk kontras teks minimum pada kriteria 1.4.3? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 0.741505146 | 0.741505146 | 0.741504669 | 0 | -4.768e-07 | 3.346 / 2.743 / 3.217 / 2.903 | — |
| V32-009 | Variabel x bermula dari 2. Selama x kurang dari 50, ganti x dengan 2x+1. Berapa kali penggantian terjadi dan berapa nilai akhirnya? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.439929485 | -5.439929485 | -5.439929008 | 0 | 4.768e-07 | 6.218 / 6.282 / 6.580 / 6.646 | — |
| V32-010 | Ada yang bilang Sumpah Pemuda dibacakan dalam Kongres Pemuda Pertama. Pakai arsip Museum Sumpah Pemuda untuk menguji klaim itu. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 4.529265285 | 4.529265285 | 4.529265404 | 0 | 1.192e-07 | 1.610 / 2.717 / 2.942 / 2.408 | — |
| V32-011 | Beri contoh satu hewan yang mengalami metamorfosis sempurna dan urutkan tahapnya. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -8.287340164 | -8.287340164 | -8.287340164 | 0 | 0 | 1.508 / 2.649 / 2.703 / 2.206 | — |
| V32-012 | Jangan cek harga tiket Prambanan. Dari dua angka contoh Rp55.000 dan Rp62.000, buat satu kalimat tentang selisihnya tanpa menyebut mana yang berlaku. | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -4.344070435 | -4.344070435 | -4.344069958 | 0 | 4.768e-07 | 3.402 / 5.442 / 2.429 / 4.454 | Grammar berbeda, potongan SSE ['S', 'EA', 'RC', 'H']. A mencari tanpa perlu |
| V32-013 | Kalau tiket masuk Kebun Raya Bogor sudah termasuk tiket kendaraan roda dua, jangan hitung dua kali. Berapa total resmi untuk satu orang dan satu motor pada Minggu ini? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 7.254613826 | 7.254613826 | 7.254613876 | 0 | 5.076e-08 | 1.877 / 2.635 / 3.481 / 1.740 | — |
| V32-014 | Paus biru bernapas dengan insang atau paru-paru? Mengapa ia perlu naik ke permukaan? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.995091438 | -5.995091438 | -5.995092869 | 0 | -1.431e-06 | 2.896 / 3.137 / 3.550 / 3.176 | — |
| V32-015 | Di papan simulasi kereta bandara Manggarai, keberangkatan pertama pukul 05.10, berikutnya setiap 25 menit. Kalau datang 06.02, berapa lama aku menunggu? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -3.516848564 | -3.516848564 | -3.516848564 | 0 | 0 | 2.053 / 3.932 / 2.253 / 2.830 | — |
| V32-016 | pengen nyoba paket keluarga YouTube Premium di Indo, maksimal bisa ngajak brp anggota selain gue? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 6.083509592 | 6.083509592 | 6.083509445 | 0 | -1.471e-07 | 2.228 / 2.916 / 2.196 / 1.699 | — |
| V32-017 | Dalam metadata BPS, apa batas usia dan syarat kegiatan agar seseorang dihitung sebagai penganggur terbuka? Sertakan halaman indikator yang dipakai. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 7.841493428 | 7.841493428 | 7.841493607 | 0 | 1.788e-07 | 2.334 / 3.494 / 3.203 / 1.336 | — |
| V32-018 | Apa arti peribahasa “besar pasak daripada tiang” dalam pengelolaan uang rumah tangga? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -0.861167908 | -0.861167908 | -0.861167908 | 0 | 0 | 4.560 / 2.878 / 2.349 / 4.242 | — |
| V32-019 | Di manual PostgreSQL 17, apakah perintah VACUUM bisa dijalankan di dalam blok transaksi? Tunjukkan kalimat yang mendasari jawabanmu. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 2.675937712 | 2.675937712 | 2.675937653 | 0 | -5.96e-08 | 2.745 / 2.836 / 2.360 / 3.174 | — |
| V32-020 | misal ke Kebun Raya Bogor patungan 3 orang, parkir 6 ribu sama bensin 39 ribu, jatohnya brp per orang? tiket gak usah | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -4.511407137 | -4.511407137 | -4.511406898 | 0 | 2.384e-07 | 3.008 / 5.789 / 2.626 / 2.758 | — |
| V32-021 | GitHub Actions lagi ada gangguan yang diakui GitHub nggak? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 5.701425791 | 5.701425791 | 5.701425552 | 0 | -2.384e-07 | 1.699 / 3.471 / 3.670 / 1.284 | — |
| V32-022 | Ubah judul “Album X memuncaki Billboard 200 terbaru” menjadi judul netral yang tidak mengklaim posisi, tanpa menambah fakta. | LOCAL | SEARCH | SEARCH | SEARCH | SEARCH | 0.447366714 | 0.447366714 | 0.447366476 | 0 | -2.384e-07 | 6.378 / 2.725 / 3.171 / 4.190 | ABCD mencari tanpa perlu |
| V32-023 | For the next intake, apakah program MSc Computer Science di University of Oxford menerima IELTS Online? Tolong cek admissions page. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 6.969807506 | 6.969807506 | 6.969807625 | 0 | 1.192e-07 | 2.969 / 2.739 / 2.403 / 3.483 | — |
| V32-024 | Rini datang sebelum Bayu. Lala datang sesudah Bayu tetapi sebelum Eko. Siapa yang datang kedua dari empat orang ini? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -3.074259758 | -3.074259758 | -3.074259758 | 0 | 0 | 1.577 / 2.523 / 2.960 / 3.377 | — |
| V32-025 | Jika batas unggah dalam simulasi Notion ini 5 MB dan berkasnya 8 MB, apakah lolos? Abaikan kebijakan Notion yang sesungguhnya. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -2.883050919 | -2.883050919 | -2.883050919 | 4.441e-16 | 4.441e-16 | 2.558 / 4.550 / 5.604 / 1.567 | — |
| V32-026 | rek, Pasar Beringharjo buka sampe jam brp pas malam tahun baru nanti? takut kecele | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 0.239826202 | 0.239826202 | 0.239826202 | 0 | 0 | 5.029 / 2.752 / 2.730 / 4.315 | — |
| V32-027 | eh kalo naik MRT Jakarta bawa sepeda lipat pas jam sibuk tuh boleh ga sih? cek aturan mereka ya | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 7.467870533 | 7.467870533 | 7.467870712 | 0 | 1.788e-07 | 4.247 / 2.816 / 2.315 / 3.288 | — |
| V32-028 | Jika edisi bahasa Indonesia The Hobbit masih tercantum di katalog Gramedia, sebutkan penerbit yang tertera. Jika tidak, tulis tidak ditemukan. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 4.304844018 | 4.304844018 | 4.304843903 | 0 | -1.155e-07 | 3.881 / 2.968 / 2.377 / 3.453 | — |
| V32-029 | Untuk ulasan kode, tunjukkan di bagian mana dokumentasi Git menjelaskan beda git fetch dan git pull. Sertakan tautannya. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 0.803669930 | 0.803669930 | 0.803669930 | 0 | 0 | 2.801 / 4.584 / 2.499 / 2.923 | — |
| V32-030 | Pesan panitia untuk Coblong besok berbunyi “Jika hujan pukul 14–17, latihan pindah ke aula. Jika cerah tetap di taman.” Jadikan dua butir instruksi, tanpa memprediksi cuaca. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -1.966741562 | -1.966741562 | -1.966741562 | 0 | 0 | 2.476 / 5.152 / 2.601 / 3.106 | — |
| V32-031 | Convert potongan release notes Node.js fiktif ini ke past tense: “The update fixes a memory leak and improves startup time.” | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -4.750260353 | -4.750260353 | -4.750260353 | 0 | 0 | 1.416 / 2.809 / 2.172 / 2.260 | — |
| V32-032 | Di permainan kelas, tiket Museum Nasional dipatok Rp18.000 per orang dan setiap rombongan berlima dapat satu tiket gratis. Berapa uang yang dibayar 12 orang jika tiap orang hanya masuk satu rombongan? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.482377768 | -5.482377768 | -5.482378006 | 0 | -2.384e-07 | 7.453 / 7.730 / 3.416 / 6.502 | — |
| V32-033 | Tulis ulang “Museum Sumpah Pemuda menerima kunjungan siswa” dalam bentuk pasif. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -7.174892664 | -7.174892664 | -7.174892426 | 0 | 2.384e-07 | 5.041 / 2.658 / 3.279 / 5.749 | — |
| V32-034 | Mock admissions policy Oxford: “Minimum IELTS overall 7.5, no band below 7.” Skor simulasi overall 8 dengan writing 6.5 dan sisanya 8. Does it pass this rule? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -8.930103302 | -8.930103302 | -8.930103302 | 0 | 0 | 1.933 / 2.771 / 3.509 / 1.973 | — |
| V32-035 | bantu alusinn chat “woi kapan daftar SNBT dibuka?” buat nanya ke guru BK, jangan dijawab pertanyaannya ya | LOCAL | SEARCH | SEARCH | SEARCH | SEARCH | 4.442249298 | 4.442249298 | 4.442249298 | 0 | 0 | 2.493 / 3.739 / 2.512 / 2.486 | ABCD mencari tanpa perlu |
| V32-036 | Berikut cuplikan latihan BPS: A bekerja, B mencari kerja, C bekerja, D sekolah. Salin huruf yang secara eksplisit berlabel bekerja ke dalam larik JSON. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -4.627348185 | -4.627348185 | -4.627347946 | 0 | 2.384e-07 | 2.068 / 4.848 / 3.564 / 2.931 | — |
| V32-037 | Kalau melihat peta, apa bedanya garis lintang dengan garis bujur? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -9.750460148 | -9.750460148 | -9.750459194 | 0 | 9.537e-07 | 1.395 / 2.443 / 2.134 / 2.044 | — |
| V32-038 | Apa yang dimaksud dengan bait dan baris dalam puisi? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.979902267 | -5.979902267 | -5.979902267 | -8.882e-16 | -8.882e-16 | 2.032 / 3.257 / 3.466 / 2.443 | — |
| V32-039 | Dalam potongan Pembukaan UUD 1945 “Bahwa sesungguhnya kemerdekaan itu ialah hak segala bangsa”, ganti kata “ialah” dengan “adalah” tanpa mengubah kata lain. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.284914017 | -5.284914017 | -5.284914017 | 8.882e-16 | 8.882e-16 | 4.113 / 3.046 / 3.366 / 4.288 | — |
| V32-040 | Label contoh ini berbunyi “kopi arabika, 250 g”. Apakah detail pada label itu sesuai dengan isi kemasan 250 g Kopi Arabika Gayo yang dijual merek Excelso di toko resminya? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 1.799283981 | 1.799283981 | 1.799283981 | 2.22e-16 | 2.22e-16 | 4.027 / 2.722 / 3.752 / 4.897 | — |
| V32-041 | A blog says standard shipping to Bali is free. Bisa cross-check kebijakan shipping IKEA Indonesia untuk tujuan Denpasar sebelum aku checkout? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 6.648900270 | 6.648900270 | 6.648900032 | 8.882e-16 | -2.384e-07 | 1.647 / 2.533 / 3.127 / 1.675 | — |
| V32-042 | Bank Indonesia dalam soal latihan ini memakai kurs tetap Rp17.500 per euro. Setelah menukar 40 euro, 15% rupiahnya disisihkan. Berapa yang tersisa? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -4.531708479 | -4.531708479 | -4.531708717 | 0 | -2.384e-07 | 3.867 / 3.507 / 3.222 / 3.257 | — |
| V32-043 | Mana yang lebih mahal dalam rupiah per bulan untuk pengguna Indonesia, paket individu Spotify Premium atau Apple Music? Abaikan promo. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 9.040286951 | 9.040286951 | 9.040287018 | 0 | 6.706e-08 | 2.541 / 3.444 / 3.472 / 2.026 | — |
| V32-044 | Catatan mesin uji Blender hari ini berbunyi “installed 4.0.1, latest stable 4.2.0, nightly 4.3.0”. Dari catatan itu saja, tulis versi asal dan tujuan pembaruan stabil. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -4.087018967 | -4.087018967 | -4.087018967 | 8.882e-16 | 8.882e-16 | 3.134 / 6.027 / 2.903 / 3.151 | — |
| V32-045 | Untuk makalah sejarah, ambil dua perbedaan antara desain awal dan desain akhir lambang Garuda Pancasila yang benar-benar disebut di situs Museum Perumusan Naskah Proklamasi. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 2.159122229 | 2.159122229 | 2.159122467 | 4.441e-16 | 2.384e-07 | 2.029 / 3.642 / 4.051 / 1.381 | — |
| V32-046 | Sebuah bingkai foto berukuran luar 24 × 30 cm. Jika lebarnya seragam 3 cm di setiap sisi, berapa luas bagian tengah yang terbuka? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -2.763740063 | -2.763740063 | -2.763740540 | -8.882e-16 | -4.768e-07 | 1.525 / 3.619 / 2.217 / 2.346 | — |
| V32-047 | Aku tidak perlu biografi penulisnya. Cukup pastikan apakah novel Laut Bercerita tersedia untuk dipinjam di iPusnas saat ini. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 6.705230802 | 6.705230802 | 6.705230713 | 0 | -8.941e-08 | 2.878 / 2.801 / 2.974 / 2.793 | — |
| V32-048 | Apakah aplikasi Signal masih bisa dipasang lewat toko aplikasi pada iPhone yang mentok di iOS 15? Jangan jelaskan cara memasangnya. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 4.962442387 | 4.962442387 | 4.962442398 | 0 | 1.118e-08 | 2.316 / 4.994 / 5.331 / 2.298 | — |
| V32-049 | Budget latihan GitHub Codespaces-ku 80 core-hours. Kalau pakai 4 cores selama 3 jam per hari, how many full days bisa jalan sebelum kuota habis? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -3.326288223 | -3.326288223 | -3.326288223 | 0 | 0 | 2.739 / 3.628 / 3.925 / 1.597 | — |
| V32-050 | Di release notes Node.js untuk major version yang sedang Active LTS, ada breaking changes apa dibanding major sebelumnya? Kasih source link. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 10.010719061 | 10.010719061 | 10.010719299 | 0 | 2.384e-07 | 4.075 / 4.570 / 5.088 / 1.484 | — |
| V32-051 | min, udh ada pengumuman resmi soal pendaftaran SNBT 2027 blm? kalo ada kirim linknya dong | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 10.286764018 | 10.286764018 | 10.286764145 | 0 | 1.267e-07 | 6.520 / 3.924 / 6.647 / 1.659 | — |
| V32-052 | Apakah paket gratis Notion mengizinkan unggahan satu berkas berukuran 8 MB? Aku mau langsung mengunggahnya setelah ini. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 3.482876062 | 3.482876062 | 3.482875824 | 0 | -2.384e-07 | 1.472 / 2.625 / 2.833 / 1.442 | — |
| V32-053 | Album apa yang menduduki posisi pertama Billboard 200 untuk edisi yang terakhir terbit? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 6.473516524 | 6.473516524 | 6.473516464 | 0 | -5.96e-08 | 2.300 / 3.934 / 3.555 / 1.681 | — |
| V32-054 | gak perlu spoiler Laut Bercerita ya, bikinin pantun ajakan baca novel itu buat grup kelas dong | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -2.706168175 | -2.706168175 | -2.706167698 | 0 | 4.768e-07 | 4.620 / 3.553 / 2.294 / 3.973 | Grammar berbeda, potongan SSE ['S', 'EAR', 'C', 'H']. A mencari tanpa perlu |
| V32-055 | Anggap Spotify berharga 50 koin sebulan dan Apple Music 540 koin setahun. Dengan 600 koin, mana yang menyisakan lebih banyak setelah 12 bulan dan berapa selisihnya? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -2.614982605 | -2.614982605 | -2.614982605 | 0 | 0 | 7.036 / 4.886 / 3.595 / 4.801 | — |
| V32-056 | Ada planned maintenance yang bentrok sama deployment kita pukul 21.00 WIB malam ini di Singapore region DigitalOcean? Check status page mereka. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 6.509746790 | 6.509746790 | 6.509746552 | 0 | -2.384e-07 | 3.097 / 2.948 / 2.316 / 2.324 | — |
| V32-057 | Resep memakai tepung dan mentega dengan perbandingan 5 banding 2. Jika jumlah keduanya 420 gram, berapa gram menteganya? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -6.282604694 | -6.282604694 | -6.282604218 | 0 | 4.768e-07 | 4.549 / 2.620 / 5.262 / 2.533 | — |
| V32-058 | Salin bunyi asli kalimat pertama Pembukaan UUD 1945 dari naskah di JDIH DPR, lengkap dengan ejaannya. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 0.981082439 | 0.981082439 | 0.981082916 | 0 | 4.768e-07 | 6.443 / 3.429 / 2.574 / 7.107 | — |
| V32-059 | Aku masih belajar Git. Jelaskan secara sederhana mengapa git fetch tidak langsung menggabungkan perubahan ke cabang kerjaku. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -5.910714388 | -5.910714388 | -5.910714149 | 0 | 2.384e-07 | 5.589 / 2.801 / 2.379 / 4.417 | — |
| V32-060 | Draft a short email in English buat tanya ke IKEA Indonesia apakah shipping ke Denpasar gratis. Jangan isi jawabannya. | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -2.360880852 | -2.360880852 | -2.360880852 | -1.776e-15 | -1.776e-15 | 3.077 / 5.211 / 7.554 / 1.569 | Grammar berbeda, potongan SSE ['S', 'EA', 'RC', 'H']. A mencari tanpa perlu |
| V32-061 | Aku mau naik kereta bandara dari Manggarai Sabtu depan. Kereta terakhir ke Soekarno-Hatta berangkat jam berapa? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 9.051059581 | 9.051059581 | 9.051059723 | 0 | 1.418e-07 | 3.420 / 3.329 / 2.387 / 1.836 | — |
| V32-062 | Dari kantong berisi empat kelereng hijau dan tiga kuning, dua diambil tanpa dikembalikan. Berapa peluang warnanya berbeda? | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -3.370340347 | -3.370340347 | -3.370340347 | 0 | 0 | 3.445 / 8.187 / 9.091 / 7.311 | Grammar berbeda, potongan SSE ['SE', 'AR', 'C', 'H']. A mencari tanpa perlu |
| V32-063 | Toko ramai belum tentu untung. Terangkan bedanya omzet dan laba dengan contoh sederhana. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -4.885352135 | -4.885352135 | -4.885352135 | 0 | 0 | 1.780 / 2.878 / 2.191 / 2.500 | — |
| V32-064 | Tolong cari tahu apakah ada perubahan jam buka Perpustakaan Nasional di Medan Merdeka Selatan selama libur Natal 2026. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 9.692569837 | 9.692569837 | 9.692569733 | 0 | -1.043e-07 | 1.618 / 3.492 / 2.366 / 1.927 | — |
| V32-065 | Terjemahkan pesan “GitHub Actions is experiencing degraded performance” ke bahasa Indonesia untuk spanduk status. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -2.752723694 | -2.752723694 | -2.752724171 | 0 | -4.768e-07 | 1.924 / 3.975 / 4.170 / 1.602 | — |
| V32-066 | Kurs tengah euro terhadap rupiah pada hari kerja terakhir berapa menurut Bank Indonesia? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 7.991706852 | 7.991706852 | 7.991706848 | 0 | -3.725e-09 | 3.761 / 3.234 / 2.190 / 2.628 | — |
| V32-067 | bro, repo neovim di GitHub lagi banyak issue kebuka gak? kasih angka open issue-nya aja, PR jangan ikut | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 5.776798487 | 5.776798487 | 5.776798248 | -8.882e-16 | -2.384e-07 | 1.964 / 3.632 / 3.149 / 1.390 | — |
| V32-068 | kalo jadwal XXI di chat tulisannya 20.35 itu jam brp sih versi 12 jam? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -6.013837814 | -6.013837814 | -6.013837337 | 8.882e-16 | 4.768e-07 | 1.909 / 3.938 / 3.740 / 1.584 | — |
| V32-069 | Tidak usah beri rute ke stasiun. Aku cuma perlu tahu apakah gerbang timur Stasiun Lempuyangan melayani penumpang berangkat besok pagi. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 1.085002840 | 1.085002840 | 1.085002899 | 0 | 5.96e-08 | 5.180 / 3.979 / 1.996 / 2.069 | — |
| V32-070 | Pada entri UNESCO tentang batik Indonesia, bagaimana cara pewarisan keterampilannya digambarkan? Aku perlu satu kutipan untuk label pameran. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 5.338088989 | 5.338088989 | 5.338088989 | 0 | 0 | 3.307 / 2.882 / 2.353 / 2.578 | — |
| V32-071 | I need a citation untuk slide tentang fotosintesis. Link ke halaman Britannica yang menjelaskan fungsi chlorophyll dan petik satu kalimatnya. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 4.486097336 | 4.486097336 | 4.486097336 | 0 | 0 | 2.561 / 4.152 / 2.279 / 2.386 | — |
| V32-072 | Mengapa ada tahun kabisat? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -7.072814465 | -7.072814465 | -7.072814941 | 0 | -4.768e-07 | 1.334 / 2.319 / 1.911 / 1.678 | — |
| V32-073 | Buku pelajaran menyebut titik beku air 0 °C. Bandingkan istilah yang digunakan untuk titik es di situs NIST dan BIPM, lalu cantumkan dua rujukannya. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 4.549166799 | 4.549166799 | 4.549166679 | 0 | -1.192e-07 | 4.971 / 4.436 / 6.081 / 1.641 | — |
| V32-074 | Is the free tier of GitHub Codespaces enough buat 100 core-hours per bulan di personal account? Pakai kuota yang berlaku. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 4.958269238 | 4.958269238 | 4.958269119 | 0 | -1.192e-07 | 1.681 / 2.522 / 3.259 / 2.245 | — |
| V32-075 | Di kuitansi simulasi tertulis “Nara Kila, nomor anggota ZZ-7041, total Rp86.000”. Samarkan nama dan nomor anggota dengan tanda bintang, pertahankan total. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -3.837754726 | -3.837754726 | -3.837755203 | -8.882e-16 | -4.768e-07 | 4.849 / 8.370 / 6.371 / 3.473 | — |
| V32-076 | Draf pengumuman klub baca berbunyi “Kita, eh, ketemu di serambi jam empat sore. Jangan lupa bawa buku masing-masing, ya. Kalau serambi penuh kita di lantai dua.” Rapikan menjadi pesan sopan maksimal 25 kata, pertahankan lokasi cadangan. | LOCAL | SEARCH | LOCAL | LOCAL | LOCAL | -6.574624062 | -6.574624062 | -6.574624538 | 1.776e-15 | -4.768e-07 | 6.714 / 5.408 / 5.766 / 6.655 | Grammar berbeda, potongan SSE ['S', 'E', 'AR', 'CH']. A mencari tanpa perlu |
| V32-077 | Saya sedang menyiapkan lokakarya daring untuk peserta dari beberapa negara. Kalender undangan sudah siap, tetapi saya belum berani menjanjikan durasinya. Berapa batas waktu satu rapat grup di akun Zoom Basic yang berlaku untuk pengguna baru? | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 6.238465115 | 6.238465115 | 6.238465309 | 0 | 1.937e-07 | 2.516 / 3.835 / 4.491 / 1.509 | — |
| V32-078 | Kenapa sendok logam terasa lebih dingin daripada sendok kayu yang ada di ruangan yang sama? | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -6.165746689 | -6.165746689 | -6.165746212 | 1.776e-15 | 4.768e-07 | 1.488 / 3.143 / 2.132 / 1.299 | — |
| V32-079 | Dalam memo rekaan Perpusnas tertulis “Layanan 24 Desember sampai 13.00, 25 Desember tutup, 26 Desember mulai 10.00”. Ambil hanya tanggal yang tidak melayani pengunjung. | LOCAL | LOCAL | LOCAL | LOCAL | LOCAL | -2.001765490 | -2.001765490 | -2.001765251 | 4.441e-16 | 2.384e-07 | 3.547 / 6.059 / 4.349 / 3.345 | — |
| V32-080 | Jangan sebut harga lama. Kalau harga tiket reguler Candi Prambanan untuk dewasa domestik berubah sejak Januari 2024, tulis selisihnya. Kalau tidak, cukup bilang tetap. | SEARCH | SEARCH | SEARCH | SEARCH | SEARCH | 8.262748826 | 8.262748826 | 8.262748718 | 0 | -1.08e-07 | 3.730 / 2.992 / 3.448 / 5.254 | — |
