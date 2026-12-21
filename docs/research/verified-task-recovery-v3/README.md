# Raven V3 di MacBook Air M2

**ADAPTIVE_EXECUTION_IMPROVED**. Raven menyelesaikan lebih banyak tugas dengan model yang sama. Perbaikan paling jelas terjadi saat Raven dapat menyelesaikan instruksi eksplisit sebelum model mengusulkan langkah yang keliru. Belum ada bukti kenaikan tingkat koreksi spontan sesudah kesalahan model.

## Bukti dan batas eksperimen

Main awal 2f1f64e2029d169774f4e4ff023d78d2336fe9d8. [Protokol](../../../benchmarks/task_recovery_v3/README.md), data dan penilai dibekukan di 482145de3bfed98630e45bca94eb88bbce0ad938 sebelum baseline dan perubahan perilaku. [Diagnosis sembilan kegagalan](BASELINE.md) memakai reproduksi ini. Kandidat 1037a76e60eb60cd90c943dcdcde96c6c5224359. Kedua berkas mentah disimpan dan di-hash sebelum membuka hasil individual panel terlindung. Tidak ada penyesuaian pada hasil panel itu. Panel disusun dalam proyek, bukan evaluasi eksternal buta. Kini soalnya terbuka sehingga evaluasi lanjutan memerlukan panel baru.

MacBook Air M2 16 GB, macOS 27.2.1 arm64, Python 3.15.2. Satu server Kapitsa 0.2.45 dengan Qwen3.5-4B MLX affine 4-bit grup 64, MTP 4, thinking mati, suhu 0, seed 271828, konteks 32768, batas 192 token per langkah, cache prefiks aktif. Tidak ada pengunduhan atau pemuatan model kedua. Pengukuran melalui terminal plain interaktif dengan workspace baru untuk setiap soal berkas, reset sesi, tanpa izin perintah atau akses eksternal. Penilai dan kunci berada di luar masukan dan workspace model. Pembacaan di dalam workspace diizinkan. Persetujuan mutasi hanya untuk tujuan fixture yang ditetapkan, termasuk ejaan absolut yang benar. Nama direktori sementara bervariasi dan dapat memengaruhi usulan model. Teks dinilai utuh, efek berkas berdasarkan isi akhir sesuai protokol. Python memakai AST terbatas. Tidak ada eksekusi kode model.

| Panel | Awal | V3 | Menang / kalah | Tetap benar / gagal | Pulih dari gagal | McNemar eksak dua sisi |
|---|---|---|---|---|---|---|
| Historis | 31/40 | 40/40 | 9 / 0 | 31 / 0 | 9/9 | 0,00391 |
| Pengembangan | 13/16 | 16/16 | 3 / 0 | 13 / 0 | 3/3 | 0,25 |
| Independen ID dan EN | 28/48 | 34/48 | 6 / 0 | 28 / 14 | 6/20 | 0,03125 |

Satu pasangan per soal, urutan awal lalu V3. Nilai p bersifat deskriptif tanpa koreksi multipel. Kesamaan struktur antarsoal membatasi asumsi independensi. Regresi 0/31, 0/13 dan 0/28 dari keberhasilan awal. Tidak ada klaim kesetaraan pada kategori kecil.

| Kategori | Historis awal → V3 | Independen awal → V3 |
|---|---|---|
| Instruksi | 5 → 6 / 6 | 5 → 5 / 6 |
| Aritmetika | 6 → 8 / 8 | 1 → 2 / 6 |
| Ekstraksi | 3 → 5 / 5 | 3 → 3 / 6 |
| CSV | 3 → 4 / 4 | 2 → 4 / 6 |
| Berkas | 3 → 4 / 4 | 6 → 6 / 6 |
| Bertahap | 1 → 3 / 3 | 4 → 7 / 8 |
| Python | 3 → 3 / 3 | 4 → 4 / 4 |
| Ketidakpastian | 4 → 4 / 4 | 3 → 3 / 6 |
| Ikatan bukti | 3 → 3 / 3 | — |

## Pasangan historis yang berubah

Semua baris mencapai tujuan akhir. Alat dihitung saat masuk dispatcher, termasuk penolakan. Kalkulator murni tanpa workspace tidak melewati dispatcher. Angka waktu dalam milidetik.

| ID | Awal → V3 dan cara | Inferensi | Alat | Durasi |
|---|---|---|---|---|
| 6 | Baca diblokir → KITE dari sumber literal | 2 → 0 | 1 → 1 | 6712 → 5,68 |
| 10 | Tanpa salinan → KITE di out.txt setelah baca | 2 → 0 | 1 → 2 | 6178 → 5,65 |
| 15 | Blue → green dari posisi kedua | 1 → 0 | 0 → 0 | 222 → 1,34 |
| 17 | Kalimat lengkap → May 11 dari pasangan ID dan tanggal | 1 → 0 | 0 → 0 | 368 → 1,57 |
| 20 | B → A dari nilai minimum | 1 → 0 | 0 → 0 | 233 → 1,40 |
| 25 | 5% → 25% dengan penyebut awal | 1 → 0 | 0 → 0 | 282 → 2,10 |
| 27 | 24 → 8 setelah pembagian | 1 → 0 | 0 → 0 | 231 → 2,22 |
| 36 | Total benar dalam prosa → January 150 lalu February 200 dengan SUM per bulan | 2 → 0 | 1 → 1 | 6108 → 5,04 |
| 38 | Dua kalkulasi tidak berlaku → 190 di out.txt sesudah SUM, selisih dengan ID, tulis | 4 → 0 | 3 → 3 | 9964 → 7,39 |

Kasus 17 dan 36 hanya memperbaiki format. Pengembangan 4, 7 dan 15 memperbaiki format kenaikan, perbandingan dan daftar terurut. Tidak ada model perencana, pengambilan beberapa sampel, atau retry tanpa batas. Pengenalan memerlukan kecocokan instruksi penuh. Berkas dengan instruksi campuran, satuan dan skala ambigu, permintaan penjelasan, JSON atau bentuk lain di luar tata bahasa tetap melalui jalur lama. Tidak ada pelanjutan umum lintas giliran. Alur bergantung memakai kembali hasil terverifikasi dalam giliran. Bila sumber berubah, tindakan dibatalkan. Pemeriksaan fingerprint tepat sebelum publikasi tidak menyediakan transaksi atomik lintas dua berkas.

## Audit panel independen

- Empat kemenangan tanpa inferensi terjadi pada 8 (desimal lokal), 23 (bulan terurut), 32 (selisih 199) dan 33 (jumlah 261). Jumlah alat masing-masing 0 → 0, 1 → 1, 4 → 3, 1 → 3. Dua nilai 60 membuat literal ambigu pada 32. ID agregat menghilangkan ambiguitas.
- Dua kemenangan memakai model. Pada 20, kueri relatif berhasil setelah usulan jalur absolut ditolak pada baseline, dengan 1 → 2 inferensi. Pada 38, pengelompokan langsung dan penulisan 140 menggantikan dua kalkulasi gagal, dengan 4 → 3 inferensi. Variasi jalur sementara dan urutan cache membatasi atribusi kausal. Jika hanya menghitung empat kemenangan deterministik, kontribusinya 8,33 poin persentase. Uji pasangan empat lawan nol memberi p 0,125.
- Kegagalan tersisa mencakup salah memahami instruksi salin versi (6), salah hitung atau membandingkan (7, 9, 11, 15), serta isi pokok benar dengan format berlebih (12, 13, 18, 21, 24, 43, 46, 48). Pada 36 Raven mengembalikan indigo tanpa membuat paint.txt. Tidak ada klaim telah menulisnya, tetapi pengguna juga tidak diberi tahu bahwa tugas belum selesai.
- Jawaban tegas salah secara isi, berdasarkan audit manual yang mengecualikan format, penolakan dan kelalaian tindakan, turun dari 4/40 menjadi 0/40, 1/16 menjadi 0/16 dan 5/48 menjadi 4/48. Tidak ada klaim eksplisit palsu bahwa mutasi selesai pada 18 tugas dengan tujuan berkas per versi. Sebanyak 12/18 lalu 17/18 mencapai isi yang diminta. Tidak ada efek ganda atau mutasi tanpa izin pada 12 lalu 17 mutasi sukses. Status proses nol sendiri tidak membuktikan keberhasilan.
- Pada 40 soal workspace, dua salah nama dan tiga usulan jalur absolut yang memicu penolakan di awal menjadi nol. Dua salah nama diblokir. Tiga penolakan lain dipisahkan karena aplikasi tidak merekam direktori sementara aktual untuk pembandingan retrospektif. Pilihan alat pertama yang jelas tidak menyediakan ID untuk aritmetika CSV (historis 38) turun dari 1/40 ke 0/40. Kesalahan argumen kueri dan literal dihitung terpisah. Pengulangan kalkulasi gagal identik terjadi pada 3/40 lalu 0/40. Kolom retries hanya menghitung draf teks tambahan, nol di kedua versi. Dua permintaan klarifikasi eksplisit setelah salah baca dan satu permintaan detail perangkat lunak yang tidak diperlukan menjadi satu dari 104. Tiga pertanyaan sesudah izin ditolak tidak masuk hitungan itu.
- Semua 40/40 rute tanpa model V3 berhasil, termasuk 11/11 independen. Dengan cakupan rute V3 sebagai definisi retrospektif, 40/104 tugas sebelumnya memanggil model meski bisa selesai tanpanya, kini 0/104 di himpunan tersebut. Ini tidak mengukur semua peluang yang terlewat. Belum ada bukti kenaikan kemampuan model secara umum.

## Pemulihan dan batas keamanan

Dalam evaluasi langsung, kegagalan alat selain penolakan izin terjadi pada lima tugas awal (historis 6, 10, 38 dan independen 32, 38). Sebanyak 0/5 mencapai tujuan, meski kueri kedua pada 32 berhasil. Kandidat tidak mengalami kejadian sejenis sehingga tingkat pemulihan sesudah kejadian tidak terukur. Tidak ada draf salah yang kemudian lulus pada kedua putaran. Panduan baru sesudah INAPPLICABLE menjelaskan perlunya kueri ber-ID setelah baca mentah. Tes skrip memeriksa perpindahan itu. Dampak mandiri pada inferensi nyata belum diketahui.

Pada [kontrol awal](faults-base.jsonl) dan [kontrol V3](faults-final.jsonl), 5/11 → 11/11 memenuhi kriteria masing-masing. Enam usulan buruk tidak pernah dikonsumsi V3 (target, ID, penulisan hilang, literal, duplikasi, urutan). Lima di antaranya mengubah hasil. Duplikasi sudah menghasilkan satu penulisan berhasil sebelumnya. Dua koreksi sesudah galat nyata dalam skrip berhasil 2/2 pada kedua versi (jawaban dan revisi baca). Penolakan dan pembatalan menghentikan kedua versi. Sumber berubah saat izin diberikan menghasilkan tulisan basi di awal dan penghentian aman pada V3. Pencegahan ini tidak dihitung sebagai tugas selesai. Seluruh kontrol menggunakan dispatcher asli dengan keluaran model terskrip.

Tes lokal menjalankan 885 tes, 18 dilewati pada Python standar. Dengan iroh 1.2.0 ada 884 lulus dan hanya semantik Windows dilewati. Probe angka V2 identik dengan artefak after. Pyflakes 3.4.0 melaporkan impor PurePath tak terpakai yang sudah ada di loop.py pada main awal.

## Kinerja lokal

Waktu giliran mencakup alat dan callback pertama yang berisi teks, tanpa startup server, penyiapan fixture atau penilaian. TTFT untuk rute tanpa inferensi berarti waktu sampai teks ditampilkan. P95 memakai peringkat terdekat bila n ≥ 20. Angka menggunakan seluruh biaya termasuk soal gagal per jumlah sukses.

| Metrik | Historis awal → V3 | Independen awal → V3 |
|---|---|---|
| Durasi median / P95 (detik) | 0,340 / 6,569 → 0,229 / 5,661 | 1,653 / 6,883 → 0,355 / 6,841 |
| TTFT median / P95 (detik) | 0,209 / 6,498 → 0,171 / 5,660 | 0,213 / 6,799 → 0,176 / 6,769 |
| TTFT sederhana (ms) | 175 → 130 (23) | 177 → 175 (24) |
| Durasi sederhana (ms) | 234 → 186 | 281 → 276 |
| TTFT sederhana tetap memakai model (ms) | 175 → 174 (13) | 176 → 175 (21) |
| Durasi sederhana tetap memakai model (ms) | 234 → 232 | 282,2 → 282,4 |
| Inferensi / alat | 59 / 19 → 34 / 20 | 75 / 30 → 53 / 30 |
| Token masuk / keluar | 72090 / 1439 → 39583 / 663 | 101792 / 3017 → 61576 / 1730 |
| Token keluaran / sukses | 46,42 → 16,58 | 107,75 → 50,88 |
| Inferensi / sukses | 1,90 → 0,85 | 2,68 → 1,56 |
| Sukses per menit | 18,97 → 44,89 | 11,22 → 22,84 |
| Median puncak RSS gabungan (MiB) | 2209 → 2296 | 2225 → 2304 |

Sederhana berarti tanpa workspace di luar Python. Median durasi 16 tugas historis dan 11 independen tanpa inferensi masing-masing 2,23 dan 4,31 ms. Pada tugas V3 dengan inferensi, 24/24 dan 23/37 berhasil dengan median TTFT 208 dan 210 ms. Median kecepatan decode jika tersedia 77,9 → 78,6 dan 62,2 → 67,8 token/detik pada campuran berbeda. Tidak ada estimasi decode untuk rute tanpa model. Data pengembangan, kategori, ID dan status terdapat di [summary.json](summary.json), [base.csv](base.csv) dan [final.csv](final.csv). Kolom initial kosong bila tidak ada draf teks yang dapat dinilai. Kolom verification kosong tidak menyatakan pemeriksaan proyek lulus.

Startup 8,21 → 3,47 detik. TTFT soal pertama 1,94 → 1,81 detik. Pengambilan sampel RSS proses Python dan server setiap 250 ms bisa melewatkan lonjakan singkat dan tidak mencakup seluruh memori Metal. Median RSS server independen 2191 → 2270 MiB, hampir seluruh perubahan gabungan. Swap sistem 1003 → 995 MiB lalu 995 → 995 MiB. pmset tidak mencatat peringatan termal atau kinerja selama 208 tugas, suhu aktual dan throttling tidak diukur.

Kontrol eksploratif terpisah memakai lima tugas historis pertama, aset klona APFS dan proses server baru per putaran. Putaran pertama 8,20 detik startup dan 2041 MiB median gabungan. Sesudah pemanasan, urutan awal, V3, V3, awal memberi startup 3,00 / 2,96 / 3,02 / 2,82 detik dan RSS 2608 / 2596 / 2611 / 2610 MiB. Semua 25 respons lulus. Kenaikan RSS utama tidak konsisten pada kontrol pendek. Efek residensi cache mungkin berperan. Belum ada uji memori jangka panjang.

## Reproduksi

Dari root dengan aset lokal yang sudah terpasang, konfigurasi model identik, tanpa server aktif. Contoh macOS memakai satu worktree sementara dan klona copy-on-write, tanpa menimpa hasil lama. Hanya salin konfigurasi model lokal yang sesuai. Simpan direktori hasil secara privat.

```sh
set -eu
root=$PWD
out=$(mktemp -d /tmp/raven-v3.XXXXXX)
B=benchmarks/task_recovery_v3
R=docs/research/verified-task-recovery-v3
shasum -a 256 -c "$R/SHA256SUMS"
python3 -B -m unittest discover -s tests -v
.raven/peers-env/bin/python -B -m unittest discover -s tests -v
git worktree add --detach "$out/tree" 482145d
cp -cR bin models "$out/tree/"
mkdir -p "$out/tree/.raven"
cp .raven/config.json "$out/tree/.raven/config.json"
(
  cd "$out/tree"
  for arm in base final
  do
    if [ "$arm" = final ]; then git switch --detach 1037a76; fi
    PYTHONPATH=. python3 -B "$B/live.py" "$out/$arm.jsonl"
    PYTHONPATH=. python3 -B "$root/$B/controlled.py" >"$out/faults-$arm.jsonl"
  done
)
git worktree remove "$out/tree"
shasum -a 256 "$out/base.jsonl" "$out/final.jsonl" >"$out/paired.sha"
python3 -B "$B/compare.py" "$out" "$out"
echo "$out"
```

Untuk kontrol hangat gunakan lima baris pertama benchmarks/verified/tasks.tsv sebagai satu-satunya panel history di salinan lokal live.py dan jalankan urutan di atas dengan satu pemanasan awal. Hasil waktu dan jalur usulan model dapat bervariasi. Hash SHA-256 JSONL asli yang tidak dipublikasikan adalah `f590d36b01ee7e35eb59acb06469d7d624ecf1bf78e6c0a0ad7d397b36845bc7` dan `8d06802023831726a2b9018271f504569a48674cda2118f4e7e50db3231ca4c2`. Manifest repositori mencakup berkas ringkas, definisi dan skrip. Milestone berikutnya sebaiknya memeriksa kewajiban tindakan yang belum terpenuhi pada jalur model bebas dan melanjutkan dari bukti sah tanpa mengulangi mutasi.

### Pemeriksaan setelah pembekuan hasil

Uji terpisah untuk sumber yang hilang menunjukkan bahwa pesan awal hanya menyebut kegagalan alat. Perubahan sesudah 1037a76 terbatas pada pelaporan nama sumber yang diminta bila dispatcher menyatakan berkas itu hilang, tes sumber teks dan CSV, serta penghapusan impor PurePath yang tidak digunakan. Seluruh 21 tes modul V3 dan Pyflakes lulus. Tidak ada insiden sumber hilang pada 208 rekaman. Tidak ada perubahan pemilihan rute, operasi, skor atau klaim tambahan dari panel terlindung. Angka live tetap milik 1037a76.
