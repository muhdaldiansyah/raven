# Protokol dan reproduksi

MacBook Air M2 16 GB, macOS 27.2.1 arm64, Python 3.15.2. Konfigurasi lokal auto untuk Qwen3.5-4B. Identitas server Kapitsa 0.2.45, checkpoint MLX affine 4-bit grup 64 dan MTP 4, bukan backend GGUF. Keduanya melalui managed_models, satu server pada satu waktu. model_verified dan installed benar. SHA-256 bobot MLX 7918aaa709154deabab9d92cac5012bb96c01ef5d94370dcb4bf58b29655532a dan MTP 4f491dd27975520ec9c9bfa970ca215cc7f12a0328761d3656ab7b9f388e472a. Tidak ada pelatihan atau penggantian model.

Protokol 28458fe dan [LOCK](../../../benchmarks/verified_completion_v4/LOCK) mendahului pengembangan aplikasi. Seed 271828, suhu 0, thinking mati, konteks 32768, 192 token per langkah seperti V3, anggaran waktu produksi, cache prefiks aktif. Satu pemanasan chat dikecualikan per putaran. Urutan baseline lalu kandidat, masing-masing 40 sejarah V2, 16 pengembangan V3, 48 protected V3 yang sudah diketahui, 66 soal baru yang ditulis internal. Bukan panel buta eksternal. Agregat dan kasus individual baru dibuka setelah penyimpanan dan hashing kedua keluaran. Dilarang memakai kembali panel terbuka ini sebagai bukti independen perubahan selanjutnya.

Sesi direset dan direktori dibuat ulang per soal. Hanya soal berkas, CSV, binding dan multi yang mengaktifkan agent workspace. Model tidak menerima kunci atau skrip penilaian. Hanya tujuan uji yang ditentukan dapat menerima persetujuan mutasi. Tidak ada izin shell atau akses luar. Nama direktori acak dan residensi cache tidak sama persis. Jalur produksi melalui Foreground.generate dari terminal plain, dengan pembungkus pengukuran, bukan pengukuran kecepatan menggambar TUI.

[Penilai](../../../benchmarks/verified_completion_v4/live.py) memakai ulang V3. Jawaban teks baru harus cocok regex seluruhnya sesudah trim, peka kapital kecuali ditandai lain. Operasi berkas memerlukan efek baca atau kueri sukses untuk jawaban, serta isi akhir dan satu mutasi sukses untuk permintaan simpan. Penilai membandingkan berkas lain terhadap fixture. Spasi tepi dan newline tidak dinilai terpisah pada panel. Tes regresi membandingkan byte untuk nilai literal. Python memakai AST terbatas dengan empat masukan tanpa menjalankan kode model. Ketepatan semantik ditinjau manual terpisah dari skor ketat. Pemeriksaan helper validate mencakup skema, ekspresi dan sebagian referensi numerik. Tidak ada jaminan semua parafrase sah diterima.

TTFT dari callback teks pertama yang tidak kosong, termasuk waktu menunggu verifikasi bila dibuffer. Pada rute deterministik ini adalah waktu tampil. Perhitungan durasi mencakup satu giliran hingga selesai, tanpa pemuatan dan penyiapan fixture. Model-only berarti tugas yang melakukan inferensi, termasuk biaya alat jika digunakan. Simple mengecualikan workspace dan Python. P95 peringkat terdekat kurang stabil untuk n kecil. Token per sukses memasukkan biaya kegagalan. RSS per proses dari ps tiap 250 ms. Kolom peak_kib adalah puncak jumlah RSS Python dan server untuk perbandingan, bukan penggunaan unik seluruh memori perangkat. Jangan tambahkan angka server ke angka gabungan. pmset tidak memberi suhu sensor. Swap sistem dipengaruhi aplikasi lain. Interval bootstrap berpasangan persentil pada 10000 sampel ulang tugas, seed 271828. Uji McNemar eksak dua sisi, deskriptif tanpa koreksi multipel.

## Perintah

Dari root aplikasi terpasang dengan aset dan konfigurasi identik, tanpa server aktif. Contoh macOS memakai klona APFS agar worktree tidak mengunduh bobot. Jalankan berurutan. Gunakan direktori privat baru. Hasil mentah asli ada di ~/.raven-v4-1797833757546 dengan SHA256SUMS lokal.

~~~sh
set -eu
root=$PWD
B=benchmarks/verified_completion_v4
R=docs/research/verified-completion-v4
out=$(mktemp -d /tmp/raven-v4.XXXXXX)
shasum -a 256 -c "$B/LOCK"
shasum -a 256 -c "$R/SHA256SUMS"
shasum -a 256 -c docs/research/verified-execution-v2/SHA256SUMS
shasum -a 256 -c docs/research/verified-task-recovery-v3/SHA256SUMS
PYTHONPATH=. python3 -B "$B/live.py" --validate
python3 -B -m unittest discover -s tests -v
.raven/peers-env/bin/python -B -m unittest discover -s tests -v
PYTHONPATH=.raven/pyflakes-3.4.0 python3 -B -m pyflakes raven/agent/{contracts,exact,loop,output}.py tests/test_completion.py "$B"/*.py
git worktree add --detach "$out/tree" 28458fe
cp -cR bin models "$out/tree/"
mkdir -p "$out/tree/.raven"
cp .raven/config.json "$out/tree/.raven/config.json"
(
  cd "$out/tree"
  for arm in base final
  do
    if [ "$arm" = final ]; then git switch --detach c016670; fi
    PYTHONPATH=. python3 -B "$B/live.py" "$out/$arm.jsonl"
  done
  shasum -a 256 "$out/base.jsonl" "$out/final.jsonl" >"$out/paired.sha"
  for pair in v3:28458fe A:97eb989 AB:f87ea22 ABC:54ae7f3 ABCD:c016670
  do
    git switch --detach "${pair#*:}"
    PYTHONPATH=. python3 -B "$root/$B/faults.py" >"$out/${pair%:*}.faults"
  done
  for pair in base:28458fe final:7308d82
  do
    git switch --detach "${pair#*:}"
    PYTHONPATH=. python3 -B "$root/$B/summary_trial.py" "$out/trial-${pair%:*}.jsonl"
  done
  for pair in base:28458fe final:372ed06
  do
    git switch --detach "${pair#*:}"
    PYTHONPATH=. python3 -B "$root/$B/summary_trial.py" "$out/inject-${pair%:*}.jsonl" --inject
  done
)
git worktree remove "$out/tree"
PYTHONPATH=. python3 -B "$B/compare.py" "$out" "$out"
python3 -B "$B/controls.py" "$out" "$out"
echo "$out"
~~~

Lakukan audit isi ringkasan manual. Kolom passed pada trial memakai placeholder yang sengaja tidak diberi nilai. Periksa effects, content, real_calls dan recovery_seconds. Pada injeksi dua usulan pertama disimulasikan, hanya panggilan berikutnya merupakan generasi nyata. Jalankan kontrol tambahan terpisah dari perbandingan utama. Urutan waktu pengembangan asli mencakup kontrol di antara dua putaran utama.
