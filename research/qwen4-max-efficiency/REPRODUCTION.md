# Reproduksi lokal

Gunakan direktori ini di worktree eksperimen. Diperlukan Python 3, Command Line Tools Apple, Mac M2 16 GiB serta instalasi terpisah Raven dengan kedua shard Ora dan b13368 resmi, dua dylib terverifikasi dan berkas runtime pendamping. Variabel RAVEN_ROOT menunjuk akar instalasi tersebut. Default relatif ialah direktori raven sejajar dengan worktree ini. Kode aplikasi aktual harus sesuai e1dc66c. Periksa status dan ruang disk. Hindari menjalankan inferensi lain bersamaan.

Bandingkan A dan B dari lab dengan satu perintah offline berikut.

```sh
./REPRODUCE.sh
```

Setiap pemanggilan membuat ID baru dan menambahkan baris ke EXPERIMENTS.jsonl. Nama run berisi waktu. Baca kolom summarize.py sebagai ID, kasus, TTFT s, TPS server, RSS GB, ledger GB, Δ wired GB, Δ swap MiB, disk proses GB, thermal, draft, accepted. Baris recheck.py menggabungkan dua kasus dan menampilkan jumlah request, interval aktual, TPS klien, TPS dinding, TPS server, jumlah mismatch, median TTFT, usulan, diterima. Bukti lama tetap tersedia. Verifikasi hash memerlukan pembacaan sekitar 23 GB. MODE General dan prompt mentah tetap berlaku. Untuk uji aplikasi normal dengan model yang sudah dipilih, gunakan python3 run.py dari instalasi Raven. Tidak ada preset baru.

## Hitung ulang tanpa inferensi

```sh
python3 -B summarize.py
python3 -B analysis.py
python3 -B compare.py
python3 -B quality.py
python3 -B benchmarks/routing_verify.py
python3 -B benchmarks/stream_summary.py raw/stream.csv raw/stream_reverse.csv
python3 -B profiles/critical.py raw/split.tsv | cmp - profiles/critical.jsonl
python3 -B profiles/critical.py raw/gpu.tsv | cmp - profiles/gpu.jsonl
python3 -B profiles/traffic.py
```

## Replikasi mendalam

Gunakan salinan lab terpisah dengan raw dan EXPERIMENTS.jsonl baru agar ID tidak bertabrakan. Jangan menghapus bukti awal. Untuk hook dibutuhkan clone llama.cpp lokal dengan objek Git b13368. L menunjuk clone itu. Siapkan direktori profiles, reports, environment dan raw, lalu jalankan dari salinan.

```sh
clang -framework Foundation environment/thermal.m -o environment/thermal
bin="$RAVEN_ROOT/bin/llama-b13368"
sh implementations/build_split.sh "$L" "$bin"
sh implementations/build_routing.sh "$L" "$bin" profiles
sh implementations/build_mtp.sh "$L" "$bin"
clang -O3 -fblocks implementations/bandwidth.c -o profiles/bandwidth
python3 -B inventory.py "$RAVEN_ROOT"/models/Qwen4-35B-A3B-Ora-2.6bpw-*.gguf >environment/gguf.json
caffeinate -i python3 -B bench.py a1:20:base:48 b:26:base:48 split:26:split:48 route:26:route:48 cpu:40:base:48 mt1:20:m1:48 mt2:20:m2:48 mt3:20:m3:48 mt4:20:m4:48 b2:26:base:48 a2:20:base:48
python3 -B benchmarks/ranges.py raw/route.csv >raw/ranges.txt
python3 -B micro.py stream
python3 -B micro.py stream_reverse
python3 -B micro.py bandwidth
python3 -B ple.py >raw/ple.json
sh confirm.sh
sh sustain.sh
```

Spesifikasi setiap pengujian juga tercatat dalam kolom spec dengan urutan ID, jumlah layer expert CPU, mode, batas, suite opsional, konteks opsional. Gunakan ID baru untuk pengulangan. Bentuk CPU murni 40:base berbeda dari 40:allcpu yang tetap menempatkan komponen lain pada Metal. Uji lapangan b13710 opsional terpisah memerlukan sh environment/latest.sh dan persiapan draft seperti pada RUNTIME_COMPARISON.md, hanya bila sengaja mengunduh artefak publik. Setelah itu follow.sh mereplikasi pembanding lanjutan. Jangan gunakan pustaka interposer b13368 pada runtime lain.

Sesudah semua batch selesai, jalankan `sh verify.sh` untuk membandingkan payload baru terhadap bukti, menguji guard, mencocokkan log dengan event, menghitung ulang hasil dan memeriksa kedua profil. Skrip ini khusus lab dengan paket bukti lengkap termasuk combo.sh. Hash draf lokal eksperimen terpisah ada di environment/dflash_provenance.json. Tidak ada ketergantungan Python eksternal untuk eksperimen lokal. Formatter pengembangan Ruff dipakai terpisah. Dalam salinan bersih, jalankan batch.sh hanya bila kedua artefak eksperimen upstream sudah disiapkan. Uji dengan penamaan ID lama memerlukan folder raw kosong, sedangkan REPRODUCE.sh membuat ID baru otomatis.

Uji tambahan sesudah audit kedua mengisolasi KV tanpa MTP memakai `python3 -B bench.py kvisolate:20:kv:128:long` di lab baru. repeat.py memeriksa prompt yang sama dalam satu proses, compare.py membandingkan antarkonfigurasi. Pengulangan lokal REPRODUCE.sh tercatat dengan awalan rep20261225203940 dalam laporan. Perbandingan awal yang gagal new/new1 tidak perlu diulang.
