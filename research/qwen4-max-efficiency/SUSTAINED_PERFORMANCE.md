# Pengukuran sesi kontinu

Satu proses tiap baris. Setiap sesi memiliki enam permintaan berturut-turut tanpa jeda buatan. Kecepatan decode dibobot waktu interval klien. Kolom dinding termasuk prefill tetapi di luar startup. Thermal menunjukkan awal, maksimum dan akhir. Perubahan RSS dan ledger memakai median tiga sampel pertama sesudah health dan tiga sampel menjelang akhir.

|ID|Spec|Durasi proses s|Awal 3|Akhir 3|Δ %|Decode|Dinding|Diterima|Δ RSS MB|Δ ledger MB|Thermal|Δ swap MiB|
|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---:|
|la|la:20:base:128:long|54.7|16.25|14.56|-10.4|15.36|14.23|—|2114.0|0.6|[1, 1, 1]|0.0|
|lb|lb:20:m1:128:long|93.8|9.04|9.11|+0.8|9.07|8.28|304/456|2182.1|80.5|[1, 1, 1]|0.0|
|lc|lc:16:m1:128:long|77.3|10.81|11.25|+4.1|11.02|10.08|319/441|1628.2|90.9|[1, 1, 1]|0.0|
|ld|ld:16:m1:128:long|77.6|11.23|11.23|+0.0|11.23|10.01|319/441|1702.0|90.8|[1, 1, 1]|0.0|
|le|le:20:m1:128:long|78.3|11.22|10.80|-3.7|11.00|9.91|304/456|2633.5|89.6|[1, 1, 1]|0.0|
|lf|lf:20:base:128:long|73.8|11.11|11.95|+7.6|11.51|10.56|—|2346.6|68.5|[1, 1, 1]|0.0|
|lqa|lqa:20:base:128:long|52.8|15.11|17.24|+14.1|16.10|14.75|—|2089.8|0.7|[0, 1, 1]|0.0|
|lg|lg:20:combo:128:long|65.1|14.63|11.47|-21.6|12.85|11.99|328/433|2285.9|5.9|[1, 1, 1]|0.0|
|lh|lh:20:combo:128:long|73.5|11.07|11.50|+3.9|11.28|10.54|328/433|2312.7|1.0|[1, 1, 1]|0.0|
|lqb|lqb:20:base:128:long|69.9|11.82|11.92|+0.9|11.87|11.12|—|2093.2|0.7|[1, 1, 1]|0.0|

|Pasangan|TPS decode|Δ tok/s|Δ % vs kontrol blok|TPS dinding|Usulan|Diterima|Mismatch jumlah|
|---|---:|---:|---:|---:|---:|---:|---:|
|la+lf|13.159|+0.000|+0.00|12.121|0|0|0|
|lb+le|9.945|-3.214|-24.42|9.024|912|608|0|
|lc+ld|11.126|-2.033|-15.45|10.045|882|638|0|
|lqa+lqb|13.664|+0.000|+0.00|12.679|0|0|0|
|lg+lh|12.016|-1.647|-12.06|11.218|866|656|0|

Enam sesi ABCCBA berlangsung berurutan pada mesin fanless, tanpa kegagalan. Masing-masing sesi menggunakan proses baru, enam POST, tiga isi prompt dan 768 ID teramati. Durasi tiap proses 55–94 detik, total waktu proses sekitar 7,6 menit. Keadaan fair sepanjang enam sesi tidak menjamin frekuensi yang identik. Selisih kontrol 15,36 ke 11,51 tok/s pada urutan berlawanan menunjukkan variasi besar. MTP1 pada kedua penempatan kalah dari A dalam kedua arah. Besar efek dipengaruhi urutan. Kenaikan RSS dari awal memuat halaman model sesuai kebutuhan, bukan bukti kebocoran. Tidak ada hasil sesi berbagai jam atau jaminan untuk suhu ruang dan beban lain. Laju dinding tidak menyertakan hash, startup atau jeda antarproses.
