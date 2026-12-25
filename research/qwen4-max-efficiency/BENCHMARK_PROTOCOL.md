# Protokol runtime

Gunakan lab terpisah dan instalasi lokal. SHA-256 dua shard diperiksa per peluncuran Python, lalu satu proses server per konfigurasi. Kolom verification dicatat ulang untuk referensi, biaya hanya sekali tiap batch. Load dari sebelum Popen sampai health. TTFT dari sebelum POST sampai SSE pertama berisi token atau teks. Tidak termasuk cold load, verifikasi, rendering terminal maupun pemeriksaan jawaban. Waktu total sampai event stop. Dua POST utama memakai prompt identik, greedy seed 41, 25 token, 48 keluaran dipaksa termasuk sesudah EOS, tanpa reuse. Bandingkan case 01 sesama proses hangat. Case 00 adalah permintaan pertama proses baru. Cache berkas tidak pernah dipaksa dingin. Jangan gabungkan startup beda kondisi. Konfigurasi direkam di EXPERIMENTS.jsonl. Kontrol berurutan a1,b lalu b2,a2 diselingi uji lain. Split, gpu, route dan mem mengukur instrumentasi terpisah. Server b13368 memakai General, perintah sesuai ORA_M2 kecuali variabel uji. Endpoint completion memakai pembungkus ChatML tetap, tidak menguji template default Reasoning.

TPS decode = (predicted_n − 1) × 1000 / predicted_ms. Untuk gabungan jumlahkan pembilang dan penyebut terpisah. TTFT dan persentil jeda event berasal dari jam monoton klien. Pada spekulasi, beberapa event bisa tiba serentak. P95 nearest rank. Jangan menyimpulkan kualitas dari pemaksaan panjang. Validasi terpisah dengan EOS normal dan kunci di quality.py. Kandidat promosi harus lebih cepat lintas urutan dan tugas, tanpa regresi yang tidak dijelaskan, penambahan swap atau pelanggaran guard. Tidak ada uji signifikansi per token karena autokorelasi. Konfirmasi panjang memakai tiga tugas berulang, prompt baru setiap POST. Panjang konteks yang disetel terpisah dari jumlah token yang benar-benar diisi.

## Konfirmasi laju

Suite long berurutan ABCCBA (la–lf), A 20/20, B penempatan sama dengan MTP1, C 16/24 MTP1.
Enam respons per server, 128 token per respons, 768 per proses, 1.536 per konfigurasi. Tiga prompt berbeda diulang sekali agar paruh awal dan akhir memiliki beban serupa. Hitung throughput berdasarkan interval SSE dan dinding termasuk prefill. Catat jumlah aktual serta token akhir yang tidak cocok. Efek suhu dan urutan masih mungkin karena desain berblok pada satu mesin. Periksa hasil tiap pasangan, jangan mengoptimalkan ulang pada kasus kualitas.

## Replikasi dan konteks terisi

Follow-up memakai kontrol MTP1 sebelum dan sesudah pengukuran llama_process yang disinkronkan. Untuk transfer, satu prompt 231 token yang sama, dua kali tanpa reuse per proses, urutan nonaktif–aktif–aktif–nonaktif. Ulang runtime upstream dalam urutan yang sama untuk MTP1. Catat kualitas kombinasi Q8 dan MTP sebagai eksplorasi tambahan setelah hasil utama. Retrieval di 16k mengisi sekitar 4k lalu 8k, kode BY472 di tengah. Kriteria ketat adalah BY472 saja setelah trim. Bandingkan hanya dengan prompt identik.

Jika kombinasi MTP1 dan Q8 tidak mengalami kegagalan tambahan pada qd, jalankan lagi ABBA terpisah dengan baseline lqa/lqb dan kombinasi lg/lh karena penyaringan comb mempertahankan ID pendek. Jangan gabungkan kontrol dari blok termal berbeda untuk mengeklaim efek kausal.
