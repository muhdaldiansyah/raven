# 04 · Kernel IQ2 dan eksperimen paralel

[Indeks](README.md) · [Replay routing](05-routing-io.md) · [Peta bukti](07-bukti.md)

Semua pengujian di halaman ini memakai sebagian bobot asli dan input sintetis. Expert yang dipilih tetap. Disk, persiapan aktivasi, router, attention dan model lengkap berada di luar pengukuran. Durasi di tabel adalah median, kecuali tabel pembagian satu layer.

## Kernel terisolasi

| CPU, 78 matriks layer 0–25 | Waktu per putaran | Percepatan |
|---|---:|---:|
| Satu thread | 40,672 ms | 1× |
| Empat thread membagi baris | 10,880 ms | 3,74× |
| Empat thread membagi expert | 10,837 ms | 3,75× |

Delapan expert per layer, aktivasi Q8_K, 189.923.328 byte bobot per putaran, sembilan putaran setelah pemanasan. Pembagian per expert menang 8/9 kali dengan selisih hanya 0,043 ms. Ketiga hasil identik, 624 sampel lolos pemeriksaan terhadap dekuantisasi. IQ2_S, XS dan XXS masing-masing memakai 28, 25 dan 25 tensor. Durasi per tensor 165,8 / 124,2 / 122,8 µs. Bentuk dan ukuran format ikut berbeda. RSS puncak 205,57 MB.

| Metal, 42 matriks layer 26–39 | Median GPU | Median total |
|---|---:|---:|
| 14 graf, satu per layer | 5,725 ms | 9,587 ms |
| Satu graf independen | 4,792 ms | 5,161 ms |
| IQ2_S, 17 matriks | 2,207 ms | 2,547 ms |
| IQ2_XS, 20 matriks | 2,262 ms | 2,540 ms |
| IQ2_XXS, 5 matriks | 0,605 ms | 0,878 ms |

Kernel `MUL_MAT_ID` memakai aktivasi FP32. Semua 336 sampel lolos pemeriksaan numerik. RSS 223,67 MB. Penurunan waktu total 46,2% ketika digabung menjadi satu graf terjadi pada operasi independen. Dependensi antarlayer dan gate/up ke down belum dimodelkan pada tahap ini.

## CPU dan Metal dengan pekerjaan independen

| Jadwal | Total ms | CPU ms | GPU ms | Irisan ms |
|---|---:|---:|---:|---:|
| Berurutan | 19,166 | 10,937 | 7,736 | 0 |
| Paralel penuh | 11,029 | 10,961 | 8,656 | 8,656 |
| Tujuh kelompok | 11,464 | 11,030 | 5,752 | 5,752 |

Kolom adalah median terpisah. Paralel penuh menang 9/9 putaran, hemat 42,45%. Setiap kelompok berisi dua layer GPU serta tiga atau empat layer CPU. Jika diakumulasikan, 100% dan 93,2% durasi GPU beririsan dengan fase CPU pada kedua metode paralel. RSS 415,86 MB. Semua hasil cocok dengan referensi masing-masing perangkat. Pengukuran tidak membuktikan bahwa 40 layer token tunggal dapat berjalan bersamaan atau bahwa bandwidth DRAM tidak membatasi model.

## Delapan expert di dalam satu layer

Setiap layer diuji sendiri. Jalur mengikuti `SiLU(gate(x)) × up(x)` lalu down, sinkronisasi dan penjumlahan berbobot di CPU. Delapan expert dipadatkan ke slot lokal. Bobot penggabungan sintetis menurun dari 8/36 ke 1/36. Empat thread CPU. Satu pemanasan lalu 14 putaran per skenario. Total 3.920 pengukuran. Angka merupakan rata-rata median dari 40 layer.

| CPU / Metal | µs per layer | Tunggu dan baca GPU, µs | Jumlah layer tercepat |
|---|---:|---:|---:|
| 8 / 0 | 582,53 | — | 0 |
| **6 / 2** | **479,79** | 3,21 | **31** |
| 5 / 3 | 522,17 | 114,40 | 9 |
| 4 / 4 | 616,21 | 273,54 | 0 |
| 3 / 5 | 711,74 | 437,76 | 0 |
| 2 / 6 | 817,28 | 610,72 | 0 |
| 0 / 8 | 1.039,07 | 1.015,77 | 0 |

6/2 menghemat 17,64% terhadap 8/0. Jumlah median 6/2 sebesar 19,19 ms. Memilih pemenang tiap layer sesudah melihat hasil hanya menurunkannya menjadi 19,09 ms. 5/3 menang pada layer 13, 19–22 dan 26–29. Belum ada alasan menerapkan kebijakan khusus per layer. Mode 0/8 mengembalikan keluaran ke CPU tiap layer sehingga tidak mewakili inference Metal penuh.

RSS puncak 136,86 MB. Penggabungan hasil cocok dengan referensi masing-masing perangkat. Deviasi L2 relatif maksimum terhadap CPU saja 0,437% untuk 6/2. Termal nominal dan tidak ada swapout baru pada rangkaian microbenchmark. Temuan 6/2 perlu dibaca bersama [hasil routing nyata](05-routing-io.md).

Bukti di bawah `ora/` dalam `iq2bench`, `iq2metal`, `iq2parallel`, dan `intra8`. Masing-masing berisi `report.md` dan `times.csv`.
