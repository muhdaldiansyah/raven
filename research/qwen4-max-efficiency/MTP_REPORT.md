# MTP pada Qwen4 Ora

metadata qwen4exp.block_count 41 dan nextn_predict_layers 1. Blok 40 memuat perhatian penuh, indexer, MoE, HC dan enam nextn (eh_proj, enorm, hnorm, hc_head_norm/down/up). Periksa environment/gguf.json. Loader konvensional mengabaikan tensor itu, sedangkan draft-mtp menginisialisasi konteks terhadap model target. Sumber [qwen4exp.cpp](https://github.com/ggml-org/llama.cpp/blob/7b923e60af99239b876f33c192b736623ab573cf/src/models/qwen4exp.cpp#L326) memakai state HC dan embedding berikutnya. Satu blok dilangkahkan ulang. b13368 dan b13710 mengeksekusinya pada sistem campuran ini, tanpa head eksternal. Delapan normalisasi cocok tepat setelah transformasi dengan versi 1207 dan tidak cocok dengan versi awal. Lihat SOTA_REVIEW.md dan environment/mtp_version.json untuk batas identifikasi.

## Screening greedy 20/20

|Kedalaman|Usulan|Terima|Tolak|Rasio|TTFT warm s|TPS server|Ledger GB|Δ wired GB|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|0 a1|0|0|0|—|0,583|17,14|0,434|7,097|
|1 mt1|27|20|7|74,07%|0,574|18,29|0,568|7,726|
|2 mt2|42|25|17|59,52%|0,603|18,18*|0,574|7,727|
|3 mt3|53|29|24|54,72%|0,685|18,04|0,580|7,725|
|4 mt4|70|29|41|41,43%|0,591|15,62|0,583|7,748|

`*` Klien menerima 47 ID pada mt2. Laju aktual 17,79. Lihat INDEPENDENT_VERIFICATION.md. Draft greedy memakai sample-and-match di [common/speculative.cpp](https://github.com/ggml-org/llama.cpp/blob/7b923e60af99239b876f33c192b736623ab573cf/common/speculative.cpp). Target tetap menentukan token yang diterima. Pemrosesan batch dan perbedaan penempatan bisa mengubah numerik. Tidak ada bukti bitwise setara. Dalam uji utama panjang, B menerima 608/912 dan C 638/882. Rasio tinggi tidak membayar seluruh biaya draft dan verifikasi. B membaca 3,48 dan 3,63 GB menurut penghitung proses, A 0,86 dan 1,74 GB. Ini tidak memisahkan byte expert spekulatif dari perbedaan token, paging dan startup.

Keputusan untuk penggunaan umum adalah RESEARCH_ONLY. Tingkat penerimaan dan keuntungan satu prompt tidak cukup untuk memprediksi interaksi antara head, K/V, operasi pemrosesan batch dan tekanan memori saat sesi memanjang.

## Mengapa MTP tidak otomatis lebih cepat

Interposer b13368 implementations/mtp.cpp mengidentifikasi konteks dengan ctx_type, mencatat panjang batch dan lokasi panggilan llama_process. Ia melakukan sinkronisasi eksplisit setelah tiap panggilan sehingga pengukuran memakai batas kerja selesai. Analisis raw/timed.csv oleh profiles/mtp_cost.py mengeluarkan prefill 21 + 4 token dan memakai permintaan kedua. Waktu decode terukur 2.551,9 ms, sekitar 1,07% lebih lambat dari rerata dua kontrol yang mengapitnya (2.526,2 dan 2.523,4 ms). Perbedaan mencakup logging dan variasi alami. Setiap kontrol menerima 20 dari 27 usulan, masing-masing 48 token.

|Kerja dalam 27 siklus|ms/siklus|Total ms|
|---|---:|---:|
|Usulan D1|7,035|189,94|
|Verifikasi target T2|84,554|2.282,95|
|Pembaruan state D2|2,357|63,63|
|Di luar panggilan terukur|0,57|15,38|

Satu siklus menghasilkan 1 + 20/27 = 1,741 interval efektif. Waktu rata-rata 94,515 ms/siklus, mayoritas verifikasi. Untuk mencapai 20 tok/s pada biaya itu perlu penerimaan ≥89,0%. Dengan penerimaan teramati perlu menekan biaya menjadi 87,04 ms atau kurang. Menghapus seluruh 7,035 ms usulan saja masih menyisakan 87,48 ms. Pada biaya tetap dan penerimaan 100%, batas hitung lokal depth 1 adalah 21,16 tok/s. Ini bukan batas keras model. Pada sesi panjang penerimaan 20/20 turun menjadi 66,67% dan biaya per siklus ikut berubah. Karena itu tidak tepat mengalikan TPS autoregresif dengan jumlah token per siklus.
