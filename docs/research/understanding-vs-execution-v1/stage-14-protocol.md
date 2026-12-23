# Tahap 14 — Protokol: suara terbanyak dari beberapa jawaban bebas

**Status: disetujui Aldi untuk maksimum 48 inferensi, dengan syarat Oracle@5, aturan suara, dan klasifikasi kesalahan dibekukan sebelum inferensi.** Baseline mengikuti [Tahap 13](stage-13.md), yang mempertahankan penalaran bebas (R).

## Pertanyaan

1. Apakah suara terbanyak dari lima jawaban R lebih tepat daripada satu jawaban R pada soal yang lebih sulit?
2. Di mana ruang peningkatannya: menghasilkan jawaban benar, atau memilihnya?

Pendekatan ini tidak menambah instruksi atau struktur. Harganya sekitar lima kali inferensi. Suara terbanyak hanya membantu jika jawaban benar lebih sering muncul daripada setiap jawaban salah. Jika model berulang kali membuat kesalahan yang sama, suara terbanyak ikut salah.

## Kondisi

Semua metrik memakai prompt R yang sama dan berasal dari 48 inferensi yang sama.

| Metrik | Definisi | Inferensi per soal |
|---|---|---:|
| **G0** | Satu jawaban, suhu 0. Baseline R saat ini | 1 |
| **S** | Rata-rata ketepatan lima sampel tunggal, dalam satuan soal (jumlah sampel benar dibagi lima) | 5, dipakai bersama |
| **V5** | Suara terbanyak dari kelima sampel itu | 5, dipakai bersama |
| **Oracle@5** | Soal yang dijawab benar oleh minimal satu dari kelima sampel | 5, dipakai bersama |

- **V5 terhadap S** mengukur pengaruh pemungutan suara pada distribusi yang sama.
- **V5 terhadap G0** mengukur manfaat praktis terhadap pilihan saat ini.
- **Oracle@5 terhadap V5** mengukur ruang yang hilang saat memilih jawaban. Oracle@5 bukan kemampuan sistem, karena memakai kunci.
- **S terhadap G0** menunjukkan pengaruh mengganti seluruh konfigurasi decoding, bukan suhu saja.

V3, yaitu rata-rata semua kombinasi tiga dari lima sampel, dilaporkan sebagai eksplorasi tanpa inferensi tambahan.

### Prompt

Sama dengan kondisi R pada Tahap 13, diikuti satu baris kosong dan soal.

```text
Solve the following problem. Reason freely, using as much space as you need, before you give the final result.

Finish with the final answer alone on the last line, in this form:
ANSWER: your final answer
```

## Soal

Delapan soal baru dari delapan jenis masalah, empat berbahasa Indonesia dan empat berbahasa Inggris. Semua jawaban berupa satu bilangan. Teks dan kunci ada di [tasks.py](stage-14/tasks.py). Setiap kunci dihitung dengan dua cara.

| Soal | Jenis | Kunci |
|---|---|---:|
| L1 | Status stok dengan dampak berpasangan | 234 |
| L2 | Penjadwalan satu mesin dengan aturan prioritas | 240 |
| L3 | Tarif bertingkat dengan pengecualian | 159200 |
| L4 | Irisan tiga himpunan, lalu perubahan | 57 |
| L5 | Urutan berdasarkan petunjuk | 6 |
| L6 | Koreksi catatan yang salah | 693 |
| L7 | Biaya terendah dengan stok terbatas | 1841 |
| L8 | Dua siklus kerja dan satu masa cuti | 20 |

Jenisnya sengaja beragam. Tahap 11–13 berpusat pada pelacakan perubahan status, dan setengah soal Tahap 13 diselesaikan semua kondisi.

## Pelaksanaan

- Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, maksimum 4.096 token.
- **G0:** suhu 0, seed 271828.
- **Sampel:** suhu 0,7, top_p 0,8, top_k 20, seed 271829–271833. Nilai ini mengikuti rekomendasi kartu model Qwen3.5-4B untuk tugas umum tanpa thinking. `presence_penalty` 1,5 dari rekomendasi yang sama tidak dipakai, karena menghukum pengulangan angka dan menjadi faktor tambahan.
- **Urutan:** delapan G0 lebih dulu, lalu lima putaran yang masing-masing memuat semua soal.
- **Penghentian dini:** jika G0 benar ≥ 7/8, eksperimen berhenti setelah 8 inferensi, karena keunggulan dua soal tidak mungkin tercapai. Hasilnya dilaporkan sebagai **tidak diuji**, bukan negatif. Skor G0 yang rendah tidak menghentikan eksperimen. Tidak ada soal yang dibuang atau diganti berdasarkan hasil.
- Tidak ada pengulangan atau pemanasan. Protokol, soal, kunci, dan evaluator diberi hash sebelum inferensi.

Perkiraan waktu sekitar 25 menit, berdasarkan rata-rata 29 detik per jawaban R pada Tahap 13.

## Penilaian

- **Jawaban.** Diambil dari baris `ANSWER:` terakhir, juga jika respons kemudian terpotong.
- **Normalisasi.** Teks jawaban harus memuat tepat satu bilangan. Mata uang, satuan, Markdown, dan pemisah ribuan diabaikan, dan `57,0` sama dengan `57`. Pemisah yang diikuti tepat tiga angka dibaca sebagai pemisah ribuan. Nilai dalam satuan lain dari yang diminta tidak dikonversi.
- **Tidak valid.** Tanpa baris jawaban, tanpa bilangan, atau dengan lebih dari satu bilangan dinilai salah dan abstain. Respons terpotong tanpa jawaban juga abstain. Penalarannya tidak dipakai untuk menebak jawaban.
- **Suara.** Nilai yang paling sering muncul dipilih. Jika seri, termasuk 2–2–1 dan 1–1–1–1–1, dipilih nilai seri yang muncul lebih dulu menurut urutan seed. Jika semua sampel abstain, V5 salah. Sebagai pembanding sekunder dilaporkan ketepatan harapan jika seri diundi.
- **Asal keunggulan.** Jumlah abstain, seri, dan kemenangan dengan satu suara dilaporkan. Keunggulan yang hanya berasal dari jawaban yang tidak selesai dibedakan dari keunggulan atas jawaban yang salah.
- **Perbandingan berpasangan.** Soal yang dimenangkan dan dikalahkan V5 terhadap G0 dilaporkan satu per satu.
- **Keragaman kesalahan.** Untuk setiap soal dicatat jumlah sampel benar, jumlah nilai berbeda, dan suara untuk jawaban salah terbanyak.
- **Oracle@5 yang didukung prosedur.** Setiap jawaban benar diperiksa manual. Oracle@5 dilaporkan juga tanpa jawaban yang benar karena kebetulan. Ini terutama penting untuk L5, karena jawabannya hanya 1–7.
- **Biaya.** Token dan waktu V5 adalah jumlah kelima sampel. Cache prompt dapat mempercepat sampel berikutnya, sehingga latensi hanya pengamatan.
- **Validitas sampling.** Jumlah teks berbeda dilaporkan per soal. Jika kelima sampel identik kata per kata pada semua soal, sampling tidak berfungsi dan hasilnya tidak sah. Teks yang berbeda belum membuktikan bahwa top_p dan top_k diterapkan, sehingga batasan ini tetap dicatat.

### Klasifikasi kesalahan

Setiap jawaban salah, termasuk G0, diberi satu label menurut **kesalahan pertama yang memengaruhi jawaban akhir**.

| Label | Definisi |
|---|---|
| **I · Interpretasi** | Fakta, aturan, atau besaran yang ditanyakan dibaca berbeda dari teks |
| **P · Prosedur** | Isi soal dibaca benar, tetapi langkah atau kemungkinan yang diperlukan salah, terlewat, atau dihitung dua kali |
| **A · Aritmetika** | Langkahnya benar, tetapi hasil hitungnya salah |
| **T · Tidak selesai** | Tidak ada jawaban valid, dan tidak ada kesalahan lain yang ditemukan sebelumnya |
| **X · Tidak jelas** | Tidak dapat ditentukan dari teks |

Dua respons dianggap memiliki **kesalahan yang sama** jika kesalahan pertamanya terjadi pada langkah soal yang sama dengan cara yang sama, bukan hanya karena nilai akhirnya sama. Untuk soal yang gagal pada semua sampel, prosedurnya dibandingkan satu per satu.

Claude dan Astra memberi label secara terpisah. Tingkat kesepakatan dan setiap perbedaan dilaporkan. Label ini menjelaskan letak kesalahan, bukan membuktikan penyebabnya. Kesalahan yang berulang dapat berasal dari pemahaman, aritmetika, bias terhadap pola tertentu, atau sampling yang kurang beragam.

## Keputusan yang ditetapkan sebelumnya

Aturan dibaca dari atas ke bawah. Hasil pertama yang terpenuhi menentukan arah utama. Selisih dihitung dalam satuan soal.

| Urutan | Hasil | Arah penelitian |
|---:|---|---|
| 1 | V5 − G0 ≥ 2 **dan** V5 − S ≥ 1 | Replikasi, lalu sampling adaptif dan penghentian dini |
| 2 | Oracle@5 − nilai tertinggi dari V5 dan G0 ≥ 2 | Verifikasi dan pemilihan kandidat |
| 3 | Lainnya | Representasi masalah dan kemampuan penalaran. R dipertahankan |

- Jika aturan 1 terpenuhi dan selisih pada aturan 2 juga ≥ 2, keduanya dilaporkan.
- Aturan 2 memakai Oracle@5 yang didukung prosedur.
- Jika S − G0 ≥ 1, pengaruh konfigurasi decoding dicatat sebagai pertanyaan sekunder.

Ambang ini adalah kriteria pilot. Delapan soal tidak cukup untuk menyimpulkan keunggulan statistik.

Jumlah soal gagal dengan jawaban salah yang sama pada ≥ 3 suara dilaporkan sebagai petunjuk kesalahan berulang. Ini statistik deskriptif, bukan bukti kegagalan pemahaman, dan tidak berlaku jika V5 tidak gagal.

Tidak ada hasil yang langsung membenarkan perubahan produksi.

### Kepekaan desain

[Simulasi](stage-14/simulate.py) dengan 8 soal dan 5 sampel menunjukkan peluang memenuhi aturan 1 sekitar 41–60% jika kesalahan model beragam, dan 7–19% jika kesalahannya cenderung sama. Asumsinya adalah ketepatan rata-rata 55–70 persen dengan variasi antar soal, dan penghentian dini tidak ikut disimulasikan. Eksperimen ini hanya dapat menemukan pengaruh besar, dan hasil negatif bukan bukti bahwa pemungutan suara tidak berguna. Tiga sampel per soal lebih murah (32 inferensi), tetapi peluangnya turun menjadi 19–27% pada kesalahan yang beragam.

## Batasan yang diketahui

- Tingkat kesulitan belum diuji.
- Satu soal per jenis tidak cukup untuk menyimpulkan per jenis.
- G0 hanya satu keluaran, sehingga selisihnya terhadap V5 dapat berubah karena kebetulan. Syarat V5 − S mengurangi risiko itu.
- Kapitsa mengenali parameter sampling, tetapi pengaruhnya melalui API belum diuji karena memerlukan inferensi. Hasil sampel dengan MTP mungkin tidak dapat diulang persis.
- Soal dan evaluator ditulis Claude.

## Tinjauan desain

GPT-6.3 Astra Medium meninjau draf ini satu kali secara read-only, dengan putusan **siap setelah perbaikan**. Ia menyelesaikan kedelapan soal dari teksnya dan memperoleh kunci yang sama.

| Tingkat | Temuan | Tindak lanjut |
|---|---|---|
| Tinggi | Penghentian pada G0 ≤ 1/8 membuang kondisi dengan ruang kenaikan terbesar, sedangkan G0 = 7/8 sudah membuat syarat utama mustahil | Berhenti hanya pada G0 ≥ 7/8, dilaporkan sebagai tidak diuji |
| Sedang | Interpretasi baris kedua tabel keputusan salah | Diganti |
| Sedang | Abstain dan seri dapat menjadi sumber keunggulan | Aturan dilengkapi dan jumlahnya dilaporkan |
| Sedang | Klaim kesalahan berulang terlalu kuat | Menjadi statistik deskriptif |
| Sedang | S–G0 bukan pengaruh suhu saja, dan pemeriksaan sampling lemah | Klaim dipersempit dan batasan dicatat |
| Rendah | Kalimat kiriman pada L1 ambigu | Diperjelas |
| Rendah | Asumsi simulasi tidak terdokumentasi | Skrip disimpan |

Astra menilai 48 inferensi layak. Aldi kemudian meninjau desain ini dan meminta Oracle@5 sebagai metrik utama, aturan suara yang lengkap, dan klasifikasi kesalahan yang dibekukan. Ketiganya ditambahkan sebelum inferensi, bersama tabel keputusan yang baru. Versi akhir ini belum ditinjau ulang oleh Astra. Runner dan evaluator ada di [experiment.py](stage-14/experiment.py).
