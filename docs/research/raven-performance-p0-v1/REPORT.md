# P0 · Pertahankan prefill, kurangi pekerjaan berulang

**KEEP** untuk buffer SHA-256 dan deduplikasi prefill Ora yang selesai. **KEEP_EXPERIMENTAL** untuk mode hemat kerja `RAVEN_ORA_WARMUP=startup`. **REVERT** untuk hash paralel. Tidak ada dasar mengganti klien Python demi TTFT.

## Reproduksi

Dari root dengan Ora terpilih, reasoning on, tanpa server lain. Commit 5c5120c memakai kode aplikasi 61c19af, b7459ce berisi perubahan Python. Jangan beralih revisi jika ada perubahan lokal yang berbenturan. Jalankan tiap uji setelah tekanan memori normal. Setiap perintah live memulai dan menutup satu server.

```sh
unset RAVEN_ORA_WARMUP RAVEN_ORA_PREFILL
python3 run.py
# Alternatif eksperimen, hanya siapkan prefix awal untuk chat biasa
RAVEN_ORA_WARMUP=startup python3 run.py

# Pengukuran terpisah dari CLI, setelah keluar dari Raven
git switch --detach 5c5120c
python3 -B -m benchmarks.p0 before
git switch experiment/raven-performance-p0-v1
python3 -B -m benchmarks.p0 after
python3 -B -m benchmarks.p0 control > /tmp/raven-p0-control.jsonl
python3 -B -m benchmarks.p0 wire /tmp/raven-p0-control.jsonl
PYTHONPATH=tests python3 -B -m unittest test_performance_p0 test_ora test_warmup test_unified_startup test_runtime_profiles test_runtime_command test_setup_readiness test_speculative
```

Control dan wire menggunakan biner release yang sudah tersedia di rust/target/release/raven-rs dari 8f21b86. Jika belum ada, build di worktree terpisah dengan `cargo build --locked --release --manifest-path <worktree>/rust/Cargo.toml --target-dir "$PWD/rust/target" -j 2`. Wire hanya memakai fixture HTTP lokal. Jalankan pada tanggal yang sama dengan control karena tanggal adalah bagian dari system prompt.

[Data mentah](../../../benchmarks/results/raven-performance-p0-v1/) menggunakan jam monotonic dalam ms. Mac14,2 M2 16 GiB, Ora 2,6 bpw 23.388.860.896 byte. b13368-7b923e60a SHA-256 b98ac18a32c1f421253cdf26b304884469a9f40f585d1bab8579544ca3a3108f. CPU/Metal 20/20, thread 4/4, 4096, K/V F16 default, mmap lazy PLE, direct prefill dan filter lewat dua salinan DYLD privat terverifikasi. Tanpa MTP, expert streaming tambahan atau bias adaptif. Argumen aktual di baris pertama setiap run. Cache per request aktif, satu slot, thinking low, seed 271828, suhu 0, batas uji 96, default 2048, margin 256. Tidak memakai model lain.

## P0.1 · Startup

| Run | SHA kedua shard | Probe dan peluncuran hingga siap | Total manager | Permintaan live |
|---|---:|---:|---:|---:|
| before · aplikasi awal | 14,040 s | 7,254 s | 21,340 s | 3 |
| prepared · [paralel, dibatalkan](../../../benchmarks/results/raven-performance-p0-v1/parallel.patch) | 13,444 s | 5,904 s | 19,389 s | 5 |
| after · buffer tunggal | 13,172 s | 6,188 s | 19,401 s | 5 |
| control · ulang proses baru | 13,316 s | 6,221 s | 19,585 s | 11 |

Satu hash tiap shard, executable dan tujuh library. Dua interposer di-hash saat disalin. Pemeriksaan ulang library memakai cache digest dalam proses berdasarkan identitas file termasuk inode dan ctime. Tidak ada cache lintas proses. Setup interaktif deferred melewati provisioning. Discovery terukur di find_artifact saat launch sekitar 0,17 ms. Tidak menghapus pemeriksaan wajib. Verifikasi paralel hanya unggul 0,596 s terhadap run pertama dan menambah dua worker. Buffer tunggal pada jalur cancellable menghemat sekitar 1 MiB alokasi puncak Python pada fixture sparse 64 MiB + 11 byte, tiga pengulangan tracemalloc (buffer.jsonl). Selisih startup 1,94 s juga mencakup variasi probe dan loading. Tidak terbukti seluruhnya disebabkan perubahan kode. SHA sendiri melebihi 10 s.

Init adalah impor harness, bukan seluruh TUI. Launch diukur sejak ensure_local hingga runtime terikat. Attach adalah GET /props dan pemeriksaan alias/build pada server hidup, sekitar 0,4 ms. Bukan jalur attach eksternal baru. Perkiraan launch + visible pertama 34,68 → 28,90 s, tanpa sampel ps dan overhead UI. Waktu dari penciptaan proses OS hingga layar pertama tidak diukur.

## P0.2 · TTFT

Pengukuran Foreground tanpa workspace memakai session, fitting, callback dan commit nyata. TTFT sejak masuk transaksi sampai delta nonkosong pertama termasuk reasoning. Visible sejak waktu yang sama hingga callback teks nonspasi. Admission mencakup bukti idle, bukan waktu antre internal server. Tokenisasi mencakup template dan tokenizer. Waktu dispatch mencakup admission. Total Python sampai commit. Rust memakai prep + waktu stream dari /metrics, HTTP langsung memakai body siap kirim. Rendering terminal, suhu, waktu tunggu internal dan residensi halaman per tensor tidak tersedia.

Kontrol setelah priming, urutan Python, Rust, HTTP, Rust, Python. Lima jawaban OK, 244 token input, 240 cache, 4 dievaluasi, 25 output. TTFT 225, 227, 126, 119, 141 ms. Prefill 221, 225, 124, 118, 137 ms. Visible 1,40–1,54 s. Budget sampling dan pesan cocok. JSON berbeda urutan kunci dan spasi, 1572 vs 1538 byte. Fixture offline memeriksa payload Rust dan argumen tokenizer. Python merekam hash urutan ID yang sama pada replay. ID internal Rust saat live tidak ditangkap terpisah.

**CONFIRMED** waktu prefill menjelaskan hampir semua selisih historis 4,80 s pada median lama. **NOT_SUPPORTED** bahasa klien, isi prompt chat atau ketimpangan jumlah cache sebagai penyebab utama. **LIKELY** pemanasan halaman berkontribusi. Pada after, server menambah 2,81 GB disk read dan 172.962 page-in pada turn pertama. Dalam kontrol warm, pembacaan disk stabil setelah replay pertama. **INCONCLUSIVE** kontribusi tepat SSD, suhu atau keadaan GPU pada run lama. Replay identik di bawah 500 ms tidak mewakili pertanyaan baru. Startup prefill 239 token selama 6,95 s diikuti 14 token foreground dan TTFT 791 ms. Tidak ada jawaban terlihat di bawah 1 s.

## P0.3 · Prefix

| Turn | Input | LCP dengan input sebelumnya, mode startup | Cache penuh / startup | Evaluasi penuh / startup | TTFT penuh / startup ms |
|---|---:|---:|---:|---:|---:|
| 1 | 254 | — | 0 / 0 | 254 / 254 | 8429 / 7412 |
| 2 | 276 | 254 | 258 / 250 | 18 / 26 | 797 / 1080 |
| 3 | 303 | 276 | 282 / 272 | 21 / 31 | 1009 / 1388 |
| 4 | 325 | 303 | 307 / 305 | 18 / 20 | 723 / 782 |
| 5 | 353 | 325 | 330 / 321 | 23 / 32 | 1102 / 1288 |

Penuh memakai prepared T1–3, lalu control T4–5 setelah resume tiga pasangan sintetis yang sama. Mode startup memakai after T1–5 kontinu. Input tokenizer identik per giliran dan hasil benar, termasuk Aldi, Jakarta dan Raven. LCP terhadap input prefill kosong adalah 261/285/310/333, cache aktual tiga token lebih rendah. Sufiks asisten dapat ikut tersimpan, misalnya 305 cache vs 303 LCP. Rasio eligible pasti N/A karena urutan lengkap KV termasuk generasi tidak terekspos. Cache hitungan aplikasi bukan bukti KV. Tanggal, skema tool, reset, instruksi atau compaction dapat mengubah prefix. Tidak ada perubahan urutan atau isi pesan.

Perbandingan terbersih T2–3 setelah T1 identik. Prefill latar 36 token + 39 foreground vs 57 foreground saja. Tambahan 18 evaluasi memberi median TTFT 903 vs 1234 ms. Total prompt processing 3,172 vs 2,398 s. Jumlah waktu transaksi dan prefill latar sekitar 4,72 vs 3,95 s tanpa jeda pengguna. Ini skenario prefill sudah selesai, bukan pengujian balapan live. Pertahankan prefill untuk responsivitas, gunakan opsi startup bila memprioritaskan kerja total. Deduplikasi dua panggilan warm identik menghasilkan satu pekerjaan startup. Tidak mengasumsikan penghematan satu prefill per turn.

24 permintaan nyata terdiri dari 18 foreground dan 6 latar. Empat launch karena pressure 2 menghentikan before setelah T2 dan prepared setelah T3. Control juga berhenti setelah T5 saat semua hasil sudah tercatat. Tidak ada kenaikan swap pada sampel, 698,5 → 690,5 MiB. Tidak ada server tertinggal. RSS ps dalam KiB, kedua proses dilaporkan terpisah. Pemeriksaan pressure per giliran bisa melewatkan puncak.

128 tes terfokus lulus. Setelah run live, review statis diikuti tambahan konfirmasi idle sebelum fitting duplikat, tes invalidasi dan cancellation akhir, pemeriksaan worker serta metadata pada skrip. Perubahan akhir itu diuji offline. Tidak ada klaim kualifikasi produksi menyeluruh.
