# Raven V3.3 · Optimasi Candidate Scoring

24 Desember 2026 · MacBook Air M2 16 GiB · Qwen4-35B-A3B Ora 2,6 bpw · b13368 · basis Raven 8b190f9

**Rekomendasi riset — USE_DIRECT_LOGITS.** D mempertahankan 120/120 keputusan B, termasuk tiga kesalahan historis. Waktu rata-rata turun 0,931 detik (25,20%). D melewati target rerata 2,8 detik dengan selisih kecil 35,6 ms. Keunggulan ini belum menjamin latensi serupa pada sesi lain. Implementasi ini khusus eksperimen, memerlukan dylib Darwin terpisah dan tidak diaktifkan di Raven.

[Protokol](protocol.md) · [Inspeksi source dan review](runtime_inspection.md) · [Tabel lengkap](tables.md) · [120 soal](tables.md#seluruh-120-pertanyaan) · [Seluruh selisih dan kegagalan](tables.md#perbedaan-dan-kesalahan-bersama) · [Metrik](metrics.json) · [Galat per soal](numerical_equivalence.json) · [Jurnal](results/sessions.jsonl)

## Hasil utama

| Metrik | A Grammar | B Full Scoring | C Optimized API | D Direct Logits |
|---|---:|---:|---:|---:|
| Benar | 111/120 | 117/120 | 117/120 | 117/120 |
| Akurasi | 92,50% | 97,50% | 97,50% | 97,50% |
| Balanced accuracy | 92,86% | 97,54% | 97,54% | 97,54% |
| Presisi SEARCH | 87,30% | 96,49% | 96,49% | 96,49% |
| Recall SEARCH | 98,21% | 98,21% | 98,21% | 98,21% |
| F1 SEARCH | 92,44% | 97,35% | 97,35% | 97,35% |
| Presisi / recall LOCAL | 98,25 / 87,50% | 98,41 / 96,88% | 98,41 / 96,88% | 98,41 / 96,88% |
| Macro F1 | 92,50% | 97,49% | 97,49% | 97,49% |
| FP / FN / invalid | 8 / 1 / 0 | 2 / 1 / 0 | 2 / 1 / 0 | 2 / 1 / 0 |
| Sama dengan B | 114 | 120 | 120 | 120 |
| Sama dengan jalur historis masing-masing | 120 | 120 | 120 | 120 |
| Rerata (s) | 3,052 | 3,696 | 3,345 | 2,764 |
| Median (s) | 2,549 | 3,272 | 2,926 | 2,366 |
| p95 (s) | 6,378 | 6,282 | 6,580 | 6,361 |
| Timer server (s) | 3,048 | 2,431 | 2,491 | 2,761 |
| Residu (ms) | 3,65 | 1.265,05 | 854,30 | 3,56 |
| Body rata-rata (byte) | 1.452 | 24.819.038 | 24.819.037 | 621 |
| Total waktu keputusan (s) | 366,21 | 443,48 | 401,42 | 331,73 |
| Token input / output | 15.870 / 271 | 15.870 / 120 | 15.870 / 120 | 15.870 / 120 |

120 inference per arm, satu per keputusan. A memproduksi teks melalui SSE. B/C/D memakai satu posisi prediksi dan mengabaikan token sampel. Waktu keputusan mencakup menunggu respons lengkap. Predicted_ms 0,001 pada B/C/D tidak dapat dipakai untuk menyimpulkan kecepatan decoding. Jumlah forward pass internal tidak diekspos. A memiliki TTFT rata-rata 2,918 detik dan kecepatan decode yang dilaporkan 9,93 tok/s. Rincian prompt, kategori, matriks, biaya dan ekstrem ada di [tabel](tables.md#hasil-utama).

## Kesetaraan

- Teks soal cocok dengan kedua panel asal, 64 LOCAL dan 56 SEARCH. Hash pesan cocok dengan kedua arm historis, panjang input sama dan seluruh arm memberi urutan token prompt identik per soal. Hash per soal untuk token hasil render lama tidak tersedia. Contoh template sintetis termasuk batas satu token LOCAL 37787 dan SEARCH 42106 cocok dengan snapshot. Semua 480 cache_n nol.
- Margin B persis sama dengan scoring historis. Dua nilai logit float32 dan indeks baris identik pada B/C/D di semua 120 soal. Peringkat dan log-probabilitas yang dilaporkan B/C juga identik. Pengurangan setelah normalisasi di B memberi perbedaan maksimum 1,78 × 10⁻¹⁵ nat terhadap C.
- Galat absolut D dibanding B memiliki median 1,19 × 10⁻⁷, p95 4,77 × 10⁻⁷ dan maksimum 1,43 × 10⁻⁶ nat (V32-014), seluruhnya di bawah batas 2 × 10⁻⁵. Galat relatif maksimum 6,43 × 10⁻⁷. Perbedaan absolut terbesar pada probabilitas relatif sekitar 1,04 × 10⁻⁷. Perbandingan dua logit pada tensor B sendiri memberi galat margin yang sama. Ini konsisten dengan pembulatan jalur probabilitas float32. Tidak ada perubahan tanda. Margin terkecil 0,239826 nat pada V32-026. Panel ini tidak memastikan kesetaraan bit atau perilaku tepat di sekitar seri.
- D menghasilkan rasio probabilitas antarkandidat. Tidak ada probabilitas absolut, massa, atau peringkat global dari D. Peringkat di tabel berasal dari B yang mengembalikan seluruh kosakata. Nilai relatif belum terkalibrasi. E tidak dijalankan karena normalisasi global tidak diperlukan untuk hipotesis keputusan dan akan menambah kerja pada jalur yang diukur.

## Penghematan B ke D

| Komponen per keputusan | Baseline | Optimized | Penghematan absolut | Penghematan % |
|---|---:|---:|---:|---:|
| Wall | 3,6957 s | 2,7644 s | 0,9312 s | 25,20% |
| Runtime terlapor | 2,4306 s | 2,7609 s | −0,3303 s | −13,59% |
| Di luar timer | 1.265,05 ms | 3,56 ms | 1.261,49 ms | 99,72% |
| Body HTTP | 24.819.038 B | 621 B | 24.818.416 B | 99,9975% |
| Baca body | 8,167 ms | 0,090 ms | 8,077 ms | 98,90% |
| Parsing dan scoring | 472,401 ms | 0,145 ms | 472,256 ms | 99,97% |
| CPU klien | 500,27 ms | 7,89 ms | 492,38 ms | 98,42% |
| CPU server | 2.211,15 ms | 1.517,93 ms | 693,21 ms | 31,35% |

**Apa yang dihemat.** Pelaporan seluruh distribusi mahal di kedua sisi. B menghabiskan 407,8 ms untuk parsing dan 64,6 ms untuk scoring. Setelah mengurangi kedua waktu itu dan pembacaan body, 784,5 ms belum teratribusi. Timer tidak memisahkan penyalinan, alokasi, sorting, softmax, konstruksi respons, serialisasi, antrean, transport lengkap atau pembebasan objek. Durasi baca body saja tidak mengukur seluruh transfer. CPU proses dan wall tumpang tindih. Pemeriksaan serta pembacaan dua float di D rata-rata 6,81 µs sebelum write. Pembacaan FD dan keputusan Python sekitar 78 µs. Body maksimum D 626 byte, ditambah 24 byte lokal. Total 74.531 byte HTTP ditambah 2.880 byte lokal, dibanding 2.978.284.502 byte body B. Telemetri lokal juga berjalan pada baseline.

**Tanpa komponen native baru.** C mengurangi CPU klien 83,24% dan waktu total 9,48%, masih mengirim seluruh kosakata. Server CPU justru naik 1,55% pada rerata sampel, dengan interval selisih mencakup nol. C membutuhkan pemeliharaan parser khusus b13368 dan tidak mengecek massa global. B paling sederhana untuk audit distribusi lengkap. A cukup memakai GBNF bawaan dan parser lama, tetapi membuat enam pencarian tak perlu lebih banyak daripada D.

**Dibanding Grammar.** D lebih cepat pada 75/120 soal, rerata hemat 0,287 s (9,41%). Dibanding B, D lebih cepat pada 91/120, namun p95 D justru 79 ms lebih tinggi. Interval eksploratif 95% untuk penghematan rerata D sebesar 0,067–0,508 s terhadap A dan 0,698–1,175 s terhadap B. Lihat [bootstrap blok](tables.md#selisih-berpasangan-eksploratif). Waktu runtime D lebih tinggi daripada B walaupun prompt identik. Fluktuasi antarpermintaan, urutan, tekanan memori dan efek sistem belum terisolasi. Penghematan berasal dari pemrosesan output. Pada D sendiri waktu kini didominasi prefill. Tidak ada bukti komputasi inti model lebih cepat.

## Kegagalan dan batas bukti

- V31-035 meminta tanggal pencatatan Angkor di daftar UNESCO. Keempat arm memilih LOCAL. Oracle mengharuskan verifikasi sumber walaupun tahunnya stabil.
- V32-022 dan V32-035 hanya meminta penyuntingan judul Billboard dan pelunakan pesan tentang SNBT. Semua arm memilih SEARCH. Tugas transformasi dapat selesai dari masukan. Model mungkin memperlakukan topik di dalam kutipan sebagai permintaan fakta. Penyebab internal belum terbukti.
- Hanya A salah pada V31-028 serta V32-012, 054, 060, 062 dan 076. Dua soal penalaran dan empat tugas lokal dengan konteks beragam diarahkan ke SEARCH. Potongan SSE di tabel tidak membuktikan urutan ID token. Tidak ada regresi terhadap scoring lama. Ini panel regresi yang sudah pernah dilihat. Akurasi mengukur routing, bukan kualitas jawaban atau efektivitas pencarian.

## Resource dan operasi

Satu sesi 1.730,44 s (28 menit 50 detik) termasuk startup 20,03 s dan preflight. Panel 1.698,80 s termasuk lima jeda 30 detik. Jumlah waktu keputusan 1.542,84 s. Tidak ada error teknis panel, restart, retry, atau sel hilang. Di luar panel terdapat 3 inference bridge, 6 probe B/C/D dan 3 pemeriksaan pemanasan V3.2. Satu startup pra-uji gagal akibat opsi linker dan satu impor skrip sempat gagal, keduanya sebelum panel. [Rincian](runtime_inspection.md#catatan-pra-uji).

1.696 sampel mencatat tekanan normal 1.643, peringatan 53 dan kritis 0. Swap sistem 819,75 → 600,25 MiB (−219,50 MiB). RSS puncak tersampel server 3,343 GiB, runner 0,256 GiB, gabungan simultan 3,498 GiB. RSS tidak mengukur seluruh unified memory. Puncak singkat dapat terlewat dan proses yang sama dapat mempertahankan alokasi arm sebelumnya. Seluruh 126 pemeriksaan pmset tanpa peringatan tercatat, tetapi tidak menyediakan status daya CPU. Throttling dan utilisasi GPU tidak dapat dipastikan. Tidak ada koneksi di luar loopback dalam jalur eksperimen. Pembatasan sandbox dan audit socket diwarisi dari desain V3.2. Tidak ada perubahan kebijakan produksi.

## Keputusan engineering

D memenuhi seluruh target numerik dan performa titik pada perangkat ini. Mempertahankan verifikasi produksi dan isolasi akses mengurangi risiko, tetapi tidak membuktikan keamanan menyeluruh. Ukuran direktori artefak sekitar 1,5 MiB di disk. Binary llama-server dan libllama tetap asli. Ada biaya native berupa observer arm64 50.728 byte, ABI spesifik commit, validasi ulang saat upgrade, dan korelasi FD yang hanya layak pada permintaan serial terkendali. Untuk pemakaian lebih luas, antarmuka selective logits resmi dengan identitas permintaan akan lebih mudah dipelihara. Perbandingan bisa diperluas secara matematis ke beberapa kandidat satu token dengan posisi yang sama. Kandidat multi-token memerlukan likelihood sekuens. Keduanya belum diuji di sini. Proyeksi selektif dan reuse prefiks hanya peluang riset mendatang. Tidak ada integrasi produksi.

## Reproduksi dan audit

Dari root repo di mesin dengan aset terverifikasi dan toolchain Apple clang 21.0.0 (clang-2100.4.1.1), gunakan perintah berikut untuk memeriksa hasil yang ada.

```sh
(cd experiments/web_v3_3 && shasum -a 256 -c freeze.sha256)
python3 -B -m experiments.web_v3_3.analyze
PYTHONPATH=tests python3 -B -m unittest experiments.web_v3_3.tests test_ora test_runtime_command test_runtime_profiles test_runtime_metrics test_web test_web_auto test_context_capacity_v2 test_context_projection
```

98 tes terfokus dan regresi lulus dalam sandbox offline. Pemanggilan awal tanpa PYTHONPATH=tests gagal mengimpor test_runtime_profiles dari test_ora. Seluruhnya lulus setelah jalur modul tes disertakan. Suite peer dan suite penuh tidak dijalankan. Lihat [freeze](freeze.sha256) dan [manifest keluaran](outputs.sha256).

Perintah peluncuran asli berikut hanya untuk direktori hasil baru yang kosong tanpa subdirektori results. Runner menolak menimpa hasil. Jangan menjalankannya kembali untuk audit. Opsi --resume hanya untuk sesi terputus dengan freeze sama. Generator V3.1 menggunakan tanggal mesin sehingga preflight akan menolak tanggal selain snapshot 2026-12-24. Jangan mengubah jam sistem. Reproduksi lintas tanggal memerlukan injeksi tanggal snapshot khusus di harness terpisah dengan pemeriksaan hash yang sama.

```sh
d=experiments/web_v3_3
tmp=$(mktemp -d)
sh "$d/build.sh" "$tmp"
bash "$d/offline.sh" "$tmp/tap.dylib"
```

SHA-256 dylib eksperimen `acf857389139f45150e3dea14bb5740105f7a8c77dc3e6e218414f2286dd0d3d`. Build memakai -O2 -Wall -Wextra -Werror -dynamiclib, install name @rpath/v33.dylib dan libllama lokal sesuai [build.sh](build.sh). Tidak ada model atau binary dalam hasil.
