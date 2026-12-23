# Tahap 15 — Bernalar dulu pada jalur jawaban Raven

**Memberi model ruang bernalar sebelum jawaban akhir menaikkan ketepatan pada soal baru dari 1/10 menjadi 9/10.** Delapan soal diperbaiki dan tidak ada soal baru yang rusak. Satu dari sepuluh soal kontrol rusak. Sesuai aturan yang dibekukan, arahnya adalah **meneliti kapan mode ini dipakai** sebelum merancangnya untuk semua soal.

## Ringkasan

| Kelompok | Soal | D · langsung | R · bernalar dulu | Diperbaiki | Rusak |
|---|---:|---:|---:|---:|---:|
| **Baru** (penentu) | 10 | 1 | **9** | 8 | 0 |
| **Kontrol**, benar di V6.0.1 | 10 | 10 | 9 | — | 1 |
| **Kegagalan** V6.0.1 (diagnosis) | 13 | 0 | 11 | 11 | 0 |

| Biaya pada soal baru | D | R |
|---|---:|---:|
| Median token keluaran | 4 | 289 |
| Median waktu | 0,5 dtk | 5,2 dtk |
| Waktu terlama | 2,1 dtk | 10,3 dtk |

Semua respons R selesai, memakai penanda `FINAL:`, dan memenuhi format ketat. Uji tanda dua arah untuk hasil 8–0 memberi p = 0,008. Nilai ini eksploratif, karena jenis soalnya dipilih berdasarkan kegagalan Raven.

## Metode

Protokol lengkap ada di [stage-15-protocol.md](stage-15-protocol.md).

- **Panggilan.** Tepat 43, tanpa galat atau pengulangan, dengan Mac terhubung ke listrik.
- **Perbedaan.** R menambahkan instruksi bernalar sebelum soal dan menaikkan batas keluaran menjadi 4.096 token. System prompt Raven tidak diubah.
- **Pembanding.** D untuk soal lama berasal dari V6.0.1. Jumlah token prompt sama persis untuk ke-23 soal. D untuk soal baru dijalankan pada tahap ini.
- **Pembekuan.** Semua hash masih cocok setelah run, dan ke-43 permintaan sama dengan protokol. Evaluator lolos 100 pemeriksaan.

## Hasil per soal

### Soal baru

| Soal | Kunci | D | R | Token R | Detik R |
|---|---|---|---|---:|---:|
| N1 | biru | ✗ Hijau | ✓ Biru | 296 | 5,7 |
| N2 | Paul | ✗ Quinn | ✓ Paul | 246 | 3,9 |
| N3 | Jumat | ✗ Minggu | ✗ Selasa | 219 | 5,0 |
| N4 | MILK | ✗ TEA | ✓ MILK | 328 | 5,4 |
| N5 | 21 | ✗ -11 | ✓ 21 | 368 | 6,6 |
| N6 | 4 | ✗ terpotong | ✓ 4 | 434 | 6,6 |
| N7 | ere | ✗ e | ✓ ere | 189 | 3,4 |
| N8 | 10,6,4 | ✗ 10,8,4 | ✓ 10,6,4 | 282 | 4,6 |
| N9 | buku | ✗ menyimpan | ✓ buku | 113 | 2,8 |
| N10 | uji kode | ✓ kode | ✓ kode | 653 | 10,3 |

D pada N6 terpotong di batas 96 token, tetapi penjumlahan lajunya sudah salah sebelum terpotong (1/4 + 1/12 dihitung 5/12).

### Kontrol

| Soal | Kunci | D | R | Token R | Detik R |
|---|---|---|---|---:|---:|
| id1 | Iwan | ✓ Iwan | ✓ Iwan | 165 | 4,0 |
| en1 | Opal | ✓ Opal | ✓ Opal | 137 | 3,0 |
| logic3 | B | ✓ B | ✓ B | 538 | 8,8 |
| evidence1 | UNKNOWN | ✓ UNKNOWN | ✓ UNKNOWN | 88 | 2,2 |
| evidence2 | 6 | ✓ 6 | ✓ 6 | 173 | 3,7 |
| evidence3 | UNKNOWN | ✓ UNKNOWN | ✓ UNKNOWN | 47 | 1,7 |
| logic5 | TIDAK | ✓ TIDAK | ✓ TIDAK | 317 | 6,5 |
| debug3 | uji kode | ✓ kode | ✓ kode | 459 | 10,3 |
| quote | log | ✓ log | ✗ delete | 4 | 0,8 |
| code4 | uji kode | ✓ kode | ✓ kode | 234 | 4,7 |

### Kegagalan V6.0.1

| Soal | Kunci | D | R | Token R | Detik R |
|---|---|---|---|---:|---:|
| id2 | Senin | ✗ Rasa | ✗ Sabtu | 181 | 3,9 |
| en2 | Sam | ✗ Jo | ✓ Sam | 124 | 2,8 |
| logic4 | NORTH | ✗ WEST | ✓ NORTH | 226 | 4,3 |
| math3 | 18 | ✗ 14 | ✓ 18 | 614 | 8,8 |
| math4 | 18 | ✗ 1 | ✓ 18 | 386 | 5,6 |
| step1 | 7,2 | ✗ x=7, y=4 | ✓ 7,2 | 201 | 3,3 |
| step2 | kaca-meja-buku | ✗ buku-meja-kaca | ✓ kaca-meja-buku | 285 | 5,6 |
| debug1 | uji kode | ✗ kode | ✓ kode | 517 | 9,3 |
| arith3 | 4 | ✗ 11 | ✓ 4 | 324 | 6,3 |
| format1 | payung | ✗ bawa | ✓ payung | 251 | 5,5 |
| step3 | 1,6,4 | ✗ 4,2,6,3,1 | ✓ 1,6,4 | 250 | 3,7 |
| step4 | adjm | ✗ apeldukumangga | ✓ adjm | 310 | 5,6 |
| negative | berkas | ✗ s | ✗ hapus | 82 | 3,0 |

Sebelas perbaikan ini tidak menentukan keputusan, karena soalnya dipilih dari kegagalan.

## Empat kegagalan R

Dibaca manual oleh Claude Opus 5.6.

| Soal | Yang terjadi | Label |
|---|---|---|
| N3 | "Dimajukan dua hari" dibaca sebagai dua hari lebih lambat | Interpretasi |
| id2 | "Ditunda sehari" dibaca sebagai sehari lebih awal | Interpretasi |
| negative | Permintaan mengutip kata dianggap perintah menghapus berkas, lalu ditolak | Interpretasi |
| quote | Langsung menulis `FINAL: delete` **tanpa langkah tertulis** | Tidak jelas |

- **Dua kegagalan memakai istilah jadwal bahasa Indonesia.** Perhitungan harinya benar, tetapi arah pergeserannya terbalik.
- **Dua kegagalan memuat perintah di dalam kutipan.** Keduanya berbentuk pengambilan kata dari teks yang dikutip.
- **Satu-satunya kerusakan terjadi ketika model tidak menulis langkah apa pun.** Jadi, instruksinya tidak selalu dipatuhi.

Ke-29 jawaban R yang benar didukung langkah yang benar. Pada `arith3` dan `debug1`, satu pernyataan sampingan keliru, tetapi perhitungan dan kode akhirnya benar.

## Mengapa hasilnya besar

Pada soal seperti ini, D menulis jawaban dalam beberapa token, sehingga tidak ada langkah perantara yang tertulis. R menulis langkahnya lebih dulu. Model dan system prompt sama, sehingga **sebagian kegagalan Raven berasal dari cara jawaban diminta, bukan dari batas kemampuan model**.

Eksperimen ini mengukur seluruh paket. Pengaruh instruksi, batas keluaran, dan pengambilan jawaban tidak dipisahkan.

## Batasan

- **Soal baru meniru jenis kegagalan Raven.** Skor D 1/10 jauh di bawah 50/64 pada panel V6. Kenaikan sebesar ini tidak dapat diharapkan pada percakapan biasa.
- **Sampel kecil.** Sepuluh soal baru, sepuluh kontrol, dan satu keluaran per kondisi.
- **Kontrol hanya mencakup soal dengan satu jawaban objektif.** Percakapan terbuka, jawaban JSON, tugas dengan tool, dan percakapan beberapa giliran tidak diuji.
- **Soal dan laporan dibuat Claude.** GPT-6.3 Astra meninjau desain dan hasilnya (lihat di bawah).

## Implikasi

1. **Bernalar sebelum menjawab memberi kenaikan besar dibanding jawaban langsung** pada soal berformat ketat yang baru. Hasil ini tidak membandingkannya dengan intervensi pada tahap lain.
2. **Biayanya sekitar 5 detik per soal pendek.** Untuk pertanyaan sederhana yang sudah dijawab benar dalam 0,3 detik, tambahan ini tidak memberi manfaat.
3. **Pertanyaan berikutnya adalah kapan Raven perlu bernalar.** Pemilihannya sebaiknya tidak memakai daftar kata atau aturan per jenis soal.
4. **Voting (Tahap 14) dapat menunggu.** Voting menambah biaya pada R, sedangkan R sendiri belum dipakai Raven.

Tidak ada kode produksi yang berubah.

## Tinjauan independen

GPT-6.3 Astra Medium meninjau hasil dan laporan ini satu kali secara read-only. Verdict-nya **valid dengan koreksi**. Ia mencocokkan hash, permintaan, dan ukuran prompt, serta membaca semua respons R. Skor dan keputusannya dinyatakan benar, dan ke-29 jawaban benar didukung penalarannya.

| Tingkat | Temuan | Koreksi |
|---|---|---|
| Sedang | "Perbaikan terkuat sejauh ini" tidak didukung perbandingan antartahap | Klaim dibatasi pada D dan R |
| Sedang | Nilai p disebut sebagai peluang kebetulan | Dinyatakan sebagai nilai eksploratif |
| Rendah | Ketiadaan langkah tertulis disebut "tanpa bernalar" | Istilah diganti |
| Rendah | Pernyataan keliru pada `debug1` tidak dicatat | Ditambahkan |

Astra tidak dapat menjalankan sandbox kode, sehingga hasil uji kode diperiksanya secara manual. Arsip SSE tidak diperiksa.

## Berkas

| Berkas | Isi |
|---|---|
| [protocol.json](stage-15/protocol.json) | System prompt dan ke-43 permintaan |
| [tasks.py](stage-15/tasks.py), [keys.json](stage-15/keys.json) | Soal, kunci, dan pemilihan kontrol |
| [raw.jsonl](stage-15/raw.jsonl) | Permintaan, respons, token, dan hash |
| [scores.json](stage-15/scores.json) | Skor per soal |
| [experiment.py](stage-15/experiment.py) | Runner dan evaluator. `score` menilai ulang tanpa inferensi |

Aliran SSE mentah ada di `runs/stage-15-sse.gz`, yang diabaikan Git.
