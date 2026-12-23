# Kandidat konfirmasi — Relevansi peristiwa terhadap tujuan

**Status: kandidat, belum disetujui dan belum dijalankan.** Desain ini ditulis GPT-6.3 Astra Medium pada 22 Desember 2026 dalam penilaian independen atas Tahap 1–11, sebelum Tahap 12. Bagian “Desain asli” disalin tanpa perubahan isi.

## Catatan Claude setelah Tahap 12

- **Tambahkan baseline R.** Kedua kondisi asli meminta Python. Tanpa penalaran bebas seperti pada [Tahap 12](stage-12.md), eksperimen ini tidak menunjukkan apakah Python menambah ketepatan.
- **Periksa tingkat kesulitan.** R mencapai 15/16 pada S dan H. Soal baru perlu lebih sulit agar perbedaan dapat terlihat.
- **Hindari instruksi format ganda** pada soal, karena hal itu menghabiskan token pada kondisi thinking.
- **Bagian yang paling berharga:** pasangan soal dengan narasi sama dan tujuan berbeda, serta variasi angka tersembunyi.

## Desain asli

**Hipotesis:** memilih representasi berdasarkan tujuan meningkatkan ketepatan prosedur dan kemampuan membedakan peristiwa relevan dari peristiwa netral.

### Desain — 16 panggilan lokal

Delapan soal baru, masing-masing dua kondisi dalam konteks independen.

| Kondisi | Instruksi inti |
|---|---|
| A | Susun penyelesaian ringkas langkah demi langkah, kemudian tulis Python yang dapat dijalankan. |
| B | Tentukan besaran yang diminta, identifikasi dampak setiap peristiwa terhadap besaran tersebut beserta alasannya, kemudian tulis Python yang dapat dijalankan. |

Keduanya memakai satu inferensi, format keluaran sama, maksimum 1.024 token, konfigurasi model tetap, tanpa contoh domain, koreksi, atau larangan menghitung. Urutan AB/BA diseimbangkan.

**Kasus:** empat pasangan dengan narasi identik dalam tiap pasangan, tetapi pertanyaan akhir berbeda.

| Pasangan | Tujuan pertama | Tujuan kedua |
|---|---|---|
| K1–K2 | Kekayaan bersih | Saldo kas |
| K3–K4 | Total barang milik organisasi | Barang fisik di satu lokasi |
| K5–K6 | Kapasitas tersedia | Kapasitas aktif |
| K7–K8 | Jumlah anggota keseluruhan | Jumlah anggota suatu kategori |

Gunakan domain baru dan variasikan bahasa. Pastikan suatu peristiwa netral untuk satu tujuan menjadi relevan untuk tujuan pasangannya. Ini menguji fleksibilitas, sekaligus mendeteksi strategi mengabaikan transfer secara membabi buta.

**Penilaian:** bekukan soal, kunci, dampak peristiwa, dan tiga variasi numerik tersembunyi per soal sebelum inferensi. Minta fungsi Python dengan parameter masukan. Jalankan fungsi yang sama pada soal asli dan variasinya tanpa inferensi tambahan.

Metrik utama adalah prosedur benar pada seluruh variasi dan keberhasilan kedua anggota setiap pasangan. Catat terpisah kesalahan semantik, sintaks, eksekusi, jawaban tertanam, pemotongan, nilai akhir, token, dan latensi. Nilai prosedur secara buta terhadap kondisi jika memungkinkan.

**Keputusan yang dibekukan sebelumnya:**

- **B unggul bersih ≥2 kasus dan meningkatkan pasangan lengkap:** lanjutkan replikasi lintas domain.
- **B hanya unggul pada tujuan agregat:** indikasi strategi sempit. Jangan promosikan.
- **Semantik membaik tetapi program gagal:** prioritaskan penerjemahan dan pemeriksaan implementasi.
- **Keduanya gagal secara semantik:** uji verifikasi independen berikutnya.
- **Seri atau B lebih buruk:** pertahankan pendekatan sederhana A dan hentikan pengembangan prompt tersebut.

Ini eksperimen penyaringan, sehingga ambang keputusan bersifat praktis dan tidak membuktikan signifikansi statistik.

