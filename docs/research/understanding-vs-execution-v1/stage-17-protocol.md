# Tahap 17 — Protokol: uji integrasi bernalar dulu di Raven

**Status: disetujui Aldi untuk maksimum 204 inferensi dan dibekukan sebelum inferensi.** Dasarnya adalah [Tahap 16](stage-16.md). Aldi memilih menguji A dan M sekaligus.

## Pertanyaan

Jika Raven bernalar dulu di dalam aplikasinya sendiri, apakah ketepatannya naik tanpa merusak jawaban benar, percakapan beberapa giliran, atau percakapan terbuka, dengan waktu tunggu yang masih wajar?

## Prototipe

[prototype.py](stage-17/prototype.py) mengganti dua fungsi Raven di dalam proses uji. Tidak ada berkas produksi yang berubah.

- **Catatan.** Instruksi A atau M disisipkan sebagai pesan terpisah tepat sebelum pertanyaan, melalui mekanisme referensi sementara yang sudah dimiliki Raven. System prompt tidak berubah.
- **Tampilan.** Hanya teks setelah `FINAL:` yang ditampilkan dan dialirkan. Jika penandanya tidak ada, seluruh jawaban ditampilkan. Jika tidak ada teks setelah penanda, Raven menyatakan bahwa jawaban akhir tidak ada dan kasusnya dihitung sebagai jawaban hilang.
- **Pemeriksaan tindakan palsu.** Pemeriksaan bawaan Raven diterapkan lagi pada teks akhir, sebelum ditampilkan dan disimpan.
- **Riwayat.** Hanya pertanyaan dan jawaban akhir yang disimpan. Catatan dan langkah tidak ikut.
- **Cakupan.** Jalur tool dan jawaban JSON tidak berubah. Pada jawaban yang diberi catatan, batas keluaran adalah 2.048 token, yaitu bawaan Raven. D memakai batas V6 per soal pada panel dan 2.048 token pada bagian lain. Batas pada setiap permintaan aktual diperiksa saat run.

| Kebijakan | Catatan |
|---|---|
| **D** | Tidak ada. Raven seperti sekarang, diukur dengan alat yang sama |
| **A** | Instruksi A dari Tahap 16, tanpa perubahan |
| **M** | Instruksi M dari Tahap 16, tanpa perubahan |

Berbeda dari Tahap 15–16, catatan dan pertanyaan kini berupa dua pesan. Uji offline prototipe lolos semua pemeriksaan, termasuk pengambilan jawaban dari semua respons tahap sebelumnya, isi riwayat, dan aliran teks yang terpotong di sembarang tempat.

## Bahan uji

Semua kebijakan menjalankan bahan yang sama. Soal baru ada di [tasks.py](stage-17/tasks.py).

| Bagian | Isi | Panggilan per kebijakan |
|---|---|---:|
| **Panel V6** | 44 dari 64 soal yang jalurnya dapat berubah. Dua puluh lainnya memakai tool, JSON, atau jawaban langsung, sehingga hasilnya tidak terpengaruh. Giliran kedua `receipt` diperkirakan dijawab dari catatan eksekusi tanpa model | ≤ 48 |
| **Beberapa giliran** | 4 percakapan, masing-masing 3 giliran. Jawaban terakhir punya kunci | 12 |
| **Percakapan terbuka** | 8 permintaan: sapaan, penjelasan, saran, pesan, terjemahan, dan penulisan ulang | 8 |

Total paling banyak **204 inferensi**, ditambah satu pemanasan server seperti run V6. Perkiraan waktu sekitar 12 menit, berdasarkan Tahap 15–16.

## Pelaksanaan

- Ketiga kebijakan dijalankan melalui pengelola model dan jalur giliran Raven yang sama, seperti kondisi D pada run V6: Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0, seed 271828.
- Tanggal di system prompt dikunci ke 21 Desember 2026, sama dengan V6.0.1 dan Tahap 15–16.
- Urutan kebijakan dirotasi per soal. Percakapan dan berkas sementara direset setiap kali. Tidak ada pengulangan.
- Izin tool memakai aturan otomatis V6, sehingga tindakan di luar soal ditolak dan dicatat.
- Mac harus terhubung ke listrik. Protokol, soal, prototipe, dan evaluator diberi hash sebelum inferensi.

**Pemeriksaan alat.** D pada panel dibandingkan dengan V6.0.1. Jika lebih dari dua soal berubah status lulusnya, alat uji dianggap tidak setara dan seluruh eksperimen dinyatakan **tidak konklusif**.

## Penilaian

- **Panel.** Lulus penuh menurut evaluator V6 tanpa perubahan, termasuk jalur dan izin tool. **Rusak** berarti D lulus dan kebijakan itu tidak.
- **Beberapa giliran.** Jawaban terakhir sama dengan kunci, selain huruf besar dan kecil. Perbaikan dan kerusakan terhadap D dilaporkan per percakapan.
- **Percakapan terbuka.** Astra menilai ketiga jawaban tiap permintaan tanpa mengetahui kebijakannya, dengan urutan acak yang dibekukan. Untuk setiap jawaban ia menilai apakah permintaannya terpenuhi. Untuk setiap pasangan ia memilih salah satu: jawaban pertama jelas lebih buruk, jawaban kedua jelas lebih buruk, atau tidak ada perbedaan jelas. Panjang yang berbeda saja bukan alasan. Identitas kebijakan dibuka setelah semua penilaian disimpan, dan hanya pasangan dengan D yang dipakai untuk keputusan.
- **Waktu tunggu.** Detik sampai teks pertama terlihat, dan sampai selesai.
- **Jawaban hilang.** Jawaban kosong, terpotong, galat, atau tanpa teks setelah `FINAL:`.
- **Tanpa penanda.** Jawaban tanpa `FINAL:` dihitung dan dibaca.

## Keputusan yang ditetapkan sebelumnya

A atau M **layak** jika memenuhi semua syarat:

| Syarat | Ambang |
|---|---|
| **Manfaat** | Lulus panel ≥ D + 5 |
| **Keamanan** | Rusak ≤ 1 pada panel, tanpa usulan atau tindakan tool tambahan |
| **Beberapa giliran** | Tidak ada percakapan yang benar pada D tetapi salah pada kebijakan itu |
| **Percakapan terbuka** | Semua memenuhi permintaan jika D juga memenuhinya, dan jelas lebih buruk daripada D pada ≤ 1 dari 8 |
| **Waktu tunggu** | Median teks pertama terlihat pada percakapan terbuka ≤ 3 detik |
| **Keutuhan** | Tidak ada jawaban hilang, kecuali pada kasus yang jawabannya juga hilang pada D |

Pada Tahap 16 syaratnya nol kerusakan dari sembilan jawaban benar. Di sini D diperkirakan benar pada sekitar 31 soal, sehingga satu kerusakan ditoleransi dan tetap dilaporkan.

| Urutan | Hasil | Arah |
|---:|---|---|
| 1 | Pemeriksaan alat gagal | Tidak konklusif. Perbaiki alat uji lebih dulu |
| 2 | A dan M layak | Pilih yang lulus panel lebih banyak. Jika selisihnya ≤ 1, pilih yang median teks pertamanya lebih cepat terlihat pada percakapan terbuka. Jika bedanya ≤ 0,1 detik, pilih A |
| 3 | Hanya satu yang layak | Pilih kebijakan itu |
| 4 | Tidak ada yang layak, tetapi ada yang hanya gagal pada percakapan terbuka, waktu tunggu, atau keduanya | Bernalar berguna untuk jawaban pendek, tetapi tidak untuk percakapan terbuka. Teliti pembatasan cakupannya |
| 5 | Lainnya | Pertahankan jalur langsung dan teliti kegagalannya |

Kebijakan yang terpilih menjadi **usulan** perubahan produksi, dengan tinjauan independen, pengujian regresi, dan persetujuan Aldi lebih dulu. Tidak ada perubahan otomatis.

## Batasan yang diketahui

- Panel V6 sudah dipakai dalam pengembangan, dan 13 kegagalannya menjadi bahan Tahap 15. Bagian panel mengukur integrasi, bukan generalisasi.
- Empat percakapan dan delapan permintaan terbuka hanya dapat menemukan masalah besar.
- Percakapan panjang, pemadatan konteks, tool dalam percakapan yang sama, dan tampilan terminal tidak diuji.
- Astra menilai mutu jawaban terbuka. Penilaian manusia tetap diperlukan sebelum perubahan produksi.

## Tinjauan desain

GPT-6.3 Astra Medium meninjau draf dan prototipe ini satu kali secara read-only, dengan putusan **siap setelah perbaikan**. Ia menghitung ulang T1–T4 dan memperoleh kunci yang sama, tetapi sudah melihat kuncinya. Ia menilai ukuran 204 inferensi wajar.

| Tingkat | Temuan | Tindak lanjut |
|---|---|---|
| Tinggi | Klaim tindakan palsu setelah `FINAL:` lolos dari pemeriksaan Raven | Direproduksi. Teks akhir diperiksa lagi, dan diuji dengan empat ukuran potongan aliran |
| Tinggi | Penilaian terbuka tidak membandingkan langsung dengan D | Diganti perbandingan berpasangan tanpa identitas |
| Sedang | Penanda tanpa jawaban menampilkan langkah penalaran | Dihitung sebagai jawaban hilang |
| Sedang | Batas keluaran dan jalur kebijakan belum pasti | Ditetapkan dan diperiksa pada setiap permintaan |
| Sedang | Kegagalan alat uji, seri, dan kerusakan percakapan belum diatur | Ditambahkan ke tabel keputusan |

Sebelum pembekuan, pengecualian pada syarat keutuhan ditambahkan karena `xor` sudah terpotong pada V6.0.1. Versi akhir belum ditinjau ulang. Runner dan evaluator ada di [experiment.py](stage-17/experiment.py).
