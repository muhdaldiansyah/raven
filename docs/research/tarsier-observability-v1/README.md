# Local event protocol v1

Baseline Raven 50b116d, Tarsier ad1a768. The plain and full-screen Foreground call run_agent_turn, then the shared chat or agent fitting path and the streaming engine. AgentEvent communicates UI progress only. The registry validates tools and requests authorization before handlers. EffectLedger, VerificationTurn, evidence IDs and pending writes drive completion. Shell output is bounded before it reaches the model. The conversation history can include synthesized workspace action text. A marker in prose is never an effect.

One Raven process owns one private Unix stream in ~/.tarsier/run. Clients receive newline-framed JSON only. Metadata is the default. No client input controls the application. Turn, request and operation numbers are session-scoped. Producer sequence and monotonic nanoseconds establish order and timing. UTC timestamps are for presentation. Raw traces require an explicit session command. No extra model requests, workspace reads or changes to prompts. Records of application decisions are distinct from external diagnostics.

## Panduan singkat

Jalankan `cd ~/raven && python3 run.py`. Buka terminal lain dan jalankan
`cd ~/tarsier && ./start monitor` dengan Tarsier V14. Urutannya bebas.
Satu pengamat aktif. Ctrl+C pada pengamat tidak membatalkan giliran Raven.
Gunakan `/debug status`, `/debug off` atau `/debug on`. Untuk memulai tanpa
socket, gunakan `RAVEN_MONITOR=off python3 run.py`.

Metadata tidak memuat teks prompt, nama file, isi dokumen atau argumen mentah.
Gunakan `/debug trace on` di Raven lalu `./start monitor --trace` di Tarsier
untuk data sensitif berikutnya. Aktifkan pengamat dahulu agar awal jejak tertangkap.
`/debug neural on` menandai permintaan untuk eksperimen replay lokal.
`/debug trace off` atau `/debug neural off` mereset sesi ke metadata.
`/debug off` menutup socket. Tidak ada perekaman otomatis.

Trace bisa memuat riwayat, isi file dan data pribadi. Setiap proses lokal dengan
hak pengguna yang sama bisa menjadi pengamat. Batasi penggunaan pada data yang
boleh dibaca. Jangan bagikan log mentah. Pola kredensial umum menahan seluruh
bidang sensitif event terkait, tanpa jaminan menyaring semua rahasia.
Perekaman ke ~/.tarsier/sessions membutuhkan pilihan eksplisit di Tarsier.
Panduan lengkap ada di docs/research/raven-live-debugger-v14 pada repo Tarsier.

## Batas implementasi

Transport POSIX memakai direktori 0700 dan socket 0600. Tidak ada penerima
perintah. Windows dan direktori tak aman menonaktifkan tap tanpa mengubah jalur
asisten. Antrean 256 event dengan 32 tempat terakhir dilindungi dari DEBUG.
Riwayat sambung ulang berisi 128 metadata. Batas metadata 16000 byte, data
sensitif 120000 byte. Konsumen lambat dapat terputus pada 2,5 MB. Periksa
sequence, drops dan penanda redaksi. Ketiadaan event tidak membuktikan
ketiadaan tindakan. Waktu first_visible diukur pada callback, bukan piksel.
history_commit berasal dari pemilik sesi setelah worker selesai, dengan
source_turn sebagai korelasi. Jalur khusus seperti web, resep dan kompaksasi
tidak selalu menghasilkan satu rangkaian event giliran standar.
Konteks adalah payload aplikasi sebelum templating server. Cache prompt yang
diminta belum membuktikan cache hit. Tidak ada aktivasi live atau chain of thought.

## Evaluasi pada MacBook Air M2 16 GB

Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45 MTP 4, konteks 32768, suhu 0,
seed 271828, tanpa thinking. Harness V3 dengan batas 192 token, satu pemanasan,
enam kasus sintetis diulang lima kali, workspace dan sesi baru per kasus.
Putaran pertama menggunakan ee4ca2d, urutan balik f0b5d2b setelah penguatan
privasi dan riwayat. Satu server per putaran, baseline 50b116d secara terpisah.
Setiap baris per putaran 30/30, 20 inferensi, 4730 token masuk dan 50 keluar.
Tidak ada event hilang pada panel. Angka di bawah dalam ms.

| Mode | Median | P95 | Callback pertama | Median urutan balik | P95 balik | Callback balik |
|---|---:|---:|---:|---:|---:|---:|
| Baseline |187.59|204.42|129.81|—|—|—|
| Off |170.55|195.79|113.30|170.22|186.10|115.20|
| Metadata |171.63|196.70|113.85|173.15|186.85|117.17|
| Verbose |172.35|195.84|113.77|173.03|186.80|117.28|
| Trace |172.33|196.47|114.74|171.48|187.14|115.78|
| Record |170.66|194.89|113.34|165.66|186.88|110.47|

Metadata terhadap off bertambah 1,08 dan 2,93 ms. Target di bawah 1%
tidak konsisten. Trace bertambah 1,78 dan 1,26 ms. Variasi antarserver
menghalangi klaim percepatan. RSS pengamat sekitar 20–21 MiB, CPU pengamat
0,06–0,09 detik per panel. Puncak kumulatif Python 46,08–46,44 MiB.
RSS server maksimum bervariasi 1791–2516 MiB antarproses. Tidak dijumlahkan
sebagai memori fisik. Swap teramati 963,25 MiB sebelum dan sesudah, tanpa
peringatan termal dari pmset. Sampel pendek tidak mengukur ketahanan berjam-jam.

## Reproduksi

Dari root Raven dengan aset lokal siap dan Raven interaktif ditutup.
Demo mengaktifkan perekaman sensitif hanya untuk fixture sintetis. Proposal
terkontrol setelah delapan giliran live melewati registry dan otorisasi asli.
Perintah tetap dijalankan di direktori sementara. Dua keluaran panjang Qwen
terpotong dan terdeteksi. Pengamat tersambung ulang setelah giliran ketiga.
Tes injeksi V4 24/24 memenuhi kriterianya. Suite bersih dengan paket opsional
905 lulus dan satu dilewati khusus Windows. Jalankan dari checkout bersih
karena tes entry point mensyaratkan hanya run.py di root.

```sh
python3 -B -m unittest discover -s tests -v
out=$(mktemp -d)
mkdir "$out/base" "$out/reverse"
git archive 50b116d | tar -xf - -C "$out/base"
PYTHONPATH="$out/base:." python3 -B -c 'import runpy,pathlib; from raven import paths; paths._ROOT=pathlib.Path.cwd(); runpy.run_path("benchmarks/observability/measure.py",run_name="__main__")' "$out" baseline
PYTHONPATH=. python3 -B benchmarks/observability/measure.py "$out" off metadata verbose trace record
PYTHONPATH=. python3 -B benchmarks/observability/measure.py "$out/reverse" record trace verbose metadata off
python3 -B benchmarks/observability/summarize.py "$out" "$out/reverse"
PYTHONPATH=. python3 -B benchmarks/observability/demo.py
```
