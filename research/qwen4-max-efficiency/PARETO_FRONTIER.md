# Pilihan menurut tujuan

|Tujuan|Hasil yang dapat dipertahankan|Batas|
|---|---|---|
|Burst 48 token warm|comb 19,36 tok/s, MTP1 + KV Q8 pada 20/20|Kuantisasi KV terpisah dari runtime, satu prompt|
|Tanpa kuantisasi KV|s16m 19,25 tok/s|Wired +8,72 GB dan keluaran menyimpang|
|Minim alokasi wired|cpu +0,19 GB, 13,03 tok/s warm|RSS 6,31 GB dan bertambah sesuai durasi|
|Lebih sedikit wired dengan Metal|b 26/14, +5,54 GB, 16,54 tok/s warm|RSS 2,88 GB dibanding 2,34 pada a1. Tidak menjumlahkan metrik|
|Minimum kebutuhan fisik total|Tidak teridentifikasi|Ledger tidak mencakup seluruh residency berkas dan Metal|
|Respons cepat pada riwayat bersama|Prefix dan empat checkpoint aktif|Sangat bergantung panjang prefix identik|
|Keseimbangan kualitas, pemeliharaan dan suhu|20/20 b13368 tanpa MTP, 4k|Dua sesi A berbeda 3,85 tok/s. Tidak ada bukti satu pemenang termal universal|

Ini pilihan bersyarat. Tidak ada data yang mengurutkan seluruh konfigurasi dalam satu frontier RAM fisik vs throughput stabil. Laju tiap blok panjang dan biaya dinding dilaporkan dalam SUSTAINED_PERFORMANCE.md.

Laju berkelanjutan terbaik di antara pasangan yang diuji adalah 20/20 tanpa MTP. Gabungan dua pasang kontrol 13,41 tok/s, sesi tunggal lqa 16,10, terendah lf 11,51. Kombinasi tercepat pada screening kalah pada ABBA panjang dan tidak mengalahkan kontrol dalam tambahan wired.
