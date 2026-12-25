# Matriks peluang untuk Ora di M2

Prioritas 1 berarti ukur dengan checkpoint saat ini. Prioritas 2 berarti uji bila ada sinyal pada jalur kritis. Prioritas 3 berarti jangan ganti runtime produksi berdasar bukti yang tersedia. Kompleksitas merupakan penilaian implementasi relatif. Status dan SHA lengkap tersedia di [snapshot](environment/pulls.json).

|Sumber dan revisi|Mekanisme → manfaat yang diuji|Kompatibilitas dan biaya|Risiko|Irisan Raven|Prioritas|
|---|---|---|---|---|---|
|[Qwen 1207](https://huggingface.co/Qwen/Qwen4-35B-A3B/tree/c93e56b88723044caa5fb44d752795e41f7a0cc8), [Ora](https://huggingface.co/oracomputing/Qwen4-35B-A3B-Ora-GGUF/tree/9ec7eff2ded6ad0ed4b62ed43c0de63f1065e07b)|MTP satu blok berulang → amortisasi baca bobot|GGUF terpasang, rendah|Biaya draft dan gabungan expert saat verifikasi|Profil biasa tanpa spekulasi|1|
|[b13710](https://github.com/ggml-org/llama.cpp/compare/b13368...b13710)|Perubahan scheduler dan graf → ukur delta runtime|arm64, rendah untuk biner, sedang untuk injeksi|ABI plugin internal dan ukuran batch|Kontrol b13368|1|
|[DFlash2 #33695](https://github.com/ggml-org/llama.cpp/pull/33695), 071be6ee merged|Tap input attention dan selector → usulkan satu blok per langkah|b13710, sedang|Metadata tap dan pre-tokenizer lama, verifikasi memperbesar batch|Memakai target Ora tetap|1|
|[ggml Metal](https://github.com/ggml-org/llama.cpp/tree/5090ef2882aa8c665218b633b840ef48afd186c0/ggml/src/ggml-metal/kernels)|Distribusi layer, kernel IQ2 dan GDN → kurangi waktu lintas perangkat|M2, rendah untuk penempatan, tinggi untuk kernel|Wired bertambah atau fallback CPU|20/20 dan 26/14|1|
|[#34226](https://github.com/ggml-org/llama.cpp/pull/34226), faab8beb merged|F_NOCACHE dan slot → batasi duplikasi file|macOS, sedang|Miss SSD membatasi laju, repack bisa menonaktifkan cache|Replay pembaca paralel|1|
|[#34315](https://github.com/ggml-org/llama.cpp/issues/34315), terbuka 10 Des|LRU PLE → batasi retensi baris|Hipotesis terpisah, sedang|Duplikasi page cache, locality rendah|mmap lazy dan prefetch tersaring|1 untuk trace|
|[MoE-Infinity](https://openreview.net/pdf?id=BL7WMLJKZM), BL7WMLJKZM|Riwayat aktivasi → perkecil miss|Transfer algoritme, sedang|Kebocoran trace dan byte sia-sia|Simulasi LRU|1 untuk trace|
|[#34267](https://github.com/ggml-org/llama.cpp/pull/34267), c1592b0d merged dan [#34318](https://github.com/ggml-org/llama.cpp/pull/34318), 1bf661cf merged|Bagian CPU di graf dan penyesuaian otomatis → kurangi stall|b13710, sedang|Estimasi memori bukan jaminan|Pembagian expert 6/2|2|
|[#35007](https://github.com/ggml-org/llama.cpp/pull/35007), 5ba75cd1 terbuka|Prefetch tensor di batch besar → sembunyikan sebagian I/O|M4 mini 16 GB, sedang|Buffer tambahan tiga tensor, baca berlebih|Direct prefill Raven berbeda|2|
|[#34165](https://github.com/ggml-org/llama.cpp/pull/34165), bb41f534 terbuka|CPU memcpy saat antrean idle → hilangkan blit|M5, sedang|Sinkronisasi dan lifetime buffer|Transfer pada batas graf|2|
|[#34806](https://github.com/ggml-org/llama.cpp/pull/34806), 89fbc131 terbuka|QSA top-k dan FA sparse → kurangi gather konteks panjang|Metal, tinggi|Dukungan shape dan akurasi|Peringatan FA kv_rows lokal|2|
|[#34174](https://github.com/ggml-org/llama.cpp/pull/34174), 83729742 merged|KV sparse dipetakan ke file → hemat kapasitas GPU|b13710, sedang|Penulisan SSD dan stall, state rekuren tetap|Konteks 4096 kecil|3|
|[#33248](https://github.com/ggml-org/llama.cpp/pull/33248), 8c0513cf terbuka|Tier host tambahan → cegah miss perangkat mencapai SSD|Mode otomatis sengaja melewati iGPU, tinggi|Duplikasi RAM terpadu|Cache expert replay|3 untuk tier kedua|
|[#34663](https://github.com/ggml-org/llama.cpp/pull/34663), 3ede4287 terbuka|Satu command buffer dengan shared event → overlap|M3+ tanpa IQ2, sangat tinggi|Fallback generik|Prototipe hybrid|3|
|[MLX-LM](https://github.com/ml-explore/mlx-lm/tree/bd0c171d51c5791b9640688ae23b915cf3fdf4b5/mlx_lm/models/qwen4_exp), bd0c171d|Eksekusi MLX → alternatif GPU|Konversi dan kuantisasi lain, tinggi|MTP dilewati loader ini|Eksperimen MLX historis|3|
|[Kapitsa](https://github.com/nace-ai/kapitsa/blob/05fc3fb2026f29dcf6030cfd8b6a0e9332002dac/src/model/expert_store.cpp), 05fc3fb2|Worker pread dan cache → kontrol kapasitas|Implementasi Apple, tinggi untuk IQ2 Ora|Perubahan format dan kualitas|Hybrid Q2_0 historis gagal|3|
|[Pre-gated](https://arxiv.org/abs/2308.12066), 2308.12066|Memajukan keputusan router → buka waktu prefetch|Perubahan arsitektur, tinggi|Mengubah jalur matematis bila dipakai hard routing|Prediksi disarankan hanya untuk I/O|3|
