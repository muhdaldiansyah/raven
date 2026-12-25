Worktree terisolasi dari e1dc66c. Bukti Q dan G tidak ditemukan. Gunakan runtime dan shard utama hanya untuk baca.
8 screen b13710, placement, prefix quality sustained independent
9 GPU timeline, cache, stock upstream, context and memory quality sustained
11 regressions and thermal recovery confirmation
11 quality and context sustained review
12 paired ABCCBA, plus adaptive and KV/CPU ablations review
Kontrol berpasangan selesai, b13710 dan DFlash2 menghasilkan token. Profil split dan GPU berhasil. PLE dan streaming selesai. Audit independen awal ada di reports/review1.txt. Tes Ora 11/11 dan suite 1063 dengan 47 skip. QA 9/12, QB sama, QC 8/12. Sesi ABCCBA berjalan, cek STATE.json dan EXPERIMENTS.jsonl. Lanjutkan follow.sh setelah cooldown. Evaluasi combo.sh menurut BENCHMARK_PROTOCOL.md.
13 MTP costs, pair confirmation, real retrieval, prefill reversal independent
Commit lokal eb8b53b menyimpan hasil utama dan implementasi instrumen. ABCCBA selesai. 4.608 token, tidak ada mismatch panjang. 13,159 vs 9,945 vs 11,126 tok/s. Cooldown kembali ke nominal. Trace MTP mengukur 84,55 ms verifikasi batched. Pengulangan prefill ABBA menghasilkan TTFT hangat turun 11,4% dengan ID identik.
13 Q8 MTP confirmation between two local controls independent
14 isolate repeated-prompt divergence under Q8 alone final
Replikasi 231 token, b13710, deep, combo dan perintah offline selesai. Audit kedua menemukan pengulangan definisi pada Q8+MTP1. Divergensi mulai token 88 direproduksi di lg dan lh. Kvisolate sebagai pemeriksaan terakhir, di luar blok seleksi. Jangan gunakan sesi tambahan sebagai pengganti kontrol berpasangan.
KV Q8 saja tidak mereproduksi regresi. verify.sh lulus, 74 jendela server tanpa tumpang tindih. Dua mismatch hanya pada mt2. Tidak ada server uji tersisa. Semua hasil di cabang riset terisolasi. Kesimpulan KEEP_CURRENT_CONFIGURATION.
16 Complete, no pending experiments
