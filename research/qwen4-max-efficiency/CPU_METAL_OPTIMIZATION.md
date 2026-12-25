# CPU dan Metal

Bukti operator b13368 di CRITICAL_PATH.md dan profiles. Biaya CPU expert 13,78 ms dari 60,51 ms per langkah pada 26/14. Perubahan pembagian kerja baris ke expert dahulu hanya 0,043 ms dalam replay 78 matriks. Menulis ulang kernel IQ2 atas dasar itu tidak sebanding dengan ketidakpastian dan risiko numerik. Identifikasi GPU dengan timestamp menunjukkan kerja GPU aktif selama mayoritas sinkronisasi. Memindah pekerjaan dari layer CPU ke Metal mengurangi jumlah penghalang serta menaikkan wired. Expert bersama kecil (proksi 64 MB/token) dapat dihitung dari input lebih awal, tetapi mengubah urutan memakai kembali buffer memerlukan pembuktian lifetime. Tidak ada klaim overlap yang belum diuji. QSA memakai fallback K/V rows pada M2 walau FA on.

- Pada prompt pendek 20/20, tiga thread decode t3 17,17 tok/s hangat berada di dekat kontrol empat thread. Batch empat thread dipertahankan. Tidak menggeneralisasi ke seluruh kasus.
- 16/24 dengan empat thread 17,76 tok/s, dengan MTP1 19,25. Tambahan wired 8,09 / 8,72 GB. 12/28 dan semua Metal tidak diulang karena kedua konfigurasi sebelumnya memicu tekanan.
- 20/20 prefill langsung hanya menyala ketika batch eligible. Log a1 hanya mengonfirmasi dimuat, pfx dan qa mengonfirmasi aktif. old tidak menjadi pembanding transfer yang sah untuk batch besar karena memakai 25 token. Periksa pfx dan pembanding panjang tersendiri.
- Interposer C++ split dan Objective-C++ gpu mengukur jalur tanpa mengganti hasil kernel. Prototipe slot Metal memakai pemeriksaan memcmp sebelum menarik kesimpulan. Bukti numerik pemindahan byte tidak membuktikan kesetaraan operator. Tidak ada perubahan ABI produksi.

## Replikasi transfer prefill produksi

Empat proses baru pp1–pp4, urutan nonaktif, aktif, aktif, nonaktif. Dua permintaan tanpa reuse per proses, masing-masing 231 token prompt dan 32 keluaran, batch empat thread. raw/pp2.log dan raw/pp3.log merekam direct prefill active. Semua delapan urutan ID sama. Pada permintaan kedua, TTFT 1,601 → 1,401 dan arah balik 1,539 → 1,381 detik. Rerata 1,570 → 1,391 (−0,179 detik, −11,4%). Laju decode masing-masing 18,21, 18,09, 18,11 dan 18,15 tok/s. Ledger puncak naik sekitar 0,08 GB. Nilai 4,007 detik pada permintaan pertama pp1 mencakup pembacaan lebih besar, tidak menjadi dasar klaim. Hasil mendukung penggunaan yang sudah ada pada prompt cukup panjang.
