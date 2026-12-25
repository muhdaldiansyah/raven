# Validasi terpisah

Dua belas pemeriksaan dikunci di quality.py dan quality.sha sebelum inferensi. IF2, IF4, IF5, MT2 dan adaptasi AC1 bersumber dari benchmarks/cases.json. MT2 di sini memakai riwayat tetap, bukan interaksi langsung. Pencarian kode loker memakai 1.173 token masukan, 1 jawaban unik. Dua tugas Python memeriksa AST tanpa menjalankan keluaran. Lihat [jawaban lengkap](reports/quality.txt), [token](reports/agreement.json) serta quality-plan.md. Jawaban akhir dinilai secara deterministik.

|Konfigurasi|Lulus ketat|Pasangan soal persis sama dengan qa|Perbedaan|
|---|---|---|---|
|qa 20/20|9/12|12|Selasa ditebalkan, dua keluaran JSON memakai pagar Markdown|
|qb 20/20 MTP1|9/12|12|104/104 ID sama|
|qc 16/24 MTP1|8/12|11|3973 diakhiri titik sehingga gagal format angka saja|

Semua lolos Python, debugging, logika, ekstraksi, MT2 dan retrieval. Nilai aritmetika qc benar. Validator Raven asli mengabaikan beberapa tanda baca dan penekanan. Skor ketat yang dibekukan tetap dipertahankan. Ketiga jawaban JSON memuat data yang diminta tetapi tidak lolos parser JSON langsung. TTFT retrieval 6,85 / 7,53 / 7,21 detik. Sampel kecil dengan keluaran pendek ini tidak membuktikan kesetaraan logit, kualitas jawaban terbuka, kemampuan berbahasa luas atau akurasi pada 32k. Perbedaan urutan floating point saat memverifikasi secara batch mungkin menjelaskan divergensi, tetapi belum terisolasi.

## Panggilan tool asli

toolA dan toolB memakai pertanyaan AC1 resmi tanpa petunjuk jawaban, skema calculate milik ToolRegistry Raven, endpoint chat native, validasi argumen dan calculate lokal. Keduanya memilih satu panggilan, mengalikan 1234 dengan 5678, menerima hasil dan mengembalikan 7006652 persis. Tidak ada akses shell, berkas atau workspace. Ini memeriksa round trip tool yang dibatasi satu skema. Loop agen multi-tool dan otorisasi terminal tidak dinilai di sini. AC1 format JSON bebas di atas tetap dinilai terpisah.

Eksplorasi qd (20/20, MTP1 dan KV Q8_0) menghasilkan 104/104 ID sama dengan qa, 9/12 lulus. Hasil ini diperoleh setelah QA awal. Tidak ada promosi berdasar kesamaan sampel kecil. Lihat ADDITIONAL_RESEARCH.md untuk uji retrieval 4.116 dan 7.836 token.

Pada sesi panjang blok KV8, keenam respons identik antarpengulangan lg dan lh tetapi berbeda dari lqa dan lqb. Hanya 168 dari 768 ID di posisi sama yang cocok antara lqa dan lg. Perbandingan per posisi setelah divergensi tidak mengukur kualitas semantik. Semua sesi panjang adalah uji laju dengan batas tetap.

## Regresi yang dikonfirmasi secara independen

repeat.py membandingkan permintaan 0 vs 3, 1 vs 4, 2 vs 5 dengan payload identik dan cache_n nol. Dari 30 pasangan utama, tepat dua berbeda. Pada kedua sesi lg dan lh, pertanyaan rekursi berubah di token ke-88 lalu menggandakan definisi Base Case. MTP1 dengan KV F16 maupun kontrol tanpa MTP tidak menunjukkan masalah ini. Uji pasca-audit kvisolate memakai KV Q8 saja tanpa MTP. Ketiga pasangan identik, tidak ada duplikasi tersebut, laju gabungan 15,23 tok/s. Uji isolasi setelah pengamatan ini tidak masuk estimasi ABBA. Ini mendukung dugaan interaksi tetapi tidak menetapkan akar numerik atau masalah pada semua konteks Q8. Keluaran persis di [laporan pengulangan](reports/repeat.txt).
