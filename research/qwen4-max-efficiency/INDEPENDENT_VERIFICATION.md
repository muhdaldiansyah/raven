# Pemeriksaan adversarial

Sesi Codex CLI baru, ephemeral read-only, gpt-6.3-astra medium, menghitung kembali sembilan kontrol tanpa menjalankan server. [Hasil awal](reports/review1.txt) mengungkap dua ketidakcocokan penghitung pada mt2. Ada 47 ID yang diterima masing-masing dibanding 48 token terlapor, sehingga nilai server 18,18 pada warm tidak layak dianggap 48 token yang sampai. Laju klien 17,79. Kedua hasil mt2 dikeluarkan sebagai kandidat. Dokumen itu adalah penilaian awal sebelum konfirmasi panjang.

Audit terpisah audit.py membaca event, batas jendela proses, penghitung VM dan teks log tanpa mengimpor analisis performa. [Hasil](reports/independent.txt). Skrip compare.py mencocokkan prompt, parameter dan ID. benchmarks/routing_verify.py memakai pemisahan batch PLE secara independen dan menghitung ulang hit LRU serta byte. Keluaran profil split dan gpu cocok byte demi byte ketika dihitung ulang dari TSV.

|Status|Kesimpulan|
|---|---|
|VERIFIED|Dua hash shard, 40 layer utama, blok MTP mampu berjalan. Tidak ada overlap jendela server tercatat. Log server dan streaming cocok untuk ketiga pasangan sesi panjang utama.|
|VERIFIED|Kontrol, MTP1, 16/24 MTP1 masing-masing mengulang ID persis di enam dari enam permintaan lintas proses. Kedua varian MTP berbeda dari kontrol di semua respons panjang.|
|SUPPORTED|Biaya sinkronisasi awal 26/14 memuat GPU aktif. Satu profil nominal dan satu profil fair memiliki biaya berbeda.|
|PRELIMINARY|Manfaat transfer pread langsung dibanding staging pada data cache hangat dan kebijakan admission per layer. Keduanya belum menjadi bukti peningkatan inferensi.|
|INCONCLUSIVE|Kesetaraan semantik jawaban panjang, pemakaian fisik menyeluruh, laju stabil berjam-jam, batas maksimum teoretis.|
|REJECTED|Klaim bahwa 19,25 tok/s dari satu permintaan pendek menunjukkan kinerja harian MTP1 16/24. Dua sesi lebih panjang menghasilkan 11,02 dan 11,23 tok/s.|

Dua urutan pada satu laptop tidak memberi estimasi presisi distribusi populasi. Interval token bertetangga tidak independen. Kontrol A pada awal dan akhir berbeda 3,85 tok/s. Thermal fair tidak mengisolasi perubahan frekuensi. TTFT dipengaruhi residency berkas, I/O, kondisi sesi serta panjang prompt. Penurunan pada b13710 pertama tidak bisa diatribusikan ke revisi saja.

## Putaran kedua

[Audit baca-saja kedua](reports/review2.txt) memakai konteks baru dan perhitungan mandiri. Semua lima laju pasangan dan hasil prefill cocok. Audit menghitung 3.059 sampel dari 69 percobaan sebelum REPRODUCE.sh. Temuan kualitas berdampak tinggi dikonfirmasi langsung lewat repeat.py. Identitas keluaran pada posisi sama lintas sesi ternyata tidak menjamin identitas saat urutan permintaan berubah. Regresi kombinasi Q8 + MTP1 dicatat di QUALITY_VALIDATION.md dan menggugurkan promosi. Selisih 25–26% antar-kontrol pembuka dan penutup membatasi klaim kausal besarnya penalti. Pengulangan formal kedua ini menutup pemeriksaan independen.

Uji langsung REPRODUCE.sh berhasil sesudah cooldown. Empat hasil warm ABBA 18,09 / 18,46 / 18,58 / 18,33 tok/s. Rerata MTP1 18,52 vs kontrol 18,21 (sekitar +1,7%), lebih kecil dari estimasi awal putaran pertama. Gunakan hasil perbandingan panjang sebagai dasar keputusan. Perintah ini memakai log baru dan tidak menimpa rekaman asli.
