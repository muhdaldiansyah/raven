# Keputusan pada token pertama Qwen4 Ora

**Pertahankan low.** Dalam pilot ini bias ringan pada penutup tidak mempersingkat percakapan. Menghilangkan seluruh thinking berisiko menurunkan kualitas. Belum ada dasar untuk memasang pengendali baru.

## Pengukuran

Raven e1dc66c, harness aeea0ec, Mac M2 16 GiB b13368 Ora 2.6 bpw, 20/20 empat thread, konteks 4096, prefix sistem percakapan Raven, template dari server. Satu server per batch, greedy seed 41 batas 256, satu pemanasan per blok. Gunakan /completion mentah setelah /apply-template. TTFT dihitung sejak request completion sampai teks nonspasi pertama setelah ID 248069 untuk low, sejak request sampai teks pertama untuk dua kondisi lain. Waktu tidak mencakup template, startup, atau TUI. Semua 6 percakapan per blok cache_n=0. Prompt more berdiri sendiri. Ini bukan pengulangan sesi Aldi.

| a2 | Lulus ketat | Median TTFT chat | Median prefill server | Median total chat |
|---|---:|---:|---:|---:|
| low |15/18|3,00 s|1,54 s|5,28 s|
| off |13/18|4,50 s|4,50 s|10,81 s|
| low + penutup di prompt |15/18|6,64 s|6,64 s|12,55 s|

Satu kali tiap kondisi, blok tetap low/off/close dengan urutan soal dibalik pada off. Prefill sangat berubah, termal nominal hingga fair, AC beralih ke baterai. Jangan tafsirkan tabel sebagai peringkat kecepatan. Median selisih TTFT dan prompt_ms per chat sebesar 1,47 s untuk low (median 22 token sebelum penutup) dan sekitar 0,003 s untuk lainnya. Selisih termasuk overhead. Menutup lewat prompt melewati biaya generasi penutup. Enam chat diperiksa kualitatif, tanpa skor objektif. Pada off, more mencapai batas 256 dan melanjutkan cerita tanpa konteks.

Kunci di trial.py dan ../quality.py. Aritmetika tanggal hari Jumat +58 hari = Minggu. Off memberi Sabtu dan close memberi Rabu. Off juga kehilangan satu kelulusan karena memberi penjelasan tambahan untuk angka 40. Close memperbaiki format AC1 sehingga total yang sama menyembunyikan regresi. AC1 hanya pemilihan alat berbasis teks. Kegagalan low berupa format JSON berpagar dan jawaban Python dengan penjelasan. 18 tugas terlalu sedikit untuk menjamin kualitas umum.

## Sinyal

Hitung selisih logprob kandidat tertinggi dan penutup dari top 32 sebelum sampling. Jika penutup tidak terlihat gunakan selisih terhadap posisi 32 sebagai batas bawah. [Sumber b13368](https://github.com/ggml-org/llama.cpp/blob/7b923e60af99239b876f33c192b736623ab573cf/tools/server/server-context.cpp#L2545). Kolom gap lama di JSONL keliru menambahkan bias permintaan. Abaikan, gunakan top melalui verify.py. Skrip trial.py kini menyimpan raw_gap. Probe satu token terpisah bersuhu 1 tanpa truncation sampler.

Simulasi argmax pada distribusi terukur, hanya bias penutup dan tanpa penalti lain. +0,5 sampai +4 tidak membalik pilihan mana pun. +8 hanya membalik python (6,38). Semua chat berselisih minimal 13,33. Hello minimal 18,03. Tidak ada ambang monoton yang melewati hello tanpa juga melewati python. Ini tidak menilai manfaat reasoning dari seluruh hidden state atau sampling stokastik. Tidak menguji model lain, melatih adapter atau mengklaim percepatan nyata dari simulasi.

## Reproduksi

Jalankan dari direktori ini di worktree riset dengan aset Raven terpasang dan tanpa server aktif. Gunakan ID baru agar log tidak tertimpa. Monitor dan pemeriksaan shard mengikuti ../bench.py. Tanggal sistem mengikuti Raven, gunakan system di JSONL untuk membandingkan perubahan.

    python3 -B report.py
    python3 -B verify.py
    mkdir -p raw ../environment
    clang -framework Foundation ../environment/thermal.m -o ../environment/thermal
    caffeinate -i python3 -B run.py rep1 probe-low-off-close-probe36

verify.py memeriksa data historis a1 dan a2. report.py mencakup pengulangan. p1 gagal sebelum server karena timer, p2 memeriksa template dan ID. a1 dihentikan setelah probe lengkap karena penutup dikirim tanpa teks. Abaikan seluruh generasi low a1. a2 mengidentifikasi token melalui ID. Tidak ada perubahan aplikasi.

Top 32 identik pada 24/24 pasangan probe +20 dan +36. Tekanan memori normal dan kenaikan swap teramati 0 MiB. a2 selesai exit 0.
