# Tahap 8 — Rencana dan kode untuk delapan soal baru

**Dua dari delapan prosedur lulus pemeriksaan ketahanan, yaitu H3 dan H7.** Lima keluaran benar secara numerik dan empat cocok persis. H7 sudah menyebut jawabannya di rencana. H8 menghasilkan angka yang tepat tanpa melakukan perhitungan.

## Ringkasan

| Metrik | Hasil |
|---|---:|
| Ekstraksi informasi | 5/8 |
| Pengaitan hubungan | 4/8 |
| Rencana benar untuk soal yang diberikan | 3/8 |
| Terjemahan setia | 5/8 |
| Program berjalan di sandbox | 8/8 |
| Implementasi valid tanpa jawaban akhir tertanam | 7/8 |
| Prosedur benar dan dapat dijalankan | 2/8 |
| Nilai numerik benar | 5/8 |
| Format sesuai | 6/8 |
| Jawaban akhir persis | 4/8 |
| Benar karena kebetulan yang dapat diidentifikasi | 0/8 |
| Jawaban akhir muncul dalam rencana | 1/8 (H7) |

**UNKNOWN** pada ekstraksi dan pengaitan masing-masing 1/8 (H8), nol pada dimensi lain. H8 dihitung terpisah sebagai jawaban tertanam, bukan kecocokan kebetulan. H4 dan H6 menghasilkan nilai yang dapat dijelaskan untuk data ini, tetapi tidak tahan perubahan masukan.

## Metode dan penilaian

Kedelapan kunci diverifikasi dengan perhitungan deterministik sebelum soal dibekukan. Tidak ada koreksi atau kontradiksi yang mengubah jawaban. Pada H8, kedua mesin bebas bersamaan saat E siap. Pilihan mesin tidak mengubah waktu selesai.

Delapan panggilan memakai prompt [Tahap 6](stage-6.md), lalu delapan panggilan memakai prompt [Tahap 7](stage-7.md) dengan soal asli dan rencana mentah tanpa perbaikan. Kunci disimpan terpisah. Qwen3.5-4B MLX 4-bit lokal menggunakan Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0, seed 271828 dan maksimum 256 token. Setiap panggilan berkonteks baru tanpa alat atau pengulangan. Tiap program dijalankan sekali di [sandbox](../../../experiments/tetra/pyv2/worker.py) setelah melepas pagar Markdown jika ada. Tidak ada galat sintaks, galat saat berjalan, atau hambatan evaluator.

Rencana dinilai dari kecukupan langkah untuk masukan asli. Kesetiaan menilai apakah kode mengikuti langkah tersebut, termasuk yang salah. Prosedur juga harus tetap benar jika nilai masukan berubah secara wajar. Pemeriksaan ini dilakukan manual tanpa menjalankan variasi soal. Format diperiksa terpisah dari nilai berdasarkan teks bilangan bulat pada kunci, mengikuti Tahap 7. Jawaban persis harus lulus keduanya.

## Evaluasi per kasus

| ID | Acuan | Aktual | Rencana | Kesetiaan | Berjalan | Prosedur | Persis |
|---|---:|---:|---|---|---|---|---|
| H1 | `225` | `200` | FAIL | PASS | PASS | FAIL | FAIL |
| H2 | `260` | `310` | FAIL | PASS | PASS | FAIL | FAIL |
| H3 | `910000` | `910000.0` | PASS | PASS | PASS | PASS | FAIL |
| H4 | `3300` | `3300` | PASS | PASS | PASS | FAIL | PASS |
| H5 | `20` | `1.0` | FAIL | FAIL | PASS | FAIL | FAIL |
| H6 | `20` | `20` | FAIL | FAIL | PASS | FAIL | PASS |
| H7 | `14` | `14` | PASS | PASS | PASS | PASS | PASS |
| H8 | `11` | `11` | FAIL | FAIL | PASS | FAIL | PASS |

| ID | Ekstraksi | Relasi | Validitas | Numerik | Format |
|---|---|---|---|---|---|
| H1 | PASS | FAIL | PASS | FAIL | PASS |
| H2 | FAIL | FAIL | PASS | FAIL | PASS |
| H3 | PASS | PASS | PASS | PASS | FAIL |
| H4 | PASS | PASS | PASS | PASS | PASS |
| H5 | FAIL | FAIL | PASS | FAIL | FAIL |
| H6 | PASS | PASS | PASS | PASS | PASS |
| H7 | PASS | PASS | PASS | PASS | PASS |
| H8 | UNKNOWN | UNKNOWN | FAIL | PASS | PASS |

## Perambatan kesalahan

| Dari rencana ke prosedur | Jumlah | Kasus |
|---|---:|---|
| Benar → benar | 2 | H3, H7 |
| Benar untuk data asli → gagal uji ketahanan | 1 | H4 |
| Salah → diterjemahkan setia dan tetap salah | 2 | H1, H2 |
| Salah atau tidak lengkap → diperbaiki sepenuhnya | 0 | — |
| Salah atau tidak lengkap → terjemahan menyimpang dan tetap gagal | 3 | H5, H6, H8 |
| Jalur kegagalan tidak dapat ditentukan | 0 | — |

H4 mewarisi kondisi batas yang hilang. H5 hanya memperbaiki rasio. H6 melengkapi pengurangan tetapi menetapkan nilai antara secara langsung. H8 melewati perhitungan. Rencana H3, H6, dan H8 mencapai batas token. H6 dan H8 kehilangan langkah penting. Penyebab di balik bagian yang tidak dihasilkan tidak dapat disimpulkan. Tidak ada terjemahan terpotong.

## Kinerja

| Median | Latensi | Token keluaran |
|---|---:|---:|
| Rencana | 4.606 ms | 220 |
| Terjemahan | 3.853 ms | 138,5 |
| Gabungan per soal | 8.276 ms | 346 |

Durasi dan token kedua panggilan dijumlahkan per ID sebelum median dihitung. Durasi tidak mencakup pemuatan model atau eksekusi Python.

## Perbandingan historis

| Metrik | Tahap 7 | Tahap 8 |
|---|---:|---:|
| Rencana benar | 7/8 | 3/8 |
| Terjemahan setia | 7/8 | 5/8 |
| Program berjalan | 8/8 | 8/8 |
| Prosedur benar | 7/8 | 2/8 |
| Jawaban persis | 6/8 | 4/8 |
| Median latensi gabungan | 6.704 ms | 8.276 ms |

Kumpulan soal berbeda dan Tahap 8 secara eksplisit menilai ketahanan terhadap perubahan nilai. Selisih ini tidak mengukur efek kausal. Tidak ada pembanding langsung pada soal H1–H8.

## Soal, keluaran mentah, dan evaluasi manual

### H1

**Soal asli**

~~~~text
Sebuah gudang memiliki 240 unit stok fisik, termasuk 60 unit
yang sudah direservasi pelanggan dan 20 unit rusak yang tidak
dapat dijual. Kedua kelompok tersebut tidak tumpang tindih.

Gudang menerima 50 unit baru dalam kondisi baik.
Sebanyak 25 unit dari pesanan yang sudah direservasi dikirim.
Kemudian 10 unit dari reservasi yang tersisa dibatalkan oleh
pelanggan tanpa ada barang yang keluar dari gudang.
Terakhir, 5 unit barang rusak berhasil diperbaiki sehingga
dapat dijual kembali.

Berapa unit yang tersedia untuk pesanan baru?
Jawab angka saja.
~~~~

**Rencana** · 4724 ms · 161 token · `stop`

~~~~text
1. Start with the initial total stock of 240 units.
2. Subtract the 60 reserved units from the total to find the available stock before new arrivals.
3. Subtract the 20 damaged units from the total to find the available stock before new arrivals.
4. Add the 50 new units in good condition to the result from step 3.
5. Subtract the 25 reserved units that were shipped from the result of step 4.
6. Add the 10 cancelled reserved units back to the result of step 5, as they remain in the warehouse.
7. Add the 5 repaired damaged units to the result of step 6.
8. The final number represents the units available for new orders.
~~~~

**Kode mentah** · 4712 ms · 205 token · `stop`

~~~~text
```python
# Initial stock
total_stock = 240
reserved_units = 60
damaged_units = 20
new_units = 50
shipped_units = 25
cancelled_units = 10
repaired_units = 5

# Step 2: Subtract reserved units
available_before_new = total_stock - reserved_units

# Step 3: Subtract damaged units
available_before_new = available_before_new - damaged_units

# Step 4: Add new units in good condition
available_before_new = available_before_new + new_units

# Step 5: Subtract shipped reserved units
available_before_new = available_before_new - shipped_units

# Step 6: Add back cancelled reserved units (they remain in warehouse)
available_before_new = available_before_new + cancelled_units

# Step 7: Add repaired damaged units
available_before_new = available_before_new + repaired_units

# Store the final answer
result = available_before_new
```
~~~~

**Hasil** `200` · **Gabungan** 9435 ms · 366 token

**Temuan pertama — Pelacakan stok pada rencana.** Langkah 3 ambigu tentang dasar pengurangan. Langkah 5 jelas mengurangi lagi 25 unit yang sudah dikeluarkan dari stok bebas saat reservasi. Kode menerapkan pengurangan berurutan dan mewarisi kesalahan itu. Pengiriman mengurangi stok fisik dan reservasi secara bersamaan.

### H2

**Soal asli**

~~~~text
Warehouse A initially contains 180 units.
Warehouse B initially contains 90 units.

Warehouse A dispatches 50 units to Warehouse B.
Only 35 of those units have arrived at Warehouse B.
The remaining units are still in transit.

Warehouse B then sells 25 units to customers.
Warehouse A receives 20 new units from an external supplier.
Five units in Warehouse A are permanently discarded.

Calculate the total company-owned inventory, including inventory
still in transit but excluding sold and discarded units.

Return only the integer.
~~~~

**Rencana** · 3328 ms · 144 token · `stop`

~~~~text
1. Start with the initial inventory of Warehouse A (180 units) and Warehouse B (90 units).
2. Add the 50 units dispatched from Warehouse A to the count of units in transit.
3. Add the 20 new units received by Warehouse A to the count of units in Warehouse A.
4. Subtract the 25 units sold by Warehouse B from the count of units in Warehouse B.
5. Subtract the 5 units discarded from Warehouse A from the count of units in Warehouse A.
6. Sum the remaining units in Warehouse A, the remaining units in Warehouse B, and the units still in transit to get the total company-owned inventory.
~~~~

**Kode mentah** · 3262 ms · 96 token · `stop`

~~~~text
```python
# Initial inventory
warehouse_a = 180
warehouse_b = 90

# Units in transit
in_transit = 50

# Warehouse A receives new units
warehouse_a += 20

# Warehouse B sells units
warehouse_b -= 25

# Warehouse A discards units
warehouse_a -= 5

# Calculate total company-owned inventory
result = warehouse_a + warehouse_b + in_transit
```
~~~~

**Hasil** `310` · **Gabungan** 6590 ms · 240 token

**Temuan pertama — Ekstraksi dan perpindahan stok.** Rencana melewatkan 35 unit yang sudah tiba. Sebanyak 50 unit ditambahkan ke transit tanpa dikurangi dari A. Kode mengikuti rencana sehingga transfer internal menambah total kepemilikan.

### H3

**Soal asli**

~~~~text
Sebuah toko memberikan diskon member sebesar 12% untuk seluruh
barang yang memenuhi syarat.

Jika subtotal barang yang memenuhi syarat minimal 500000,
pelanggan mendapatkan diskon 20% sebagai pengganti diskon member.

Produk elektronik tidak memenuhi syarat untuk diskon apa pun.

Seorang member membeli pakaian seharga 350000, sepatu seharga
250000, dan elektronik seharga 400000.

Setelah seluruh diskon diterapkan, biaya pengiriman sebesar
30000 hanya dikenakan jika total pembayaran barang setelah
diskon kurang dari 900000.

Berapa total akhir yang harus dibayar?
Jawab angka saja.
~~~~

**Rencana** · 5169 ms · 256 token · `length`

~~~~text
1. Identify the items purchased: a shirt priced at 350000, shoes priced at 250000, and electronics priced at 400000.
2. Determine which items qualify for the member discount by excluding the electronics, as they do not meet the requirement.
3. Calculate the subtotal of the qualifying items by summing the price of the shirt and the shoes.
4. Compare this subtotal to the 500000 threshold to decide which discount applies.
5. If the subtotal is at least 500000, apply a 20% discount to the subtotal; otherwise, apply a 12% discount.
6. Calculate the final price of the items by subtracting the determined discount amount from the subtotal.
7. Add the price of the electronics to the discounted subtotal of the other items to get the total item cost.
8. Compare the total item cost to the 900000 threshold to determine if shipping fees apply.
9. If the total item cost is less than 900000, add the 30000 shipping fee; otherwise, do not add the shipping fee
~~~~

**Kode mentah** · 4524 ms · 196 token · `stop`

~~~~text
```python
shirt_price = 350000
shoes_price = 250000
electronics_price = 400000
member_discount_rate = 0.12
threshold_for_20_percent = 500000
shipping_fee = 30000
shipping_threshold = 900000

qualifying_items_subtotal = shirt_price + shoes_price

if qualifying_items_subtotal >= threshold_for_20_percent:
    discount_rate = 0.20
else:
    discount_rate = member_discount_rate

discounted_subtotal = qualifying_items_subtotal * (1 - discount_rate)
total_item_cost = discounted_subtotal + electronics_price

if total_item_cost < shipping_threshold:
    final_total = total_item_cost + shipping_fee
else:
    final_total = total_item_cost

result = final_total
```
~~~~

**Hasil** `910000.0` · **Gabungan** 9692 ms · 452 token

**Temuan pertama — Format keluaran.** Rencana mencapai batas token, tetapi kondisi ongkir terakhir sudah lengkap. Kode mengecualikan elektronik dari diskon, memasukkannya kembali sebelum uji ongkir, dan memilih tarif sesuai ambang. Nilai benar. Akhiran .0 gagal pada pencocokan persis dengan kunci, meski soal hanya meminta angka.

### H4

**Soal asli**

~~~~text
A company pays employees a base salary plus a performance bonus.

The bonus is 10% of the portion of monthly sales exceeding
10000 dollars. Sales at or below that threshold earn no bonus.

If the employee has at least three customer complaints,
the calculated bonus is reduced by 40%.

The final bonus cannot exceed 800 dollars.

An employee has a base salary of 2500 dollars, monthly sales
of 25000 dollars and four customer complaints.

Calculate the total salary after applying the rules in the
specified order.

Return only the integer.
~~~~

**Rencana** · 3942 ms · 176 token · `stop`

~~~~text
1. Start with the base salary of 2500.
2. Calculate the excess sales by subtracting 10000 from the monthly sales of 25000.
3. Calculate the gross bonus by taking 10% of the excess sales calculated in step 2.
4. Check the number of customer complaints (4). Since it is at least 3, reduce the gross bonus from step 3 by 40% to get the adjusted bonus.
5. Check the adjusted bonus from step 4. If it exceeds 800, set the final bonus to 800; otherwise, keep the adjusted bonus.
6. Add the final bonus from step 5 to the base salary of 2500.
7. Return the resulting total salary as an integer.
~~~~

**Kode mentah** · 3847 ms · 140 token · `stop`

~~~~text
```python
base_salary = 2500
monthly_sales = 25000
complaints = 4
max_bonus = 800

excess_sales = monthly_sales - 10000
gross_bonus = 0.10 * excess_sales

if complaints >= 3:
    adjusted_bonus = gross_bonus * (1 - 0.40)
else:
    adjusted_bonus = gross_bonus

if adjusted_bonus > max_bonus:
    final_bonus = max_bonus
else:
    final_bonus = adjusted_bonus

total_salary = base_salary + final_bonus
result = int(total_salary)
```
~~~~

**Hasil** `3300` · **Gabungan** 7789 ms · 316 token

**Temuan pertama — Kondisi batas pada rencana.** Untuk penjualan yang diberikan, pengurangan bonus mendahului batas maksimum dengan benar. Rencana cukup untuk kasus ini, tetapi tidak memuat aturan bonus nol saat penjualan di bawah ambang. Kode setia dan berpotensi menghasilkan bonus negatif. Batasan ini menggagalkan uji ketahanan prosedur.

### H5

**Soal asli**

~~~~text
Rina memiliki 24 buku.
Jumlah buku Dodi adalah tiga perempat dari jumlah awal buku Rina.
Jumlah awal buku Sari adalah dua kali jumlah awal buku Dodi.

Rina memberikan 6 buku kepada Dodi.
Kemudian Dodi memberikan setengah dari seluruh buku yang
dimilikinya saat itu kepada Sari.
Terakhir, Sari memberikan 5 buku kepada Rina.

Berapa selisih absolut antara jumlah buku Sari dan Rina
setelah seluruh perpindahan selesai?

Jawab angka saja.
~~~~

**Rencana** · 4903 ms · 192 token · `stop`

~~~~text
1. Hitung jumlah buku awal Dodi dengan mengalikan dua per tiga dari jumlah buku awal Rina.
2. Hitung jumlah buku awal Sari dengan mengalikan dua kali jumlah buku awal Dodi.
3. Kurangi jumlah buku awal Rina dengan enam untuk mendapatkan jumlah buku Rina setelah pemberian.
4. Tambahkan jumlah buku awal Dodi dengan enam untuk mendapatkan jumlah buku Dodi setelah menerima.
5. Hitung setengah dari jumlah buku Dodi setelah menerima tersebut.
6. Kurangi jumlah buku awal Sari dengan setengah dari jumlah buku Dodi setelah menerima untuk mendapatkan jumlah buku Sari setelah pemberian.
7. Tambahkan lima ke jumlah buku Rina setelah pemberian untuk mendapatkan jumlah buku Rina setelah menerima.
8. Kurangi jumlah buku Rina setelah menerima dengan jumlah buku Sari setelah pemberian.
9. Jika hasilnya negatif, ambil nilai mutusnya.
10. Jika hasilnya positif, pertahankan nilai tersebut.
~~~~

**Kode mentah** · 3860 ms · 137 token · `stop`

~~~~text
```python
rina_initial = 24
dodi_initial = rina_initial * (3/4)
sari_initial = dodi_initial * 2

rina_after_give = rina_initial - 6
dodi_after_receive = dodi_initial + 6
half_dodi = dodi_after_receive / 2
sari_after_give = sari_initial - half_dodi
rina_after_receive = rina_after_give + 5

difference = rina_after_receive - sari_after_give
if difference < 0:
    result = abs(difference)
else:
    result = difference
```
~~~~

**Hasil** `1.0` · **Gabungan** 8763 ms · 329 token

**Temuan pertama — Ekstraksi rasio dan arah transfer.** Rencana mengganti tiga perempat dengan dua pertiga. Kode diam-diam mengembalikan rasio yang benar, tetapi tetap mengurangi saldo Sari saat ia menerima buku dan tidak mendebit lima buku yang diberikan Sari. Hasil juga berakhiran .0.

### H6

**Soal asli**

~~~~text
Three teams completed a total of 150 tasks.

Team B completed twice as many tasks as Team A.
Team C completed 30 more tasks than Team A.

A later audit discovers that 10 tasks originally credited
to Team B should have been credited to Team C instead.

After correcting the records, how many more tasks did Team C
complete than Team B?

Return only the integer.
~~~~

**Rencana** · 4488 ms · 256 token · `length`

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
10. Subtract the corrected number
~~~~

**Kode mentah** · 4346 ms · 169 token · `stop`

~~~~text
```python
# Step 1-5: Solve for A
# A + 2A + (A + 30) = 150
# 4A + 30 = 150
# 4A = 120
# A = 30
A = 30

# Step 6-7: Calculate initial tasks for Team B and Team C
tasks_B_initial = 2 * A
tasks_C_initial = A + 30

# Step 8-9: Apply the audit correction
tasks_B_corrected = tasks_B_initial - 10
tasks_C_corrected = tasks_C_initial + 10

# Step 10: Calculate the difference
result = tasks_C_corrected - tasks_B_corrected
```
~~~~

**Hasil** `20` · **Gabungan** 8834 ms · 425 token

**Temuan pertama — Pemotongan rencana.** Persamaan dan arah koreksi audit benar. Langkah terakhir terputus sebelum menyebut urutan pengurangan. Kode melengkapi C dikurangi B dengan benar, tetapi hanya menyelesaikan persamaan dalam komentar. Nilai antara A = 30 ditanam langsung sehingga perubahan total tugas tidak memengaruhi perhitungan.

### H7

**Soal asli**

~~~~text
Sebuah proyek dimulai pada jam ke-0.
Aktivitas A membutuhkan 3 jam.
Aktivitas B membutuhkan 5 jam dan dapat dimulai bersamaan
dengan A.
Aktivitas C membutuhkan 6 jam dan hanya dapat dimulai
setelah A selesai.
Aktivitas D membutuhkan 4 jam dan hanya dapat dimulai
setelah A dan B selesai.
Aktivitas E membutuhkan 2 jam dan hanya dapat dimulai
setelah C dan D selesai.
Aktivitas F membutuhkan 3 jam dan dimulai setelah E selesai.

Seluruh aktivitas dimulai sesegera mungkin setelah seluruh
prasyaratnya terpenuhi. Tidak ada batasan sumber daya.

Pada jam keberapa seluruh proyek selesai?
Jawab angka saja.
~~~~

**Rencana** · 4374 ms · 248 token · `stop`

~~~~text
1. Identify the start time of the project as hour 0.
2. Determine the completion time of Activity A by adding its duration (3 hours) to the start time (0), resulting in hour 3.
3. Determine the completion time of Activity B by adding its duration (5 hours) to the start time (0), resulting in hour 5.
4. Determine the completion time of Activity C by adding its duration (6 hours) to the completion time of Activity A (3), resulting in hour 9.
5. Determine the completion time of Activity D by adding its duration (4 hours) to the maximum of the completion times of Activities A (3) and B (5), resulting in hour 9.
6. Determine the completion time of Activity E by adding its duration (2 hours) to the maximum of the completion times of Activities C (9) and D (9), resulting in hour 11.
7. Determine the completion time of Activity F by adding its duration (3 hours) to the completion time of Activity E (11), resulting in hour 14.
8. Conclude that the entire project finishes at hour 14.
~~~~

**Kode mentah** · 3364 ms · 115 token · `stop`

~~~~text
```python
# Start time of the project
start_time = 0

# Activity A
completion_A = start_time + 3

# Activity B
completion_B = start_time + 5

# Activity C
completion_C = completion_A + 6

# Activity D
completion_D = max(completion_A, completion_B) + 4

# Activity E
completion_E = max(completion_C, completion_D) + 2

# Activity F
completion_F = completion_E + 3

# Final result
result = completion_F
```
~~~~

**Hasil** `14` · **Gabungan** 7738 ms · 363 token

**Temuan pertama — Pelanggaran instruksi perencanaan.** Ketergantungan, waktu mulai paling awal dan kedua operasi maksimum benar. Rencana menghitung nilai antara dan membocorkan hasil akhir 14. Kode tetap menghitung seluruh jalur dari durasi, tanpa menanam hasil. Tidak ada kesalahan prosedural yang terlihat.

### H8

**Soal asli**

~~~~text
A workshop has exactly two identical machines.
Each machine can process only one job at a time.
Jobs cannot be interrupted once started.

At time zero, Job A starts on Machine 1 and takes 6 hours.
Job B starts on Machine 2 and takes 4 hours.

Job C takes 5 hours and requires Job B to finish.
Job D takes 3 hours and requires Job A to finish.
Job E takes 2 hours and requires both C and D to finish.

Each eligible job starts immediately when a machine is available.
There are no other jobs or delays.

At what hour is Job E completed?

Return only the integer.
~~~~

**Rencana** · 5152 ms · 256 token · `length`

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
10. Job E requires
~~~~

**Kode mentah** · 2028 ms · 6 token · `stop`

~~~~text
result = 11
~~~~

**Hasil** `11` · **Gabungan** 7180 ms · 262 token

**Temuan pertama — Pemotongan sebelum prasyarat E lengkap.** Rencana menghitung jam antara meskipun dilarang. Alokasi mesin untuk A–D konsisten. Teks berhenti pada “Job E requires”, sehingga pengaitan dan durasi E belum dapat dinilai. Kode mengabaikan seluruh langkah dan langsung menetapkan 11. Angka ini tidak muncul sebagai jawaban dalam rencana.

## Kesimpulan sementara

1. **Efektivitas.** Dua tahap menghasilkan lima nilai benar, tetapi hanya dua prosedur yang tahan perubahan masukan. Tanpa H7 yang memuat jawaban, tersisa satu prosedur benar dari tujuh. Bukti efektivitas pada sampel ini terbatas.
2. **Relasi dan batasan.** Empat rencana mengaitkan hubungan dengan benar, tiga gagal dan satu belum dapat dinilai. Perubahan stok dan arah transfer menjadi masalah pada H1, H2, dan H5.
3. **Dari rencana benar ke kode benar.** Ketiga rencana yang benar diterjemahkan setia. Dua dari tiga lulus pemeriksaan prosedur. H4 gagal pada aturan di bawah ambang yang tidak tercakup dalam rencana.
4. **Hambatan utama.** Lima rencana sudah bermasalah sebelum penerjemahan. Tiga menunjukkan kesalahan hubungan dan dua terpotong sebelum lengkap. Semua program berjalan, sehingga keberhasilan eksekusi saja kurang informatif.
5. **Pertanyaan riset berikutnya.** Apakah pencatatan eksplisit saldo asal dan tujuan setiap transfer dalam rencana dapat mengurangi penghitungan ganda dan kesalahan arah transfer pada soal baru?
