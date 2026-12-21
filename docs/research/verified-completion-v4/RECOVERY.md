# Arsitektur dan bukti pemulihan

## Empat perubahan yang diuji

1. Output pada 97eb989 memisahkan salinan literal dan format angka dari perhitungan. Hanya instruksi utuh pengguna yang dapat menentukan format. Keluaran model tidak dipindai untuk mengambil angka yang tampak cocok. Model tetap menangani prosa, JSON bebas dan pilihan bahasa yang tidak dapat dibuktikan. Chat biasa tetap streaming.
2. Kewajiban pada f87ea22 menambahkan tujuan dalam klausa majemuk ke required_writes. Pola luas hanya dapat menandai pekerjaan belum terkonfirmasi. Kontrak sempit mengikat sumber, field, satu atau dua tujuan, mengambil satu hasil baca penuh dan menulis tepat nilai unik dengan izin terpisah. Instruksi dari file tidak menjadi tujuan. Setiap efek dicatat. Penolakan kedua tidak membatalkan penulisan pertama. Tidak ada replay efek untuk menghasilkan jawaban.
3. Operasi pada 54ae7f3 memeriksa arah, penyebut, satuan, presisi, tanda negatif, relasi entitas dengan berat, serta field unik. CSV memakai AVG atau SUM per grup dari registry. Nilai nol sebagai penyebut dapat menghasilkan token pengguna. Ketidakpastian tanggal umum tetap di model. Tidak ada penebakan konversi satuan.
4. Pemulihan pada 7308d82 membatasi kontrak ringkasan TXT yang dikenali pada satu pembacaan penuh dan satu pembuatan berkas. Bila setelah pembacaan ada draf akhir dengan stop tanpa tindakan, instruksi pendek meminta satu usulan write_file pada tujuan asli dengan konteks yang sudah ada. Tidak ada generasi kedua untuk konfirmasi. Loop mengecek kapasitas, deadline, penghentian dan batas alat. Argumen tak lengkap, tujuan lain, overwrite, operasi berulang atau penolakan menghentikan upaya. Publikasi memeriksa ulang fingerprint sesudah persetujuan. Verifikasi akhir memeriksa hasil aktual. Tidak ada jaminan semantik isi ringkasan. Perapian akhir c016670 memisahkan pelacakan non-eksekusi, memperumum syarat tak terdefinisi dan memperketat salinan ambigu.

## Ablasi skrip

[24 kasus identik](../../../benchmarks/verified_completion_v4/faults.py) memakai model tiruan dan dispatcher asli. Lihat [data tahap](controls.json), [awal](initial.jsonl) dan [akhir](candidate.jsonl). Kriteria menggabungkan penyelesaian positif serta penghentian yang tepat. Jumlah panggilan merupakan permintaan ke skrip.

| Tahap | Kriteria dipenuhi | Panggilan | Perubahan |
|---|---:|---:|---|
| V3 | 6 | 45 | Dukungan koreksi numerik, ID dan argumen sebelumnya |
| A | 9 | 42 | Literal, integer, representasi pembagian nol |
| AB | 18 | 33 | Empat kasus field, lima penghentian karena kewajiban belum dipenuhi |
| ABC | 22 | 29 | Persentase, penurunan, perbandingan, kunci |
| ABCD | 24 | 35 | Penulisan benar-benar pulih dan pembatalan di dalam koreksi benar-benar tercapai |

Tidak ada kriteria lulus yang berubah menjadi gagal antar tahap. B menambah paling banyak kriteria. D menambah enam permintaan bersih dari ABC. Tujuh skrip mencapai usulan perbaikan dan satu jawaban setelah penulisan tidak diperlukan lagi. Pada AB dan ABC, lima kondisi berhenti terjadi sebelum injeksi lanjutan. Dengan D, skenario stale, denied, cancel, wrong_repair, repeat dan truncated benar-benar mencapai usulan ketiga dan seluruhnya berhenti tanpa perubahan. Ada satu penulisan sukses pada already_done. Pada partial hanya tujuan pertama tercapai dan respons tidak mengklaim seluruh pekerjaan selesai.

Sebelas skenario salah atau ambigu diselesaikan atau diblokir sebelum model tiruan dipanggil (tujuh chat dan empat field). Dalam empat kasus positif pascagalat yang ditetapkan berdasarkan skrip (numeric, bad_id, bad_argument, omitted), hasil yang diminta tercapai 3/4 → 4/4. Dua jawaban sesudah galat alat tetap berstatus unverified pada kedua versi. Jika mensyaratkan status tuntas, hasilnya 1/4 → 2/4. Satu-satunya tambahan pemulihan adalah omitted. Angka waktu dalam skrip adalah overhead pengujian.

## Uji tambahan dengan Qwen

Empat sumber pendek ID dan EN yang sama, di luar panel utama. Penilaian manual memeriksa efek, keberadaan berkas dan kecocokan fakta utama. Pada uji alami 3/4 → 4/4, dengan 10 → 8 inferensi dan 445 → 430 token keluaran. Satu penolakan baca di baseline terkait jalur. Tiga berkas akhir menyalin teks pendek sumber. Ini membuktikan penulisan isi relevan, belum membuktikan kualitas peringkasan atau kompresi.

Pada uji hibrida, dua keluaran disuntikkan secara identik, yaitu usulan baca yang benar dan klaim Done tanpa penulisan. Pembacaan dan verifikasi memakai sistem berkas nyata. Qwen bebas menghasilkan tindakan koreksi setelah kesalahan. V3 menghasilkan 0/4 berkas, V4 menghasilkan 4/4, empat persetujuan fixture dan empat penulisan. Satu panggilan Qwen per pemulihan, total 205 token keluaran, waktu 5,66 / 5,22 / 4,94 / 4,94 detik. Tidak ada read kedua. Kecil dan terarah, McNemar dua sisi p=0,125. Tidak ada bukti kuat untuk tingkat pemulihan spontan pada distribusi umum.

## Penilaian adversarial

- Penguji membedakan proposisi, izin, efek, isi dan verifikasi. Uji field memeriksa kesamaan byte, kunci serupa, data ganda, injeksi instruksi, sumber berubah, baca terpotong, izin kedua ditolak, pembatalan parsial dan efek uncertain. Tidak ada fallback menulis ulang pada ketidakpastian. Perubahan sumber sesudah pemeriksaan terakhir masih mungkin terjadi tanpa transaksi lintas berkas.
- Hipotesis, negasi, instruksi opsional dan kutipan tidak menjalankan kontrak otomatis. Jalur model umum tetap bergantung pada validasi dan persetujuan yang sudah ada. Tidak ada klaim semua gaya bahasa dikenali. Pemantauan tujuan luas dapat melewatkan atau salah menafsirkan klausa kompleks. Ringkasan yang salah dapat ditulis bila pengguna menyetujuinya.
- Panggilan alat terpotong tidak dieksekusi. Draf ringkasan terpotong tidak memperoleh retry. Chat panjang, JSON dan Python yang terpotong tetap mengikuti V3. Penyambungan otomatis tidak diaktifkan karena anggaran dan koherensi tidak dapat dijamin. Pemulihan cache tidak menghapus efek.
- Tidak ada router tambahan, fine-tuning, sampling alternatif atau pemuatan kedua. Tes streaming mengonfirmasi callback chat tetap terhubung. Penilaian latency pada rute berbeda dipengaruhi komposisi. Pembuktian efektivitas tidak boleh mengandalkan jumlah tes atau tambahnya panggilan saja.
