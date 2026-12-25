# Transfer dan retensi expert

**RESEARCH_ONLY untuk streaming manual.** Ada keuntungan transfer di cache berkas hangat, dan kebijakan kecil yang menahan pilihan awal per layer menghindari kegagalan LRU global. Keduanya belum membuktikan peningkatan tok/s model lengkap.

## Jalur yang tersedia di mesin ini

[llama.cpp b13368](https://github.com/ggml-org/llama.cpp/blob/7b923e60af99239b876f33c192b736623ab573cf/src/llama-moe-cache.cpp#L560-L579) sudah memiliki pembaca `__APPLE__` dengan deskriptor terpisah, penjajaran halaman, `F_NOCACHE` dan fallback mmap. Tabel dokumentasi hanya menyebut iOS pada baris Apple. Keberadaan kode belum menyatakan jalur ini aktif. [Kode penyalinan](https://github.com/ggml-org/llama.cpp/blob/7b923e60af99239b876f33c192b736623ab573cf/src/llama-context.cpp#L3412-L3500) membaca pilihan router, menggabungkan indeks bertetangga, menangani padding dan unggahan. Interposer prefill Raven dipakai untuk batch banyak token dengan cache MoE nonaktif.

[PR #33248](https://github.com/ggml-org/llama.cpp/pull/33248) masih terbuka saat pengambilan data di `environment/upstream.json`. [Revisi yang diperiksa](https://github.com/ggml-org/llama.cpp/blob/8c0513cf5e4fefad2ddbaf51768072fd6a54baf7/docs/moe-cache.md) menambah LRU RAM di antara cache perangkat dan berkas. Jalur baca langsung memakai delapan pembaca serta buffer melingkar 64 MiB per GPU. Di Apple, staging memakai CPU buffer. Mode otomatis memilih nol untuk tier host pada GPU terintegrasi. Jalur in-graph CUDA memerlukan kondisi memori khusus yang tidak berlaku pada Metal. Pada M2, salinan host, cache perangkat dan halaman berkas bersaing memperebutkan DRAM yang sama. Manfaat tier tambahan memerlukan penghematan fault yang melebihi biaya ini. PLE memakai tabel baris terpisah dan bukan sasaran cache tersebut. Tidak ada uji live atas head PR.

## Volume dan cache simulasi

Dari `environment/gguf.json`, layer 0–39 × 256 expert × 3 matriks. Tiap matriks 1.048.576 elemen dengan stride terverifikasi 270.336, 303.104 atau 335.872 byte. Satu expert 843.776–1.007.616 byte. Total 9.000 MiB, permintaan 281,25 MiB/langkah dengan delapan ID per layer. Blok 40 MTP dikecualikan. [Rekaman](PREDICTIVE_PREFETCH.md) berasal dari 26/14 terinstrumentasi, 47 langkah prompt konfirmasi, tanpa memanfaatkan prefill. Sebagian besar bobot dapat sudah ada di macOS saat inferensi sungguhan.

| Cache simulasi kosong | Hit permintaan | Hit byte | MiB miss/langkah | MiB/s pada 20 tok/s |
|---|---:|---:|---:|---:|
| Global LRU 0–256 MiB | 0% | 0% | 281,25 | 5.625 |
| Global LRU 288 MiB | 44,93% | 45,40% | 153,56 | 3.071 |
| Global LRU 512 MiB | 53,31% | 53,78% | 129,99 | 2.600 |
| Global LRU 1.024 MiB | 69,42% | 69,76% | 85,06 | 1.701 |
| Global LRU 2.048 MiB | 79,33% | 79,55% | 57,53 | 1.151 |
| Global LRU 4.096 MiB / tanpa eviction | 80,37% | 80,54% | 54,72 | 1.094 |
| LRU 7 slot per layer | 36,55% | 36,92% | 177,41 | 3.548 |
| LFU 7 slot per layer | 36,01% | 36,42% | 178,83 | 3.577 |
| Oracle MIN 7 slot per layer | 56,18% | 56,54% | 122,24 | 2.445 |

Permintaan miss berarti sumber berikutnya di hierarki, bukan selalu SSD. Batas wajib dari cache sepenuhnya kosong hanya berlaku bila tidak ada bobot relevan yang sudah resident. Sebanyak 2.953 pasangan unik menyentuh 2.696.765.440 byte pada prompt ini. MIN mempertahankan expert dengan akses berikutnya paling dekat, termasuk opsi langsung membuang miss setelah digunakan. Batas ini hanya optimal untuk pembagian tetap dan kapasitas sama per layer. Tidak ada oracle dalam inferensi.

### Analisis eksploratif setelah hasil utama

LRU global 256 MiB tidak menyimpan cukup data sampai kembali ke layer yang sama. Di bawah delapan slot per layer, LRU mempertahankan ID terakhir dengan prioritas lebih tinggi karena urutan permintaan. Cukup balik prioritas penerimaan dalam satu layer. Dengan tujuh ID **pertama** dari langkah terakhir per layer (246,094 MiB), hit byte menjadi 38,3%, 50,6%, 41,8% pada ketiga prompt, dibanding 34,0%, 44,0%, 36,9% untuk tujuh ID terakhir. Miss konfirmasi 163,68 MiB/langkah. Ini memakai informasi masa lalu saja, sesudah komputasi saat ini selesai. Cache slot tidak termasuk staging untuk miss atau struktur indeks. Uji ini eksploratif pada data yang telah dilihat.

Jika 14 layer terakhir sudah resident (3.204 MiB expert) dan lima ID awal disimpan pada setiap layer sisanya (113,2 MiB), miss pada prompt ketiga menjadi 119,18 MiB/langkah. Asumsi resident 20 layer terakhir memerlukan 4.680 MiB plus 118,125 MiB untuk tujuh ID pertama pada 20 layer awal, menghasilkan 82,47 MiB/langkah. Kedua skenario mempertahankan routing yang sama. Tidak ada relokasi perangkat nyata. Angka ini mengecualikan bobot lain dan ruang kerja.

## Replay transfer native

Prototipe `implementations/stream.mm` membaca 24 rentang gate/up/down untuk delapan expert, enam ke slot CPU dan dua ke MTLBuffer berjenis shared, dengan pembagian kerja GCD dan antrean atomik. Satu pemetaan tetap sepanjang proses. Layer 0, 7, 15, 23, 31, 39 pada langkah decode pertama prompt pelatihan mewakili 42,125 MiB muatan per kondisi. Posisi enam kondisi dirotasi per layer lalu urutan dibalik dalam proses lain. Setiap pengukuran didahului data referensi pread untuk layer tersebut. Seluruh **72/72** kombinasi lulus perbandingan byte penuh, kemudian slot dikosongkan. Termal fair dan Δ swap maupun swapout nol pada sampel `raw/micro*.vm`. Pembacaan singkat tidak menjamin kondisi di antara sampel.

| Metode | Total 6 layer maju ms | Balik ms | Median µs/layer | Antre rata-rata µs | Siap per expert µs | GiB/s logis |
|---|---:|---:|---:|---:|---:|---:|
| pread 1 | 4,378 | 3,822 | 701 | 328 | 385 | 10,03 |
| pread 4 + salin | 3,999 | 3,666 | 629 | 172 | ≤639 | 10,73 |
| pread 4 langsung | 2,047 | 1,944 | 316 | 147 | 211 | 20,62 |
| pread 8 langsung | 2,026 | 1,819 | 306 | 115 | 218 | 21,40 |
| mmap tetap + salin 4 | 2,002 | 0,993 | 202 | 115 | 164 | 27,47 |
| mmap tetap + salin 8 | 1,254 | 1,627 | 240 | 97 | 168 | 28,56 |

Jam dimulai sebelum dispatch, berakhir saat semua slot terisi, tanpa verifikasi. Antre dihitung sampai setiap rentang mulai. Siap dihitung sampai rentang terakhir untuk satu expert selesai, untuk jalur bertahap dipakai akhir seluruh penyalinan. Keduanya bagian dari total. CPU tidak menjalankan perkalian dan GPU tidak diberi command buffer. Ini microbenchmark hangat tanpa pengukuran laju fisik SSD per operasi, konsumsi CPU per kondisi, atau overlap komputasi.

**Temuan.** pread langsung empat pembaca menghemat 3,674 ms dari 7,665 ms (47,93%) atas dua putaran dan menang pada 12/12 pasangan. Delapan hanya menang 5/12 atas empat secara langsung. Urutan mengubah pemenang mmap. Metode mmap yang pertama untuk setiap layer menghabiskan total 3,919 ms, yang kedua 1,956 ms. Pemetaan pertama hampir seri dengan pread empat pembaca (3,991 ms). Proses sebelumnya bisa menghangatkan page cache. Tidak ada purge atau pengukuran fault per metode.

[Replay 6/2 terdahulu](../../docs/research/qwen4-ora-m2-v1/05-routing-io.md) mencatat 27,875 ms untuk seluruh 40 layer termasuk komputasi, dengan selisih L2 maksimal 2,94% terhadap referensi untuk eksperimen dinamis. Direktori lokal sumber lama dan `records.bin` tidak ditemukan, termasuk melalui pencarian Spotlight. Eksperimen ini menggunakan jejak baru dengan cakupan berbeda. Pengujian mmap lama memetakan dan melepas tiap matriks. Keberhasilan transfer baru tidak memvalidasi penjumlahan numerik, kesetaraan expert, efisiensi double buffering, atau pengurangan waktu token. Mengganti jalur inferensi dengan transfer eksplisit akan menambah salinan pada jalur yang dapat membaca bobot langsung dari mmap. Tanpa bukti bahwa transfer itu menggantikan waktu yang lebih besar, integrasi manual tidak didukung.

## Reproduksi

Jalankan dari direktori riset. Skrip pertama memerlukan Python ≥3.10. Analisis yang menghasilkan JSON menulis ke stdout. Skrip verifikasi diarahkan pada rekaman asli.

```sh
python3 -B benchmarks/routing.py raw/route.csv
python3 -B benchmarks/routing_verify.py
python3 -B benchmarks/admission.py
python3 -B benchmarks/ranges.py raw/route.csv | diff - raw/ranges.txt
python3 -B benchmarks/stream_summary.py raw/stream.csv raw/stream_reverse.csv
```

Untuk membangun ulang di macOS, gunakan checkout llama.cpp yang memuat commit b13368. Variabel di bawah menunjuk ke checkout, direktori biner b13368 dan shard pertama Ora. Gunakan direktori keluaran baru yang dapat ditulis.

```sh
out=$(mktemp -d)
sh implementations/build_routing.sh "$LLAMA_SRC" "$LLAMA_BIN" "$out"
"$out/stream" "$ORA_SHARD1" <raw/ranges.txt
"$out/stream" "$ORA_SHARD1" reverse <raw/ranges.txt
```

Jalankan hanya pada tekanan memori normal, termal aman dan tanpa inferensi serentak. Regenerasi jejak membutuhkan interposer hasil build yang dilampirkan lewat `DYLD_INSERT_LIBRARIES` dengan `RAVEN_ROUTES` berisi jalur CSV baru, satu slot, tanpa callback lain. Lihat `bench.py` mode `route`. Gunakan rekaman tersimpan untuk menghitung ulang hasil yang persis sama.

## Cache perangkat pada inferensi penuh

Kontrolnya adalah dua proses b13368, `cache0:40:allcpu:48` dan `cache:40:cache:48`, masing-masing dua permintaan identik dengan konteks 4.096, 25 token prompt dan 48 token greedy, cache prompt nonaktif. Penempatan `--n-gpu-layers 999 --n-cpu-moe 40` tetap memakai GPU untuk operasi selain expert dan mematikan interposer prefill pada kedua proses. Proses kedua menambah `--moe-cache-mib 512`.

| Opsi | Tok/s permintaan 1 | Permintaan 2 | Agregat 94 interval | TTFT s | Dua permintaan s | Puncak RSS GB | Footprint GB |
|---|---:|---:|---:|---|---:|---:|---:|
| Kontrol | 6,86 | 7,76 | 7,28 | 1,211 / 1,223 | 15,344 | 4,44 | 0,433 |
| Cache perangkat 512 MiB | 8,24 | 6,67 | 7,37 | 1,325 / 2,246 | 16,329 | 5,09 | 0,989 |

Rumus agregat memakai 94 dibagi jumlah dua selang dari token pertama ke terakhir pada klien. Waktu permintaan mengecualikan startup. Puncak dari sampling proses, termal maksimal fair, Δ swap dan swapout teramati nol. Kedua inferensi dalam masing-masing proses mengeluarkan token identik. Antarproses terjadi perbedaan mulai token ke-21 (8806 vs 264). Selisih agregat +0,087 tok/s (+1,2%) berubah arah antara dua permintaan. Total waktu justru bertambah 0,985 s (+6,4%). Urutan proses tunggal, waktu pemanasan berkas, perbedaan teks dan tidak adanya statistik hit internal membatasi atribusi. Log tidak memastikan direct I/O aktif. **REJECT untuk adopsi konfigurasi ini**, tanpa menggeneralisasi ke setiap ukuran atau ke tier host PR.
