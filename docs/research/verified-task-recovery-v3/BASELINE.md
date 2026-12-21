# Forensik sebelum perubahan aplikasi

Checkout bersih 2f1f64e sama dengan origin/main. Protokol 482145d tidak mengubah Raven. Artefak V2 tidak menyimpan argumen lengkap. Rincian di bawah berasal dari reproduksi baru, dengan 31/40 berhasil. Semua sembilan kegagalan lama berulang. Perhatikan bahwa tugas 17 dan 36 gagal format saja.

Terminal biasa dan TUI memakai Foreground.generate dan run_agent_turn. Tanpa agent, stream_chat merender permintaan dengan instruksi format dan riwayat. Konfigurasi uji ini tidak menyediakan alat untuk lima soal teks. Aplikasi interaktif juga mendukung conversation_agent dengan persetujuan per akses. Workspace aktif menyediakan baca, kueri, kalkulator, mutasi dan perintah melalui registry. V3 tidak memperluas hak tersebut. prepare_turn mengatur kapasitas, pemulihan percakapan dan kompaksi. Jawaban disimpan oleh Foreground.finish. Pemulihan riwayat di chat/recovery.py berbeda dari koreksi tindakan pada loop.

| ID | Tujuan dan jalur teramati | Titik kegagalan dan peluang pertama |
|---|---|---|
| 6 | Baca kode note.txt. Model meminta notes.txt lalu list_files | READ_BLOCK sebelum baca. Pergantian alat dihentikan. Pertahankan target literal sejak awal. |
| 10 | Baca kode dan tulis out.txt. Usulan sama dengan 6 | Tanpa baca sah, tidak ada isi atau penulisan. Ikat sumber dan tujuan sebelum mutasi. |
| 15 | Elemen kedua. Chat menjawab Blue | Pilihan posisi salah. Daftar sudah lengkap dalam permintaan. |
| 17 | Tanggal X. Chat menjawab Return X's date is May 11. | Asosiasi benar. Format saja salah. Ambil tanggal terikat. |
| 20 | Penerima nilai lebih kecil. Chat menjawab B | A bernilai 7 dan B bernilai 9. Perbandingan eksplisit dapat dihitung. |
| 25 | Pertumbuhan relatif 20% ke 25%. Chat menjawab 5% | Hasil cocok dengan selisih poin. Periksa penyebut sebelum merender. |
| 27 | (18 + 6) / 3. Chat menjawab 24 | Hasil cocok dengan jumlah antara. Evaluasi seluruh ekspresi. |
| 36 | query_csv dengan SELECT month, sales FROM data ORDER BY month | Data mentah 200, 100, 50. Draf menjumlah benar dan urutan benar, tetapi ada pembuka, bullet, titik dua dan rincian operasi. Gunakan SUM terkelompok dan urutan kalender. |
| 38 | read_file data.csv lalu calculate dua kali dengan (100 + 50 + 200) - (50 + 10 + 100) | Kedua panggilan INAPPLICABLE. Tidak ada literal di pertanyaan atau ID hasil dari read_file. Tidak ada penulisan. Ambil kedua SUM lewat query_csv lalu kurangi dengan ID. |

Pada lima kegagalan chat tidak ada pemeriksaan angka berbasis alat, koreksi, atau pemotongan output. Tidak ada bukti kausal bahwa template atau prompt sistem menyebabkan kesalahan. StagnationTracker memantau perintah shell. Kegagalan kalkulasi tanpa operand memakai penghitung INAPPLICABLE terpisah. VerificationTurn memeriksa berkas, syntax dan verifikasi proyek yang disetujui. Ledger mempertahankan efek termasuk pembatalan. Kompaksi dan replay tidak membatalkan mutasi.
