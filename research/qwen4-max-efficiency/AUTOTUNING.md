# Seleksi konfigurasi

Seleksi dilakukan bertahap dengan input tetap. Batas 12/28 lama yang memicu kenaikan pressure tidak dilintasi. Bidang kandidat utama adalah jumlah layer expert CPU, depth draft, kuantisasi KV dan penggunaan checkpoint. Semua ukuran RAM dilaporkan terpisah.

1. Kontrol CPU, 26 dan 20 ditambah 16 layer CPU. Pada 20/20, tiga thread dan KV8 masing-masing tidak menunjukkan selisih jelas melebihi variasi kontrol. 16/24 lebih boros wired. Simpan 20 dan 16 sebagai jangkar dan tantangan laju.
2. MTP 1–4 di 20/20. Pertahankan kedalaman 1 karena kecocokan token, laju dan rasio penerimaan. Periksa interaksi dengan 16/24, KV8, polling nol, b13710 dan adaptasi depth. DFlash2, cache 512 MiB dan n-gram tidak mempunyai keunggulan meyakinkan.
3. Verifikasi jawaban terpisah. Uji ABCCBA memakai 6 proses dan 36 respons. MTP1 20/20 dan 16/24 lebih lambat dari kontrol yang sesuai di kedua arah. Tidak ada dasar menambah lapisan cache PLE atau prediksi yang gagal seleksi terpisah. Konfirmasi kombinasi KV8 dan MTP1 memakai blok termal baru.
4. Kapasitas 2k–32k dinaikkan bertahap sambil memeriksa pressure, swap dan wired. Intervensi tanpa checkpoint menghilangkan keuntungan prefix. Perbandingan transfer langsung ABBA terpisah memastikan penggunaan code path dari penanda aktif.
5. Pemilihan berupa eliminasi dan uji interaksi terbatas, bukan pencarian semua kombinasi. Urutan, kondisi termal, pembacaan awal dan respons berbeda membatasi inferensi. Pertahankan produksi ketika perbaikan gagal terulang atau muncul regresi kualitas.

Blok terpisah lqa, lg, lh, lqb membandingkan 20/20 biasa dengan MTP1 + KV Q8_0 pada 20/20. Kontrol 16,10 dan 11,87 tok/s, kombinasi 12,85 dan 11,28. Laju gabungan kombinasi 12,02 vs 13,66 (−12,06%), dinding 11,22 vs 12,68. Bukti tidak membedakan efek KV sendiri dari efek MTP di sesi panjang. Kedua urutan menunjukkan kerugian, tetapi selisih besar antar-kontrol menunjukkan ketidakpastian ukuran efek.
