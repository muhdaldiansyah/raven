# Prediksi routing Qwen4 Ora

**REJECT untuk prefetch statistik yang diuji dengan LRU 512 MiB.** Prediksi berdasarkan token terakhir mengenai 44,93% pilihan, tetapi seluruh prediksinya sudah tersedia di cache simulasi. Prediktor antar-layer masih menjangkau sebagian miss, dengan biaya salah tebak sekitar 11 kali byte berguna. Tidak ada penambahan pada router atau jalur inferensi.

## Rekaman dan validitas

Sumber primer lokal adalah `raw/route.csv` dan eksperimen `route:26:route:48` di `EXPERIMENTS.jsonl`. Interposer `implementations/routing.cpp` b13368 mengamati tensor I32 `ffn_moe_topk-*` dan input GET_ROWS PLE melalui callback scheduler. Data awal ukuran 2 dan batch prompt 21+4, 19+4, 20+4 tidak termasuk, juga hasil layer 39 berukuran 1 pada prefill. Tiga jawaban masing-masing 48 token menyisakan 47 langkah decode × 40 layer × 8 expert berbeda dalam [0,255]. Setiap langkah lulus validasi struktur. Layer 40 khusus MTP dikeluarkan.

**Batas penting.** Observer memecah graf, memaksa sinkronisasi dan membaca balik ID. Prompt pertama menghasilkan token berbeda dari kontrol `b` mulai token ke-9 (550 vs 20003). Rekaman adalah keluaran dari eksekusi terinstrumentasi, tanpa jaminan identik dengan rute produksi. Semua proyeksi di sini bersyarat pada rekaman tersebut. Kecepatan ketika observer aktif juga tidak dipakai sebagai kontrol.

Protokol di `benchmarks/routing_protocol.md`. Latih pada prompt rekursi Python, pilih pada penjelasan hujan, uji pada permintaan surat reservasi. Tidak ada state runtime lintas prompt. Pengujian satu prompt tidak mewakili populasi pengguna. Profil statis menjumlahkan frekuensi kondisional setiap anggota himpunan expert token sebelumnya di layer sama atau layer sebelumnya di token sekarang. Histori online tiga token hanya memakai langkah selesai. Ranking mengambil delapan ID teratas lalu memangkas ke 2, 4, 8, menyaring ID yang sudah ada di cache tanpa pengganti. Identitas expert selalu mencakup layer. Oracle hanya pembanding futuristik.

## Hasil simulasi

LRU global dimulai kosong. Periksa seluruh hit layer sebelum memasukkan miss. Prediksi memakai ruang sementara satu layer hingga 7,688 MiB untuk delapan expert. Asumsi optimistis adalah seluruh prediksi yang benar tiba tepat waktu dan salah tebak tidak mencemari cache. Persentase recall mentah memakai 15.040 permintaan, termasuk langkah pertama. Presisi bersih memakai jumlah prefetch sesudah menyaring cache. Cakupan adalah bagian layer-langkah dengan setidaknya satu prefetch. Angka waktu ranking Python satu lintasan dikali 40, tanpa pemindahan bobot atau biaya cache, tidak setara kernel native.

| Prediktor k=8 | Recall mentah | Cakupan | Presisi bersih | Miss byte tertutupi | MiB berguna/langkah | MiB sia-sia/langkah | Ranking ms/langkah |
|---|---:|---:|---:|---:|---:|---:|---:|
| Tanpa | 0% | 0% | — | 0% | 0 | 0 | — |
| Token terakhir | 44,93% | 0% | — | 0% | 0 | 0 | 0,006 |
| Sering pada latih | 4,93% | 100% | 2,34% | 4,63% | 6,02 | 254,46 | 0,275 |
| Tiga token | 41,72% | 64,79% | 14,81% | 5,64% | 7,34 | 41,93 | 0,118 |
| ≥2 dari 3 | 35,37% | 0% | — | 0% | 0 | 0 | 0,097 |
| Transisi token | 8,33% | 88,46% | 4,80% | 7,81% | 10,15 | 203,38 | 0,579 |
| Transisi layer | 10,75% | 87,77% | 8,25% | 13,74% | 17,87 | 202,22 | 0,546 |
| Oracle | 100% | 98,30% | 100% | 100% | 129,99 | 0 | — |

Nilai nol dengan penyebut nol di JSON adalah penanda kosong. Cakupan 98,30% oracle berarti sebagian layer sudah seluruhnya hit. Tanpa cache, heuristik ≥2 dari 3 mencapai presisi 52,53% dan recall 35,37%, tetapi masih membuang 89,68 MiB/langkah. Pada LRU 512 MiB, tidak satu pun opsi meraih skor byte berguna dikurangi byte sia-sia positif pada dev. Pemilihan menghasilkan `none_2`. Bahkan oracle hanya mengubah waktu permintaan, tidak mengurangi volume data yang diperlukan. Net tambahan permintaan logis sama dengan byte terbuang jika tidak ada pembacaan ganda. Tidak ada pengukuran pengurangan I/O fisik, waktu yang benar-benar tersembunyi, atau tok/s untuk prediksi. Lookahead hidden state memerlukan penangkapan tambahan dan komputasi spekulatif tersendiri, belum teruji.

## Reproduksi

Dari direktori riset jalankan `python3 -B benchmarks/routing.py raw/route.csv` untuk hasil lengkap seperti `raw/forecast.json`. Hanya waktu ranking yang bergantung pada saat eksekusi. `python3 -B benchmarks/routing_verify.py` menghitung ulang reuse dan hit dari batas PLE dan ukuran blok secara terpisah. Pembacaan ini menemukan 6.758 reuse dan 8.018 hit pada 512 MiB. Lihat [transfer expert](EXPERT_STREAMING.md) untuk kebijakan cache dan pengujian native.
