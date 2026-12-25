# Model biaya per token

Model ini lokal untuk **autoregresi 26/14** pada prompt pendek yang diulang tanpa cache prompt, proses hangat. Ia tidak membatasi decoding spekulatif yang memverifikasi beberapa token bersama. Gunakan `EXPERIMENTS.jsonl`, kasus 01 ID b, 47 interval selama 2.842,440 ms = 60,477 ms/token atau 16,535 tok/s. ID b2 mengukur 64,498 ms/token, sehingga satu titik acuan tidak mewakili semua keadaan.

| Target tok/s | Batas ms | Hemat ms dari b | Pangkas waktu | Kenaikan laju | Lalu lintas bobot logis GB/s | Semua expert MiB/s |
|---:|---:|---:|---:|---:|---:|---:|
|20|50,000|10,477|17,32%|20,95%|38,85|5.625|
|25|40,000|20,477|33,86%|51,19%|48,56|7.031|
|30|33,333|27,144|44,88%|81,43%|58,27|8.438|

## Ketergantungan dan Amdahl

Pada ID split kasus 01, T = 60,508 ms. Untuk mempercepat satu bagian selama X ms dengan faktor s tanpa mengubah lainnya, waktu baru T − X + X/s. Substitusi mengandaikan beban lain tetap dan tidak menggandakan irisan.

- X = 13,782 ms untuk graf expert CPU, termasuk overhead dan akses bobot. Menggandakannya dalam laju memberi sekitar 18,65 tok/s. Menghapusnya seluruhnya menyisakan 46,726 ms atau 21,40 tok/s. Target 20 perlu sekitar **4,21×** untuk bagian ini saja. Bahkan mengganti biaya dengan 10,837 ms microbenchmark IQ2 lama secara optimistis memberi 17,37 tok/s. Angka lama mengabaikan biaya nyata.
- X = 3,040 ms seluruh pemanggilan graf Metal dari host. Menghapus seluruh waktu itu tanpa mengubah waktu tunggu memberi 17,40 tok/s. Karena GPU dapat bekerja saat host masih mengirim, realisasinya lebih kecil jika kerja GPU tetap sama.
- Mengganti graf CPU expert dengan jalur replay 40 layer memerlukan pelepasan *juga* bagian expert dari ekor Metal. Bahkan menggratiskan seluruh ekor 19,491 ms dan expert CPU sambil mempertahankan bagian depan lain menyisakan 27,235 ms. Menambah replay 27,875 ms secara serial menjadi 55,110 ms. Target 20 tetap kurang 5,110 ms meskipun proyeksi keluaran dan perhatian 14 layer terakhir ikut dianggap gratis. Ini kontra-contoh bersyarat untuk penggantian serial sederhana. Penjadwalan baru yang mengubah pekerjaan di bagian depan dapat mengubah kesimpulan.

## Ukuran aktif dan pasokan

`python3 -B profiles/traffic.py` menghitung jarak offset tensor shard pertama di [inventaris](environment/gguf.json), mengecek nama sumber terhadap graf dan mengeluarkan [rincian](profiles/traffic.json). Satu lintasan proksi menggunakan seluruh tensor blok 0–39 sekali kecuali 8/256 untuk routed expert. Sertakan satu row token standar dan 16 row PLE IQ4_NL × 72 byte, keluarkan blok MTP 40, cache KV dan aktivasi. Asumsi ini mengabaikan pengulangan baca, cache internal, padding, akses token campuran dan kemungkinan operator dilewati. Total 1.942.469.376 byte, termasuk 294.912.000 byte routed expert, 63.979.520 byte shared expert dan 358.055.936 byte kelompok keluaran. Volume bobot aktif berbeda dari ukuran berkas 23,39 GB. Pemakaian bandwidth DRAM fisik tidak tersedia dari penghitung ini.

Pada split hangat, 189.923.328 byte expert CPU dibagi 13,782 ms memberi laju efektif 13,78 GB/s. Seluruh proksi dibagi 60,508 ms memberi 32,10 GB/s. Ini laju pelayanan termasuk komputasi, dengan asumsi di atas. Tidak menunjukkan saturasi DRAM. Penempatan dan biaya unpack IQ2 memengaruhi angka itu. Tidak ada dasar mengklaim batas perangkat pada 16–17 tok/s.

Jika semua layer di-stream dan SSD efektif B MiB/s, minimal fraksi byte yang harus dipenuhi tanpa SSD ialah max(0, 1 − B/(281,25 × target)). Pada ilustrasi lama B = 1.500, perlu 73,33%, 78,67% dan 82,22% pada tiga target. B itu bukan pengukuran fisik Ora sesi ini. Dengan 14 layer sudah residen, pembilang muatan token turun ke 181,125 MiB untuk 26 layer pertama. Hanya apabila seluruh waktu token bisa digunakan untuk I/O maka syarat rata-rata tersebut cukup untuk volume, tanpa menjamin tenggat layer. Untuk hasil I/O spesifik lihat [streaming](EXPERT_STREAMING.md).

## Pemeriksaan bandwidth terpisah

implementations/bandwidth.c membaca 192 MiB berurutan dengan empat partisi dispatch_apply, penjumlahan uint64 dan validasi jumlah tiap percobaan. raw/bandwidth.csv mencatat waktu nanodetik dan GB/s. Setelah satu pemanasan, median delapan pembacaan 60,86 GB/s (58,45–62,33). Ini proksi CPU untuk larik besar. Proksi bobot 1,942 GB/token pada 30 tok/s memerlukan 58,27 GB/s sebelum biaya lalu lintas lain, hampir semua laju uji ini. CPU dan GPU berbagi DRAM tetapi pola akses dan paralelismenya berbeda. Hasil itu tidak memberikan batas keras untuk Metal atau verifikasi spekulatif.
