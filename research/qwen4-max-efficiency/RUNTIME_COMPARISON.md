# Pilihan runtime Qwen4

## Apa yang benar-benar sebanding

[llama.cpp](https://github.com/ggml-org/llama.cpp) dan ggml berlisensi MIT. [b13368](https://github.com/ggml-org/llama.cpp/commit/7b923e60af99239b876f33c192b736623ab573cf) adalah rilis v1.2.0 yang dipakai Raven. [b13710](https://github.com/ggml-org/llama.cpp/commit/5090ef2882aa8c665218b633b840ef48afd186c0) cocok dengan HEAD saat audit. [Selisih 342 commit](https://github.com/ggml-org/llama.cpp/compare/b13368...b13710) mencakup pembagian kerja expert CPU di graf, auto-fit cache, perbaikan DFlash2 dan validasi rentang PLE. Komponen startup dan prefill Raven terikat build lama. Hasil b13710 tanpa kedua komponen mengukur paket konfigurasi yang berbeda. Percobaan awal new dan new1 membuka model tetapi pemeriksaan filter khusus b13368 pada harness menghentikannya sebelum inferensi. Kode keluar nol pada penghentian normal tidak mengesahkan hasil. Gunakan hanya baris dengan keluaran aktual di [metrik](reports/metrics.json) dan [laporan akhir](FINAL_REPORT.md) untuk kecepatan dan memori.

|Implementasi|Kelayakan pada M2|Keputusan untuk perbandingan|
|---|---|---|
|b13368 + Ora GGUF|Model, tokenizer dan plugin yang dipakai aplikasi|Kontrol utama|
|b13710 + Ora GGUF|Aset arm64 tersedia. Hindari pemuatan plugin lama ke biner baru|Pisahkan startup, prefill dan decode. Tidak ada rekomendasi migrasi dari status merge|
|[MLX](https://github.com/ml-explore/mlx/tree/488232059ffcc71314262d5f87c24e1db30f3618) dan [MLX-LM](https://github.com/ml-explore/mlx-lm/blob/bd0c171d51c5791b9640688ae23b915cf3fdf4b5/mlx_lm/models/qwen4_exp/checkpoint.py), MIT|Array CPU/GPU di memori bersama, port teks mengatur shard n-gram tetapi melewati mtp. dan model.mtp.|[oQ3e-mtp](https://huggingface.co/mlx-community/Qwen4-35B-A3B-oQ3e-mtp/tree/95e250a45e26d247056b33964ccea908bc3ac1cf) Apache-2.0 berisi sekitar 30,86 GB berkas bernama safetensors termasuk indeks. Kuantisasi berbeda, label MTP belum menjamin loader mengeksekusi head. Tidak diunduh|
|[Kapitsa v0.2.45](https://github.com/nace-ai/kapitsa/releases/tag/v0.2.45), Apache-2.0|[Expert Store](https://github.com/nace-ai/kapitsa/blob/05fc3fb2026f29dcf6030cfd8b6a0e9332002dac/src/model/expert_store.cpp) menggunakan pread, worker dan F_NOCACHE. [Qwen4 resmi Kapitsa](https://huggingface.co/nace-ai/Qwen4-35B-A3B-MLX-4bit) berbentuk MLX|Belum ada jalur terverifikasi untuk campuran IQ2 Ora pada loader ini. [Hybrid Q2_0 historis](../../docs/research/qwen4-ora-m2-v1/01-model.md) gagal menyelesaikan tugas. Hasil itu tidak menilai semua bobot MLX|
|[Transformers f49b28ca](https://github.com/huggingface/transformers/tree/f49b28caecaa62d8ada68f639d06aad8b2aea7b6), Apache-2.0|Referensi arsitektur dan konversi. Bobot resmi BF16 sekitar 114 GB secara aritmetis dari 57B parameter|Ukuran jauh melebihi ruang awal 43 GiB. Tidak memuat kode model jarak jauh|
|[Metal distilled #34663](https://github.com/ggml-org/llama.cpp/pull/34663)|M3+ dan IQ4_NL. Tidak ada jalur IQ2 terverifikasi|Dikeluarkan berdasar dua syarat kompatibilitas|

## DFlash2 sebagai alternatif MTP

[Model RadixArk](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2/tree/162f0a55c9d0649a91eaf7d4514df15f6c5c95c8) dikonversi dan dikuantisasi oleh [Unsloth](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/blob/3260a77d6f04ad2a5b227b1915b6a1d148140fad/MTP/DFLASH_NOTICE) dengan lisensi Apache-2.0. Draft 240.357.440 byte memiliki lima blok, panjang blok 8, selector rank 256, top-k 16, lapisan target 20/24/28/32/36. [Perbaikan runtime #33695](https://github.com/ggml-org/llama.cpp/pull/33695) dan [konverter #34791](https://github.com/ggml-org/llama.cpp/pull/34791) digabung setelah b13368. Metadata GGUF publik tidak menyebut input attention campuran dan pre-tokenizer masih qwen35. Keduanya relevan karena default lama mengambil rerata stream.

[prepare_dflash.py](prepare_dflash.py) memeriksa SHA-256 LFS lalu membuat salinan baru dengan dflash.target_feature_tap bernilai attn_input dan tokenizer.ggml.pre bernilai qwen4. [Bukti](environment/dflash_provenance.json) menunjukkan SHA payload asli dan salinan sama. Token, merge, tipe token, template dan semua bidang tokenizer bersama identik dengan Ora. Hanya draft yang menyimpan clean_spaces=false dan mask_token_id. [Driver](https://github.com/ggml-org/llama.cpp/blob/5090ef2882aa8c665218b633b840ef48afd186c0/common/speculative.cpp) memeriksa tap dan [graf DFlash](https://github.com/ggml-org/llama.cpp/blob/5090ef2882aa8c665218b633b840ef48afd186c0/src/models/dflash.cpp) menangani selector dan konvolusi. Kecocokan format tidak membuktikan semua operator dijalankan di GPU atau bahwa prediksi menguntungkan.

Untuk mereproduksi persiapan, dari direktori riset dengan SHARD1 menunjuk shard pertama, lakukan unduhan hanya bila artefak belum ada. Perintah ini memerlukan internet untuk unduhan saja. Parameter tambahan pada [server b13710](https://github.com/ggml-org/llama.cpp/blob/5090ef2882aa8c665218b633b840ef48afd186c0/docs/speculative.md) adalah `-md environment/dflash-q4.gguf --spec-type draft-dflash2 --spec-draft-n-max 3 -fa on --jinja`. Jalankan melalui pengawas eksperimen.

```sh
set -eu
if [ ! -e environment/dflash.gguf ]; then
  url=$(python3 -c 'import json; print(json.load(open("environment/dflash_provenance.json"))["url"])')
  curl --no-clobber --fail --location --max-filesize 240357440 "$url" -o environment/dflash.gguf
fi
python3 -B prepare_dflash.py "$SHARD1"
```

## Hasil pengukuran singkat

[Eksperimen](EXPERIMENTS.jsonl) memakai Ora 2,6 bpw, 20/20, konteks 4096, satu prompt 25 token tentang rekursi, greedy, 48 token dipaksakan. Setiap pasangan adalah permintaan pertama dan kedua dalam satu proses, tanpa cache prompt. TTFT dihitung setelah server siap. Angka pemuatan dan TTFT dalam detik, memori dalam GB desimal. Wired adalah perubahan sistem. Seluruh baris di bawah menunjukkan puncak tambahan swap terukur nol.

|ID dan runtime|Load|TTFT 1 / 2|Decode tok/s 1 / 2|RSS sampel|Footprint sampel|Δ wired|Draft diterima per permintaan|
|---|---:|---:|---:|---:|---:|---:|---:|
|a2 b13368 Raven|0,59|0,61 / 0,69|16,92 / 16,74|2,42|0,44|7,10|—|
|old b13368 filter saja|6,59|3,28 / 0,61|11,05 / 17,58|2,28|0,43|7,10|—|
|mt1 b13368 MTP 1|0,93|0,73 / 0,57|16,99 / 18,29|2,25|0,57|7,73|20/27|
|latest b13710 standar|14,96|1,40 / 1,70|4,95 / 7,42|2,33|0,44|7,08|—|
|nm b13710 MTP 1|1,06|1,01 / 1,34|9,51 / 11,74|2,27|0,57|7,74|20/27|
|df b13710 DFlash2 3|1,22|2,03 / 1,14|8,43 / 9,52|2,64|0,56|7,78|25/65|

Semua urutan ID identik dengan a2/00 kecuali kedua keluaran df, yang identik satu sama lain tetapi menyimpang mulai token ke-21 (264 menggantikan 8806). [Log df](raw/df.log) mengonfirmasi ekstraksi fitur via buffer perangkat. Kedua teks masih membahas rekursi. Perbedaan batch dapat menggeser logits, seperti hipotesis pada [isu #33751](https://github.com/ggml-org/llama.cpp/issues/33751), dan sumber pergeseran di sini belum diisolasi. Jangan promosikan DFlash2 karena kesetaraan greedy tidak terpenuhi dan hasilnya kalah dari MTP 1 pada sampel ini.

Perbandingan lintas build bersifat penyaringan. Urutan proses, suhu, cache berkas dan plugin berubah. Load latest jauh lebih lama daripada nm pada build sama. Selisih tersebut tidak dapat diklaim sebagai efek MTP. RSS dan footprint kecil tidak mewakili memori sistem yang dibutuhkan untuk bobot Metal. Gunakan tabel akhir untuk konfirmasi lebih panjang dan pengulangan yang dilakukan setelah penyaringan.

## Replikasi setelah jeda termal

Urutan u1, u2, u3, u4 semuanya b13710 standar, berturut-turut tanpa MTP, MTP1, MTP1 dan tanpa MTP. Tiap proses memakai dua prompt identik 25 token. Case 01 masing-masing 18,31, 18,64, 18,62 dan 18,16 tok/s. Rerata MTP1 18,63 vs 18,24, sekitar +0,40 tok/s (+2,2%). Perbedaan besar terhadap blok awal latest/nm pada build sama menolak atribusi sederhana ke revisi runtime. Kontrol b13368 MTP1 ctrlm dan ctrlm2 pada blok replikasi mencatat 18,60 dan 18,63. Tidak ada bukti kuat untuk migrasi b13710. Uji ini tidak mengukur performa b13710 selama berjam-jam.
