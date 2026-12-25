# Qwen4 Ora pada MacBook Air M2 16 GiB

**KEEP_CURRENT_CONFIGURATION.** Pertahankan b13368, 20 layer expert CPU pertama dan 20 berikutnya di Metal, empat thread, konteks 4.096, KV F16, lazy PLE, filter startup, prefill langsung, prefix reuse dan empat checkpoint. Tidak ada perubahan produksi. Ini pilihan praktis berdasarkan pengujian lokal, bukan pembuktian konfigurasi tercepat di semua kondisi.

## Apa yang berhasil diukur

1. **Konfigurasi tercepat pada uji pendek standar** adalah 20/20 MTP-1 dengan KV Q8_0, ID comb. Sebanyak 48 token menghasilkan 47 interval hangat pada 19,36 tok/s. Dibanding rerata kontrol a1 dan a2 sebesar 16,94, selisih +2,42 tok/s atau +14,3%. Tanpa perubahan KV, 16/24 MTP-1 mencapai 19,25 tetapi memiliki regresi format.
2. **Laju yang bertahan** berbeda. Enam sesi ABCCBA mencakup 4.608 token dalam sekitar 7,6 menit proses. A 20/20 mencapai 13,16 tok/s gabungan (15,36 dan 11,51 per sesi). B 20/20 MTP-1 mencapai 9,95 (−3,21 atau −24,42%). C 16/24 MTP-1 mencapai 11,13 (−2,03 atau −15,45%). Termasuk prefill, laju dinding A 12,12, B 9,02 dan C 10,05. Indikator termal tetap fair, tetapi frekuensi aktual tidak diketahui. Isi keluaran berbeda antarvarian. Tidak ada dasar untuk memperkirakan laju berjam-jam dengan presisi.

   Blok ABBA terpisah memberi 13,66 tok/s pada 20/20 standar dan 12,02 pada MTP-1 dengan KV Q8 (−1,65 atau −12,06%). Kedua sesi kombinasi kalah dari kontrol terdekat. Empat sesi kontrol 20/20 dari dua blok menghasilkan **13,41 tok/s** saat 3.048 interval dibagi total waktu decode. Sesi tunggal tertinggi lqa, 16,10 tok/s selama 768 token. Rentang kontrol 11,51–16,10 memberi ukuran variasi praktis. Seluruh sepuluh sesi memakai 7.680 token. Satu kontrol mulai pada thermal nominal sementara sesi lain sudah fair.
3. **Memori** selama empat sesi kontrol mencapai RSS sampel 3,95 GB, ledger fisik 0,44 GB dan tambahan wired sistem sekitar 7,11 GB. Alokasi Metal 6.587 MiB dikonfirmasi terpisah lewat mem. Angka ini bertumpang tindih. vmmap mengonfirmasi ledger rendah sekalipun banyak halaman file dan buffer Metal aktif. Berkas model 23,389 GB dengan 11,520 GB tabel PLE lazy. Angka historis RSS 10,71 GB pada tugas dan panjang berbeda tidak menjadi dasar klaim penghematan.
4. **Swap** sudah terpakai 1.624,31 MiB saat penemuan perangkat. Selama sesi utama tidak ada peningkatan swap sampel atau Swapouts. Tekanan normal dan thermal maksimum fair. Pengawas reaktif tidak mengukur setiap lonjakan atau daya listrik.
5. **TTFT** teknis sesudah proses siap 3,67 / 0,58 detik pada a1 dan 0,61 / 0,69 pada a2, masing-masing untuk POST pertama dan berikutnya tanpa reuse. Proses pertama a1 memerlukan load 2,11 detik setelah batch memverifikasi shard selama 13,08 detik. Tidak ada jaminan cache berkas dingin. Jalur stream_chat Reasoning low pada aritmetika singkat memperlihatkan teks pertama dalam 4,28 lalu 0,34 detik saat prompt identik diulang. Ini bukan waktu peluncuran terminal penuh.
6. **20 tok/s sustained** belum tercapai.
7. **25 tok/s sustained** belum tercapai.
8. **30 tok/s sustained** belum tercapai. TPS prefill yang lebih tinggi tidak memenuhi target decode.
9. **Anggaran 8, 6 atau 4 GB** untuk keseluruhan memori fisik belum terbukti praktis. Bahkan saat RSS satu sesi di bawah 4 GB, tambahan wired dapat melebihi 7 GB. CPU murni memberi contoh pengurangan wired dengan beban halaman file lebih tinggi. Tidak ada eksperimen yang memaksakan batas RAM sistem.
10. **MTP native** berfungsi. Delapan tensor normalisasi konsisten dengan versi 1207, bukan bukti seluruh matriks. Dalam 27 siklus, usulan 7,03 ms, verifikasi target 84,55 ms dan pembaruan draft 2,36 ms per siklus. Mempercepat draft saja tidak cukup. Penerimaan sesi B 66,67%.
11. **Cache PLE** khusus tidak menunjukkan keuntungan. Hanya 80 dari 2.256 akses decode berulang di bagian decode. Semua byte cocok. LRU Python 32 MiB lebih lambat dari mmap hangat. Kebijakan lebih besar tidak menambah hit pada jejak ini.
12. **Streaming expert** langsung ke slot menghemat 47,93% durasi transfer dibanding staging empat pembaca dalam replay hangat. Cache perangkat 512 MiB pada eksperimen model lengkap justru menambah 6,4% durasi dua respons. Ini dua percobaan berbeda. Tidak ada klaim SSD fisik lebih cepat.
13. **Prediksi expert** statistik tidak lolos seleksi. Transisi antarlayer menutupi 13,74% byte miss dengan 202,22 MiB usulan sia-sia per langkah pada jejak uji. Prediksi token sebelumnya umumnya sudah ada di LRU. Hasil simulasi tidak mengubah routing model.
14. **Host cache #33248** relevan sebagai referensi I/O. Mode otomatis melewati GPU terintegrasi. Salinan RAM tambahan bersaing dengan Metal dan cache OS. Tidak ada hasil live dari branch PR itu.
15. **Bottleneck** terdiri dari dependensi serial antar-layer, eksekusi GPU selama host menunggu, graf CPU expert, ekor GPU dan sesekali I/O. Pada 26/14, sebelum menyalin aktivasi dan ID pilihan ke CPU, sinkronisasi pertama per layer menunggu GPU. Sinkronisasi kedua hampir kosong. Ekor menyelesaikan 14 layer terakhir dan logits. Tidak ada overlap terukur antara GPU dan graf CPU expert di profil gpu. Biaya tiap kernel attention, DeltaNet, dekuantisasi dan output belum terisolasi satu per satu.
16. **Batas berbasis bukti** adalah hasil observasi, bukan batas fisik mutlak. Kontrol b perlu menghemat 10,48 / 20,48 / 27,14 ms per token untuk 20 / 25 / 30. Proksi bobot 1,94 GB per langkah dan pembacaan CPU 60,86 GB/s tidak membuktikan saturasi DRAM. Jangan menganggap seluruh waktu tunggu bisa dihapus.
17. **Yang berhasil** adalah optimasi yang sudah tersedia. Pada 231 token, direct prefill menurunkan TTFT hangat dari 1,570 ke 1,391 detik (−11,4%) dengan ID identik. Prefix yang cocok mengurangi penghitungan dari 231 ke 5 token.
18. **Yang gagal atau belum layak** meliputi MTP sebagai default, DFlash2, prediksi statistik, tambahan cache PLE, cache expert perangkat yang diuji, serta penghapusan checkpoint. Hasil b13710 beragam. Pengulangan mencapai 18,31 tanpa MTP dan 18,64 dengan MTP-1 pada screening. Tidak ada bukti runtime baru sendiri menaikkan performa berkelanjutan.
19. **Penyebab** berbeda per jalur. Prefix menghindari kerja nyata. Prefill langsung menghindari salinan perantara. Spekulasi memerlukan verifikasi mahal, khususnya ketika prediksi salah. Cache hanya bermanfaat ketika reuse menutupi biaya pengisian dan duplikasi. Analisis rinci ada di [peta hasil](RESULTS.md).
20. **Kualitas** qa dan qb 9/12 pada pemeriksaan ketat, 104/104 ID sama. qc 8/12 karena satu titik ekstra. Dua panggilan calculate asli benar. Kombinasi KV Q8 juga menyamai 104 ID pada tugas pendek. Semua enam respons panjang tiap varian MTP berbeda dari kontrol. Dalam kedua sesi MTP1 + KV Q8, prompt yang sama pada posisi pertama dan keempat mulai berbeda pada token ke-88. Jawaban keempat mengulang definisi Base Case dua kali. Ini regresi nyata pada contoh tersebut. Selisih ID yang lain tidak otomatis berarti mutu lebih rendah.
21. **Reproduksi** setiap varian mengulang urutan token sendiri lintas proses pada posisi permintaan yang sama. Hasil dalam proses bergantung pada posisi untuk kombinasi KV Q8 + MTP1. Laju bervariasi. [Jalankan perbandingan](REPRODUCTION.md) dengan REPRODUCE.sh. [Audit independen](INDEPENDENT_VERIFICATION.md) menemukan dua ketidakcocokan penghitung mt2. Riwayat eksternal yang hilang membatasi reproduksi 2026-12-22.
22. **Penggunaan harian** tetap masuk akal untuk model ini jika ada ruang RAM dan pengguna menerima startup serta prefill. Dalam konteks 16.384, pencarian benar untuk 4.116 dan 7.836 token, tetapi memerlukan 24,79 dan 74,20 detik sampai token pertama. Kapasitas 32.768 hanya diuji dengan prompt pendek.
23. **Temuan baru** meliputi pemetaan sinkronisasi ke transfer graf, pengukuran waktu verifikasi MTP dan simulasi retensi expert per layer. Tujuh slot per layer menghindari pola pengusiran LRU global kecil pada jejak ini. Belum ada implementasi produksi kebijakan itu.
24. **Pilihan Raven** tetap profil yang ada. Jika hanya mempertimbangkan tambahan wired, 26/14 mengurangi sekitar 1,55 GB terhadap 20/20 pada kontrol pendek. Kebutuhan fisik total dan throughput panjang 26/14 belum ditetapkan.
25. **Ketidakpastian** meliputi penjadwalan ulang jalur shared expert dengan jaminan umur buffer, perubahan graf lintas perangkat, kernel QSA baru untuk konteks panjang dan prediksi berbasis hidden state. Belum ada bukti kompatibilitas, kesetaraan hasil dan potensi terukur yang cukup untuk mengganti jalur aman. Format MLX alternatif mengubah kuantisasi dan memerlukan berkas besar.

## Perbandingan

Ora berarti dua shard Qwen4-35B-A3B-Ora-2.6bpw yang sama. TTFT dalam detik pada POST awal dan kedua sesudah server siap, cache berkas alami. Prefill dan decode dari POST kedua, laju decode dihitung dari interval ID yang diterima. Sustained merujuk sesi terpisah dengan konfigurasi sama, lihat [tabel sesi](SUSTAINED_PERFORMANCE.md) untuk blok pembanding. Kolom memori adalah puncak sampel **proses pendek** dalam GB desimal, swap dalam MiB dan thermal 0 nominal, 1 fair. Skor dari suite kualitas terpisah. CPU/Metal menunjukkan layer expert. KEEP dipertahankan, TEST hanya riset, EXCLUDE berbeda jumlah token, tanda — tidak diukur. Kolom MTP mencantumkan metode alternatif bila ada.

|Configuration|Runtime|Model|Quantization|Context|CPU/Metal|MTP|Expert Cache|PLE Cache|Cold TTFT|Warm TTFT|Prefill tok/s|Decode tok/s|Sustained tok/s|Peak RSS|Physical Footprint|Wired Delta|Swap Delta|Quality|Thermal|Verdict|
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
|cpu|b13368|Ora|2.6|4096|CPU only|0|off|lazy|1.40|1.35|18.48|13.03|—|6.31|0.43|0.19|0.00|—|0|TEST|
|b|b13368|Ora|2.6|4096|26/14|0|off|lazy|0.75|0.70|35.82|16.54|—|2.88|0.44|5.54|0.00|—|0|TEST|
|a1|b13368|Ora|2.6|4096|20/20|0|off|lazy|3.67|0.58|42.96|17.14|13.16|2.34|0.43|7.10|0.00|9/12|0|KEEP|
|a2|b13368|Ora|2.6|4096|20/20|0|off|lazy|0.61|0.69|36.04|16.74|13.16|2.42|0.44|7.10|0.00|9/12|1|KEEP|
|mt1|b13368|Ora|2.6|4096|20/20|1|off|lazy|0.73|0.57|43.62|18.29|9.95|2.25|0.57|7.73|0.00|9/12|0|TEST|
|mt2|b13368|Ora|2.6|4096|20/20|2|off|lazy|0.75|0.60|41.50|17.79|—|2.36|0.57|7.73|0.00|—|0|EXCLUDE|
|mt3|b13368|Ora|2.6|4096|20/20|3|off|lazy|0.79|0.68|36.58|18.04|—|2.44|0.58|7.72|0.00|—|0|TEST|
|mt4|b13368|Ora|2.6|4096|20/20|4|off|lazy|0.71|0.59|42.33|15.62|—|2.67|0.58|7.75|0.00|—|1|TEST|
|s16|b13368|Ora|2.6|4096|16/24|0|off|lazy|0.61|0.55|45.64|17.77|—|1.88|0.44|8.09|0.00|—|1|TEST|
|s16m|b13368|Ora|2.6|4096|16/24|1|off|lazy|1.30|0.56|44.56|19.25|11.13|1.89|0.57|8.72|0.00|8/12|1|TEST|
|kv|b13368|Ora|2.6 KV8|4096|20/20|0|off|lazy|0.61|0.57|44.09|17.66|—|2.38|0.39|7.05|0.00|—|1|TEST|
|comb|b13368|Ora|2.6 KV8|4096|20/20|1|off|lazy|0.68|0.57|44.16|19.36|12.02|2.38|0.53|7.68|0.00|9/12|1|TEST|
|adapt|b13368|Ora|2.6|4096|20/20|≤3|off|lazy|0.69|0.58|43.40|17.26|—|2.35|0.58|7.74|0.00|—|1|TEST|
|cache|b13368|Ora|2.6|4096|40/0|0|512 MiB|lazy|1.33|2.25|11.13|6.67|—|5.09|0.99|2.91|0.00|—|1|TEST|
|latest|b13710|Ora|2.6|4096|20/20|0|off|lazy|1.40|1.70|14.68|7.42|—|2.33|0.44|7.08|0.00|—|1|TEST|
|nm|b13710|Ora|2.6|4096|20/20|1|off|lazy|1.01|1.34|18.64|11.74|—|2.27|0.57|7.74|0.00|—|1|TEST|
|df|b13710|Ora|2.6|4096|20/20|DFlash2|off|lazy|2.03|1.14|21.97|9.52|—|2.64|0.56|7.78|0.00|—|1|TEST|
|u1|b13710|Ora|2.6|4096|20/20|0|off|lazy|0.65|0.56|44.67|18.31|—|2.35|0.45|7.08|0.00|—|1|TEST|
|u2|b13710|Ora|2.6|4096|20/20|1|off|lazy|0.71|0.57|43.86|18.64|—|2.42|0.57|7.73|0.00|—|1|TEST|
|u3|b13710|Ora|2.6|4096|20/20|1|off|lazy|0.68|0.56|44.36|18.62|—|2.51|0.57|7.73|0.00|—|1|TEST|
|u4|b13710|Ora|2.6|4096|20/20|0|off|lazy|0.58|0.56|44.45|18.17|—|2.42|0.44|7.08|0.00|—|1|TEST|

## Putusan dan bukti

**KEEP_CURRENT_CONFIGURATION** untuk keseluruhan sistem. Rincian per teknik di [hasil mesin](FINAL_RESULTS.json). Kode, jejak dan uji berada di worktree terpisah. Tidak ada merge, push, unduhan pengganti atau perubahan runtime default. Uji regresi Ora 11 lulus. Suite penuh 1.063 dijalankan dengan 47 skip dan tanpa kegagalan. Tiga pemeriksaan tambahan mencakup guard, payload beku dan penilai. [Buka indeks seluruh artefak](RESULTS.md).

### Pemeriksaan pasca-audit

Uji tambahan KV Q8 tanpa MTP pada 768 token menghasilkan 15,23 tok/s. Ketiga pasangan prompt identik saat diulang dan tidak terjadi duplikasi definisi. Ini mendukung penolakan kombinasi Q8 + MTP1 untuk produksi, tanpa menyimpulkan sebab numeriknya. Uji terpisah ini tidak dimasukkan dalam sepuluh sesi berpasangan. Pengulangan REPRODUCE.sh memberi kenaikan pendek MTP1 hanya 1,7% pada pasangan baru. Sebanyak 74 jendela server tercatat, termasuk tiga percobaan yang berhenti sebelum inferensi. Dua putaran peninjauan independen dan pemeriksaan lokal membedakan hasil terulang dari dugaan. Lihat [kegagalan](FAILURES.md) dan [batas memori](HARDWARE_SAFETY.md).
