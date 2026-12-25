a — log dibuka hanya tulis, verifikasi pread gagal EBADF. Buka x+b, ulang sebagai a1.
new:20:latest:48 RavenError('The Ora prefetch filter did not confirm startup. Stopping the server.')
new1:20:newmtp:48 RavenError('The Ora prefetch filter did not confirm startup. Stopping the server.')

## Diagnosis dan pemulihan

- a adalah satu percobaan verifikasi log yang gagal sebelum token pertama. Hasil a1 berhasil setelah koreksi akses baca.
- new dan new1 memakai interposer filter b13368 dalam probe lintas build. Tidak ada pesan skip yang disyaratkan harness, sehingga server dihentikan sebelum token pertama. Sumber b13710 masih memberi saran WILLNEED hanya atas komplemen rentang lazy. Alasan persis penanda tidak terpanggil belum dipastikan. Coba ulang dalam isolasi penuh tanpa ekstensi b13368, validasi revisi dan konteks. latest/nm lalu u1–u4 berhasil. Pemeriksaan Raven produksi tidak diubah.
- mt2 dua kali memberi 47 ID alih-alih 48. Kedua kali proksi laju server lebih tinggi. Keluarkan dari ranking. Tidak ada klaim sumber selisih di tokenizer.
- Bukti lama Q dan G tidak tersedia. Pencarian nama terindeks serta audit Git mengembalikan laporan, bukan semua log lama. Gunakan split, gpu dan route yang baru.
- Modul gguf Python tidak tersedia. inventory.py membaca metadata biner langsung dengan pustaka standar. Nama dan dimensi disilang dengan loader, tidak ada model diubah.
- Profil memperingatkan fallback FA K/V rows dan variasi alokasi compute Metal. Catat sebagai keterbatasan kompatibilitas. Uji Q8 tidak berarti bobot expert ikut berubah.
