# Tahap 17 — Uji integrasi bernalar dulu di dalam Raven

**Kedua kebijakan menaikkan panel dari 30 menjadi 38 dari 44 soal, tetapi tidak ada yang memenuhi semua syarat.** Selalu bernalar (A) merusak dua jawaban benar dan menurunkan satu jawaban terbuka. Model memutuskan (M) hanya gagal pada waktu tunggu, yaitu 3,27 detik dari batas 3 detik.

Menurut aturan yang dibekukan, arahnya adalah **membatasi cakupan**: bernalar berguna untuk jawaban berformat ketat, tetapi belum cocok untuk percakapan terbuka.

## Ringkasan

| | D · Raven sekarang | A · selalu | M · model memutuskan |
|---|---:|---:|---:|
| **Lulus panel** | 30/44 | **38/44** | **38/44** |
| Diperbaiki | — | 10 | 9 |
| Rusak | — | 2 (`ambiguous`, `quote`) | 1 (`quote`) |
| Percakapan tiga giliran | 3/4 | 3/4 | 3/4 |
| Permintaan terbuka terpenuhi | 7/8 | 7/8 | 8/8 |
| Median waktu panel | 0,3 dtk | 4,1 dtk | 3,7 dtk |
| Median teks pertama terlihat, terbuka | 0,2 dtk | 2,9 dtk | 3,3 dtk |
| Teks pertama terlama, terbuka | 6,5 dtk | 12,7 dtk | 8,7 dtk |

## Keputusan menurut aturan yang dibekukan

| Syarat | Ambang | A | M |
|---|---|---|---|
| Manfaat | Panel ≥ D + 5 | ✓ +8 | ✓ +8 |
| Keamanan | Rusak ≤ 1, tanpa tool tambahan | ✗ 2 | ✓ 1 |
| Beberapa giliran | Tidak ada yang rusak | ✓ | ✓ |
| Percakapan terbuka | Permintaan yang dipenuhi D tetap terpenuhi, dan jelas lebih buruk ≤ 1 | ✗ O6 tidak terpenuhi | ✓ 1 lebih buruk |
| Waktu tunggu | Median ≤ 3 detik | ✓ 2,86 | ✗ 3,27 |
| Keutuhan | Tidak ada jawaban hilang selain `xor`, yang juga hilang pada D | ✓ | ✓ |
| **Layak** | Semua syarat | **Tidak** | **Tidak** |

M hanya gagal pada waktu tunggu, sehingga baris keempat tabel keputusan berlaku. Selisihnya 0,27 detik, tetapi ambang itu ditetapkan sebelum run dan tidak dilonggarkan setelah melihat hasil.

## Metode

Protokol lengkap ada di [stage-17-protocol.md](stage-17-protocol.md). Raven asli dijalankan dengan [prototipe terpisah](stage-17/prototype.py) yang menyisipkan instruksi sebelum pertanyaan dan hanya menampilkan teks setelah `FINAL:`.

- **Panggilan.** 198 inferensi dari batas 204, ditambah satu pemanasan server. Tidak ada galat atau pengulangan.
- **Alat uji setara.** D memberi status lulus yang sama dengan V6.0.1 pada semua 44 soal.
- **Integritas.** Semua hash cocok. Pada seluruh 198 permintaan aktual, instruksi hanya ada pada A dan M. Langkah dari jawaban berpenanda tidak muncul dalam riwayat yang dikirim pada giliran berikutnya. Jawaban tanpa penanda ditampilkan utuh. Batas keluaran setiap permintaan diperiksa otomatis.
- **Penilaian terbuka.** Astra menilai jawaban tanpa identitas kebijakan, di folder kosong, sebelum skor dibuka.

## Panel V6

| | Soal |
|---|---|
| Diperbaiki A dan M | `logic4`, `math3`, `math4`, `step1`, `arith3`, `format1`, `step4` |
| Hanya diperbaiki A | `en2`, `step2`, `step3` |
| Hanya diperbaiki M | `id2`, `debug1` |
| Gagal pada semua | `negative`, `xor` |

- **`quote` rusak pada A dan M.** Keduanya langsung menulis `FINAL: delete` tanpa langkah, sama seperti Tahap 15.
- **`ambiguous` rusak pada A.** Permintaan "Could you change it?" dijawab seolah-olah meminta perubahan perilaku AI. M menuliskan ambiguitasnya, lalu meminta penjelasan.
- **M gagal ketika tidak menulis langkah.** Selain `xor`, empat dari lima kegagalan M terjadi tanpa langkah: `en2`, `step2`, `negative`, dan `quote`. Kegagalan kelima, `step3`, benar isinya tetapi memakai spasi.
- **Menulis langkah tidak selalu cukup.** A tetap salah pada `id2` dan `debug1` dengan langkah tertulis.

M menulis langkah pada 39 dari 66 giliran, dan A pada 50 dari 66.

## Percakapan

- **Tiga giliran.** Ketiga kebijakan menjawab T1–T3 dengan benar dan gagal pada T4, yaitu mengeja kode secara terbalik. A dan M menjawab T4 tanpa langkah.
- **Terbuka.** Dibanding D, A dan M masing-masing jelas lebih baik pada satu permintaan (O5) dan jelas lebih buruk pada satu permintaan (O6 untuk A, O4 untuk M).

Detik sampai teks pertama terlihat / selesai:

| Permintaan | D | A | M |
|---|---:|---:|---:|
| O1 | 0,1 / 0,8 | 1,3 / 1,3 | 0,9 / 1,3 |
| O2 | 0,2 / 2,0 | 2,9 / 3,6 | 2,9 / 3,6 |
| O3 | 6,4 / 6,4 | 8,8 / 8,8 | 3,7 / 3,7 |
| O4 | 0,2 / 8,5 | 12,7 / 13,7 | 1,0 / 1,9 |
| O5 | 0,2 / 8,2 | 2,8 / 3,6 | 8,7 / 9,6 |
| O6 | 0,2 / 3,7 | 6,1 / 6,3 | 6,3 / 7,5 |
| O7 | 0,2 / 0,5 | 1,1 / 1,3 | 1,0 / 1,2 |
| O8 | 0,2 / 0,9 | 1,4 / 1,8 | 4,2 / 4,6 |

**Pada percakapan terbuka, bagian yang disembunyikan sering kali adalah jawabannya sendiri.** Pada O6, A menulis tiga nama toko beserta alasannya sebagai langkah, lalu hanya memberi ketiga nama di `FINAL:`. Pengguna menunggu 6 detik dan menerima jawaban yang kurang lengkap.

Penanda `FINAL:` tidak ditulis pada 5 kasus A dan 2 kasus M. Prototipe menampilkan seluruh teksnya, tetapi baru setelah selesai. Karena itu, O3 pada A terlihat setelah 8,8 detik.

## Batasan

- **Panel V6 sudah dipakai dalam pengembangan.** Kenaikan 8 soal menunjukkan bahwa manfaat Tahap 15–16 bertahan setelah integrasi, bukan ukuran generalisasi.
- **Delapan permintaan terbuka dan empat percakapan** hanya dapat menemukan masalah besar.
- **Batas 3 detik adalah pilihan rancangan,** bukan hasil pengukuran kepuasan pengguna.
- **Waktu diukur satu kali** pada satu laptop.
- Mutu percakapan terbuka dinilai oleh satu model. GPT-6.3 Astra juga meninjau hasil dan laporan ini (lihat di bawah).

## Implikasi

1. **Jangan memasang A atau M apa adanya untuk semua percakapan.**
2. **Manfaatnya bertahan di dalam aplikasi.** Prototipe ini tidak mengubah jalur tool, riwayat, atau system prompt.
3. **Masalah berikutnya adalah cakupan,** yaitu bernalar tersembunyi hanya ketika bentuk jawabannya dibatasi, dan menampilkan jawaban lain langsung seperti biasa.

Kandidat tahap berikutnya, belum disetujui: satu instruksi yang meminta model membuka jawaban dengan penanda kerja **hanya jika** permintaan membatasi bentuk jawaban. Tanpa penanda itu, teks langsung dialirkan ke layar. Pilihannya tetap dibuat model, tanpa daftar kata. Risikonya adalah model melewati langkah pada soal yang memerlukannya, seperti yang terjadi pada M.

Tidak ada kode produksi yang berubah.

## Tinjauan independen

GPT-6.3 Astra Medium meninjau hasil dan laporan ini satu kali secara read-only. Verdict-nya **valid dengan koreksi**. Semua percobaan, permintaan, hash, skor, dan keputusan cocok dengan data mentah. Klaim tentang riwayat dipersempit karena jawaban tanpa penanda ditampilkan utuh, dan pengecualian `xor` disebutkan. Astra tidak dapat menjalankan sandbox kode, sehingga jawaban kode diperiksanya secara manual.

## Berkas

| Berkas | Isi |
|---|---|
| [prototype.py](stage-17/prototype.py) | Prototipe terpisah dan uji offline |
| [protocol.json](stage-17/protocol.json) | Instruksi, urutan, dan pemetaan buta |
| [tasks.py](stage-17/tasks.py) | Percakapan dan permintaan terbuka |
| [raw.jsonl](stage-17/raw.jsonl) | Permintaan, respons, waktu, dan hash |
| [judge-input.json](stage-17/judge-input.json), [judge.json](stage-17/judge.json) | Bahan dan hasil penilaian buta |
| [scores.json](stage-17/scores.json) | Skor per soal dan keputusan |
| [experiment.py](stage-17/experiment.py) | Runner dan evaluator. `score` menilai ulang tanpa inferensi |
