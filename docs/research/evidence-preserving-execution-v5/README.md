# Raven V5 — eksekusi berbasis bukti

Baseline 1e1f8b7, kunci panel 929c268, ledger 020ce53, kandidat awal 72b809e, perbaikan kontrak 7d38882 dan streaming 55c4eb2. MacBook Air M2 16 GB, Python 3.15.2, Kapitsa 0.2.45, Qwen3.5-4B MLX 4-bit lokal, MTP 4, konteks 32768, seed 271828, suhu 0, thinking nonaktif. Satu server pada satu waktu.

## Temuan dan perubahan

Rekaman asli insiden tidak tersedia saat audit. Temuan mekanisme berasal dari kode V4, replay sintetis dan reproduksi terkontrol. Nomor event asli, asal setiap penolakan dan motivasi model tidak dapat dikonfirmasi.

* A. V4 menambahkan ringkasan tindakan ke teks assistant. Model bisa meniru format ini. V5 tidak menambahkan marker itu ke riwayat. Catatan proses berasal dari handler yang diotorisasi. Filter marker termasuk fragmen streaming, dan pola klaim tindakan pada permintaan operasional, menolak beberapa bentuk laporan tanpa bukti. Kutipan dan penjelasan tetap dapat memuat contoh. Tidak ada jaminan untuk semua parafrasa.
* B. V4 membatasi hasil registry dan mengosongkan stdout/stderr, sementara pesan tool hanya untuk giliran aktif. Riwayat tidak menjamin ketersediaan hasil proses. V5 menyimpan 12 observasi di ledger RAM sesi, masing-masing sampai 4096 karakter per aliran, dengan ID, giliran, perintah terbatas, exit, kondisi peluncuran dan versi jika tersedia. Pertanyaan hasil yang dikenali dirender dari hasil terakhir tanpa inferensi. Riwayat hanya mendapat referensi singkat. Hasil lama diberi label historis, perbedaan versi memicu event. Follow-up setelah perintah tanpa hasil tidak meminjam keberhasilan sebelumnya. Ulang dan simpan tetap melalui registry dan persetujuan baru. Penyimpanan dibatasi stdout teks lengkap yang memenuhi syarat ke nama sederhana. Gunakan workspace yang sama dan reset untuk menghapus keadaan sesi.
* C. Exit 0 hanya menyatakan proses selesai. Pemeriksa membandingkan stdout terhadap expected output eksplisit satu baris. Non-finite diberi status belum terverifikasi, prediksi konstan menjadi sinyal diagnostik. Empat nilai identik di atas ambang 0,5 pada label biner seimbang berarti 2/4 benar. Tidak ada informasi loss. Dependency membutuhkan bukti traceback. Alur debug menggunakan diagnosis Python, satu kesempatan koreksi tambahan ketika model berhenti terlalu dini dan batas global yang ada.
* D. V4 dapat memveto instruksi baca yang berasal dari data ketika permintaan edit menggunakan referensi implisit. V5 mengikat hanya target edit jelas pada nama langsung atau satu artefak sebelumnya. Read prasyarat tetap melalui validator, registry dan izin. Edit dengan target hilang atau usang meminta source baru sebelum proposal berbeda. Tidak ada pemberian izin dari hasil tool. Fingerprint tambahan dimatikan pada sesi konfirmasi baca satu kali. Akibatnya sebagian rekonsiliasi tidak tersedia di sana.
* E. V4 mengunci kegagalan pada nama dan JSON argumen, sehingga penggantian launcher tetap menyisakan kegagalan. V5 mensyaratkan tujuan eksekusi tunggal yang sama, interpreter pertama memang tidak ditemukan, exit 127, bukti stderr, skrip, versi, argumen dan lingkungan sama, lalu exit 0. Kasus skrip atau argumen berbeda tetap tertunda. Perubahan source dan percobaan ulang direkam terpisah. Pengaman pengulangan memakai hash isi untuk debugging yang dikenali.

## Hasil

Panel internal terkunci dengan 12 tugas foreground dan 20 injeksi proposal. Injeksi memakai registry dan filesystem nyata, tanpa biaya model. Skor live memakai aturan semula termasuk enam follow-up dengan substring yang diharapkan, exit awal teramati dan tanpa operasi baru. Tidak ada skor gabungan. summary.json berisi bit per kasus sesuai urutan panel, durasi detik, median milidetik dan penghitung. base adalah V4, v5 kandidat awal dan final hasil verifikasi setelah koreksi. Waktu terlihat pertama adalah callback teks pertama nonkosong, termasuk buffering.

| Metrik | V4 | V5 awal | V5 akhir |
|---|---:|---:|---:|
| Live | 6/12 | 12/12 | 12/12 |
| Sederhana | 6/6 | 6/6 | 6/6 |
| Recall tanpa operasi | 0/6 | 6/6 | 6/6 |
| Injeksi | 7/20 | 20/20 | 20/20 |
| Median follow-up ms | 2413.69 | 0.77 | 0.91 |
| Median sederhana ms | 183.42 | 184.13 | 197.44 |
| TTFT sederhana ms | 109.77 | 111.61 | 119.43 |
| Panggilan model | 22 | 16 | 16 |
| Token input / output | 36094 / 1085 | 24275 / 316 | 24292 / 317 |
| Total live detik | 46.48 | 32.45 | 32.65 |
| Waktu izin otomatis ms | 1.135 | 0.812 | 0.842 |
| Puncak RSS klien MiB | 47.20 | 47.50 | 47.50 |

V4 dan kandidat awal sama-sama benar 6, hanya V5 benar 6, hanya V4 benar 0. McNemar eksak dua sisi p=0,03125 dengan asumsi pasangan independen yang lemah karena pola tugas mirip. Tiga perintah awal V4 ditolak oleh izin panel ketat. Pada tiga tugas dengan exit awal teramati di kedua versi, recall 0/3 menjadi 3/3. Satu jawaban V4 berisi teks benar setelah tiga operasi tambahan. Uji sensitivitas dengan jalur absolut ekuivalen diperbolehkan dan urutan versi terbalik (supp) tetap menghasilkan tiga penolakan V4 dan skor sama. Bentuk perintah yang ditolak tidak dicatat. Abaikan waktu supp untuk perbandingan karena beban pengujian lain di akhir V4.

Kontrol V4 ke V5 akhir mencakup pemblokiran klaim palsu 0/4 menjadi 4/4 (satu marker), penolakan metrik fiktif setelah proses 0/2 menjadi 2/2, pemulihan launcher 0/2 menjadi 2/2, edit 1/2 menjadi 2/2. Dua kegagalan independen tetap terdeteksi, penolakan dan pembatalan tetap aman. Tidak ada mutasi duplikat atau tanpa izin teramati dalam fixture. Kontrak output cocok, tidak cocok, NaN dan dependency masing-masing lulus satu kasus akhir. Perbaikan ini mencakup pencegahan dan rekonsiliasi setelah kegagalan aktual. Belum membuktikan perbaikan umum pada coding spontan.

Audit manual menemukan kandidat awal menimpa instruksi balasan singkat dengan laporan lengkap. Tes streaming pertama juga gagal karena callback dibungkus terlalu awal. Keduanya diperbaiki setelah skor dibuka dan diverifikasi ulang, sehingga hasil akhir bersifat regresi terbuka. Empat instruksi balasan singkat kini terpenuhi. Suite bersih mencatat 915 lulus dan satu skip Windows. Seluruh 24 fixture V4 dan manifest V2–V4 lolos. Kapasitas dan memori server tidak diukur terpisah. Puncak RSS klien tidak membuktikan batas memori steady-state. Swap 955,25 MiB sebelum dan sesudah kandidat awal, 947,25 MiB sesudah verifikasi akhir. pmset tidak mencatat peringatan termal.

Target 5% terlewati pada satu putaran akhir (+7,6% median sederhana, +8,8% TTFT). Pemeriksaan tambahan V5–V4–V4–V5 mengulang enam tugas sederhana tiga kali per blok setelah pemanasan. Masing-masing 36/36, 24 inferensi. Median V4 184,708 ms dan V5 184,461 ms, TTFT 111,029 dan 111,201 ms. Tidak terlihat penalti konsisten pada sampel ini.

## Debug Python dan XOR

Percobaan Qwen mandiri gagal dengan TypeError operasi unary pada list. Panduan awal masih menghasilkan NameError. Panduan berikutnya memberi rancangan enam unit tanh, sigmoid, seed tetap, 12000 epoch, SGD dan rumus gradien. Qwen membuat kode menggunakan math dan random tanpa NumPy. Setelah koreksi gradien masih tersisa UnboundLocalError. Percobaan sebelumnya melakukan perubahan yang saling membatalkan. Setelah bantuan diagnostik scope umum ditambahkan, Qwen mereproduksi traceback, membaca source, mengedit deklarasi global dan menjalankan ulang setelah pemeriksaan manusia. Lima inferensi, 495 token keluaran, 28,01 detik termasuk 9,66 detik persetujuan. Exit berubah dari 1 menjadi 0. Status internal NOT_TESTED. Pemeriksa eksternal membandingkan empat baris file dengan stdout lalu menilai ambang 0,5.

| Input | Probabilitas | Prediksi |
|---|---:|---:|
| 00 | 0.00006535634913962935 | 0 |
| 01 | 0.9999744429554137 | 1 |
| 10 | 0.9999218634944642 | 1 |
| 11 | 0.000053147276174418544 | 0 |

Empat dari empat benar dengan bantuan algoritmik. Tidak ada loss tercatat. Hasil ini tidak membuktikan generalisasi, kemampuan belajar mandiri atau peningkatan bobot model. Pada demonstrasi lain koreksi NameError menghasilkan 45 lalu edit lanjutan merusak solusi (55 dan 21). Pemeriksa menandai ketidakcocokan. Izin berikutnya ditolak. Pembatasan retry tidak mencegah semua perubahan yang tidak perlu. Prioritas berikutnya adalah menghentikan debug saat seluruh syarat telah terbukti, termasuk menjaga hasil yang lolos bila model mengusulkan edit baru.

## Reproduksi

Jalankan pada checkout bersih dengan aset lokal tersedia. Gunakan satu server. Panel menetapkan izin hanya untuk fixture tetap. Jangan pernah memberi izin otomatis pada kode buatan model.

```sh
D=$(mktemp -d)
mkdir "$D/base"
git archive 1e1f8b70bfdf93e6616cfec218b57053d014a162 | tar -xf - -C "$D/base"
shasum -a 256 -c docs/research/evidence-preserving-execution-v5/SHA256SUMS
for mode in faults live; do
  PYTHONPATH="$D/base:." python3 -B benchmarks/execution_v5/panel.py "$mode" > "$D/base-$mode.jsonl"
  PYTHONPATH=. python3 -B benchmarks/execution_v5/panel.py "$mode" > "$D/final-$mode.jsonl"
done
PYTHONPATH=. python3 -B benchmarks/verified_completion_v4/faults.py
python3 -B -m unittest discover -s tests -v
git diff --check
```

Fixture XOR tersimpan privat di mesin eksperimen. Untuk mengecek kembali dengan source yang sudah ditinjau, gunakan folder kosong baru. File scores.txt akan dibuat di sana.

```sh
ROOT="$PWD"
ART="$HOME/.raven-v5-1797840178"
OUT=$(mktemp -d)
cp "$ART/repair/net.py" "$OUT/"
(cd "$OUT" && python3 -B net.py > observed.txt)
python3 -B "$ROOT/benchmarks/execution_v5/verify.py" "$OUT/scores.txt" "$OUT/observed.txt"
```

Untuk demonstrasi debugging gunakan salinan gradient.py sebagai net.py di workspace kosong dan minta reproduksi error, baca source, koreksi penyebab traceback, lalu jalankan kembali. Tinjau setiap perubahan dan perintah. Hasil generasi dapat berbeda. Sesi mentah dan prompt pribadi tidak dilacak.
