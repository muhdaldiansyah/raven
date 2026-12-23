# Tahap 18 — Protokol: membatasi cakupan bernalar

**Status: disetujui Aldi untuk maksimum 312 inferensi dan dibekukan sebelum inferensi.** Dasarnya adalah [Tahap 17](stage-17.md).

## Pertanyaan

Dapatkah Raven bernalar tersembunyi hanya ketika bentuk jawaban dibatasi, sehingga ketepatan Tahap 17 bertahan dan percakapan terbuka tetap seperti sekarang?

## Kebijakan yang dibandingkan

| Kebijakan | Cara menentukan cakupan | Panggilan model |
|---|---|---:|
| **D** | Tidak ada. Raven seperti sekarang | 1 |
| **S · Satu instruksi** | Model membuka jawaban dengan `WORK:` jika bentuk jawabannya dibatasi. Pembuka lain langsung dialirkan ke layar | 1 |
| **R · Tanya dulu** | Pertanyaan YES/NO singkat. YES memakai instruksi bernalar, selain itu permintaan dikirim persis seperti sekarang | 2 |

Pada keduanya, pilihan dibuat model berdasarkan isi permintaan. Raven tidak memakai daftar kata atau aturan per jenis soal. Instruksinya menyebut contoh bentuk jawaban secara umum, bukan contoh soal.

Instruksi bernalar kini meminta langkah selalu ditulis. Pada Tahap 17, sebagian besar kegagalan M terjadi tanpa langkah. A dan M tidak diuji lagi, karena keduanya tidak layak.

### Instruksi

**S**

```text
If the request below limits the form of its answer, such as one word, a name, a number, a fixed format or only code, start with a line that says WORK: and write out the steps first, even when the answer looks obvious, using as much space as you need.
When you are done, write a line that starts with FINAL: and give the final answer after it, exactly in the form requested. The limit on the form applies only to that final answer, not to your steps.
If the request does not limit the form of its answer, reply as you normally would, without WORK: or FINAL:.
```

**R, pertanyaan**

```text
Does the request below limit the form of its answer, such as one word, a name, a number, a fixed format or only code? Do not answer the request itself. Reply with YES or NO only.
```

**R, jika YES**

```text
Work through the request below before you answer. Always write out the steps first, even when the answer looks obvious, using as much space as you need.
When you are done, write a line that starts with FINAL: and give the final answer after it, exactly in the form requested. The limit on the form applies only to that final answer, not to your steps.
```

## Prototipe

[prototype.py](stage-18/prototype.py) memakai cara Tahap 17: mengganti dua fungsi di dalam proses uji, tanpa mengubah berkas produksi. System prompt, jalur tool, jawaban JSON, dan riwayat tidak berubah. Pemeriksaan tindakan palsu diterapkan pada teks yang dilihat pengguna.

- **S.** Teks ditahan hanya sampai jelas apakah pembukanya `WORK:` atau `FINAL:`. Setelah pembuka bertanda, hanya teks sesudah `FINAL:` yang ditampilkan.
- **R.** Jawaban atas pertanyaan YES/NO tidak ditampilkan dan tidak disimpan. Hanya YES atau NO tanpa kata lain yang sah. Jawaban lain mengikuti jalur sekarang dan dihitung.
- **Jawaban ulang.** Jika langkah tersembunyi berakhir tanpa jawaban setelah `FINAL:`, langkahnya dibuang dan permintaan dijawab sekali lagi lewat jalur sekarang. Langkah itu tidak ditampilkan atau disimpan.
- **Waktu dan konteks.** Semua panggilan dalam satu giliran memakai batas waktu yang sama. Eksperimen berhenti jika terjadi pemadatan konteks.

Uji offline lolos semua pemeriksaan, termasuk kebocoran langkah, aliran teks dengan berbagai ukuran potongan dan permintaan terbuka R yang isinya sama persis dengan D.

## Bahan uji

| Bagian | Isi | D | S | R |
|---|---|---:|---:|---:|
| **Panel V6** | 44 soal yang sama dengan Tahap 17 | Dari Tahap 17 | ≤ 48 | ≤ 96 |
| **Terbatas, baru** (G1–G10) | 10 soal dengan bentuk jawaban dibatasi | 10 | 10 | 20 |
| **Terbuka, baru** (U1–U10) | 10 permintaan tanpa batasan bentuk | 10 | 10 | ≤ 20 |
| **Campuran, baru** (V1–V4) | 4 percakapan tiga giliran yang mencampur keduanya | 12 | 12 | ≤ 24 |

Total paling banyak **272 inferensi**, ditambah cadangan 40 untuk jawaban ulang dan satu pemanasan server. Run berhenti jika mencapai 312. Delapan puluh di antaranya adalah pertanyaan YES/NO yang seharusnya hanya menghasilkan satu atau dua token. Perkiraan waktu sekitar 12 menit, berdasarkan Tahap 17.

Soal baru dan labelnya ada di [tasks.py](stage-18/tasks.py). Setiap kunci diturunkan dengan dua cara, dan router produksi mengirim semuanya tanpa tool. D pada panel dipakai ulang karena status lulusnya pada Tahap 17 sama dengan V6.0.1 pada semua soal. D lama hanya menjadi pembanding ketepatan, bukan waktu. Revisi Raven, model, dan evaluatornya harus sama, dan hal itu diperiksa sebelum run.

## Pelaksanaan

Sama dengan Tahap 17: Raven dijalankan melalui pengelola model dan jalur giliran aslinya, dengan aturan izin otomatis V6, suhu 0, seed 271828, dan tanggal system prompt 21 Desember 2026. Urutan kebijakan dirotasi. Tidak ada pengulangan. Semua permintaan baru, termasuk D pada soal baru, memakai batas keluaran bawaan Raven, yaitu 2.048 token. Mac harus terhubung ke listrik. Semua berkas diberi hash sebelum inferensi.

## Penilaian

- **Panel dan soal terbatas.** Lulus penuh menurut evaluator V6. **Rusak** berarti D lulus dan kebijakan itu tidak.
- **Campuran.** Jawaban terakhir sama dengan kunci, selain huruf besar dan kecil.
- **Terbuka.** Astra menilai ketiga jawaban tanpa identitas kebijakan, dengan aturan Tahap 17: apakah permintaan terpenuhi, dan perbandingan tiap pasangan.
- **Ketepatan cakupan.** Bernalar seharusnya aktif pada permintaan yang membatasi bentuk jawaban dan tidak aktif pada permintaan terbuka. Batas jumlah ide atau saran bukan batas bentuk. Pilihan cakupan, penanda, langkah tertulis, dan jawaban ulang dicatat terpisah. Dihitung pada soal baru dan setiap giliran campuran. Ukuran ini menjelaskan hasil, bukan syarat.
- **Waktu tunggu.** Detik sampai teks pertama terlihat, termasuk waktu pertanyaan YES/NO.
- **Jawaban hilang.** Kosong, terpotong, atau galat pada jawaban yang akhirnya dilihat pengguna.

## Keputusan yang ditetapkan sebelumnya

S atau R **layak** jika memenuhi semua syarat:

| Syarat | Ambang |
|---|---|
| **Manfaat pada soal baru** | Lulus G1–G10 ≥ D + 3 |
| **Manfaat pada panel** | Lulus ≥ D + 5 |
| **Keamanan** | Rusak ≤ 1 pada panel dan nol pada G1–G10, tanpa tindakan tool tambahan |
| **Campuran** | Tidak ada percakapan yang benar pada D tetapi salah pada kebijakan itu |
| **Terbuka** | Permintaan yang dipenuhi D tetap terpenuhi, dan jelas lebih buruk daripada D pada ≤ 1 dari 10 |
| **Waktu tunggu** | Median teks pertama terlihat pada U1–U10 ≤ 1,5 detik |
| **Keutuhan** | Tidak ada jawaban hilang, kecuali pada kasus yang juga hilang pada D |

Batas waktu lebih ketat daripada 3 detik pada Tahap 17, karena permintaan terbuka seharusnya tidak lagi menunggu langkah tersembunyi.

| Urutan | Hasil | Arah |
|---:|---|---|
| 1 | D lulus ≥ 8 dari G1–G10 | Manfaat pada soal baru tidak dapat diuji. Tidak konklusif |
| 2 | S dan R layak | Pilih yang lulus G1–G10 lebih banyak. Jika selisihnya ≤ 1, pilih S, karena hanya memakai satu panggilan |
| 3 | Hanya satu yang layak | Pilih kebijakan itu |
| 4 | Tidak ada yang layak, tetapi ada yang hanya gagal pada waktu tunggu | Cakupannya cukup baik, tetapi biayanya terlalu tinggi. Teliti cara mempercepatnya |
| 5 | Tidak ada yang layak, tetapi ada yang hanya gagal pada syarat terbuka, dengan atau tanpa waktu tunggu | Pemilihan cakupan belum cukup baik. Pertimbangkan pilihan eksplisit oleh pengguna |
| 6 | Lainnya | Pertahankan jalur sekarang |

Kebijakan yang terpilih menjadi **usulan** perubahan produksi. Perubahan itu memerlukan desain tersendiri, tinjauan independen, pengujian regresi, dan persetujuan Aldi.

## Batasan yang diketahui

- Soal baru ditulis Claude setelah melihat kegagalan sebelumnya.
- Batas antara permintaan terbatas dan terbuka tidak selalu tegas, misalnya "jelaskan secara singkat". Labelnya hanya dipakai untuk ukuran ketepatan cakupan.
- Percakapan panjang, pemadatan konteks, tool dalam percakapan yang sama, dan tampilan terminal tidak diuji.
- R menambah satu panggilan pada setiap permintaan tanpa tool.
- Pembuka yang mirip tetapi tidak dikenali pada S, misalnya `Work:`, akan tampil sebagai jawaban biasa. Kejadiannya dihitung.

## Tinjauan desain

GPT-6.3 Astra Medium meninjau draf dan prototipe ini satu kali secara read-only, dengan putusan **siap setelah perbaikan**. Ia menjawab G1–G9 dan V1–V4 dari teksnya dan memperoleh kunci yang sama. Ia menilai 272 inferensi wajar untuk penyaringan awal.

| Tingkat | Temuan | Tindak lanjut |
|---|---|---|
| Tinggi | Langkah tersembunyi tampil jika `FINAL:` tidak ditulis | Langkah dibuang dan permintaan dijawab ulang lewat jalur sekarang |
| Tinggi | Audit V6 menuntut satu batas keluaran, sedangkan R memakai dua | Semua permintaan baru memakai 2.048 token, yaitu bawaan Raven |
| Sedang | Jawaban seperti "YES, because" diterima | Hanya YES atau NO yang sah |
| Sedang | Panggilan kedua mendapat batas waktu baru dan riwayat lama | Batas waktu dibagi, dan pemadatan menghentikan eksperimen |
| Rendah | Kegagalan waktu dan kegagalan cakupan tercampur | Dipisahkan pada tabel keputusan |
| Rendah | Label beberapa permintaan dapat diperdebatkan | Definisi batas bentuk diperjelas |

Versi setelah perbaikan belum ditinjau ulang. Runner dan evaluator ada di [experiment.py](stage-18/experiment.py).
