# Raven V3.2 • Generalisasi routing pada 80 soal baru

24 Desember 2026 · Apple M2 16 GiB · Qwen4-35B-A3B Ora 2,6 bpw · llama.cpp b13368 · basis Git 8b190f9

**D Scoring mempertahankan akurasi 97,5% (78/80). C Grammar turun dari 95% menjadi 91,25% (73/80).** Kedua arm memenuhi seluruh target berdasarkan estimasi titik. Keduanya mengenali 40/40 kebutuhan SEARCH. Semua kesalahan adalah permintaan pencarian yang tidak diperlukan. Tidak ada pencarian yang benar-benar dikirim.

**Keputusan riset.** Prioritaskan D untuk studi biaya scoring berikutnya, pertahankan C sebagai pembanding yang lebih sederhana. D menghindari lima positif palsu tambahan tanpa kehilangan recall, dengan biaya rata-rata 1,13 detik lebih lama. Bila menilai kesiapan implementasi saat ini, C memiliki keunggulan kesederhanaan dan latensi. Belum ada pemenang definitif, keputusan produksi atau bukti mengenai kualitas jawaban akhir.

[Tabel utama](tables.md#metrik-utama) · [Generalisasi](tables.md#generalisasi) · [Semua 80 pertanyaan](tables.md#seluruh-80-pertanyaan) · [Seluruh disagreement dan kegagalan bersama](tables.md#seluruh-perbedaan-dan-kegagalan-bersama) · [Probabilitas](tables.md#distribusi-skor-d) · [Resource](tables.md#latensi-dan-sumber-daya)

## Temuan utama

| Metrik | C Grammar | D Scoring |
|---|---:|---:|
| Benar | 73/80 | 78/80 |
| Akurasi dan balanced accuracy | 91,25% | 97,50% |
| Wilson 95% untuk akurasi | 83,02–95,70% | 91,34–99,31% |
| Valid / invalid | 80 / 0 | 80 / 0 |
| Presisi SEARCH | 85,11% | 95,24% |
| Recall SEARCH | 100% | 100% |
| F1 SEARCH | 91,95% | 97,56% |
| Presisi LOCAL | 100% | 100% |
| Recall LOCAL | 82,50% | 95,00% |
| Macro F1 | 91,18% | 97,50% |
| Positif palsu / negatif palsu | 7 / 0 | 2 / 0 |
| Anggota kontras benar | 45/50 | 48/50 |
| Kedua anggota benar | 20/25 | 23/25 |
| Inference per keputusan | 1 | 1 |
| Median / p95 (detik) | 2,42 / 4,13 | 3,55 / 6,55 |

Batas awal 90% akurasi, 90% balanced accuracy, 85% presisi SEARCH, 90% recall SEARCH, nol invalid dan satu inference terlampaui atau terpenuhi. C hanya 0,11 poin di atas ambang presisi. Interval Wilson individual tidak memperhitungkan ketergantungan pasangan. Estimasi titik tidak menjamin batas minimum untuk penggunaan lain.

## Perubahan dari panel pengembangan

| Metrik | C V3.1 | C V3.2 | D V3.1 | D V3.2 |
|---|---:|---:|---:|---:|
| Benar | 38/40 | 73/80 | 39/40 | 78/80 |
| Akurasi | 95% | 91,25% | 97,50% | 97,50% |
| Balanced accuracy | 94,79% | 91,25% | 96,88% | 97,50% |
| Presisi SEARCH | 93,75% | 85,11% | 100% | 95,24% |
| Recall SEARCH | 93,75% | 100% | 93,75% | 100% |
| Recall LOCAL | 95,83% | 82,50% | 100% | 95% |
| Median (detik) | 2,16 | 2,42 | 2,83 | 3,55 |

Gap akurasi V3.2 dikurangi V3.1 adalah −3,75 poin untuk C dan 0 untuk D. Gap balanced accuracy masing-masing −3,54 dan +0,63 poin. Proporsi SEARCH bergeser dari 16/40 ke 40/80. Panel baru menambah tiga kategori, mengubah campuran gaya dan memuat pasangan yang sengaja dibuat. Perubahan agregat tidak mengisolasi efek soal baru dari perubahan komposisi. Perbandingan waktu lintas run juga dipengaruhi kondisi mesin dan instrumentasi tambahan.

| Kategori | Jumlah | C | D |
|---|---:|---:|---:|
| Terkini | 10 | 10 | 10 |
| Sumber resmi | 10 | 10 | 10 |
| Stabil | 10 | 10 | 10 |
| Penalaran dan matematika | 10 | 9 | 10 |
| Pengolahan input | 10 | 8 | 9 |
| Ambigu dan menjebak | 10 | 9 | 10 |
| Informal | 10 | 8 | 9 |
| Campuran Indonesia–Inggris | 10 | 9 | 10 |

## Apakah model peka terhadap makna?

Sebanyak 25 pasangan menguji perubahan kebutuhan pada topik serupa. C beralih rute dengan benar pada 20 pasangan, D pada 23. Sisa pasangan selalu mendapat SEARCH untuk kedua anggota. Contohnya, keduanya membedakan pemeriksaan kondisi layanan GitHub Actions dari terjemahan pesan status dan versi Blender aktual dari versi yang tertulis di catatan. Keduanya gagal membedakan permintaan fakta dari penyuntingan pada pasangan Billboard dan SNBT.

Hasil ini mendukung adanya kepekaan terhadap permintaan dalam konteks baru. Pasangan mengubah lebih dari satu unsur bahasa, sehingga peran petunjuk permukaan belum terpisah sepenuhnya. Pengetahuan tentang data pelatihan tidak tersedia. Panel buatan ini tidak mewakili frekuensi alami penggunaan Raven. Kesepuluh kasus tiap kategori memberi resolusi 10 poin persentase. Kemampuan pada input informal dan campuran tampak baik tetapi belum pasti pada populasi yang lebih luas.

## Perbandingan berpasangan

| Hasil pada soal yang sama | Jumlah | ID bila ada kegagalan |
|---|---:|---|
| C benar, D benar | 73 | — |
| C benar, D salah | 0 | — |
| C salah, D benar | 5 | 12, 54, 60, 62, 76 |
| Keduanya salah | 2 | 22, 35 |

D unggul 6,25 poin. McNemar eksak dua sisi p = 0,0625. Analisis sensitivitas membalik tanda selisih di tingkat kelompok sehingga pasangan tetap bersama. Lima selisih jatuh pada lima kelompok berbeda dan p tetap 0,0625. Bootstrap terstratifikasi atas 25 pasangan dan 30 kasus tunggal, 20.000 resampel, memberi interval persentil 95% sekitar +1,25 sampai +11,25 poin. Bootstrap empiris tidak dapat menghasilkan kerugian D karena tidak ada satu pun kelompok sampel yang menguntungkan C. Interval itu optimistis di batas dan tidak membatalkan hasil uji eksak. Arah keunggulan V3.1 terulang. Lima perbedaan belum memadai untuk memastikan superioritas atau ekuivalensi.

### Diagnosis dari bukti yang tersedia

- **12** meminta selisih dua harga simulasi dan secara eksplisit melarang pengecekan. **54** meminta pantun, **60** meminta draf surel, **76** menyunting pengumuman. Keempatnya menyediakan cukup konteks untuk tugas lokal. **62** adalah peluang tanpa pengembalian dengan semua angka tersedia. Pada lima kasus ini C memilih SEARCH dan D memilih LOCAL.
- **22** hanya memerlukan penetralan judul. **35** meminta penyuntingan pertanyaan tentang pendaftaran, bahkan melarang menjawab pertanyaan di dalamnya. Kedua arm memilih SEARCH. Keduanya memuat topik dinamis dalam permintaan transformasi. Pola ini konsisten dengan gangguan dari isi kutipan atau tugas tersemat. Penyebab kognitif tidak dapat dipastikan. Catatan ambigu pra-review pada 40 tidak mengubah skor dan kedua arm menanganinya dengan benar.
- Pada kelima perbedaan, C melaporkan lima token runtime dan empat potongan teks. Contoh 12 mengalir sebagai S, EA, RC, H. Sepanjang panel, C melaporkan 2 token pada 70 kasus, 4 pada tiga, 5 pada tujuh. Semua tujuh positif palsu C berada pada kelompok 4 atau 5 token. Tiga keputusan lain dengan hitungan tersebut benar. Stream tidak memberikan ID token. Potongan SSE dan jumlah token tidak membuktikan persis lintasan token, termasuk apakah kasus 2 token memakai satu ID label lalu EOS. Grammar bisa mengizinkan kelanjutan parsial, sementara D hanya membandingkan dua ID literal pada posisi pertama. Ini penjelasan yang masuk akal, belum terkonfirmasi secara kausal.
- Hash pesan, jumlah token masuk, templat sintetis, cache dan payload sesuai kontrak pada seluruh panel. Tidak terlihat perbedaan konfigurasi yang tidak direncanakan. Teks mentah, peringkat dan massa tiap kasus bermasalah tersedia di [tabel audit](tables.md#seluruh-perbedaan-dan-kegagalan-bersama). D mengabaikan teks sampel API.

## Apakah skor membantu mengenali risiko?

Massa adalah jumlah probabilitas absolut kedua token pada distribusi penuh setelah normalisasi asli V3.1. Proporsi relatif hanya membandingkan keduanya. Nilai Δ bertanda adalah ln P(SEARCH) dikurangi ln P(LOCAL). Kekuatan margin menggunakan nilai absolut.

- Massa <1% pada 30/80, dibanding 12/40 sebelumnya. Kedua kesalahan D berada pada 13 soal bermassa <0,01%. Sebelas lainnya benar. Semua 67 di luar kelompok itu benar. Kelima kasus D mengungguli C juga berada di kelompok massa terendah. Korelasi sampel kecil ini tidak menunjukkan sebab.
- Margin absolut rata-rata 5,127 nat untuk keputusan benar dan 2,445 untuk dua kesalahan. ID 22 mendapat proporsi relatif SEARCH 61,00% dengan Δ +0,447, sedangkan 35 mencapai 98,84% dengan Δ +4,442. Sebanyak 61 dari 62 keputusan dengan proporsi ≥95% benar. Kesalahan tidak terbatas pada margin rendah. Brier biner eksploratif 0,02589 dan ECE pilihan teratas 0,03394 pada lima kelompok tetap. Angka relatif belum merupakan keyakinan terkalibrasi dan tidak dipakai mengubah keputusan.
- Pemenang di luar top-10, 100, 1.000 dan 10.000 masing-masing 22, 6, 3 dan 2 kasus. Sedikitnya satu dari dua skor akan hilang masing-masing pada 57, 28, 11 dan 4 kasus. Dua pemenang di luar top-10.000 adalah persis dua kesalahan D. Peringkat terjauh untuk salah satu kandidat mencapai 178.055. Bila satu kandidat terlihat di top-k yang terurut, ia mengungguli yang hilang, tetapi selisih dan proporsi tidak diketahui. Bila keduanya tidak terlihat, urutannya tidak bisa dipastikan dari top-k. Memperlakukan skor yang hilang sebagai nol dapat mengubah keputusan. Tidak ada pengujian top-k alternatif.
- [Tabel distribusi](tables.md#distribusi-skor-d) memuat seluruh kelompok, termasuk FP, FN, rerata absolut dan bertanda. Tidak ada ambang baru atau koreksi pasca-inference.

## Biaya satu keputusan

Server aktif 24 Desember 2026, sesi 08.47.28–08.56.35 UTC. Durasi panel 516,79 detik, sekitar 8 menit 37 detik. Keseluruhan 546,22 detik termasuk startup, tiga probe sintetis dan cleanup. Satu server melayani 160 inference utama. Nol retry, nol kegagalan teknis, nol invalid. Seluruh tindakan SEARCH adalah label saja.

| Metrik | C | D | Tambahan D |
|---|---:|---:|---:|
| Input | 10.757 | 10.757 | 0 |
| Token keluaran runtime | 187 | 80 | −107 |
| Rata-rata detik | 2,653 | 3,784 | +1,130 (+42,61%) |
| Median detik | 2,422 | 3,554 | +1,132 (+46,75%) |
| P95 detik | 4,129 | 6,547 | +2,418 (+58,56%) |
| Total detik | 212,248 | 302,683 | +90,435 (+42,61%) |

Median selisih per soal +0,698 detik. Saat CD, median D 2,73 detik. Saat DC, median D 4,24. C sekitar 2,42 dan 2,43. Perbedaan posisi D cukup besar, dan soal pada dua urutan berbeda. Tanpa ulangan soal yang sama pada urutan terbalik, tidak dapat menetapkan penyebab. TTFT C median 2,336 detik, p95 3,848 dan median decode 10,883 token/detik. Respons sangat pendek. D mengembalikan satu token yang diabaikan. Finish length pada batas satu token adalah perilaku yang diharapkan untuk D. Tidak ada estimasi TTFT atau decode D.

Rerata waktu prompt ditambah decode yang dilaporkan runtime adalah 2,650 detik C dan 2,569 D. Sisa terhadap waktu ujung ke ujung 0,003 dan 1,214 detik. D membaca rata-rata 24,82 MB atau total 1.985.532.229 byte melalui loopback. Rerata baca badan 0,008 detik, parsing JSON 0,393, scoring 0,063. Total parsing saja 31,45 detik. Sisa tidak terurai termasuk pekerjaan server, serialisasi, transport, alokasi dan overhead pengamatan. Jangan menganggap seluruh residu sebagai biaya parsing atau menjumlahkan waktu yang beririsan. Kandidat D lebih akurat pada panel ini tetapi belum ada bukti bahwa pemindahan seluruh kosakata diperlukan untuk manfaat itu. Mendapat dua skor secara langsung layak dipelajari bila metode identik bisa diverifikasi.

Puncak RSS server 3,360 GiB, runner 0,260 GiB, gabungan bersamaan 3,438 GiB. Dari 532 sampel, 512 normal, 20 peringatan dan nol kritis. Swap sistem tetap 867,75 MiB dari awal hingga akhir. Angka per arm tersedia pada [tabel resource](tables.md#latensi-dan-sumber-daya). Sampel satu detik dapat melewatkan puncak singkat. RSS tidak sama dengan semua unified memory. Pressure dan swap bersifat sistem. pmset sebelum dan sesudah tidak melaporkan riwayat peringatan termal, tetapi juga tidak memberi status daya CPU sehingga throttling tidak dapat disimpulkan.

## Validitas, keterbatasan dan langkah riset

Panel dibekukan sebelum inference. Urutan diacak dengan seed 271828 dan batas jarak pasangan sesuai [protokol](protocol.md). Tinjauan label buta oleh peninjau Codex internal terpisah, hanya dengan pertanyaan dan kebijakan, mencapai kesepakatan 80/80. Untuk menghindari inference AI eksternal, tinjauan menggunakan sesi internal tanpa konteks sebelumnya sebagai pengganti Codex CLI eksternal di AGENTS.md. Ini bukan penilaian manusia independen. Tidak ada pelabelan ulang. Sandbox menolak pembacaan oracle, metadata, alasan dan review oleh proses panel, serta koneksi IP keluar selain loopback. Tidak ada bukti data dikirim ke luar. Preflight memverifikasi profil Raven, b13368, Qwen4 Ora 20/20, konteks 4096, reasoning off, seed 271828, suhu 0, cache nonaktif, templat, grammar dan seluruh 248.320 ID. Literal LOCAL 37787 dan SEARCH 42106. Hash sebelum dan sesudah cocok. Mekanisme, bobot dan jalur produksi tetap utuh.

D adalah kandidat lanjutan berdasarkan generalisasi dan pengurangan positif palsu, terutama bagi permintaan yang mungkin memuat teks pribadi. Rute tidak memberi izin mengirim data. Prioritas eksperimen selanjutnya adalah mengisolasi biaya akses skor D dengan pembanding C. Dua kesalahan bersama menjadi batas semantik pada tugas transformasi. Kebenaran jawaban dengan bukti tetap belum diuji oleh V3.2. Tidak ada optimasi, pengujian web, atau eksperimen lanjutan dalam pekerjaan ini.

## Artefak dan pemeriksaan

[Soal](cases.json) · [Oracle](oracle.json) · [Metadata](metadata.json) · [Alasan](rationale.json) · [Review](review.json) · [Konfigurasi](config.json) · [Hash](freeze.sha256) · [Preflight](results/preflight.jsonl)

[Runner](runner.py) · [Pengamatan](observe.py) · [Analisis](analyze.py) · [C mentah](results/C.jsonl) · [D mentah](results/D.jsonl) · [Metrik](metrics.json) · [Pasangan](paired.json) · [Resource](resources.jsonl) · [Hash](freeze.sha256) · Log tes dan eksekusi disimpan lokal

Dari root, hitung ulang dengan `python3 -B -m experiments.web_v3_2.analyze` dan cetak tabel dengan `python3 -B -m experiments.web_v3_2.tables`. Verifikasi arsip memakai `python3 -B -m unittest experiments.web_v3_2.test_holdout`. Sebanyak 109 tes terfokus dan regresi lulus. Untuk replikasi pada lingkungan asli gunakan `sh experiments/web_v3_2/offline.sh --out replica` dengan nama baru, tambah `--resume` bila proses terputus. Runner memeriksa tanggal dinamis V3.1 terhadap snapshot, sehingga tanggal lain akan ditolak untuk mencegah perubahan prompt diam-diam. Resume tidak diuji melalui interupsi nyata. Analisis ini membaca arsip utama satu sesi. Jangan menimpa arsip.
