# Raven V3.4 · Keputusan LOCAL/SEARCH di dalam percakapan

25 Desember 2026 · MacBook Air M2 16 GiB · Qwen4-35B-A3B Ora 2,6 bpw · b13368 · basis Raven `feebf32`

**Hasil: lulus dengan catatan, pada panel yang sudah pernah dilihat.** Pertanyaan "jawab sendiri atau cari di web" ditaruh di ujung percakapan yang sedang berjalan. Dengan instruksi sistem yang menyebut pencarian web tersedia dan batas keputusan yang digeser, semua syarat yang dikunci sebelum tes terpenuhi. Salah satunya pas di batas (115 dari 120). Tidak ada perubahan di kode produksi Raven.

Tiga tahap, masing-masing satu percobaan per soal. Panelnya 120 soal V3.3 dan kunci jawaban V3 serta V3.2, tanggal dibekukan ke 2026-12-24.

## 1. Menyimpan instruksi (`rute/`)

Permintaan terpisah seperti V3.3, dengan `max_tokens 1` dan `logit_bias` untuk dua label. Tidak perlu komponen native.

| Kondisi | Soal | Rata-rata | Token dari simpanan |
|---|---:|---:|---:|
| Tanpa simpanan | 120 | 2,52 s | 0 |
| Dengan simpanan, berturut-turut | 120 | 1,22 s | 95 |
| Dengan simpanan, diselingi permintaan obrolan | 12 | 1,43 s | 0 |

- Semua 252 keputusan sama dengan scoring penuh V3.3 (117/120 benar). Syarat awal terpenuhi: 120/120 sama dan waktu turun paling sedikit 30% (terukur 51,6%, rentang 95% 1,09–1,53 s).
- Penghematan itu hilang begitu ada obrolan, karena Raven memakai satu slot. Angka 1,43 s bukan penghematan: 17 keputusan terakhir dijalankan di sesi lain yang lebih cepat.

## 2. Pertanyaan di ujung percakapan (`ujung/`)

Di Ora, `enable_thinking: false` mengubah baris pertama prompt ("Reasoning effort is set to …") sehingga seluruh simpanan batal. Karena itu bagian berpikir ditutup di ujung (`</think>`) dan awal prompt dibiarkan sama. Kalimat pertanyaan dipilih dari tiga versi dan dua peran pesan (enam kombinasi) dengan 16 soal latihan, lalu dikunci.

| Ujian | Syarat | Hasil |
|---|---|---|
| 120 soal, pesan pertama | ≥115 benar, ≤3 SEARCH terlewat | 111, 7 terlewat. **Gagal** |
| 120 soal, setelah dua tanya jawab lain | sama | 99, 21 terlewat. **Gagal** |
| 24 pertanyaan lanjutan | ≥22 dan lebih baik dari permintaan terpisah | 24 (terpisah 16). Lulus |
| Tambahan waktu, 8 giliran percakapan | ≤2,0 s, awal jawaban dalam 0,3 s dari tanpa keputusan | 1,01 s, awal jawaban rata-rata 0,45 s dibanding 0,51 s (terpisah 5,37 s). Lulus |
| 48 token pertama keluaran sama | 3/3 | 3/3. Lulus, lihat catatan |

**Catatan keluaran.** Ketiga keluaran 48 token itu seluruhnya masih penalaran internal. Kesamaan jawaban yang dibaca pengguna belum diuji. Waktu juga diukur sampai token pertama, termasuk token penalaran.

Kunci 40 soal baru (latihan dan lanjutan) dibuat Claude dan dilabeli terpisah oleh GPT-6.3 Astra tanpa melihat kunci itu. Keduanya sama di 40 soal (`codex_label.txt`).

## 3. Instruksi sistem dan batas keputusan (`condong/`)

Hipotesis: kalimat "You run offline…" di instruksi sistem mendorong Ora memilih LOCAL. Dua kalimat di instruksi sistem diganti, dan frasa "even though you run offline" di pertanyaan keputusan dihapus (`SWAP` dan `NEW_INSTRUCTION` di `condong/dasar.py`). Pengaruh masing-masing tidak dipisahkan. Yang dicatat adalah `log(P(SEARCH)/P(LOCAL))`. Batas dipilih dari separuh soal dan diterapkan ke separuh lainnya, dua arah. Soal lanjutan memakai batas dari seluruh 120 soal (−3,37).

| Ujian | Instruksi sekarang, batas 0 | Instruksi baru, batas 0 | **Instruksi baru, batas digeser (hasil utama)** |
|---|---|---|---|
| Pesan pertama | 111, 7 terlewat | 117, 2 terlewat | **118, 1 terlewat** |
| Tengah percakapan | 99, 21 terlewat | 116, 4 terlewat | **115, 2 terlewat** |
| Lanjutan | 24/24 | 24/24 | **24/24** |

Angka pertama adalah jumlah benar dari 120. Kolom "instruksi sekarang" berasal dari tahap 2.

Menggeser batas ada biayanya. Di tengah percakapan, dua pencarian yang terlewat pulih, tetapi tiga permintaan yang cukup dijawab sendiri (V32-035, V32-060, V32-079) berubah menjadi SEARCH. Di produksi, pencarian yang tidak perlu dapat mengirim teks pengguna ke luar, jadi izin sebelum mencari tetap diperlukan.

## Batas bukti

- **Panelnya sudah pernah dilihat.** Kalimat baru ditulis setelah kesalahan tahap 2 dibaca. Kedua separuh berasal dari panel yang sama. Ini belum membuktikan hasil pada soal baru.
- **Belum ada satu batas yang tervalidasi.** Angka utama menggabungkan dua batas: −0,86 dari satu separuh dan −3,57 dari separuh lain.
- **115 dari 120 tepat di syarat.** Satu kesalahan lagi berarti gagal.
- **Pembanding tidak lengkap.** Tahap 3 dihentikan di 475 dari 528 setelah lengan utama lengkap (264). 53 sisanya adalah instruksi lama. 211 yang sempat jalan sama persis dengan tahap 2.
- **Sesi terputus.** Pengaman memori menghentikan tahap 1 dan 3 beberapa kali. Skrip melanjutkan dari soal berikutnya dan tidak mengulang keputusan yang tersimpan. Waktu keputusan tahap 3 (instruksi baru 2,06 s, seluruhnya 2,36 s, maksimum 9,71 s) diukur saat memori sempit, jadi tidak sebanding dengan tahap 2. Jumlah jeda dan identitas sesi tidak tersimpan di JSONL.
- **Ragam percakapan sempit.** Kondisi "tengah percakapan" memakai satu riwayat yang sama untuk 120 soal, 24 soal lanjutan berasal dari 13 riwayat, dan waktu diukur pada satu percakapan buatan. Soal lanjutan ditulis untuk percobaan ini dan kemungkinan lebih mudah daripada panel.
- **Belum diuji:** pengaruh instruksi baru pada jawaban biasa, mutu hasil pencarian, dan percakapan lebih dari sekitar 1.300 token.

## Audit

```sh
for k in rute ujung condong; do python3 -B experiments/web_v3_4/$k/hitung.py; done
python3 -B experiments/web_v3_4/condong/viewer.py experiments/web_v3_4/condong
```

Perintah kedua membuka jendela yang menampilkan hasil tahap 3 (tkinter). Jendela itu selalu memakai batas 0, jadi "Mid-conversation" tampil belum lulus.

Skrip dikunci dengan SHA-256 sebelum inferensi. Setelah itu hanya baris alamat folder yang diubah menjadi relatif, dan urutan soal di `rute/hitung.py` ditetapkan supaya rentangnya selalu sama. Karena itu empat berkas (`rute/*.py`, `ujung/lib.py`, `condong/hitung.py`) tidak lagi cocok dengan sidiknya, dan kecocokan aslinya tidak bisa diperiksa dari repo ini saja. Sidik asli, 16 digit pertama:

| Berkas | Sidik |
|---|---|
| `rute/run.py`, `rute/hitung.py` | `7220a6226516d563`, `12512a60b7d3f508` |
| `ujung/lib.py`, `ujung/uji.py`, `ujung/percakapan.py`, `ujung/lanjutan.json` | `2c39d943a42d83ad`, `faeebb128ac21fb9`, `f076d47963fa065d`, `7c1965dea319fdd7` |
| `condong/dasar.py`, `condong/uji.py`, `condong/hitung.py` | `1e756c957c92d11c`, `c074e67eb303fdea`, `e7ee3e061070c17a` |

`run.py`, `uji.py`, `latih.py`, dan `probe.py` menjalankan Ora. `run.py`, `uji.py`, dan `soal.py` menulis di samping skripnya. Jangan dijalankan untuk audit.

## Tinjauan independen

GPT-6.3 Astra (medium, baca-saja) menghitung ulang semua angka dari JSONL. Angka akurasi, pemilihan batas silang, dan kelulusan tahap 3 terkonfirmasi, dan tidak ada data pribadi yang ditemukan. Temuannya tentang keluaran 48 token, cakupan perubahan instruksi, cakupan waktu, dan sidik sudah dimasukkan ke laporan ini.
