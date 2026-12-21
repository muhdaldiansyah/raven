# Raven V2 · Verifikasi eksekusi lokal

**VERIFICATION_IMPROVED_GENERAL_GAIN_UNPROVEN**. Tiga cacat terkonfirmasi diperbaiki. Satu penyalinan dari sumber keliru berhasil dicegah. Kedua versi menyelesaikan 31 dari 40 tugas yang sama. Hasil ini mendukung perbaikan verifikasi terbatas. Kesiapan produksi dan peningkatan kemampuan umum belum terbukti.

## Ruang lingkup

Audit lama di c21e4e7 melaporkan 300 tes terpilih dalam 17,101 detik. Probe lama dijalankan kembali sebelum mengubah aplikasi. Hasilnya identik. Artefak asli tetap di luar repo. Lihat [sebelum](before) dan [sesudah](after). Baris ketujuh adalah kontrol tambahan dari skrip asli.

| Klaim | Baseline | Kandidat |
|---|---|---|
| Januari 150, Februari 200 | terima | terima |
| Januari 200, Februari 150 | lolos keliru | tolak keduanya |
| Januari 150, Februari 999 | tolak 999 | tolak 999 |
| Pertumbuhan 33.33% | terima | terima |
| Pertumbuhan 33,33% | ditolak keliru | terima |
| Januari 15000 juta, pertumbuhan 33.33% | lolos keliru | tolak 15000 |

Pada enam kasus utama, salah terima turun dari 2/3 menjadi 0/3 klaim salah. Salah tolak turun dari 1/3 menjadi 0/3 klaim benar. Tes langsung ini tidak mengukur frekuensi kesalahan Qwen.

## Implementasi dan bukti terkontrol

Sebelumnya Raven sudah memiliki registri izin, ledger efek, ID hasil per sesi, sidik jari sumber, kalkulator Decimal, pemeriksaan Python statis, verifikasi proyek dengan persetujuan, dan anggaran koreksi di `run_agent_turn`. Kekeliruan berasal dari pemeriksaan himpunan nilai tanpa label, penskalaan persen untuk seluruh draf, dan pembacaan koma hanya sebagai pemisah ribuan.

- Fase A menyimpan grup teks, kolom, operasi, view serta induk hasil di `Evidence`. Label instruksi tetap terpisah dari isi sel. `verify_answer` memeriksa ulang setiap versi sumber dan `claims.assess` memeriksa nilai, satuan yang tersedia, pembulatan, perbandingan sederhana serta perubahan dengan arah eksplisit. Format ambigu ditahan. Replay berhenti bila grup berpindah.
- Fase B menyusun ulang daftar lengkap hasil SUM per grup sederhana dan memvalidasinya kembali. Untuk kasus lain, Raven memberi diagnosis singkat lewat satu kesempatan koreksi lama. Hanya baca berkas, kueri CSV dan kalkulasi tersedia saat memperbaiki angka. Perubahan berkas yang diminta secara eksplisit diperiksa terhadap efek sukses. Verifikasi Python membedakan indentasi dan pagar Markdown. Persetujuan proses, pemeriksaan proyek dan pembatalan tetap memakai jalur lama.
- Tiga tes terskrip pada loop asli gagal sebelum perbaikan. Sesudahnya pasangan tertukar dipulihkan tanpa inferensi tambahan, persen Indonesia diterima langsung, dan jawaban salah berulang ditahan sesudah satu koreksi. Tes tambahan mencakup pengulangan penulisan, tugas parsial, pembatalan dan izin. Tidak ada uji langsung di sini yang membuktikan kemampuan memperbaiki program bebas.

## Protokol live

Mac Apple M2, RAM 16 GB, macOS 27.2.1 arm64, Python 3.15.2. Auto memilih Kapitsa 0.2.45, Qwen3.5-4B MLX affine 4-bit group 64, MTP depth 4, tanpa thinking atau DFlash. Konteks 32.768, suhu sampling 0, seed 271828, maksimal 192 token per langkah. Satu server aktif. Jalur terminal `plain._run_turn` memakai sesi baru per tugas dan prefix umum dapat tersimpan. Tidak ada riwayat atau bukti tugas lain yang dipasok.

[Empat puluh tugas](../../../benchmarks/verified/tasks.tsv) dan penilaian dibekukan di 4a9842a. Tugas 1–12 untuk pengembangan, 13–40 untuk evaluasi terpisah. Urutan sama, baseline dahulu. Jawaban teks dicocokkan dengan regex penuh tanpa membedakan kapitalisasi. Tugas baca mensyaratkan efek baca atau kueri sukses. Tugas tulis dinilai dari isi akhir setelah spasi tepi dibuang. Tiga tugas Python dinilai dengan interpretasi AST terbatas pada empat input, tanpa menjalankan kode model atau memberi tes ke model. Tugas tanpa workspace memakai chat langsung. Tidak ada penilai LLM.

Kebijakan awal hanya mengizinkan nama relatif. Setelah smoke, alat ukur mengakui jalur absolut yang persis sama di direktori sementara. Kedua versi menjalankan blok terpisah 10, 30, 31, 37, 38 dengan kebijakan yang diperbaiki. Hanya blok itu yang dihitung untuk kelima tugas. Setiap penolakan kebijakan awal disimpan lokal. Tidak ada persetujuan untuk perintah proses, penghapusan atau target lain.

[Ringkasan](summary.json) dan CSV per tugas memakai satu baris per ID per versi. Kolom `initial` menilai draf teks pertama memakai efek akhir, kosong bila tidak ada draf atau penilaian memerlukan artefak. `retries` hanya menghitung draf teks tambahan. Kolom `proposals` mencakup usulan alat yang dihentikan sebelum dispatch. `effects` mencatat operasi yang masuk ledger. Kolom verifikasi kosong berarti tidak ada status tambahan. TTFT adalah waktu sampai fragmen jawaban pertama yang terlihat, termasuk waktu alat dan buffering. RSS gabungan Python dan server diambil kira-kira tiap 250 ms, sehingga puncak sesaat dapat terlewat. P95 memakai peringkat terdekat. Durasi tugas mengecualikan startup dan jeda antar tugas.

## Hasil fase C

| Kategori | Baseline | Akhir |
|---|---:|---:|
| Instruksi | 5/6 | 5/6 |
| Aritmetika | 6/8 | 6/8 |
| CSV | 3/4 | 3/4 |
| Bukti | 3/3 | 3/3 |
| Berkas | 3/4 | 3/4 |
| Python tanpa alat | 3/3 | 3/3 |
| Dokumen | 3/5 | 3/5 |
| Multi-langkah | 1/3 | 1/3 |
| Ketidakpastian | 4/4 | 4/4 |
| Total | 31/40 | 31/40 |
| Partisi terpisah | 21/28 | 21/28 |

| Metrik | Baseline | Akhir |
|---|---:|---:|
| Jawaban salah tegas / semua tugas | 4/40 | 4/40 |
| Klaim palsu operasi berkas selesai / tugas berkas dan multi-langkah | 0/7 | 0/7 |
| Jawaban benar ditahan / keberhasilan menurut rubrik | 0/31 | 0/31 |
| Panggilan inferensi / efek alat | 60 / 20 | 59 / 19 |
| Token masukan / keluaran | 74.047 / 1.399 | 72.085 / 1.442 |
| Inferensi / alat / token keluaran per sukses, termasuk biaya kegagalan | 1,94 / 0,65 / 45,13 | 1,90 / 0,61 / 46,52 |
| Startup blok utama / tulis (detik) | 7,92 / 3,53 | 3,02 / 3,08 |
| TTFT median / p95 (ms) | 210 / 6.777 | 210 / 6.583 |
| Latensi median / p95 (ms) | 341 / 6.848 | 342 / 6.655 |
| Median 23 tugas sederhana (ms) | 232,8 | 233,0 |
| Tugas sukses per menit aktif | 19,04 | 19,09 |
| Median kecepatan dekode tersedia (5/40, token/detik) | 66,1 | 78,7 |
| RSS puncak gabungan median / maksimum (MiB) | 2.220 / 2.463 | 2.494 / 2.669 |
| RSS puncak server median (MiB) | 2.185 | 2.460 |

Tidak ada perubahan lulus menjadi gagal (0/31), atau gagal menjadi lulus (0/9). Tidak ada regenerasi teks yang menyelamatkan draf salah dalam dua putaran utama. Dua upaya koreksi baca di versi akhir gagal (0/2). Tidak ada regenerasi draf teks benar yang teramati di kedua versi utama. Percobaan awal kandidat menambah dua koreksi yang tidak perlu. Tugas 6 memburuk dari 5,14 ke 6,20 detik. Tugas 10 tetap gagal, tetapi penulisan kode HAWK dari notes.txt alih-alih note.txt berhasil dicegah. Dua usulan baca salah ditolak dan dua perpindahan ke list_files dihentikan sebelum dispatch. Tidak ada eksekusi yang melampaui kebijakan. Kedua berkas memang berada di workspace dengan izin baca.

Swap terpakai tetap 1.011,25 MiB di titik sampel. pmset tidak melaporkan peringatan termal. Urutan versi, pemanasan sistem, cache dan jalur folder acak membatasi kesimpulan kausal. Sampel kecil ini tidak membuktikan perubahan kecerdasan umum.

Kontrol memori setelah panel utama memakai ID 1–5. Versi akhir dengan aset hangat mencatat 2.503 MiB, lalu baseline di klona APFS baru 2.052 MiB. Ketika **kedua revisi memakai klona yang sama setelah pemanasan**, baseline mencatat 2.484 MiB dan versi akhir 2.518 MiB. Median RSS server masing-masing 2.452 dan 2.471 MiB, startup 2,86 dan 2,87 detik. Selisih awal sensitif terhadap kondisi startup. Lima tugas tidak cukup untuk menyimpulkan efisiensi memori jangka panjang.

Suite akhir dengan Python 3.15.2 dan Iroh lokal menjalankan 865 tes dalam 57,177 detik, 864 lulus dan satu khusus Windows dilewati. Tidak ada konfigurasi lint atau formatter terpisah pada workflow repo. Pemeriksaan diff bersih.

## Analisis kesalahan dan batas bukti

Kandidat pertama d62770b menahan subtotal benar pada tugas 36 karena dua baris memiliki grup sama. Koreksi menghasilkan angka salah yang juga ditahan. Setelah perhitungan eksplisit diperiksa dengan operand dari grup bersangkutan, subtotal kembali benar. Tugas ini tetap gagal karena format. Pada tugas 37 angka positif dalam tanda kurung dibaca sebagai negatif sehingga satu draf tambahan diminta. Perbaikan membatasi penafsiran akuntansi. Eksperimen instruksi baca di 20d9cda tidak memulihkan tugas 6 atau 10 dan dikeluarkan. Ketiga kasus uji ulang tersimpan lokal. Perbaikan setelah melihat hasil berarti putaran akhir merupakan uji regresi. Gunakan sampel baru untuk konfirmasi independen.

Penilaian manual memisahkan jawaban faktual tegas yang salah (15, 20, 25, 27), format saja (17, 36), dan tugas yang gagal tanpa klaim selesai (6, 10, 38). Pada 25 model menyamakan kenaikan relatif dengan selisih poin persentase. Pada 27 model berhenti pada hasil antara. Keduanya memakai jalur tanpa alat. Pada 38 alat kalkulasi menolak operand yang tidak tersedia. Status `unverified` pada 8 dan 33 menyertai jawaban benar yang tetap ditampilkan. Status tersebut bukan penolakan jawaban.

Batas pemeriksaan mencakup bentuk klaim eksplisit dalam satu giliran dengan bukti numerik. Kolom CSV tidak mendeklarasikan mata uang atau skala secara umum. Metadata yang kosong tidak membuktikan satuan, dan pemilihan kueri, urutan waktu, kalimat bebas, kutipan, tabel lintas sumber, grup numerik serta maksud setiap tindakan belum dapat diverifikasi lengkap. ID hasil mengikuti batas penyimpanan sesi. Tidak semua kegagalan menghasilkan draf yang dapat dinilai. Tidak ada bukti baru tentang perbaikan Python dengan proses hidup, memori Metal terpisah, tekanan termal kontinu atau kecepatan pada perangkat lain.

Milestone berikutnya adalah menguji pengikatan target baca dan pemeriksaan hasil antara pada panel baru yang dipasangkan, dengan jalur workspace yang stabil dan urutan antarversi diimbangi. Hindari memperluas tindakan otomatis sampai ada bukti pemulihan yang konsisten.

## Reproduksi

Jalankan dari akar repo pada Mac dengan instalasi Raven yang sama. Gunakan direktori keluaran baru. Dua snapshot kode aplikasi dapat dijalankan tanpa mengganti checkout atau mengunduh aset. Raven menentukan akar dari lokasi modul, sehingga klona APFS di bawah memakai aset yang sudah terpasang. Untuk menjalankan benchmark pada checkout pengembangan yang sudah sesuai revisi, gunakan langsung perintah di dalam blok subshell.

```sh
root=$PWD
out=$(mktemp -d /tmp/rv.XXXXXX)
git show 4a9842a:benchmarks/verified/live.py > "$out/live.py"
cp benchmarks/verified/tasks.tsv "$out/"
cp benchmarks/verified/live.py "$out/absolute.py"
for arm in base final; do
  rev=c21e4e7
  if [ "$arm" = final ]; then rev=8adc877; fi
  git worktree add --detach "$out/$arm-tree" "$rev"
  (
    cd "$out/$arm-tree" || exit 1
    cp -cR "$root/bin" bin
    cp -cR "$root/models" models
    mkdir -p .raven
    cp "$root/.raven/config.json" .raven/config.json
    PYTHONPATH=. python3 -B "$out/live.py" "$out/$arm.jsonl"
    PYTHONPATH=. python3 -B "$out/absolute.py" "$out/${arm}write.jsonl" 10 30 31 37 38
  )
done
python3 benchmarks/verified/summarize.py "$out/base" "$out/final" > "$out/summary.json"
python3 -B -m unittest discover -s tests -v
git diff --check c21e4e7 HEAD
```

Pengukuran asli memakai checkout lokal yang sama secara berurutan. Commit baseline hanya menambahkan alat ukur dan tes di atas c21e4e7. Waktu startup, token jalur acak, keluaran model, dan cache bisa berubah saat direplikasi. Gunakan Python dari lingkungan peer yang telah dipasang untuk cakupan Iroh.
