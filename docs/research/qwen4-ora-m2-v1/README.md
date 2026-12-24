# Qwen4 Ora pada MacBook Air M2 16 GB

Catatan riset 22–23 Desember 2026 · Qwen4-35B-A3B Ora 2.6 bpw · llama.cpp b13368

**Keputusan eksperimen** — pertahankan Ora sebagai model utama. Gunakan 26/14, empat thread, polling 50 dan op offload bawaan sebagai kontrol untuk pengujian bahasa Inggris. Simpan 20/20 sebagai pembanding kecepatan historis. Panduan penggunaan [profil opsional 20/20 di Raven](../../USAGE.md#qwen4-ora-on-m2) tersedia terpisah.

**Target 20 tok/s berkelanjutan dengan RAM rendah dan tanpa tambahan swap belum terbukti.** Belum ada bukti kebutuhan RAM total di bawah 4 GB. Prioritas pertama adalah menjaga kondisi termal dan tekanan memori Mac, lalu kualitas jawaban dan kompromi RAM terhadap kecepatan.

| Pertanyaan | Jawaban singkat | Rincian |
|---|---|---|
| Mengapa memilih Ora? | Pada contoh pendek, Ora lebih koheren daripada ArkCompact. Uji Glimmer terhenti saat kondisi termal naik. | [01 · Model dan Kapitsa](01-model.md) |
| Berapa kecepatan model lengkap? | 15,62 tok/s pada 20/20 untuk dua prompt lama. Kontrol bahasa Inggris 26/14 mencapai 13,64 tok/s pada uji penjadwalan. | [02 · Inferensi dan kualitas](02-inferensi.md) |
| Mengapa RSS turun saat prefetch dibatasi? | Jumlah halaman berkas yang masuk RSS berubah. Alokasi Metal tetap besar. | [03 · Memori dan profil waktu](03-memori-profil.md) |
| Apakah CPU dan GPU bisa bekerja bersamaan? | Ya, untuk pekerjaan independen. Pada uji satu layer, 6/2 menang di 31 dari 40 layer. | [04 · Kernel dan pembagian expert](04-kernel.md) |
| Apakah 6/2 tetap unggul dengan routing nyata? | Belum konsisten. Membaca langsung ke slot bobot memberi hasil replay terbaik, 27,75 ms per 40 layer. | [05 · Routing dan I/O](05-routing-io.md) |
| Apa kontrol dan batas pengujian? | Pertahankan 26/14 dan prototipe terpisah. Utamakan tekanan memori, termal dan swap. | [06 · Model performa dan keputusan](06-keputusan.md) |
| Di mana data sumbernya? | Laporan, jejak, skrip, dan CSV berada di direktori eksperimen lokal. | [07 · Peta bukti](07-bukti.md) |
| Apakah 20 tok/s masih mungkin? | Dengan empat pembaca, pekerjaan di luar expert mendapat 22,125 ms pada rata-rata replay atau 14,619 ms dalam skenario giliran pertama. Belum terbukti pada model lengkap. | [08 · Analisis kelayakan](08-kelayakan.md) |
| Bagaimana waktu tunggu di chat Raven? | Pengujian mencakup verifikasi model, streaming, prefill dan pembagian CPU–Metal. | [09 · Respons chat](09-chat.md) |
| Apakah checkpoint mempercepat chat produksi? | Pada tiga rotasi, TTFT pertama bertambah rata-rata 1,08 detik. Pertahankan warmup penuh. | [10 · Rotasi berpasangan](10-rotasi.md) |
| Bagaimana pengaruh enam thread prefill? | Waktu tunggu awal turun pada dua pasangan. Decode tetap sekitar 16,5 tok/s. | [11 · Status dan prefill](11-prefill.md) |
| Berapa lama CPU menunggu Metal pada 20/20? | Dari 43,30 ms tunggu, 38,12 ms bertepatan dengan aktivitas GPU. | [12 · Profil 20/20](12-profil.md) |

## Cara membaca hasil

- **26/14** berarti expert pada 26 layer pertama di CPU dan 14 sisanya di Metal. **6/2** membagi delapan expert aktif dalam satu layer. **4 atau 8 pembaca** membatasi panggilan baca serentak. Thread komputasi CPU tetap empat pada uji I/O.
- **Inferensi** menjalankan model lengkap. **Profiling** menambah instrumentasi. **Microbenchmark** mengisolasi operasi terpilih. **Replay** memakai input dan routing yang sudah direkam. **Simulasi** menghitung skenario tanpa mengeksekusinya. Bandingkan hasil dalam jenis pengujian yang sama.
- **TPS gabungan** dihitung dari jumlah seluruh interval decode dibagi jumlah detik decode. Untuk setiap respons digunakan jumlah token keluaran dikurangi satu. Pemuatan dan prefill dilaporkan terpisah.
- **RSS**, *physical footprint*, tambahan *wired memory* sistem, dan alokasi Metal mengukur hal berbeda yang dapat tumpang tindih. Jangan menjumlahkannya. GB dan MB memakai basis desimal, GiB dan MiB memakai basis biner.
- **Tanpa tambahan swap** berarti terhadap baseline sesi itu. macOS sudah memakai swap sebelum sebagian besar uji. Sesi yang gagal atau dihentikan tetap dicatat.

## Titik lanjut

Mulai dari [analisis kelayakan](08-kelayakan.md) dan [keputusan riset](06-keputusan.md). Pertanyaan berikutnya adalah berapa bagian dari 26 rentang tunggu awal yang tetap serial setelah jalur expert diganti. Identitas operasinya belum tercatat. Diskusikan satu uji pembeda sebelum menjalankan benchmark baru.
