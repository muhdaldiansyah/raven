# Tahap 13 — Protokol: relevansi peristiwa terhadap tujuan

**Status: disetujui Aldi untuk 32 inferensi (R, G, A, B) dan dibekukan sebelum inferensi.** Dasarnya adalah usulan Aldi pada 22 Desember 2026 dan [desain Astra](candidate-goal-relevance.md). Baseline mengikuti [Tahap 12](stage-12.md).

## Pertanyaan

1. Seberapa baik Qwen menyelesaikan soal baru ketika bebas bernalar?
2. Apakah strategi menulis fungsi Python yang dijalankan evaluator menambah ketepatan?
3. Apakah meminta model menilai dampak setiap peristiwa terhadap tujuan menambah ketepatan?

## Kondisi

| | Jawaban langsung setelah bernalar | Fungsi Python |
|---|---|---|
| **Penalaran biasa** | R | A |
| **Penalaran berorientasi tujuan** | G (usulan tambahan) | B |

Usulan awal memuat R, A, dan B, yaitu 24 inferensi. Dalam desain itu, B berbeda dari R pada dua hal sekaligus, dan pertanyaan 3 hanya diuji di dalam kondisi Python. G melengkapi desain menjadi 2×2 dengan tambahan delapan inferensi (total 32). Setiap pertanyaan lalu memiliki 16 perbandingan berpasangan: Python dari A–R dan B–G, tujuan dari G–R dan B–A. Tinjauan Astra juga memilih 32.

Kontras Python mengukur **strategi keseluruhan**: format keluaran, parameter bernama, tuntutan berlaku umum, dan eksekusi. Kontras ini tidak mengisolasi eksekusi. Nama parameter juga dapat membantu A dan B memisahkan kategori. R dan G sengaja tidak menerima daftar itu agar R tetap menjadi penalaran bebas tanpa struktur. Kontras tujuan mengukur seluruh paket instruksi tujuan, termasuk tambahan panjang penalaran.

### Prompt

Prompt disusun dari bagian berikut, dipisahkan satu baris kosong, lalu diikuti soal. Tidak ada contoh atau istilah domain.

**Pembuka, semua kondisi**

```text
Solve the following problem. Reason freely, using as much space as you need, before you give the final result.
```

**Tujuan, hanya G dan B**

```text
In your reasoning, first state exactly which quantity the question asks for. Then, for each event, decide whether it increases, decreases or does not change that quantity, and why.
```

**Penutup R dan G**

```text
Finish with the final answer alone on the last line, in this form:
ANSWER: your final answer
```

**Penutup A dan B**

```text
Finish with one Python code block that defines this function and returns the final answer:
{signature}
The parameters are the quantities given in the problem. The function must stay correct when their values change, so compute the result from the parameters and do not copy numbers from the problem into the code.
```

Kedua soal dalam satu pasangan memakai tanda tangan fungsi yang sama dan lengkap, sehingga daftar parameter tidak membocorkan besaran yang relevan.

## Soal

Delapan soal baru dari empat narasi, dua berbahasa Indonesia dan dua berbahasa Inggris. Teks, kunci, dan variasi ada di [tasks.py](stage-13/tasks.py). Kunci dihitung dengan pembukuan lengkap dan rumus ringkas terpisah, lalu dicocokkan.

| Pasangan | Tujuan pertama | Tujuan kedua | Kunci asli |
|---|---|---|---|
| K1–K2 · koperasi | Kekayaan bersih | Saldo kas | 845, 780 |
| K3–K4 · generator | Total milik perusahaan | Fisik di satu lokasi | 200, 110 |
| K5–K6 · server | Tersedia | Aktif | 41, 39 |
| K7–K8 · klub | Seluruh anggota | Anggota bersertifikat | 130, 58 |

Setiap pasangan memuat besaran yang relevan untuk satu tujuan dan netral untuk tujuan lain, dalam kedua arah. Tiga set angka tersembunyi per narasi dibekukan sebelum inferensi. Ditambah 200 masukan acak yang sah per narasi dengan seed tetap, juga tanpa inferensi. Tambahan ini perlu karena Astra menemukan rumus salah yang lolos semua masukan awal.

### Dampak peristiwa pada angka asli

Tabel ini dibekukan untuk membaca penalaran. Angka 0 berarti netral. Urutannya mengikuti narasi.

| Soal | Nilai awal | Dampak setiap peristiwa |
|---|---:|---|
| K1 | 775 | pinjaman 0, pembelian 0, pendapatan +95, pelunasan 0, penjualan +15, biaya −40 |
| K2 | 640 | pinjaman +180, pembelian −60, pendapatan +95, pelunasan −120, penjualan +85, biaya −40 |
| K3 | 215 | pengiriman 0, peminjaman 0, konsinyasi 0, pembelian +10, pengembalian 0, kerusakan −6, penjualan −19 |
| K4 | 105 | pengiriman +28, peminjaman −16, konsinyasi +24, pembelian 0, pengembalian −12, kerusakan 0, penjualan −19 |
| K5 | 35 | mulai dipakai 0, selesai +6, pembatalan +6, perbaikan +4, reservasi baru −8, kerusakan −2 |
| K6 | 34 | mulai dipakai +14, selesai −9, pembatalan 0, perbaikan 0, reservasi baru 0, kerusakan 0 |
| K7 | 120 | bergabung +18, sertifikasi 0, keluar −11, kedaluwarsa 0, tamu 0, kembali +3 |
| K8 | 46 | bergabung +7, sertifikasi +15, keluar −4, kedaluwarsa −6, tamu 0, kembali 0 |

## Pelaksanaan

- Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0, seed 271828, maksimum 4.096 token.
- Satu inferensi per kondisi per soal, tanpa pengulangan, perbaikan kode, atau pemanasan. Urutan kondisi dirotasi antar soal.
- Protokol, kunci, dan evaluator diberi hash sebelum inferensi. Permintaan dan respons mentah disimpan seperti Tahap 12.
- Program dijalankan di [sandbox yang ada](../../../experiments/tetra/pyv2/worker.py).

## Penilaian

Semua skor utama otomatis. Aturan berikut dibekukan bersama evaluator dan diuji dengan contoh benar dan salah sebelum inferensi.

- **Jawaban teks.** Memakai normalisasi Tahap 12. Satuan, `.0`, pemisah ribuan, dan Markdown tidak mengubah nilai.
- **Kode.** Diambil dari blok kode berpagar terakhir yang mendefinisikan `solve`. Parameter diberikan menurut urutan. Hasil harus berupa satu bilangan yang sama dengan kunci. Kode tidak diperbaiki.
- **Kegagalan.** Setiap kegagalan masuk satu kelompok: terpotong, tanpa jawaban atau fungsi, galat kode, atau nilai salah.

| Ukuran | Kondisi | Definisi |
|---|---|---|
| **Ketepatan jawaban** (utama) | Semua | Nilai pada baris `ANSWER:` atau hasil fungsi pada angka asli sama dengan kunci |
| **Ketepatan prosedur** (utama) | A, B | Fungsi lulus angka asli, ketiga variasi, dan 200 masukan acak. Kelulusan sebagian dilaporkan terpisah |
| **Pasangan lengkap** | Semua | Kedua soal dalam pasangan benar |
| **Sensitivitas per besaran** | A, B | Setiap parameter dinaikkan satu satuan. Perubahan hasil harus sama dengan kunci, termasuk nol untuk besaran netral |
| **Format persis** | R, G | Baris terakhir persis `ANSWER: <kunci>` |
| Token dan latensi | Semua | Dicatat sebagai pengamatan |

R dan G tidak menghasilkan prosedur yang dapat dijalankan ulang. Ketahanan terhadap variasi karena itu hanya membandingkan A dan B. Pembedaan peristiwa relevan dan netral dinilai manual dari penalaran keempat kondisi terhadap tabel dampak di atas. Skor manual ini bersifat sekunder karena penilainya mengetahui kondisinya. Peristiwa yang tidak disebut dicatat terpisah dari peristiwa yang salah dinilai.

## Keputusan yang ditetapkan sebelumnya

Delapan soal dari empat narasi terlalu sedikit untuk kesimpulan statistik. Ambang berikut adalah pilihan praktis untuk menyaring arah. Aturan dibaca berurutan.

1. **Ruang kenaikan.** Sebuah kontras ketepatan hanya ditafsirkan jika kondisi pembandingnya benar ≤ 6/8. Jika R ≥ 7/8, G–R dan A–R tidak dapat menunjukkan peningkatan yang berarti.
2. **Syarat unggul.** Untuk tujuan (G–R, B–A) dan Python (A–R, B–G):
   - jika kedua kontras dapat ditafsirkan, gabungannya unggul bersih ≥ 3 dari 16 dan tidak ada yang negatif;
   - jika hanya satu, kontras itu unggul bersih ≥ 2 dari 8 dan hasilnya dianggap lebih lemah;
   - keunggulan muncul pada minimal dua narasi, dan jumlah pasangan lengkap tidak turun.
3. **Prosedur.** Dinilai terpisah: B unggul atas A ≥ 2 dari 8 pada minimal dua narasi.

| Hasil | Implikasi |
|---|---|
| Tujuan memenuhi syarat | Replikasi pada narasi baru |
| Python memenuhi syarat | Teliti strategi kode, lalu pisahkan pengaruh eksekusi dari penulisan rumus |
| Hanya prosedur B yang unggul | Potensi untuk prosedur yang dapat dipakai ulang |
| Tidak ada yang memenuhi syarat | Pertahankan R |
| Semua kondisi ≤ 3/8 | Selain hasil di atas, selidiki pelacakan peristiwa sebelum menambah struktur |

Tidak ada hasil yang langsung membenarkan perubahan produksi.

## Batasan yang diketahui

- Tingkat kesulitan belum diuji. Uji coba memerlukan inferensi di luar anggaran.
- Angka soal kecil. Pada Tahap 10–11, aritmetika bertahap Qwen tidak menunjukkan kesalahan. Keunggulan A atas R lebih mungkin berasal dari penulisan rumus daripada ketelitian eksekusi.
- Soal ditulis Claude setelah melihat kegagalan terdahulu dan masih berpusat pada perubahan status.

## Tinjauan desain

GPT-6.3 Astra Medium meninjau draf ini satu kali secara read-only, dengan verdict **siap setelah perbaikan**. Ia menyelesaikan kedelapan soal dari teksnya dan memperoleh kunci yang sama.

| Temuan | Tindak lanjut |
|---|---|
| Kontras Python tidak mengisolasi eksekusi | Klaim dipersempit menjadi strategi keseluruhan |
| Rumus salah dapat lolos semua masukan | Direproduksi. 200 masukan acak menolaknya pada 63 kasus |
| Aturan keputusan dapat bertentangan | Aturan diurutkan dan syarat penyebaran narasi ditambahkan |
| Sensitivitas parameter berbeda dari relevansi peristiwa | Ukuran dipisahkan dan tabel dampak dibekukan |
| Evaluator belum cukup ditentukan | Aturan ekstraksi dan kegagalan ditulis |
| Dua kejanggalan teks dan variasi | Diperbaiki |

Versi setelah perbaikan belum ditinjau ulang. Runner dan evaluator dibuat setelah tinjauan ini dan diuji tanpa inferensi ([experiment.py](stage-13/experiment.py)).

Dua aturan diperjelas dalam kode sebelum pembekuan. Penyebaran narasi dihitung dari selisih bersih gabungan kontras yang dapat ditafsirkan. Jumlah pasangan lengkap juga dibandingkan secara gabungan pada kontras yang sama.
