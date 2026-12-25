# Audit bukti Ora pada M2

Basis Raven `e1dc66c` di main bersih, satu worktree sebelum isolasi. Cabang relevan mencakup `feat/ora-reasoning-low`, `feat/kapitsa-apple-silicon`, `refactor/kapitsa-refinement-v1`, `perf/sustained-inference` dan `perf/context-prefill`. [Indeks 01–12](../../docs/research/qwen4-ora-m2-v1/README.md) pada basis itu menjadi rujukan nomor bab di bawah. Riwayat penting meliputi `b0dc847` (registrasi Ora), `d3a3cc2` (01–08), `216615e` (filter dan prefix), `8b190f9` (09–12 dan prefill), dan `1a473e8` (reasoning low).

**Ketersediaan.** Kedua direktori di [07](../../docs/research/qwen4-ora-m2-v1/07-bukti.md), `~/Qwen4-M2-20261222/` dan `~/glimmer/ora25-20261222/`, tidak ditemukan. Pencarian indeks Spotlight atas nama direktori serta profile26, profile20-MtC5ix dan dynamic62 juga nihil. Ini membatasi audit log lama, tanpa membuktikan ketiadaan semua salinan di luar indeks. Checksum lama tidak menyediakan data mentah. Agregat historis di bawah berasal dari dokumen Git. Trace baru memiliki identitas sendiri.

**Identitas.** Ukuran lokal kedua berkas cocok dengan `raven/engine/ora.py` dan revisi Ora `9ec7eff2ded6ad0ed4b62ed43c0de63f1065e07b` di 07, yakni 11.868.602.656 dan 11.520.258.240 byte, total **23.388.860.896 byte**. Pemeriksaan ukuran terpisah dari verifikasi kriptografis. SHA-256 aktual via `shasum -a 256 bin/ora*.dylib bin/llama-b13368/llama-server` cocok dengan ketiga konstanta di ora.py (awalan 410c8af1, fa89b37f dan b98ac18a). Sumber b13368 pada objek Git lokal `7b923e60af99239b876f33c192b736623ab573cf` dapat dibaca utuh lewat git show walau HEAD berbeda.

## Temuan per teknik sebelum program ini

| Bab | Teknik | Status historis | Bukti dan pembatas |
|---|---|---|---|
| 01 | Kapitsa 0.2.45 Q2_0 + dense MLX Q4, ArkCompact asli | REJECTED | 3,98 GB footprint saat cache 0,679 GB, 5,07/6,39 tok/s tetapi teks berulang, Python gagal. Format berbeda dari Ora IQ2. |
| 01 | Glimmer | REJECTED | Termal fair, tidak selesai, model lain. |
| 01 | Ora CPU | BENCHMARKED | 9,34 tok/s, RSS 9,10 GB. Dua potongan 64 token, tidak setara dengan sesi 512 token. |
| 02 | Penempatan statis 20/20 | BENCHMARKED | Sesi awal gabungan 15,62 tok/s, RSS 10,71 GB. Sweep dua prompt LRU dan Python greedy, satu slot, 4.096 konteks dan batas 512 menghasilkan 15,05, RSS 10,09 GB. Pada sweep yang sama 16/24 mencapai 15,29 dengan Δ wired 8,25 GB dan 26/14 mencapai 12,40 dengan Δ wired 5,54 GB. |
| 02–03 | 12/28 dan Metal penuh | REJECTED | Tekanan memori level 2, Metal penuh diikuti kenaikan swap 436,44 MiB. |
| 02,06,08 | 26/14 kontrol Inggris | BENCHMARKED | sched26/on, 4/4 thread, poll 50/0, op offload aktif, filter kedua shard, 4.096, 3 × 96, 285 interval/20,901248 detik = 13,636 tok/s, RSS 4,730 GB, Δ wired 5,580 GB, 5.111 MiB Metal, swap awal 1.781,94 MiB tidak bertambah. |
| 02 | 2/3/6 thread decode, tanpa op offload | REJECTED | Empat terbaik pada 26/14 pendek. Tanpa offload 13,37 dan token ketiga prompt berubah. Poll 100 pada rangkaian itu NOT_TESTED. |
| 03 | mmap PLE lazy, filter startup produksi | PRODUCTION_INTEGRATED | PLE sudah dikecualikan dari prefetch massal. Produksi menyaring satu WILLNEED besar shard pertama. Interposer lama untuk kedua shard dan variasi petunjuk kecil BENCHMARKED. RSS bergantung residensi halaman berkas. |
| 03,08,12 | 26 tunggu awal dan ekor GPU | UNRESOLVED | 26/14 memiliki 27 tunggu, 20/20 memiliki 21. Log lama tidak mencantumkan operator. Lihat [hasil baru](CRITICAL_PATH.md). |
| 04 | IQ2 CPU empat thread, Metal satu graf, penjadwalan paralel, 6/2 | MICROBENCHMARK_ONLY | 10,837 ms CPU 26 layer, 5,161 ms Metal 14 layer satu graf, paralel independen 11,029 vs 19,166 ms. Intra-layer 6/2 menang 31/40, input sintetis. |
| 05 | Perekaman aktivasi dan router | IMPLEMENTED_AND_VERIFIED | 10 token cocok kontrol, 8 langkah dipakai dari 9. Rekaman tidak ditemukan sekarang. |
| 05 | 6/2 dan 8/0, pread paralel, dua cabang, langsung ke slot | REPLAY_ONLY | 6/2 pertama 102,59 vs 102,03 ms. Langsung 4/8 pembaca 27,875/27,751 ms hanya expert. Belum ada 8/0 identik. Selisih L2 6/2 sampai 2,94%, tanpa propagasi antar-layer. |
| 05 | mmap ulang per matriks | REJECTED | 113/320 lengkap sebelum timeout. Tidak menguji mmap persisten. |
| 05,08 | LRU dan batas dingin | SIMULATION_ONLY | 1.321 pasangan unik, 1.155,555 MiB dari 2.250 MiB. LRU 1.024 MiB mencapai 48,40% permintaan dan 48,64% byte. |
| 09 | Streaming semua respons terlindungi, prompt ringkas | REJECTED | Klaim palsu sempat tampil pada 5/6 ukuran potongan. Prompt ringkas mengubah semua jawaban. |
| 09,11 | Hash paralel atau buffer ulang | BENCHMARKED | Perbaikan rata-rata 0,38 dan 0,22 detik dengan variasi besar. Verifikasi lengkap tetap diperlukan. |
| 09–10 | Warmup 32 lalu penuh | REJECTED | TTFT pertama 7,28 vs 6,20 detik pada tiga rotasi dan jeda 5 detik. Semua sembilan pasangan teks berubah. |
| 11–12 | Enam thread prefill | BENCHMARKED | TTFT awal lebih pendek tetapi rotasi email pertama 15,57 vs 16,58 decode dan 32,25 vs 37,35 prefill. |
| 09–12 | Warmup penuh, prefix reuse, status Drafting, tunggu worker 10 ms, direct prefill | PRODUCTION_INTEGRATED | Status mempercepat umpan balik saja. Profil 20/20 lama 16,54 vs 16,58 dengan 4/4. Ketepatan soal kereta tetap bermasalah. |
| 01–12 | MTP pada kedua shard Ora ini, cache aplikasi khusus PLE, prediksi expert produksi | NOT_TESTED | Bab tersebut tidak menyediakan hasil model lengkap yang sesuai. |

## Batas penerapan

README, USAGE, ARCHITECTURE, BENCHMARKS dan `raven/engine/{profiles.py,ora.py,ora_startup.c,ora_prefill.cpp}` membedakan profil CPU standar b13041 dari ORA_M2 opsional 20/20 b13368. Yang terakhir memakai mmap lazy tanpa repack, PLE CPU, empat checkpoint, 4/4 thread, tanpa warmup internal server. Warmup percakapan Raven terpisah. Pustaka direct prefill hanya menangani unggahan multi-token yang lolos validasi MTL0 dengan sinkronisasi dan empat pekerja. Decoder satu token melewati jalur itu. Label loaded tidak membuktikan transfer active. Reasoning produksi low sekarang berbeda dari chat lama yang mematikannya. Ukur TTFT event awal terpisah dari callback teks yang dapat ditahan pemeriksaan klaim.

`git show b3f851c:research/qwen4-runtime/findings.md` dan `configs/L-cpumoe-mtp1.json` pada revisi yang sama mengidentifikasi **AD-IQ2-PLE4-Mixed-v1**, bukan Ora. CPU 13,6–13,7 tok/s dan MTP 57–62% penerimaan dalam arsip itu tidak dipindahkan ke Ora. `qbench.py` lama berguna untuk definisi footprint. `benchmarks/preserve.py` mengasumsikan satu GGUF, `benchmarks/model_evaluation_v1/run.py` punya jalur Kapitsa MTP depth 4 yang eksplisit, sedangkan `experiments/web_v3*` mengukur keputusan pencarian. Tidak satu pun merupakan pembanding langsung untuk dua shard dan satu sesi decode yang disamakan. TPS historis gabungan memakai jumlah (token keluaran − 1) per respons dibagi total waktu decode. Jangan menjumlahkan RSS, footprint, wired dan alokasi Metal.

## Pemeriksaan silang ukuran

Nama dagang 2,6 bpw konsisten dengan shard pertama sekitar 2,645 bit per elemen (11.868.602.656 byte termasuk metadata dibagi 35.896.231.808 elemen × 8). Shard kedua memuat 20.480.458.752 elemen PLE IQ4_NL pada 4,5 bit/elemen. Seluruh berkas sekitar 3,319 bit/elemen. raw/mem.log menampilkan 56,38 B dan 3,32 BPW. Ketiganya memakai penyebut berbeda. Ukuran dan parameter tidak menjamin jumlah halaman resident.
