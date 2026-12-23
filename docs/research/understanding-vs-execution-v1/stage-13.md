# Tahap 13 — Orientasi tujuan dan fungsi Python terhadap penalaran bebas

**Tidak ada kondisi yang memenuhi syarat unggul atas penalaran bebas (R).** R menjawab benar 6 dari 8 soal, orientasi tujuan (G) 7, Python (A) 6, dan gabungan keduanya (B) 6. Sesuai aturan yang dibekukan sebelum inferensi, keputusannya adalah **pertahankan R**.

## Ringkasan

| Metrik | R · bebas | G · tujuan | A · Python | B · tujuan + Python |
|---|---:|---:|---:|---:|
| Jawaban benar | 6/8 | 7/8 | 6/8 | 6/8 |
| Prosedur benar | — | — | 5/8 | 5/8 |
| Pasangan lengkap | 2/4 | 3/4 | 2/4 | 3/4 |
| Terpotong | 1/8 | 1/8 | 1/8 | 3/8 |
| Median token keluaran | 1.601 | 1.062 | 1.564 | 2.739 |
| Total token keluaran | 14.032 | 13.977 | 15.075 | 22.492 |
| Median latensi | 25,0 dtk | 19,2 dtk | 25,4 dtk | 45,8 dtk |
| Total waktu inferensi | 234 dtk | 240 dtk | 262 dtk | 379 dtk |

Format baris akhir R dan G selalu persis ketika jawabannya benar. Latensi hanya pengamatan, diukur satu kali dengan daya baterai.

## Metode

Protokol lengkap, prompt, dan aturan keputusan ada di [stage-13-protocol.md](stage-13-protocol.md).

- **Panggilan.** Tepat 32, tanpa pemanasan, pengulangan, galat, atau perbaikan kode. Setiap kondisi menjawab delapan soal baru dari empat narasi.
- **Konfigurasi.** Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0, seed 271828, maksimum 4.096 token.
- **Pembekuan.** Protokol, soal, kunci, evaluator, dan sandbox diberi hash sebelum inferensi. Semua hash masih cocok setelahnya, dan ke-32 permintaan aktual sama dengan protokol. Evaluator lolos 69 pemeriksaan dengan contoh benar dan salah.

## Hasil per soal

✂ berarti respons mencapai batas 4.096 token. Kolom terakhir memuat token keluaran R / G / A / B.

| Soal | Kunci | R | G | A | B | Token |
|---|---:|---|---|---|---|---|
| K1 · Kekayaan bersih | 845 | ✓ | ✓ | ✓ | ✓ | 1517 / 1720 / 1955 / 2430 |
| K2 · Saldo kas | 780 | ✓ | ✓ | ✓ | ✓ | 797 / 998 / 1040 / 1459 |
| K3 · Milik perusahaan | 200 | ✗ ✂ | ✓ | ✗ 188 | ✗ 188 ✂ | 4096 / 3751 / 2646 / 4096 |
| K4 · Fisik di River | 110 | ✓ | ✓ | ✓ | ✗ ✂ | 1716 / 1125 / 1882 / 4096 |
| K5 · Tersedia | 41 | ✗ 35 | ✗ ✂ | ✓ jawaban, ✗ prosedur | ✓ jawaban, ✗ prosedur ✂ | 1685 / 4096 / 1245 / 4096 |
| K6 · Aktif | 39 | ✓ | ✓ | ✗ ✂ | ✓ | 2884 / 924 / 4096 / 3048 |
| K7 · Semua anggota | 130 | ✓ | ✓ | ✓ | ✓ | 614 / 710 / 1106 / 1519 |
| K8 · Bersertifikat | 58 | ✓ | ✓ | ✓ | ✓ | 723 / 653 / 1105 / 1748 |

K1, K2, K7, dan K8 diselesaikan semua kondisi. **Seluruh perbedaan berasal dari empat soal K3–K6.**

Kode B pada K3 dan K5 diambil dari blok yang selesai sebelum respons terpotong, sesuai aturan evaluator.

## Keputusan menurut aturan yang dibekukan

| Kontras | Unggul | Kalah | Bersih | Dapat ditafsirkan |
|---|---|---|---:|---|
| Tujuan: G–R | K3 | — | +1 | Ya |
| Tujuan: B–A | K6 | K4 | 0 | Ya |
| Python: A–R | K5 | K6 | 0 | Ya |
| Python: B–G | K5 | K3, K4 | −1 | Tidak, G sudah 7/8 |
| Prosedur: B–A | K6 | K4 | 0 | Ya |

- **Tujuan tidak memenuhi syarat.** Gabungan bersih +1 dari 16, sedangkan syaratnya +3.
- **Python tidak memenuhi syarat.** Satu-satunya kontras yang dapat ditafsirkan bernilai 0, sedangkan syaratnya +2.
- **Prosedur B tidak lebih baik daripada A.** Keduanya 5/8.

Hasil ini tidak membuktikan bahwa kedua strategi tidak berguna. Delapan soal hanya dapat menunjukkan pengaruh yang besar, dan pengaruh sebesar itu tidak terlihat.

### Apakah pemotongan mengubah kesimpulan?

Tidak. Enam respons terpotong: R pada K3, G pada K5, A pada K6, dan B pada K3, K4, serta K5. Jika nilai terakhir yang dinyatakan dalam penalaran ikut dihitung, R menjadi 7, G 8, A 7, dan B tetap 6. Selisih G–R tetap +1 dan B–A menjadi −1. Hitungan ini dibuat setelah melihat hasil dan tidak menggantikan skor resmi.

## Mengapa gagal

| Kasus | Yang terjadi | Jenis |
|---|---|---|
| K3 · A, B | Mengurangi 12 generator milik pelanggan yang dikembalikan, padahal tidak pernah dimiliki perusahaan. Hasil 188 | Relevansi peristiwa |
| K3 · R | Membuat kesalahan yang sama, lalu memperbaikinya sendiri menjadi 200. Terpotong saat memeriksa ulang | Tidak selesai |
| K4 · B | Menganggap generator yang masih di jalan akhirnya tiba. Hasil 121, terpotong sebelum kode selesai | Relevansi peristiwa |
| K5 · R | Menganggap server dari reservasi yang dibatalkan "hilang dari sistem", bukan kembali tersedia. Hasil 35 | Pasangan dampak |
| K5 · G | Menyatakan 41 berkali-kali, tetapi totalnya 105, bukan 96. Terus mencari kesalahan sampai terpotong | Tidak selesai |
| K5 · A, B | Jawaban 41 benar, tetapi jumlah pada peristiwa ditulis langsung dalam kode | Prosedur tidak umum |
| K6 · A | Mencapai 39 berkali-kali, lalu berputar pada tafsir kalimat terakhir sampai terpotong | Tidak selesai |

### Relevansi peristiwa

Dinilai manual oleh Claude Opus 5.6 tanpa penyamaran kondisi, sehingga lebih lemah daripada skor otomatis. Pada A dan B, uji sensitivitas program mendukung pembacaan ini.

- **Instruksi tujuan tidak mencegah kesalahan relevansi.** B menilai setiap peristiwa secara eksplisit pada K3, tetapi tetap menulis bahwa pengembalian barang pelanggan mengurangi kepemilikan. G benar pada peristiwa yang sama.
- **Dampak akhir yang salah**, dari 50 peristiwa per kondisi dan dicocokkan dengan tabel beku: R 1 (pembatalan pada K5), G 0, A 1 (pengembalian pada K3), B 3 (pengembalian pada K3, pengiriman dan kerusakan pada K4). Dua kesalahan B pada K4 berasal dari satu anggapan. Jumlah ini terlalu kecil untuk membedakan kondisi.
- **Tidak ada peristiwa yang terlewat.** Setiap respons menyebut semua peristiwa pada soalnya.
- **Label dan perhitungan dapat berbeda.** Pada K2, G menulis bahwa tiga pembayaran membuat kas "meningkat lalu menurun", tetapi menghitungnya dengan benar.

### Pemeriksaan diri

Empat respons menemukan bahwa jumlah server tidak lagi 96. R dan A pada K6 memperbaikinya, meski A kemudian terpotong sebelum menulis fungsi. R pada K5 membenarkan totalnya yang salah, dan G pada K5 tidak pernah selesai. Pemeriksaan diri kadang berhasil dan kadang gagal. Empat kasus dalam satu narasi belum cukup untuk menilai keandalannya.

### Prosedur

Sepuluh program lulus angka asli, ketiga variasi, dan seluruh 200 masukan acak. Dua program lain (K5 pada A dan B) memberi jawaban benar, tetapi gagal pada ketiga variasi dan hanya cocok pada 7 dari 200 masukan acak. Keduanya menulis jumlah peristiwa langsung dalam kode. B secara eksplisit menganggap parameter seperti `cancelled` bukan jumlah pada cerita, sedangkan A tidak menjelaskan alasannya. **Jawaban benar tidak cukup untuk menyimpan sebuah program sebagai prosedur.**

## Batasan

- **Setengah soal terlalu mudah.** Empat soal tidak membedakan kondisi, sehingga ukuran efektifnya lebih kecil daripada delapan.
- **Satu keluaran per kondisi.** Variasi antar pengulangan atau antar susunan prompt tidak diukur, sehingga selisih satu soal tidak dapat dibedakan dari kebetulan.
- **Batas 4.096 token** memengaruhi keempat kondisi, terutama B.
- **Python mengukur seluruh strategi,** bukan eksekusi saja.
- **Soal, evaluator, dan penilaian manual dibuat Claude.** GPT-6.3 Astra meninjau laporan ini satu kali (lihat di bawah).

## Implikasi

1. **R tetap menjadi baseline dan pilihan utama** untuk soal seperti ini. Bukti saat ini belum membenarkan tambahan instruksi tujuan atau jalur Python demi ketepatan.
2. **Python tetap kandidat untuk prosedur yang dapat dipakai ulang,** dengan syarat diuji pada masukan lain. Pemeriksaan sederhana dengan mengubah parameter dapat menemukan program yang menyalin angka.
3. **Paket instruksi tujuan ini belum memenuhi ambang adopsi.** Hasilnya tidak berlaku untuk semua instruksi penalaran. G memperoleh skor tertinggi tanpa tambahan total token, sehingga pengaruh kecil tetap mungkin. Kegagalan yang tersisa adalah salah menilai peristiwa, menyalin angka ke dalam kode, dan tidak berhenti setelah memperoleh jawaban.

Kandidat tahap berikutnya, belum disetujui: apakah beberapa jawaban R dengan pemungutan suara mengalahkan satu jawaban R pada soal yang lebih sulit? Pendekatan ini tidak menambah instruksi atau struktur, dan biayanya mudah dihitung.

Keberatan terkuat dari Astra: belum ada bukti bahwa kesalahan antarsampel cukup beragam untuk diperbaiki dengan suara terbanyak. Pada suhu 0 dan seed tetap, pengulangan dapat memberi jawaban identik, sedangkan menaikkan suhu adalah faktor baru. Desainnya perlu membandingkan suara terbanyak dengan satu sampel dari distribusi yang sama dan dengan R pada suhu 0, serta mencatat biaya dan korelasi kesalahan.

## Tinjauan independen

GPT-6.3 Astra Medium meninjau respons mentah, evaluator, dan laporan ini satu kali secara read-only. Verdict-nya **valid dengan koreksi**. Skor, penerapan aturan keputusan, hash, dan hitungan ulang respons terpotong dinyatakan sesuai bukti. Semua temuan diperiksa ulang pada data mentah dan terbukti.

| Tingkat | Temuan | Koreksi |
|---|---|---|
| Sedang | A pada K6 juga mendeteksi dan memperbaiki total server | Klaim pemeriksaan diri diubah dari tiga dan satu menjadi empat dan dua |
| Sedang | Satuan hitung kesalahan relevansi tercampur, dan peristiwa yang terlewat tidak dilaporkan | Dihitung per peristiwa. B berubah dari 2 menjadi 3 |
| Sedang | Kesimpulan tentang instruksi penalaran terlalu luas | Dibatasi pada paket instruksi yang diuji |
| Rendah | Penjelasan kegagalan prosedur K5 kurang tepat | Kecocokan 7/200 dan perbedaan A dan B dicatat |

Astra tidak menjalankan ulang sandbox, 69 pemeriksaan evaluator, arsip SSE, atau waktu pembekuan. Versi setelah koreksi belum ditinjau ulang.

## Berkas

| Berkas | Isi |
|---|---|
| [protocol.json](stage-13/protocol.json) | Ke-32 permintaan |
| [tasks.py](stage-13/tasks.py), [keys.json](stage-13/keys.json) | Soal, kunci, variasi, dan masukan acak |
| [raw.jsonl](stage-13/raw.jsonl) | Permintaan, respons, token, dan hash |
| [scores.json](stage-13/scores.json) | Skor dan kode yang diambil |
| [experiment.py](stage-13/experiment.py) | Runner dan evaluator. `score` menilai ulang tanpa inferensi |

Aliran SSE mentah ada di `runs/stage-13-sse.gz`, yang diabaikan Git.
