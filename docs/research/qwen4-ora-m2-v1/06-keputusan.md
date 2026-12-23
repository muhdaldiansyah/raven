# 06 · Model performa dan keputusan penelitian

[Indeks](README.md) · [Peta bukti](07-bukti.md)

## Keputusan yang masih berlaku

1. Gunakan Qwen4 Ora 2.6 bpw sebagai model utama dan prompt bahasa Inggris untuk pekerjaan berikutnya. Pertahankan data Indonesia dan Python sebagai sejarah pembanding.
2. Kontrol model lengkap memakai 26/14, empat thread decode dan batch, polling 50, polling batch 0, op offload bawaan dan konteks 4.096. Selalu nyatakan apakah interposer pembatas prefetch digunakan.
3. Acuan prototipe memakai 6/2 dan empat pembaca langsung ke slot. Delapan pembaca memberi waktu terendah pada replay pendek. Belum ada bukti bahwa 6/2 dengan pembacaan langsung mengungguli 8/0 dengan pembacaan langsung.
4. Tidak ada dasar statistik untuk probabilitas keberhasilan target yang pernah disebut dalam diskusi. Jangan memakai angka probabilitas itu. Tidak ada hasil berkelanjutan untuk target 20 tok/s atau jaminan RAM total 4 GB.
5. Pertahankan prototipe terpisah. Tidak ada keputusan mengadopsi interposer, memodifikasi loader atau mengganti runtime Raven.

## Anggaran satu token

Target 20 tok/s memberi 50 ms per token. Kontrol Inggris 13,636 tok/s setara sekitar 73,34 ms. Diperlukan pengurangan sekitar 23,34 ms atau 31,8% dari waktu dinding. Ini sama dengan kenaikan laju sekitar 46,7%. Gunakan satu baseline agar persentase tidak tercampur.

Jika jalur expert 27,751 ms dapat dipertahankan dalam inferensi nyata, tersedia 22,249 ms untuk seluruh pekerjaan tersisa yang tidak tumpang tindih. Ini perhitungan bersyarat. **Jangan mengurangkan durasi replay dari durasi model lain untuk menyimpulkan biaya non-expert.** Belum ada pengukuran keduanya dalam eksekusi yang sepadan.

### Tiga cara menilai kelayakan

| Alat analisis | Cara pakai | Data yang masih kurang |
|---|---|---|
| Jalur kritis | Petakan dependensi per layer. Waktu dua cabang paralel mengikuti cabang yang selesai terakhir ditambah pekerjaan serial. Keluarkan irisan sekali. | Durasi attention, shared expert, PLE, routing, salin dan tunggu pada jejak yang sama |
| Hukum Amdahl | Untuk fraksi waktu kritis `f` yang dipercepat `s` kali, batas percepatan sederhana `1 / ((1 − f) + f/s)`. | Fraksi yang benar-benar dapat dipangkas, termasuk dampak jalur baru terhadap komponen lain |
| Roofline dan I/O | Bandingkan biaya hitung dan byte yang dipindahkan terhadap throughput efektif. Untuk pekerjaan yang sepenuhnya tumpang tindih, batas bawah waktunya adalah nilai terbesar di antara biaya tersebut. | Bandwidth efektif CPU dan Metal bersamaan, byte fisik, serta latensi baca pada tekanan memori yang sepadan |

Contoh Amdahl dengan baseline 73,34 ms. Jika hanya 20% waktu kritis yang dapat diubah, menghilangkan seluruh bagian itu pun masih menyisakan sekitar 58,67 ms. Jangan mengalikan percepatan 42,45%, 17,64% dan 26,82% dari tiga eksperimen yang mengukur pekerjaan bertumpang tindih.

### Sensitivitas terhadap cache

Untuk 281,25 MiB bobot aktif dan target 20 tok/s, permintaan ideal di bawah lapisan cache adalah `5.625 × (1 − h) MiB/s`, dengan `h` fraksi **byte** yang dilayani cache. Hit berdasarkan jumlah expert hanya pendekatan karena ukuran format berubah.

| Hit byte | Permintaan MiB/s |
|---:|---:|
| 0% | 5.625 |
| 50% | 2.812,5 |
| 80% | 1.125 |
| 90% | 562,5 |
| 95% | 281,25 |

Itu belum termasuk pembacaan tambahan, PLE atau latensi sinkronisasi. Cache berkas macOS dapat mengurangi I/O fisik tetapi tetap menggunakan memori. Bandwidth ArkCompact di [01](01-model.md) memakai satuan dan pola akses berbeda.

## Urutan penelitian tanpa pencarian membabi buta

**Tahap 1 dan 2 telah dianalisis dari bukti yang ada.** [Bab 08](08-kelayakan.md) merinci batas waktu, sensitivitas terhadap urutan baca, kebutuhan cache dan skenario RAM. Durasi non-expert serta RAM total berkelanjutan masih belum diketahui. Berhenti untuk diskusi sebelum tahap 3.

1. **Audit dan model waktu.** Pisahkan waktu yang diketahui, saling beririsan, dan belum terukur dari profil serta replay. Jika suatu biaya belum bisa diidentifikasi, laporkan sebagai rentang atau variabel tak diketahui.
2. **Analisis sensitivitas.** Cari kombinasi biaya non-expert dan hit byte yang masih memungkinkan 50 ms. Untuk batas RAM 4, 6, 8, 10 dan 12 GB, tandai hasil yang belum diukur sebagai tidak diketahui. Jangan mengisi kurva Pareto dari RSS proses saja.
3. **Pilih satu uji pembeda setelah diskusi.** Jika biaya non-expert dominan, fokuskan pengukuran pada jalur kritis inferensi lengkap. Jika ketergantungan cache dominan, evaluasi jejak lebih panjang. Jika keputusan utamanya pembagian expert, bandingkan 6/2 dengan 8/0 menggunakan metode baca langsung yang identik. Tidak perlu mengulang seluruh kombinasi.
4. **Validasi sebelum adopsi.** Tetapkan input Inggris, tokenizer, seed atau greedy, panjang keluaran, urutan berimbang, baseline, kualitas yang dapat diterima dan kriteria berhenti. Periksa TTFT, prefill, decode, kebenaran, variasi, memori dan termal. Pisahkan hasil startup, sesi hangat dan beban panjang. Perbedaan logits atau jawaban memerlukan evaluasi kualitas.

## Batas keselamatan dan catatan operasional

- Utamakan kesehatan laptop. Satu server lokal. Hindari pengulangan Metal penuh dan 12/28 yang pernah memicu tekanan memori. Jangan mematikan perlindungan macOS atau memaksa pengosongan cache.
- Catat baseline **baru** sebelum tiap sesi. Skrip lama sering mengandung nilai swap historis dan membuka file keluaran secara eksklusif. Jangan menjalankannya apa adanya atau menimpa bukti.
- Hentikan saat tekanan tidak normal, termal keluar dari nominal, swap atau penghitung swapout naik, pemantauan gagal atau batas tahap terlampaui. Catat proses parsial dan periksa ulang setelah keluar. Penghentian reaktif tidak menjamin nol lonjakan.
- Contoh terakhir untuk profil server adalah RSS 4,8 GB, Δ wired 6 GB dan 90 detik. Replay terakhir memakai RSS 300 MB, Δ wired 512 MB dan 35 detik. Ini batas per eksperimen, bukan spesifikasi aman universal. Jangan menaikkannya otomatis.
- Simpan bukti baru di direktori terpisah. Perbarui indeks, keputusan, batas interpretasi dan sidik berkas. Hentikan tiap tahap untuk diskusi sebelum memperluas pengujian atau mengubah Raven.
