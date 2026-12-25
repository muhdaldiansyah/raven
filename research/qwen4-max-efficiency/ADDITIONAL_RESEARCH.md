# Prefix, konteks, KV dan spekulasi

Pada pfx, server menerima 230 token lalu permintaan serupa 231 token. Dengan cache_prompt aktif, hanya 5 token diproses. TTFT 0,264 s dibanding 1,365 s ketika pertanyaan kedua yang sama dikirim lagi tanpa reuse. Penghematan sekitar 1,10 s atau 81%. Hanya satu urutan, sehingga gunakan sebagai bukti mekanisme. Pada nos tanpa checkpoint, server kembali menghitung 231 token meskipun reuse diminta (1,26 s). Pertahankan empat checkpoint. Log merekam checkpoint sebesar 63,094 MiB per salinan pada konteks ini. Konfigurasi tidak berarti empat salinan selalu ada.

|Kapasitas|ID|Alokasi Metal MiB|RSS sampel GB|Ledger GB|Δ wired GB|
|---:|---|---:|---:|---:|---:|
|2.048|c2|6.538|2,285|0,383|7,042|
|4.096|mem|6.587|2,626|0,445|7,112|
|8.192|c8|6.687|2,525|0,541|7,210|
|16.384|c16|6.888|2,603|0,752|7,419|
|32.768|c32|7.288|3,005|1,172|7,839|

Kapasitas terkonfirmasi lewat props dan log memory breakdown saat keluar. Dengan 25 token masukan dan 48 keluaran (mem 96), 32k memakai 701 MiB Metal lebih dari 4k. Ini bukan pengujian 32k terisi. KV F16 4k memakai 80 + 20 MiB untuk dua struktur berbeda, di luar status recurrent 63 MiB. Kuantisasi kedua cache ke Q8_0 pada kv menurunkan ledger ke 394 MB. Satu uji hangat 17,66 tok/s tidak membuktikan percepatan. Q8_0 mengubah angka internal dan perlu evaluasi sendiri.

N-gram sederhana ukuran 4, draft 3 pada ng tidak menghasilkan penghitung draft terkonfirmasi. Teks nonrepetitif pendek bukan kasus ideal. Adaptasi dengan p-min 0,65 pada MTP3 mengurangi usulan menjadi 41, menerima 23 pada permintaan kedua. Waktu pembangkitan usulan bertambah 421,07 ms dari log kumulatif. Throughput 17,26 tok/s tidak melampaui MTP1. Tanpa sinyal positif, depth lebih tinggi dari empat tidak diprioritaskan.

## Retrieval yang benar-benar mengisi konteks

Dengan kapasitas 16.384, 20/20 dan prefill langsung aktif, deep menemukan BY472 persis pada kedua panjang. Permintaan pertama 4.116 token, 166,03 tok/s prefill, TTFT 24,792 s. Kedua 7.836 token, 105,61 tok/s, TTFT 74,203 s. Keduanya cache_n nol. Puncak selama proses RSS 3,559 GB, ledger 0,975 GB, Δ wired 7,474 GB, Δ swap 0 MiB. Frasa pengisi repetitif mengurangi keragaman expert dan baris PLE. Urutan dan pemanasan tidak dikendalikan berpasangan. Hasil tidak mengesahkan dokumen alami atau akurasi 16k/32k penuh. Saat penghentian, log mencatat buffer komputasi Metal 174,16 MiB dibanding estimasi 173,68 MiB. Perbedaan alokasi aktual juga tercatat saat qa. Kedua server menyelesaikan permintaan dan keluar normal.
