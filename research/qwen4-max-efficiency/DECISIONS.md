# Keputusan

- Muat dua shard lokal tepercaya memakai verifikasi Raven. Pisahkan b13710 dari dua dylib lama. Jangan mengunduh ulang bobot target, karena IQ2 Ora lengkap dengan head MTP 1207.
- Gunakan 20/20 dan 26/14 sebagai kontrol, 16/24 sebagai batas penempatan yang sebelumnya lolos. Hindari 12/28 yang mengaktifkan tekanan memori pada riset awal.
- Utamakan MTP1 untuk konfirmasi. MT2 kehilangan satu ID pada SSE, MT3 kurang cepat pada screening dengan tingkat penerimaan lebih rendah, MT4 kalah dari kontrol. Ambang kepercayaan diuji terpisah.
- Pertahankan prefix reuse, empat checkpoint dan lazy PLE. Evaluasi transfer expert di Metal terpisah dari inferensi. Hentikan prediksi setelah kegagalan di dev. Tidak ada evaluasi oracle sebagai calon implementasi.
- Jangan memakai laju dari warm chat atau K/V cache yang identik sebagai laju decode baru. Jangan menjumlahkan ledger, RSS, Metal dan wired.

## Penutupan

Keputusan keseluruhan KEEP_CURRENT_CONFIGURATION. Produksi tetap identik. MTP dan alternatif penempatan dipertahankan hanya dalam lab. Tolak kombinasi MTP1 + KV Q8 sebagai preset karena regresi pengulangan dan throughput di bawah kontrol dalam dua arah. Pertahankan counterexample dan dua ulasan independen. Seluruh hasil terbatas pada mesin, build, checkpoint dan beban kerja ini.
