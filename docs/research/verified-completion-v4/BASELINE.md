# Audit V3 sebelum perubahan produksi

Main lokal dan remote ae0f6def9e874776352efb6c23cacaec75434c70 identik dan bersih. Manifest V2 dan V3 serta arsip mentah lokal valid. Evaluasi V3 terdahulu 40/40, 16/16 dan 34/48. Reproduksi setelah pembekuan 28458fecfaf226c9700a0f0a9e32a2ed00deeb8f memberi 40/40, 16/16, 33/48. Semua 14 kegagalan muncul lagi, ditambah satu penolakan izin untuk jalur absolut yang diusulkan pada soal 20. Jalur direktori sementara berubah antarsoal. Jangan mengatribusikan selisih satu ini ke versi aplikasi.

Plain dan TUI membuat Foreground. generate meneruskan prompt ke run_agent_turn. Jalur chat tanpa agent menawarkan exact_answer lalu stream_chat. Dengan agent, setelah pemeriksaan kapasitas dan kompaksi, recognize dapat memilih eksekusi deterministik atau melanjutkan ke loop inferensi. Keputusan persetujuan dan hasil dicatat dispatcher, bukti numerik diberi ID oleh AgentSession, perubahan diperiksa VerificationTurn. Foreground menyimpan jawaban yang dipublikasikan. Model dan riwayat percakapan tidak berwenang menetapkan status mutasi. Timeout, pembatalan dan pemulihan cache tetap milik mekanisme lama.

## Empat belas kegagalan terdahulu

Nomor merujuk ke protected.tsv V3, kini data historis. Kecuali 21, 24, 36, semuanya melalui satu inferensi chat tanpa alat, tanpa bukti eksternal maupun pemeriksa numerik. Semua selesai dengan stop. validate_answer hanya memeriksa jenis akhir dan keberadaan teks. Pengamatan menjelaskan celah sistem. Penyebab internal model, misalnya pengaruh template atau tokenisasi, tidak diketahui.

| ID | Tujuan, bukti dan draf | Celah, perbaikan yang dapat diuji dan risiko |
|---|---|---|
| 6 | Salin v3.12.8. Jawaban membahas akses versi perangkat | Tidak ada jalur salin literal. Pertahankan tanda dan kapitalisasi. Hindari menafsirkan kutipan sebagai instruksi. |
| 7 | 97 − (8 × 9) + 6 menghasilkan 31. Draf −1 | Sufiks integer tidak dikenal. Terima integer hanya bila hasil bulat. |
| 9 | Penurunan 64% ke 48% sebesar 25%. Draf 37.5 | Pertanyaan setelah koma tidak cocok. Pakai penyebut awal dan tolak arah terbalik. |
| 11 | 12,5% dari 136 adalah 17. Draf 16.3 | Kata kerja Find di luar tata bahasa. Hindari mencocokkan angka dalam prosa umum. |
| 12 | 400 kg ke 460 kg. Draf menghitung 60/400 dan 15% dengan uraian | Satuan tidak dikenali. Pertahankan kesesuaian satuan dan batas format. |
| 13 | Nilai M adalah jade. Draf M=jade | Ikatan benar, label berlebih. Ambil hanya satu kunci unik. |
| 15 | L 19 kg lebih ringan dari S 23 kg. Draf S | Perbandingan berat di luar pemilih skor. Asosiasi atau arah mungkin salah. Tolak satuan beda dan seri. |
| 18 | Gerbang barat buka Rabu. Draf benar dengan kalimat tambahan | Tidak ada pemilih jadwal bersyarat. Menghapus kata secara membabi buta bisa membalik negasi. |
| 21 | query_csv berhasil. East 90, West 140 dalam blok kode dengan titik dua | Angka dan grup benar. Urutan kata di luar pola GROUP. Render ulang hanya dari agregat terikat, jangan sekadar menghapus Markdown. |
| 24 | query_csv menghasilkan rata-rata 57,5. Prosa dan Markdown | Nilai benar, format tidak dicek. Gunakan AVG terverifikasi, jangan menyalin sembarang angka. |
| 36 | read_file tag.txt berhasil. Draf indigo. Tidak ada write_file atau permintaan izin. paint.txt hilang | _READ hanya mengenali kode. required_writes dimulai dengan create/write/buat. Read tidak cocok. Verifikasi tujuan tidak pernah dimulai. Ikat field dan tujuan, cek fingerprint dan hasil. Hindari menyalin instruksi atau nilai ambigu. |
| 43 | Pertumbuhan dari nol. Draf menjelaskan UNDEFINED | Konvensi khusus tak dikenali. Bedakan penyebut nol dari nilai tak diketahui. |
| 46 | Dua harga tanpa tanggal. Draf menjelaskan UNKNOWN | Ketidakpastian benar, format berlebih. Hindari menebak urutan waktu dari angka. |
| 48 | 8 dibagi 0. Draf menjelaskan TAK TERDEFINISI | Instruksi kondisional di depan menutup jalur kalkulator. Pertahankan token pilihan pengguna hanya untuk kondisi terbukti. |

Audit mengonfirmasi delapan kegagalan format, empat isi, satu instruksi literal, satu tindakan hilang. Keluaran akhir saja tidak menentukan mekanisme. Pada 36 pembacaan dan ekstraksi terbukti, tetapi alasan model berhenti setelah ekstraksi tidak diketahui.
