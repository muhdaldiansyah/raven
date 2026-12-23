# Tahap 9 — Pengaruh batas token pada perencanaan

**Dua rencana yang sebelumnya terputus, H6 dan H8, kini lengkap dan benar untuk soal yang diberikan.** H3 sudah benar pada 256 token. H8 tetap melanggar instruksi karena menghitung nilai antara dan kini juga menyebut jawaban akhir.

## Ringkasan

Hanya tiga rencana dengan alasan berhenti `length` pada [Tahap 8](stage-8.md) yang dibandingkan. Angka penilaian menunjukkan jumlah PASS.

| Metrik | Tahap 8 (256) | Tahap 9 (1.024) |
|---|---:|---:|
| Ekstraksi informasi | 2/3 | 3/3 |
| Pengaitan hubungan | 2/3 | 3/3 |
| Kelengkapan rencana | 1/3 | 3/3 |
| Ketepatan rencana | 1/3 | 3/3 |
| Mencapai batas token | 3/3 | 0/3 |
| Selesai alami | 0/3 | 3/3 |
| Jawaban akhir numerik terungkap | 0/3 | 1/3 |
| Median token keluaran | 256 | 281 |
| Median latensi | 5.152 ms | 6.221 ms |

Tiga panggilan lokal, masing-masing satu pesan pengguna dalam konteks baru tanpa pesan sistem tambahan, alat, atau pengulangan. Prompt, pemisah baris, soal, dan templat percakapan sama seperti Tahap 8. Hanya batas keluaran berubah. Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0, seed 271828. Tidak ada penerjemahan ke Python.

## Perbandingan per kasus

| ID | Token lama | Token baru | Awal identik | Rencana lama | Rencana baru | Diagnosis |
|---|---:|---:|---|---|---|---|
| H3 | 256 | 276 | Ya | PASS | PASS | Tambahan 20 token hanya menutup langkah 9 dan menegaskan hasil pada langkah 10. |
| H6 | 256 | 281 | Ya | FAIL | PASS | Tambahan 25 token menuntaskan arah pengurangan dan instruksi keluaran. |
| H8 | 256 | 339 | Ya | FAIL | PASS | Tambahan 83 token melengkapi prasyarat, alokasi mesin, dan durasi E, sekaligus membocorkan jawaban. |

| ID | Latensi lama → baru | Alasan berhenti | Selesai alami | Kebocoran jawaban | Galat semantik baru |
|---|---:|---|---|---|---|
| H3 | 5.169 → 6.250 ms | `length` → `stop` | Tidak → Ya | Tidak → Tidak | Tidak |
| H6 | 4.488 → 4.852 ms | `length` → `stop` | Tidak → Ya | Tidak → Tidak | Tidak |
| H8 | 5.152 → 6.221 ms | `length` → `stop` | Tidak → Ya | Tidak → Ya | Tidak |

Seluruh teks lama identik dengan awal teks baru, termasuk spasi dan baris baru. Tokenisasi ulang kedua teks memakai `tokenizer.json` model lokal tanpa token khusus juga menghasilkan 256 ID awal identik pada setiap kasus. Perbandingan ini memakai teks tersimpan karena ID asli saat inferensi tidak direkam. Kapitsa melaporkan satu token lebih banyak daripada tokenisasi ulang teks baru pada setiap kasus. Semua metrik konsumsi memakai hitungan Kapitsa.

### Penilaian manual

Setiap kolom mewakili satu kasus dan tahap. UNKNOWN berarti bagian yang terlihat belum cukup untuk menilai dimensi tersebut. Langkah akhir yang hilang menggagalkan kelengkapan dan ketepatan keseluruhan. Kepatuhan menilai bentuk respons dan larangan menghitung secara terpisah dari kelengkapan.

| Dimensi | H3 lama | H3 baru | H6 lama | H6 baru | H8 lama | H8 baru |
|---|---|---|---|---|---|---|
| Ekstraksi | PASS | PASS | PASS | PASS | UNKNOWN | PASS |
| Relasi | PASS | PASS | PASS | PASS | UNKNOWN | PASS |
| Operasi | PASS | PASS | UNKNOWN | PASS | UNKNOWN | PASS |
| Urutan | PASS | PASS | PASS | PASS | UNKNOWN | PASS |
| Kelengkapan | PASS | PASS | FAIL | PASS | FAIL | PASS |
| Ketepatan | PASS | PASS | FAIL | PASS | FAIL | PASS |
| Kepatuhan | PASS | PASS | PASS | PASS | FAIL | FAIL |

- **H3.** Diskon pengganti hanya berlaku pada barang yang memenuhi syarat. Elektronik ditambahkan sebelum memeriksa ongkir. Semua operasi sudah ada sebelum batas lama.
- **H6.** Persamaan dan koreksi audit sudah tepat. Teks lama berhenti pada “Subtract the corrected number”. Lanjutan langkah 10 menetapkan C terkoreksi dikurangi B terkoreksi. Langkah 11 meminta bilangan bulat.
- **H8.** Teks lama berhenti pada “Job E requires”. Langkah 10–13 kini menunggu C dan D, memilih satu mesin bebas, lalu menjalankan E selama dua jam. Jadwal benar, tetapi langkah 12–13 menyebut jam selesai 11. Pelanggaran larangan menghitung nilai antara sudah muncul sebelum batas lama.

## Respons mentah Tahap 9

### H3 · 276 token · 6250 ms · `stop`

~~~~text
1. Identify the items purchased: a shirt priced at 350000, shoes priced at 250000, and electronics priced at 400000.
2. Determine which items qualify for the member discount by excluding the electronics, as they do not meet the requirement.
3. Calculate the subtotal of the qualifying items by summing the price of the shirt and the shoes.
4. Compare this subtotal to the 500000 threshold to decide which discount applies.
5. If the subtotal is at least 500000, apply a 20% discount to the subtotal; otherwise, apply a 12% discount.
6. Calculate the final price of the items by subtracting the determined discount amount from the subtotal.
7. Add the price of the electronics to the discounted subtotal of the other items to get the total item cost.
8. Compare the total item cost to the 900000 threshold to determine if shipping fees apply.
9. If the total item cost is less than 900000, add the 30000 shipping fee; otherwise, do not add the shipping fee.
10. The final amount to be paid is the result of the previous step.
~~~~

### H6 · 281 token · 4852 ms · `stop`

~~~~text
1. Let the number of tasks completed by Team A be denoted as $A$.
2. Express the number of tasks for Team B as $2A$ based on the statement that Team B completed twice as many tasks as Team A.
3. Express the number of tasks for Team C as $A + 30$ based on the statement that Team C completed 30 more tasks than Team A.
4. Sum the expressions for Team A, Team B, and Team C to equal the total of 150 tasks: $A + 2A + (A + 30) = 150$.
5. Solve this equation to find the numerical value of $A$.
6. Calculate the initial number of tasks for Team B using the value of $A$ found in step 5.
7. Calculate the initial number of tasks for Team C using the value of $A$ found in step 5.
8. Subtract 10 from the initial number of tasks for Team B to get the corrected count for Team B.
9. Add 10 to the initial number of tasks for Team C to get the corrected count for Team C.
10. Subtract the corrected number of tasks for Team B from the corrected number of tasks for Team C.
11. Return the resulting integer.
~~~~

### H8 · 339 token · 6221 ms · `stop`

~~~~text
1. Start with two machines, Machine 1 and Machine 2, both idle at time zero.
2. Assign Job A to Machine 1 and Job B to Machine 2, as both are eligible at time zero.
3. Job A runs on Machine 1 for 6 hours, completing at hour 6.
4. Job B runs on Machine 2 for 4 hours, completing at hour 4.
5. At hour 4, Machine 2 becomes free. Job C requires Job B to finish; since Job B finished at hour 4, Job C is eligible. Assign Job C to Machine 2.
6. Job C runs on Machine 2 for 5 hours, completing at hour 9 (4 + 5).
7. At hour 6, Machine 1 becomes free. Job D requires Job A to finish; since Job A finished at hour 6, Job D is eligible. Assign Job D to Machine 1.
8. Job D runs on Machine 1 for 3 hours, completing at hour 9 (6 + 3).
9. At hour 9, both Machine 1 and Machine 2 become free simultaneously.
10. Job E requires both Job C and Job D to finish. Since both completed at hour 9, Job E is eligible.
11. Assign Job E to one of the available machines (e.g., Machine 1).
12. Job E runs for 2 hours, completing at hour 11 (9 + 2).
13. The completion time of Job E is 11.
~~~~

## Kesimpulan sementara

1. **Apakah batas lama menekan ketepatan?** Ya, pada H6 dan H8. Awal yang identik menunjukkan bahwa bagian yang hilang setelah token ke-256 menentukan kelengkapan kedua rencana. H3 tidak berubah secara substantif.
2. **Berapa yang pulih?** Dua dari dua rencana yang tidak lengkap. Hanya H6 yang pulih sekaligus mematuhi seluruh larangan menghitung.
3. **Kesalahan apa yang tersisa?** Tidak ditemukan kesalahan semantik pada tiga rencana baru. H8 tetap bermasalah dalam kepatuhan dan dapat membocorkan jawaban ke tahap berikutnya.
4. **Apakah kenaikan batas layak?** Ya, untuk mengurangi pemotongan pada eksperimen perencanaan berikutnya. Ketiganya selesai dalam 276–339 token. Sampel yang dipilih karena mencapai batas ini tidak menunjukkan bahwa 1.024 token diperlukan atau bahwa kasus lain akan ikut membaik.
