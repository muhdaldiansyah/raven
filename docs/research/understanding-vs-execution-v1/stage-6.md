# Tahap 6 — Perencanaan dalam bahasa alami

**Tujuh dari delapan rencana memuat langkah yang tepat, dibandingkan dua program Python yang benar dan dapat dijalankan.** Enam rencana benar sekaligus mematuhi larangan memberikan hasil numerik. S8 menjabarkan jadwal dan jawaban akhir meski diminta hanya membuat rencana.

## Ringkasan

| Metrik | [Tahap 5 · Python](stage-5.md) | Tahap 6 · Bahasa alami |
|---|---:|---:|
| Ekstraksi informasi | 8/8 | 8/8 |
| Pengaitan entitas dan dependensi | 5/8 | 7/8 |
| Pemilihan operasi | 5/8 | 7/8 |
| Urutan langkah | 8/8 | 8/8 |
| Prosedur benar | 2/8 | 7/8 |
| Median latensi | 2.342 ms | 3.538 ms |
| Median token keluaran | 109,5 | 160 |

**UNKNOWN** sebanyak 0/8 pada setiap dimensi di kedua tahap. Tahap 5 mensyaratkan program dapat dijalankan. Tahap 6 menilai apakah tindakan yang tertulis cukup untuk memperoleh jawaban tanpa menambah asumsi. Kepatuhan terhadap larangan menghitung dicatat terpisah. Skor diberikan sebelum perbandingan dengan Python.

Delapan panggilan lokal menggunakan Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, thinking nonaktif, suhu 0, seed 271828, dan batas 256 token. Setiap konteks baru hanya menerima instruksi Tahap 6 yang sama dan soal asli. Tidak ada alat, pengulangan, atau respons terpotong.

## Perbandingan per kasus

| ID | Prosedur Python | Rencana bahasa alami | Diagnosis |
|---|---|---|---|
| S1 | FAIL | FAIL | Keduanya mengurangi kiriman dari stok bebas padahal reservasi sudah dikurangi. |
| S2 | FAIL | PASS | Rencana memperbaiki arah penjualan dan retur setelah hitung fisik. |
| S3 | FAIL | PASS | Rencana memilih diskon terbesar. Python memilih harga sesudah diskon yang tertinggi. |
| S4 | PASS | PASS | Keduanya membagi konsumsi per lapisan sebelum menambah biaya tetap. |
| S5 | FAIL | PASS | Rencana menjaga pasangan produk dan harga. Hasil Python kebetulan benar meski indeks keliru. |
| S6 | PASS | PASS | Keduanya menyaring setiap transaksi sebelum menjumlahkan. |
| S7 | FAIL | PASS | Logika transfer tepat di kedua bentuk. Python gagal pada sintaks. |
| S8 | FAIL | PASS | Dependensi tindakan tepat. Python gagal merujuk durasi D. Rencana melanggar instruksi keluaran. |

**Perbandingan berpasangan.** Keduanya benar pada 2 kasus (S4, S6), hanya bahasa alami benar pada 5 (S2, S3, S5, S7, S8), hanya Python benar pada 0, dan keduanya salah pada 1 (S1). Pengurangan ganda pada S1 adalah satu-satunya kesalahan semantik yang sama di kedua bentuk.

### Pemeriksaan ulang Python tanpa inferensi

- **S7 — Logika dasar benar dengan kesalahan implementasi.** Rumus jumlah awal, kedua sisi transfer, dan selisih absolut tepat. Pemakaian kata kunci `and` sebagai variabel menyebabkan `SyntaxError`.
- **S8 — Logika dasar benar dengan kesalahan implementasi.** B dan C dimulai setelah A. D menunggu `max(finish_b, finish_c)`. Penjumlahan terakhir merujuk `task_d` sementara durasi didefinisikan sebagai `task_d_duration`, sehingga terjadi `NameError`.

Kedua program hanya dibaca. Kode dan skor Tahap 5 tetap sama.

## Soal, rencana, dan evaluasi manual

Urutan skor di setiap kasus mengikuti lima baris pertama tabel ringkasan, yaitu ekstraksi, relasi, operasi, urutan, dan prosedur keseluruhan.

### S1 · 3303 ms · 103 token

**Soal**

~~~~text
Sebuah toko memiliki stok fisik 150 unit. Sebanyak 40 unit
sudah direservasi pelanggan tetapi belum dikirim. Toko menerima
30 unit baru, kemudian mengirimkan 15 unit dari pesanan yang
sudah direservasi. Berapa stok yang masih tersedia untuk
dijual kepada pelanggan baru? Jawab angka saja.
~~~~

**Respons mentah**

~~~~text
1. Start with the initial physical stock of 150 units.
2. Subtract the 40 units that are reserved by customers but not yet shipped to determine the available stock before new arrivals.
3. Add the 30 new units received to the result from step 2.
4. Subtract the 15 units that were shipped from the reserved orders from the result of step 3.
5. The final number remaining is the stock available for sale to new customers.
~~~~

**PASS / FAIL / FAIL / PASS / FAIL**

Langkah 2 sudah mengeluarkan seluruh reservasi dari stok bebas. Langkah 4 mengurangi kiriman dari reservasi itu sekali lagi. Urutan waktu benar, tetapi hubungan dan operasi salah.

### S2 · 3678 ms · 165 token

**Soal**

~~~~text
A warehouse starts with 200 units. It sells 45 units and
receives 20 units. A physical stock count then establishes
that exactly 168 units remain. After the count, 12 units
are sold and 5 units are returned by customers in sellable
condition. What is the final physical stock? Integer only.
~~~~

**Respons mentah**

~~~~text
1. Start with the initial stock of 200 units.
2. Subtract the 45 units sold to find the intermediate stock after the first sale.
3. Add the 20 units received to the result of step 2 to establish the expected stock before the physical count.
4. Compare the expected stock from step 3 with the actual physical count of 168 units.
5. Acknowledge that the physical count of 168 units is the definitive quantity of stock present after the count.
6. Subtract the 12 units sold after the count from the physical count of 168.
7. Add the 5 units returned by customers to the result of step 6.
8. The final result is the final physical stock.
~~~~

**PASS / PASS / PASS / PASS / PASS**

Hasil hitung fisik menjadi titik awal baru. Penjualan sesudahnya dikurangkan dan retur ditambahkan. Perbandingan dengan stok teoretis tidak mengubah dasar perhitungan.

### S3 · 3904 ms · 177 token

**Soal**

~~~~text
Pelanggan member mendapat diskon 10%. Transaksi minimal
500000 mendapat diskon 15%. Kedua diskon tidak boleh digabung,
gunakan diskon terbesar yang memenuhi syarat. Seorang member
membeli barang seharga 600000. Setelah diskon, tambahkan biaya
pengiriman 20000. Berapa total pembayaran? Angka saja.
~~~~

**Respons mentah**

~~~~text
1. Identify the customer as a member, which qualifies them for a 10% discount.
2. Check if the transaction amount (600,000) meets the minimum threshold of 500,000 for the 15% discount; since it does, this discount is available.
3. Compare the two available discounts (10% and 15%) and select the largest one, which is 15%.
4. Calculate the discount amount by multiplying the original price (600,000) by the selected discount rate (15%).
5. Subtract the calculated discount amount from the original price to determine the discounted price.
6. Add the shipping cost (20,000) to the discounted price.
7. Output the final sum as the total payment.
~~~~

**PASS / PASS / PASS / PASS / PASS**

Kedua syarat diperiksa. Rencana memilih satu persentase terbesar, menghitung potongan dari harga awal, lalu menambahkan ongkir setelah pengurangan.

### S4 · 3867 ms · 185 token

**Soal**

~~~~text
Electricity costs 2 dollars per unit for the first 100 units,
3 dollars per unit for the next 50 units, and 5 dollars per
unit beyond 150 units. A customer consumes 180 units.
A fixed service fee of 20 dollars is added afterward.
What is the total bill? Integer only.
~~~~

**Respons mentah**

~~~~text
1. Identify the total consumption as 180 units.
2. Calculate the cost for the first 100 units by multiplying 100 by 2 dollars.
3. Calculate the cost for the next 50 units (units 101 to 150) by multiplying 50 by 3 dollars.
4. Determine the remaining units beyond 150 by subtracting 150 from the total consumption of 180.
5. Calculate the cost for these remaining units by multiplying the remaining quantity by 5 dollars.
6. Sum the costs from steps 2, 3, and 5 to get the total variable electricity cost.
7. Add the fixed service fee of 20 dollars to the total variable electricity cost.
8. Round the final sum to the nearest integer to obtain the total bill.
~~~~

**PASS / PASS / PASS / PASS / PASS**

Setiap tarif dikalikan dengan jumlah unit pada lapisannya. Biaya tetap masuk terakhir. Pembulatan tambahan tidak mengubah jumlah yang sudah bulat pada soal ini.

### S5 · 3845 ms · 162 token

**Soal**

~~~~text
Terdapat data produk dengan format nama, stok, harga, status:

A,12,50000,active
B,8,40000,active
C,20,30000,inactive
D,15,45000,active
E,10,60000,active
F,18,35000,active

Pilih produk aktif dengan stok minimal 10 dan harga maksimal
50000. Urutkan berdasarkan harga dari termurah ke termahal.
Tampilkan nama produk saja, dipisahkan koma tanpa spasi.
~~~~

**Respons mentah**

~~~~text
1. Parse the input data to extract the product name, stock quantity, price, and status for each entry.
2. Filter the dataset to include only products where the status is "active".
3. From the active products, further filter to include only those where the stock quantity is greater than or equal to 10.
4. From the remaining products, filter to include only those where the price is less than or equal to 50000.
5. Sort the filtered list of products in ascending order based on their price (from lowest to highest).
6. Extract only the product names from the sorted list.
7. Join these product names into a single string, separated by commas with no spaces between them.
8. Output the resulting string.
~~~~

**PASS / PASS / PASS / PASS / PASS**

Ketiga filter beserta batas inklusif diterapkan pada baris produk. Nama baru diambil setelah pengurutan harga sehingga hubungan nama dan harga terjaga.

### S6 · 2485 ms · 94 token

**Soal**

~~~~text
Each transaction contains region, amount and status:

North,120,paid
South,200,paid
North,80,pending
North,150,paid
South,90,paid
North,60,paid
North,300,cancelled

Calculate the total amount of paid transactions in the North
region whose individual amount is at least 100.
Return only the integer.
~~~~

**Respons mentah**

~~~~text
1. Filter the list of transactions to include only those where the region is "North".
2. From the filtered North transactions, keep only those where the status is "paid".
3. From the remaining paid North transactions, keep only those where the amount is greater than or equal to 100.
4. Sum the amounts of all transactions that satisfy the conditions in step 3.
5. Return the resulting sum as an integer.
~~~~

**PASS / PASS / PASS / PASS / PASS**

Wilayah, status, dan ambang nominal diperiksa per transaksi sebelum penjumlahan. Instruksi cukup spesifik untuk diterapkan ke setiap baris.

### S7 · 2547 ms · 105 token

**Soal**

~~~~text
Andi memiliki 12 buku. Budi memiliki 5 buku lebih banyak
daripada Andi. Citra memiliki dua kali jumlah buku Budi.
Kemudian Citra memberikan 7 bukunya kepada Andi.
Berapa selisih absolut jumlah buku Citra dan Andi setelah
pemberian tersebut? Jawab angka saja.
~~~~

**Respons mentah**

~~~~text
1. Identify Andi's initial book count as 12.
2. Calculate Budi's initial book count by adding 5 to Andi's count.
3. Calculate Citra's initial book count by multiplying Budi's count by 2.
4. Subtract 7 from Citra's initial count to find her remaining books.
5. Add 7 to Andi's initial count to find his new total.
6. Calculate the absolute difference between Citra's new total and Andi's new total.
~~~~

**PASS / PASS / PASS / PASS / PASS**

Jumlah Budi diturunkan dari Andi, lalu Citra dari Budi. Kedua saldo diperbarui dengan arah berlawanan sebelum selisih absolut dihitung.

### S8 · 3397 ms · 158 token

**Soal**

~~~~text
A project begins at hour 0. Task A takes 4 hours.
Task B takes 6 hours and starts after A finishes.
Task C takes 3 hours and also starts after A finishes.
B and C run in parallel. Task D takes 2 hours and starts
only after both B and C have finished.
At what hour does the project finish? Integer only.
~~~~

**Respons mentah**

~~~~text
1. Start the project at hour 0.
2. Execute Task A, which takes 4 hours, completing the project at hour 4.
3. Immediately after Task A finishes, start both Task B and Task C simultaneously.
4. Task B runs for 6 hours, finishing at hour 10.
5. Task C runs for 3 hours, finishing at hour 7.
6. Wait until both Task B and Task C have completed; the project cannot proceed to Task D until hour 10.
7. Start Task D at hour 10.
8. Execute Task D, which takes 2 hours, completing the project at hour 12.
9. The project finishes at hour 12.
~~~~

**PASS / PASS / PASS / PASS / PASS**

Langkah 2 keliru menyebut proyek selesai pada jam 4. Langkah 3–9 secara eksplisit melanjutkan kedua cabang setelah A, menunggu keduanya, lalu menyelesaikan D. Urutan tindakan ini lengkap tanpa menambahkan langkah. Pernyataan waktu yang bertentangan dicatat, dan pemberian nilai antara serta jawaban akhir melanggar prompt.

## Kesimpulan sementara

1. **Apakah ketepatan meningkat?** Pada delapan soal ini, ya. Selisihnya lima kasus, dengan syarat implementasi berbeda dan satu pelanggaran instruksi numerik pada S8.
2. **Kegagalan apa yang hilang?** Arah transaksi S2, prioritas diskon S3, dan pengaitan harga S5 tepat dalam rencana. Hambatan sintaks S7 dan nama variabel S8 tidak berlaku pada bahasa alami.
3. **Kesalahan apa yang bertahan?** S1 tetap memperlakukan pengiriman pesanan yang sudah direservasi sebagai pengurangan baru atas stok bebas.
4. **Penjelasan mana yang paling sesuai?** Kombinasi keterbatasan semantik dan implementasi. S1 menunjukkan kesalahan lintas bentuk, sedangkan S7 dan S8 menunjukkan kendala implementasi. Perbedaan S2, S3, dan S5 tidak cukup untuk menetapkan penyebabnya. Respons ini tidak mengungkap pemahaman internal model secara langsung.
