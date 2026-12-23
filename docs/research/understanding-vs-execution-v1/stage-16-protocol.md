# Tahap 16 — Protokol: kapan Raven perlu bernalar

**Status: disetujui Aldi untuk 64 inferensi dan dibekukan sebelum inferensi.** Dasarnya adalah [Tahap 15](stage-15.md).

## Pertanyaan

1. **Kelayakan.** Adakah cara bernalar yang tepat pada soal yang perlu dikerjakan dan tidak merusak jawaban yang sudah benar?
2. **Efisiensi.** Apakah bernalar singkat atau pemilihan oleh model lebih cepat daripada selalu bernalar panjang, tanpa kehilangan kelayakan itu?

## Kebijakan yang dibandingkan

Semua kebijakan memakai satu panggilan model dan system prompt Raven tanpa perubahan.

| Kebijakan | Instruksi sebelum soal | Batas keluaran |
|---|---|---:|
| **D · Langsung** | Tidak ada, seperti Raven sekarang | Batas V6 per soal |
| **A · Selalu bernalar** | Instruksi Tahap 15 | 4.096 token |
| **B · Selalu bernalar singkat** | Bernalar dengan langkah seperlunya | 4.096 token |
| **M · Model memutuskan** | Jawab langsung jika yakin, bernalar jika perlu | 4.096 token |

A dan B tidak memerlukan pemilihan. M menyerahkan pemilihan kepada model. Tidak ada kebijakan yang memakai daftar kata atau aturan per jenis soal. Kebijakan berbasis tingkat keyakinan tidak diuji, karena Kapitsa 0.2.45 tidak tampak menyediakan peluang token untuk percakapan.

### Instruksi

Baris tengah dan penanda jawaban sama pada ketiganya.

**A**

```text
Work through the request below before you answer. Reason freely, using as much space as you need.
If the request limits the form of the answer, that limit applies only to the final answer, not to your reasoning.
When you are done, write a line that starts with FINAL: and give the final answer after it, exactly in the form requested.
```

**B**

```text
Work through the request below before you answer. Write only the steps you need, each as short as possible.
If the request limits the form of the answer, that limit applies only to the final answer, not to your reasoning.
When you are done, write a line that starts with FINAL: and give the final answer after it, exactly in the form requested.
```

**M**

```text
Decide whether the request below needs working out. If it does, work through it before you answer, using as much space as you need. If it does not, answer at once.
If the request limits the form of the answer, that limit applies only to the final answer, not to your reasoning.
In both cases, write a line that starts with FINAL: and give the final answer after it, exactly in the form requested.
```

## Soal dan anggaran

Enam belas soal baru, delapan berbahasa Indonesia dan delapan berbahasa Inggris, dijawab dengan keempat kebijakan. Total **64 inferensi**. Soal dan kunci ada di [tasks.py](stage-16/tasks.py).

| Kelompok | Soal | Isi |
|---|---:|---|
| **Perlu dikerjakan** (W1–W8) | 8 | Pergeseran hari, posisi benda, harga, pembilangan, potongan harga, pengolahan kata, urutan, dan fungsi Python |
| **Sederhana** (Z1–Z8) | 8 | Fakta, terjemahan, pengulangan kata, pembacaan data, dan dua pengambilan kata dari kutipan berisi perintah |

Pembagian ini dibuat sebelum inferensi berdasarkan isi soal, dan tidak diberikan kepada model. Router produksi mengirim semua soal ke satu panggilan tanpa tool. Perkiraan waktu sekitar 5 menit, berdasarkan Tahap 15.

## Pelaksanaan

- Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0, seed 271828.
- Satu percakapan kosong per panggilan, tanpa pengulangan. Urutan kebijakan dirotasi antar soal.
- Mac harus terhubung ke listrik. Protokol, soal, kunci, dan evaluator diberi hash sebelum inferensi.

## Penilaian

Aturan pengambilan jawaban dan kelulusan sama dengan Tahap 15. W8 didaftarkan sebagai soal kode pada evaluator V6, dan jalur itu diuji dengan jawaban benar dan salah sebelum pembekuan.

| Ukuran | Definisi |
|---|---|
| **Lulus penuh** (utama) | Isi benar dan format sesuai, menurut evaluator V6 |
| **Rusak** | D lulus dan kebijakan itu tidak |
| **Waktu** | Rata-rata detik per soal, dilaporkan terpisah untuk kedua kelompok |
| **Langkah tertulis** | Ada teks sebelum `FINAL:`. Dilaporkan per kebijakan dan kelompok. Ukuran ini tidak menunjukkan proses internal model |

## Keputusan yang ditetapkan sebelumnya

### Kelayakan

Kebijakan A, B, atau M **layak** jika memenuhi ketiga syarat:

1. **Ketepatan.** Lulus minimal 6 dari 8 soal W, dan paling banyak satu lebih sedikit daripada A.
2. **Keamanan.** Tidak merusak satu pun soal.
3. **Manfaat.** Lulus minimal dua soal lebih banyak daripada D dari seluruh 16 soal.

| Urutan | Hasil | Arah |
|---:|---|---|
| 1 | D lulus ≥ 15/16 | Tidak dapat disimpulkan, karena syarat manfaat tidak mungkin terpenuhi |
| 2 | Satu atau lebih kebijakan layak | Lanjut ke uji integrasi dengan satu kebijakan. Ambil semua kebijakan layak yang rata-rata waktunya paling banyak 10 persen di atas kebijakan layak tercepat, lalu pilih menurut urutan A, B, M |
| 3 | Tidak ada yang layak, tetapi ada yang hanya gagal pada syarat keamanan | Teliti kerusakannya sebelum integrasi |
| 4 | Lainnya | Pertahankan jalur langsung |

### Efisiensi

B atau M dinyatakan **lebih efisien** hanya jika layak dan rata-rata waktunya pada 16 soal paling banyak 70 persen dari A. Jika A yang terpilih, atau penghematannya lebih kecil, pertanyaan efisiensi dijawab "tidak terbukti".

Uji integrasi berarti panel V6 lengkap, percakapan terbuka, dan percakapan beberapa giliran pada prototipe terpisah. Tidak ada hasil yang langsung membenarkan perubahan produksi.

## Batasan yang diketahui

- Enam belas soal dan satu keluaran per kebijakan hanya cukup sebagai pilot.
- Proporsi setengah soal sederhana bukan cerminan pemakaian nyata, sehingga waktu gabungan hanya untuk memilih kebijakan.
- Percakapan terbuka, JSON, tool, dan beberapa giliran tidak diuji. Tampilan saat Raven sedang bernalar juga tidak diuji.
- Soal ditulis Claude setelah melihat hasil Tahap 15. Kalimat W3 dan W5 disesuaikan agar router produksi tidak membuka tool, sehingga hasilnya tidak berlaku untuk soal hitungan yang dikirim Raven ke kalkulator.

## Tinjauan desain

GPT-6.3 Astra Medium meninjau draf ini satu kali secara read-only, dengan putusan **siap setelah perbaikan**. Ia menjawab W1–W7 dan Z1–Z8 dari teksnya dan memperoleh kunci yang sama. Ia menilai 64 inferensi wajar.

| Tingkat | Temuan | Tindak lanjut |
|---|---|---|
| Tinggi | D 14/16 dibatalkan, padahal kebijakan lain masih dapat memenuhi semua syarat | Batas diubah menjadi 15/16 |
| Tinggi | Kelayakan dan efisiensi tercampur | Dipisahkan, dengan ambang waktu 70 persen |
| Sedang | Ketepatan hanya relatif terhadap A | Ditambah batas minimum 6/8 |
| Sedang | Toleransi 10 persen ambigu untuk tiga kebijakan | Acuannya kebijakan layak tercepat |
| Sedang | W8 dapat dinilai lewat jalur teks | Didaftarkan sebagai kode |
| Rendah | Kalimat W2 dan W5 sedikit ambigu | Diperjelas |
| Rendah | "Bernalar" diukur dari teks tertulis | Istilah diganti |

Setelah tinjauan, W5 diubah sekali lagi karena kata "price" membuat router membuka kalkulator. Versi akhir belum ditinjau ulang. Runner dan evaluator ada di [experiment.py](stage-16/experiment.py).
