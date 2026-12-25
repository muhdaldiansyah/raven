# Baseline segar

Semua angka laju berikut berasal dari 47 interval untuk 48 token pada case 01, proses hangat, prompt dihitung ulang. Model identik dan hash lolos. Tidak ada pembersihan cache. [Log eksperimen](EXPERIMENTS.jsonl) menyimpan semua hasil, termasuk case 00.

|ID|CPU/Metal expert|TTFT pertama / kedua s|TPS pertama / kedua|Peak RSS GB|Ledger GB|Δ wired GB|
|---|---|---|---|---|---|---|
|a1|20/20|3,667 / 0,583|9,424 / 17,142|2,336|0,434|7,097|
|b|26/14|0,745 / 0,699|15,465 / 16,535|2,883|0,435|5,543|
|cpu|CPU -ngl 0|1,402 / 1,354|12,900 / 13,028|6,314|0,433|0,190|
|b2|26/14|0,710 / 0,691|15,383 / 15,504|3,024|0,436|5,552|
|a2|20/20|0,611 / 0,695|16,922 / 16,736|2,417|0,435|7,105|

Rerata aritmetis dua kontrol hangat 20/20 adalah 16,939 tok/s. 26/14 sebesar 16,020. Perubahan pertama ke kedua pada a1 melibatkan page-in, inisialisasi dan pemanasan. Data baca proses 3,414 GB pada a1, mendekati nol pada a2. Keadaan termal berubah dari nominal ke fair. Empat thread CPU bertahan. Perbandingan cpu memakai filter, konteks 4.096, tanpa opsi prioritas profil SSD lama. 26/14 memakai opsi Raven yang sama seperti 20/20 sehingga berbeda dari sched26 lama.

Jalur aplikasi app memanggil stream_chat dengan reasoning Ora low, batas 512, tanpa warmup latar atau terminal. Dua pertanyaan identik 17 × 23, jawaban 391. Teks pertama 4,278 / 0,343 s, selesai 4,479 / 0,505 s. Slot menghitung 139 lalu 4 token prompt. Tidak ada riwayat multi-turn yang diteruskan. Angka ini memisahkan manfaat cache dari throughput model. Lihat raw/app.log untuk pemisahan prefill dan decode.
