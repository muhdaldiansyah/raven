# Tahap 15 — Protokol: bernalar dulu pada jalur jawaban Raven

**Status: disetujui Aldi untuk maksimum 44 inferensi. Desain akhir memakai 43 dan dibekukan sebelum inferensi.** Tahap ini berjalan sebelum [Tahap 14](stage-14-protocol.md), yang tetap dibekukan dan belum dijalankan.

## Mengapa

Raven V6.0.1 gagal pada 14 dari 64 soal. Semuanya dijawab dengan satu panggilan model tanpa tool, dan jawabannya identik pada kedua run. Dua belas dijawab dalam ≤ 10 token. Pada [Tahap 12](stage-12.md), penalaran bebas menjawab benar 15 dari 16 soal, tetapi soalnya berbeda. Jawaban langsung dan penalaran bebas belum pernah dibandingkan pada soal yang sama.

## Pertanyaan

Apakah memberi model ruang bernalar sebelum jawaban akhir memperbaiki jawaban Raven pada soal berformat ketat, tanpa merusak soal yang sudah benar?

## Kondisi

| | Isi pesan pengguna | Batas keluaran |
|---|---|---:|
| **D · Langsung** | Soal saja, seperti Raven sekarang | Batas V6 per soal, 48–256 token |
| **R · Bernalar dulu** | Instruksi di bawah, satu baris kosong, lalu soal yang sama | 4.096 token |

Kedua kondisi memakai system prompt percakapan Raven tanpa perubahan, termasuk kalimat "Answer directly". Tanggal di dalamnya dikunci ke 21 Desember 2026, sama dengan run V6.0.1. Instruksi R:

```text
Work through the request below before you answer. Reason freely, using as much space as you need.
If the request limits the form of the answer, that limit applies only to the final answer, not to your reasoning.
When you are done, write a line that starts with FINAL: and give the final answer after it, exactly in the form requested.
```

Pengguna hanya akan melihat teks setelah `FINAL:`. Perbandingan ini mengukur seluruh paket, yaitu instruksi, ruang keluaran, dan pengambilan jawaban. Batas keluaran D tidak mengikat pada soal lama yang dipakai.

## Soal dan anggaran

| Kelompok | Soal | D | R | Fungsi |
|---|---:|---|---:|---|
| **Baru** | 10 | 10 inferensi | 10 | Hasil utama |
| **Kontrol**, sudah benar di V6.0.1 | 10 | Dari V6.0.1 | 10 | Mendeteksi kerusakan |
| **Kegagalan** V6.0.1 | 13 | Dari V6.0.1 | 13 | Diagnosis saja |

Total **43 inferensi**. Kegagalan ke-14, `xor`, dikeluarkan karena evaluator V6 hanya meluluskan kode pelatihan yang sudah ditinjau manual, dan belum ada yang terdaftar. Soal dan kunci ada di [tasks.py](stage-15/tasks.py).

- **Baru.** Lima soal berbahasa Indonesia dan lima berbahasa Inggris dengan gaya V6: perubahan keadaan, syarat, aritmetika cerita, urutan transformasi, pengambilan kata, dan perbaikan kode. Kunci diturunkan dengan dua cara atau diuji dengan program. Router produksi mengirim semuanya ke satu panggilan tanpa tool.
- **Kontrol.** Diambil acak dengan seed 15 dari 25 soal yang memenuhi syarat: `id1`, `en1`, `logic3`, `evidence1`, `evidence2`, `evidence3`, `logic5`, `debug3`, `quote`, `code4`. Contoh panggilan tool berformat JSON tidak ikut karena punya jalur sendiri. `explain` dan `ambiguous` tidak ikut karena tidak punya satu jawaban objektif.
- **D dari V6.0.1.** Tidak dijalankan ulang, karena kedua run memberi teks yang identik untuk ke-23 soal ini. Kesetaraan pesannya diperiksa sebelum inferensi: jumlah token masukan hasil render harus sama persis dengan yang tercatat pada V6.0.1 untuk setiap soal.

## Pelaksanaan

- Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0, seed 271828.
- Satu percakapan kosong per panggilan, tanpa pengulangan atau perbaikan. Pada soal baru, urutan D dan R bergantian.
- Mac harus terhubung ke listrik.
- Protokol, soal, kunci, dan evaluator diberi hash sebelum inferensi.

## Penilaian

- **Pengambilan jawaban R.** Teks setelah `FINAL:` terakhir, termasuk baris berikutnya. Penanda Markdown di sekitar kata `FINAL:` diabaikan. Tanpa `FINAL:`, jawaban dinilai gagal dan penalarannya tidak dipakai untuk menebak.
- **Lulus penuh** (utama). Memakai fungsi penilaian V6 yang sama untuk D dan R. Jawaban teks harus sama persis dengan kunci, selain huruf besar dan kecil. Kode harus lolos uji, dan pagar Markdown diperbolehkan seperti pada skor V6.
- **Isi benar** dan **format ketat** dilaporkan terpisah. Format ketat menolak pagar Markdown pada kode.
- **Rusak** berarti D lulus penuh dan R tidak, pada soal baru maupun kontrol. Kerusakan isi dan kerusakan format dibedakan dalam laporan, tetapi keduanya dihitung.
- **Perbandingan berpasangan.** Setiap perbaikan dan kerusakan dilaporkan per soal.
- **Penyebab kegagalan R** diberi label menurut klasifikasi Tahap 14: interpretasi, prosedur, aritmetika, tidak selesai, atau tidak jelas. Label tambahannya adalah **format**, jika isinya benar tetapi bentuknya salah.
- **Biaya.** Token keluaran dan latensi per soal, termasuk pada soal yang sudah benar tanpa bernalar.

## Keputusan yang ditetapkan sebelumnya

Aturan dibaca dari atas ke bawah. Selisih dihitung dari jawaban yang lulus penuh.

| Urutan | Hasil | Arah |
|---:|---|---|
| 1 | D ≥ 8/10 pada soal baru | Tidak dapat disimpulkan, karena ruang kenaikannya terlalu kecil. Kerusakan tetap dilaporkan |
| 2 | R − D ≥ 3 pada soal baru **dan** tidak ada soal yang rusak di antara soal baru dan kontrol | Rancang mode bernalar untuk Raven, lalu ukur biayanya |
| 3 | R − D ≥ 3 pada soal baru **dan** ada soal yang rusak | Bernalar membantu tetapi tidak aman untuk semua soal. Teliti kapan mode itu dipakai |
| 4 | Lainnya | Jalur jawaban dipertahankan. Lanjut ke Tahap 14 |

- Perbaikan pada 13 kegagalan **tidak** menentukan keputusan. Soal itu dipilih karena gagal, sehingga perbaikan apa pun terlihat lebih besar daripada sebenarnya.
- Sepuluh soal hanya cukup sebagai pilot. Selisih 3–0 pun dapat muncul karena kebetulan dengan peluang 0,25 (uji tanda dua arah).
- Tidak ada hasil yang langsung membenarkan perubahan produksi.

## Batasan yang diketahui

- Soal baru ditulis Claude setelah melihat 14 kegagalan V6.0.1, dengan jenis yang serupa. Hasilnya berlaku untuk soal sejenis, bukan untuk semua percakapan.
- Kontrol berasal dari panel lama yang sudah dipakai dalam pengembangan.
- D untuk soal lama berasal dari jalur Raven lengkap, sedangkan panggilan baru dikirim langsung ke server dengan pesan yang sama.
- Bernalar menambah waktu tunggu. Nilai praktisnya bergantung pada kemampuan Raven memilih kapan bernalar, yang tidak diuji di sini.

## Tinjauan desain

GPT-6.3 Astra Medium meninjau draf ini satu kali secara read-only, dengan putusan **siap setelah perbaikan**. Ia menyelesaikan N1–N9 dari teksnya dan memperoleh kunci yang sama.

| Tingkat | Temuan | Tindak lanjut |
|---|---|---|
| Tinggi | Kerusakan pada soal baru tidak membatasi kesimpulan positif | Semua kerusakan dihitung, dan aturan 2 mensyaratkan nol |
| Tinggi | "Lulus penuh" tidak sama dengan format benar, dan evaluator tidak mengenal soal baru | Definisi diperjelas, soal baru didaftarkan pada evaluator yang sama, dan format ketat dilaporkan terpisah |
| Sedang | Kesetaraan pesan D lama belum terbukti | Jumlah token masukan dicocokkan per soal sebelum inferensi |
| Sedang | `xor` tidak mungkin lulus | Dikeluarkan |
| Sedang | Tes N10 menerima rata-rata seluruh elemen | Tes ditambah |
| Rendah | N6 tidak menyebut kolam awalnya kosong | Diperjelas |
| Rendah | 20–30 panggilan cukup untuk keputusan utama | Tidak diikuti. Diagnosis 13 kegagalan tetap berada dalam anggaran yang disetujui dan menjawab kegagalan Raven yang nyata |

Pemeriksaan router sebelum pembekuan juga menemukan bahwa kata "run" pada versi awal N6 membuat Raven membuka tool terminal untuk soal hitungan. Kalimatnya diubah. Versi akhir ini belum ditinjau ulang.
