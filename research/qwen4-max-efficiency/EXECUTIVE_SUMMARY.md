# Hasil utama

**Pertahankan profil Raven 20/20 b13368, empat thread, 4.096, KV F16, tanpa MTP.** Pada MacBook Air M2 16 GiB ini, empat proses kontrol × 768 token menghasilkan 13,41 tok/s gabungan berbobot waktu decode, rentang 11,51–16,10. Sepuluh sesi panjang seluruhnya mencakup 7.680 token pada tiga prompt pengembangan yang diulang. Angka tersebut menggambarkan beban uji, bukan jaminan untuk setiap percakapan.

|Blok uji|Kontrol|Perubahan|Laju perubahan|Selisih|
|---|---:|---|---:|---:|
|ABCCBA|13,16|MTP1|9,95|−24,42%|
|ABCCBA|13,16|16/24 + MTP1|11,13|−15,45%|
|ABBA terpisah|13,66|MTP1 + KV Q8|12,02|−12,06%|

Uji pendek 48 token terbaik, MTP1 + KV Q8, mencapai 19,36 tok/s. Kombinasi tersebut mengulang satu definisi saat pertanyaan diulang dalam dua sesi, meski lulus sebanyak kontrol pada soal pendek. Verifikasi target dominan pada MTP. Target 20, 25 dan 30 tok/s belum terbukti berkelanjutan. Tidak ada tambahan swap atau swapout yang teramati dalam sesi panjang. Swap sudah ada sebelumnya. Puncak kontrol panjang mencapai 3,95 GB RSS, ledger fisik 0,44 GB dan kenaikan wired sistem 7,11 GB. Jangan jumlahkan metrik itu. Anggaran total 8, 6 atau 4 GB belum terbukti.

Manfaat paling jelas untuk penggunaan harian berasal dari fitur yang sudah ada. Prefill langsung mengurangi TTFT hangat 11,4% pada 231 token. Dengan prefix cocok, hanya 5 token perlu dihitung ulang. Pada input panjang 4.116 dan 7.836 token, kode di tengah ditemukan dengan benar setelah 24,79 dan 74,20 detik.

[Kesimpulan lengkap](FINAL_REPORT.md) · [Sesi panjang](SUSTAINED_PERFORMANCE.md) · [Pemeriksaan](INDEPENDENT_VERIFICATION.md) · [Reproduksi](REPRODUCTION.md)
