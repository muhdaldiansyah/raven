# Biaya decode pada batas Metal–CPU

**Kesimpulan terukur.** Pada pembagian 26/14 CPU harus menerima hasil router sebelum mengerjakan expert. GPU baru mendapat hasil routed expert setelah CPU selesai. Dalam profil dengan timestamp GPU tidak ada irisan terukur antara eksekusi command buffer yang direkam dan panggilan komputasi graf CPU. Mayoritas waktu tunggu memuat aktivitas GPU. Mempercepat salinan atau mengurangi pemanggilan sinkronisasi berulang saja tidak menghilangkan ketergantungan itu. [Pemetaan operator dan sumber](CRITICAL_PATH.md) menjelaskan kedua alamat pemanggil.

## Host, pengukuran baru

Dua permintaan identik, prompt 25 token, masing-masing 48 token keluaran dengan EOS diabaikan, greedy. Per kasus ada 47 interval decode termasuk seluruh graf setelah token pertama. Kasus 00 terjadi setelah peluncuran proses, kasus 01 mengulang prompt pada proses yang sama tanpa meminta reuse. Kondisi cache berkas tidak dikendalikan. ID split memakai hook host, ID gpu juga mengambil timestamp command buffer. Angka ms per interval, setiap kolom menjumlah ke waktu server sesuai pembulatan.

| Kegiatan host | split 00 | split 01 | gpu 00 | gpu 01 |
|---|---:|---:|---:|---:|
| Input CPU termasuk GET_ROWS |0,014|0,012|0,520|0,033|
| Submit 26 graf Metal |2,202|2,003|4,239|4,614|
| Sinkronisasi sebelum copy ke CPU |24,841|24,595|35,637|28,476|
| Graf expert CPU |15,250|13,782|77,890|26,607|
| Submit ekor Metal |1,111|1,037|1,731|2,008|
| Sinkronisasi akhir pertama |18,857|18,454|29,234|21,369|
| Sinkronisasi lain |0,003|0,003|0,012|0,010|
| Celah di dalam batas graf |0,358|0,335|0,903|0,813|
| Selisih terhadap total server |0,318|0,288|0,554|0,349|
| **Total** |**62,955**|**60,508**|**150,719**|**84,280**|

Panggilan host Metal dapat mencakup encoding, pengiriman dan sebagian eksekusi GPU. Graf expert meliputi hitung, dekuantisasi, penjadwalan thread dan penantian memori. Celah memuat scheduling, salinan, pencatatan trace dan pekerjaan lain. Selisih server dapat mencakup sampling, persiapan input, event dan pembulatan. Tidak memisahkan biaya operasi itu secara individual. GET_ROWS tidak mencakup hashing n-gram dan semua pramuat, juga tidak mencakup proyeksi dan konvolusi PLE di Metal.

Pada split 01, layer 1 dengan operasi PLE memerlukan rata-rata 1,640 ms pada penantian pertama. Layer linear selain itu rata-rata 0,916 ms dan enam layer perhatian QSA (3, 7, 11, 15, 19, 23) 0,925 ms. Operator GATED_DELTA_NET muncul pada layer linear. QSA memakai indexer, mask dan FLASH_ATTN_EXT meski log menonaktifkan varian khusus K/V rows. Ini statistik per grup lintas layer, bukan atribusi kausal selisih kepada PLE. Tiap grup juga memproses akhir layer sebelumnya kecuali layer 0. [Rincian 26 layer](profiles/critical.jsonl) merekam waktu pemanggilan CPU, submit dan kedua sinkronisasi.

## GPU, irisan dan pengaruh kondisi mesin

Pada setiap langkah ID gpu, 26 command buffer pertama berkaitan dengan 26 batas expert dan sembilan terakhir dengan ekor. Sumber [Metal b13368](https://github.com/ggml-org/llama.cpp/blob/7b923e60af99239b876f33c192b736623ab573cf/ggml/src/ggml-metal/ggml-metal-context.m#L562-L605) memecah graf besar menjadi kelompok sekitar 256 simpul sambil menjaga fusi. Pada gpu 01, gabungan aktivitas ekor 22,487 ms. Buffer kedelapan di ekor sendiri 6,564 ms, lokasi yang layak diperiksa untuk proyeksi besar. Jejak tidak memetakan batas fusi persis atau memisahkan pengambilan logits dari komputasi.

Pada gpu 01, **44,071 ms** gabungan GPUStartTime hingga GPUEndTime. Irisan dengan semua panggilan sinkronisasi terukur **42,560 ms**, dengan submit Metal **1,424 ms** dan dengan graf CPU **0,000 ms**. Sekitar 0,087 ms lainnya berada dalam jeda host. Di dalam 28,476 ms sinkronisasi awal terdapat 21,584 ms aktivitas GPU. Bab 08 mencatat 28,596 dan 21,692 ms pada profil historis yang berbeda. Kecocokan pola timing menambah dukungan bagi diagnosis. Menghapus semua 7,295 ms sinkronisasi di luar rentang GPU terukur secara hipotetis hanya membawa gpu 01 ke sekitar 13,0 tok/s dengan biaya lain tetap. Waktu GPU tidak dijumlahkan ke tabel host. Rentang command buffer tidak mengukur persentase inti GPU yang sibuk.

**Pemeriksaan dampak pengukuran.** b, split, b2 dan gpu masing-masing dua respons identik berdasarkan ID token dan potongan teks. Durasi warm b 2.842,440 ms, split 2.843,886 (+0,051%), b2 3.031,411 (+6,65%) dan gpu 3.961,159 (+39,36%). Pembanding b2 diselingi uji lain. Selisih split terhadap b kecil dibanding variasi kontrol. Hanya satu proses per profil, tanpa estimasi pasti biaya hook. Kondisi gpu berbeda signifikan, sehingga gap gpu tidak boleh diatribusikan seluruhnya pada instrumentasi maupun termal.

- [split.vm](raw/split.vm) nominal, penghitung proses tetap 106.496 byte dan 41 pagein pada sampel selama permintaan kedua. Tidak ada bukti kebutuhan baca SSD kontinu di sini.
- [gpu.vm](raw/gpu.vm) fair, 7,367 GB baca kumulatif dan 184.374 pagein pada sampel dekat akhir kasus 00. Saat kasus 01 angka mencapai 7,374 GB dan 184.817 pagein lalu mendatar. Kasus 00 berasosiasi dengan akses penyimpanan besar dan lonjakan biaya CPU. Penghitung tidak memisahkan bobot, stall aktual, atau pemilik I/O lain. Tidak ada purge cache. Ini kondisi cache alami, tanpa kepastian cache sepenuhnya dingin.
- CPU/GPU saling menunggu pada dependensi data, dan biaya CPU peka terhadap keadaan halaman. Data tidak mengisolasi saturasi DRAM, batas ALU, alokasi, bandwidth SSD dan efek termal satu per satu. [Model performa](PERFORMANCE_MODEL.md) membatasi klaim percepatan pada skenario terukur.

## Audit dan eksekusi ulang

Jalankan `python3 -B profiles/critical.py raw/gpu.tsv` untuk [agregat GPU](profiles/gpu.jsonl). Mode gpu menahan salinan referensi command buffer yang tertunda sebelum synchronize lalu mencatat GPUStartTime dan GPUEndTime setelah fungsi asli selesai, tanpa memasang barrier tambahan. Struktur privat diperoleh saat build dari sumber terpaku. Lihat [petunjuk profil host](CRITICAL_PATH.md), ganti argumen benchmark dengan `tracegpu:26:gpu:48`. Pemeriksa menolak jumlah graf tidak cocok, nama tensor input expert berubah, pasangan sinkronisasi berbeda, cap waktu GPU di luar batas graf, atau jumlah buffer tidak sesuai. Semua rentang GPU disatukan sebelum irisan. Periksa kode keluar dan tunggu proses selesai sebelum membaca trace agar tidak menganalisis ekor parsial. Angka hanya untuk versi dan konfigurasi ini.
