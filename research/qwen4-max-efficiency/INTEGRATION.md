# Keputusan integrasi

Tidak ada perubahan pada aplikasi, registry, preset, model atau instalasi biner. Profil produksi yang dipilih pengguna tetap 20/20, konteks 4096 dan empat thread dengan b13368 serta verifikasi dua shard. Jika model lain sedang dipilih, tidak ada alih model. Jalur CPU lama tetap utuh. Lihat [pemilihan model](../../docs/USAGE.md#qwen4-ora-on-m2).

Eksperimen membutuhkan perintah eksplisit di worktree riset. REPRODUCE.sh menjalankan perbandingan pada runtime lokal dan keluar setelah menghentikan server. Proses eksperimen memakai satu slot, localhost, mode offline, disertai verifikasi hash dan pemeriksaan kapabilitas. Jalur b13710 adalah eksperimen terpisah tanpa interposer lama dan tidak menggantikan b13368. Hasil verifikasi produksi dan izin workspace tidak diubah. Kode audit tidak masuk ke paket Raven.
