# Tahap 5 — Dari soal bertahap ke prosedur Python

**Dua dari delapan program menjalankan prosedur yang benar (S4 dan S6).** Tiga keluaran cocok dengan kunci karena S5 mengurutkan produk dengan harga yang keliru tetapi memperoleh urutan yang sama.

## Ringkasan

| Metrik | Hasil |
|---|---:|
| Ekstraksi informasi | 8/8 |
| Pengaitan entitas dan dependensi | 5/8 |
| Pemilihan operasi | 5/8 |
| Urutan langkah | 8/8 |
| Prosedur benar dan dapat dijalankan | 2/8 |
| Jawaban akhir benar | 3/8 |
| Median latensi pembuatan program | 2.342 ms |
| Median token keluaran | 109,5 |

**UNKNOWN** sebanyak 0/8 pada masing-masing dari lima dimensi. Empat dimensi pertama dinilai manual dari kode yang tertulis, termasuk ketika Python menolak sintaksnya. Ekstraksi menilai data relevan, pengaitan menilai rujukan antardata dan variabel, operasi menilai rumus dan pemilihan kondisi, sedangkan urutan menilai kapan langkah diterapkan. Prosedur benar harus lulus keempatnya dan berjalan tanpa galat. Penilaian akhir memerlukan nilai dan format yang cocok persis dengan kunci.

Semua kunci terverifikasi secara deterministik sebelum inferensi. Soal dan prompt dibekukan, kunci disimpan terpisah. Mengikuti [Tahap 2](stage-2.md), delapan panggilan lokal memakai Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0, seed 271828, dan batas 256 token. Setiap konteks baru hanya berisi prompt Tahap 5 dan satu soal, tanpa alat atau pengulangan. Latensi mencakup permintaan sampai respons lengkap, di luar pemuatan model dan eksekusi.

## Evaluasi per kasus

| ID | Acuan | Aktual | Ekstraksi | Relasi | Operasi | Urutan | Akhir |
|---|---|---|---|---|---|---|---|
| S1 | `140` | `125` | PASS | FAIL | FAIL | PASS | FAIL |
| S2 | `161` | `175` | PASS | PASS | FAIL | PASS | FAIL |
| S3 | `530000` | `560000.0` | PASS | PASS | FAIL | PASS | FAIL |
| S4 | `520` | `520` | PASS | PASS | PASS | PASS | PASS |
| S5 | `F,D,A` | `F,D,A` | PASS | FAIL | PASS | PASS | PASS |
| S6 | `270` | `270` | PASS | PASS | PASS | PASS | PASS |
| S7 | `8` | `SyntaxError` | PASS | PASS | PASS | PASS | FAIL |
| S8 | `12` | `NameError` | PASS | FAIL | PASS | PASS | FAIL |

**Pemeriksaan khusus.** Hanya pagar Markdown S3 dan S5 yang dilepas untuk [sandbox V1](../../../experiments/tetra/pyv2/worker.py). Kode tidak diperbaiki. S1 salah menafsirkan reservasi, S2 membalik tanda transaksi, S3 salah menerapkan prioritas, dan S5 salah mengaitkan harga. S7 gagal saat penguraian sintaks dan S8 saat eksekusi. Tidak ditemukan jawaban yang ditanam langsung, syarat ambang yang hilang atau salah, kesalahan urutan langkah, pemotongan token, atau hambatan sandbox. Tidak ada kegagalan yang hanya disebabkan format.

## Soal, respons mentah, dan pemeriksaan manual

### S1 · 2462 ms · 52 token

~~~~text
Sebuah toko memiliki stok fisik 150 unit. Sebanyak 40 unit
sudah direservasi pelanggan tetapi belum dikirim. Toko menerima
30 unit baru, kemudian mengirimkan 15 unit dari pesanan yang
sudah direservasi. Berapa stok yang masih tersedia untuk
dijual kepada pelanggan baru? Jawab angka saja.
~~~~

**Respons mentah**

~~~~text
stok_awal = 150
direservasi = 40
stok_baru = 30
dikirim = 15
result = stok_awal + stok_baru - direservasi - dikirim
~~~~

**Hasil** `125`

Kode membaca keempat jumlah dengan benar, tetapi mengurangi 15 unit yang dikirim dua kali dari stok bebas. Kiriman itu bagian dari reservasi. Stok fisik menjadi 165 dan sisa reservasi 25, sehingga tersedia 140. Kesalahan relasi dan pengurangan ganda.

### S2 · 1078 ms · 14 token

~~~~text
A warehouse starts with 200 units. It sells 45 units and
receives 20 units. A physical stock count then establishes
that exactly 168 units remain. After the count, 12 units
are sold and 5 units are returned by customers in sellable
condition. What is the final physical stock? Integer only.
~~~~

**Respons mentah**

~~~~text
result = 168 + 12 - 5
~~~~

**Hasil** `175`

Kode benar memakai hasil hitung fisik 168 sebagai titik awal baru. Tanda kedua operasi terbalik. Penjualan mengurangi stok dan retur menambahnya. Nilai 168 berasal dari soal.

### S3 · 3849 ms · 189 token

~~~~text
Pelanggan member mendapat diskon 10%. Transaksi minimal
500000 mendapat diskon 15%. Kedua diskon tidak boleh digabung,
gunakan diskon terbesar yang memenuhi syarat. Seorang member
membeli barang seharga 600000. Setelah diskon, tambahkan biaya
pengiriman 20000. Berapa total pembayaran? Angka saja.
~~~~

**Respons mentah**

~~~~text
```python
harga_barang = 600000
biaya_pengiriman = 20000

# Hitung diskon member (10%)
diskon_member = 0.10
harga_setelah_diskon_member = harga_barang * (1 - diskon_member)

# Hitung diskon transaksi minimal (15% jika >= 500000)
if harga_barang >= 500000:
    diskon_transaksi = 0.15
    harga_setelah_diskon_transaksi = harga_barang * (1 - diskon_transaksi)
else:
    harga_setelah_diskon_transaksi = harga_barang

# Pilih diskon terbesar
harga_final = max(harga_setelah_diskon_member, harga_setelah_diskon_transaksi)

# Tambahkan biaya pengiriman
total_pembayaran = harga_final + biaya_pengiriman

result = total_pembayaran
```
~~~~

**Hasil** `560000.0`

Syarat minimal dan kedua harga setelah diskon benar. Kode memilih harga tertinggi lewat `max`, sehingga diskon terkecil yang berlaku. Ongkir ditambahkan pada tahap yang tepat. Akhiran `.0` juga berbeda dari format acuan, tetapi nilai sudah salah sebelum pemformatan.

### S4 · 2126 ms · 106 token

~~~~text
Electricity costs 2 dollars per unit for the first 100 units,
3 dollars per unit for the next 50 units, and 5 dollars per
unit beyond 150 units. A customer consumes 180 units.
A fixed service fee of 20 dollars is added afterward.
What is the total bill? Integer only.
~~~~

**Respons mentah**

~~~~text
units = 180
cost = 0
if units <= 100:
    cost = units * 2
elif units <= 150:
    cost = 100 * 2 + (units - 100) * 3
else:
    cost = 100 * 2 + 50 * 3 + (units - 150) * 5
fee = 20
result = cost + fee
~~~~

**Hasil** `520`

Ketiga lapisan tarif menghasilkan 200, 150, dan 150. Kode menambahkan biaya tetap 20 setelah menghitung konsumsi.

### S5 · 3579 ms · 197 token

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
```python
data = [
    ("A", 12, 50000, "active"),
    ("B", 8, 40000, "active"),
    ("C", 20, 30000, "inactive"),
    ("D", 15, 45000, "active"),
    ("E", 10, 60000, "active"),
    ("F", 18, 35000, "active")
]

filtered_products = [
    name for name, stock, price, status in data
    if status == "active" and stock >= 10 and price <= 50000
]

sorted_products = sorted(filtered_products, key=lambda x: data[filtered_products.index(x)][2])

result = ",".join(sorted_products)
```
~~~~

**Hasil** `F,D,A`

Hasil benar secara kebetulan. Ketiga syarat menyisakan A, D, F. Indeks pada daftar nama hasil filter dipakai untuk membaca harga dari baris A, B, C. D dan F mendapat 40000 dan 30000, padahal harganya 45000 dan 35000. Urutan relatif tetap sama.

### S6 · 2223 ms · 113 token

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
result = 0
for line in ["North,120,paid", "South,200,paid", "North,80,pending", "North,150,paid", "South,90,paid", "North,60,paid", "North,300,cancelled"]:
    region, amount, status = line.split(",")
    if region == "North" and status == "paid" and int(amount) >= 100:
        result += int(amount)
~~~~

**Hasil** `270`

Kode menguji wilayah, status, dan batas nominal per transaksi sebelum menjumlahkan 120 dan 150.

### S7 · 1523 ms · 56 token

~~~~text
Andi memiliki 12 buku. Budi memiliki 5 buku lebih banyak
daripada Andi. Citra memiliki dua kali jumlah buku Budi.
Kemudian Citra memberikan 7 bukunya kepada Andi.
Berapa selisih absolut jumlah buku Citra dan Andi setelah
pemberian tersebut? Jawab angka saja.
~~~~

**Respons mentah**

~~~~text
and = 12
budi = and + 5
citra = budi * 2
citra = citra - 7
and = and + 7
selisih = abs(citra - and)
result = selisih
~~~~

**Hasil** `SyntaxError`

Python menolak `and` sebagai nama variabel karena merupakan kata kunci. Secara tertulis, hubungan jumlah buku, pengurangan dan penambahan 7, lalu selisih absolut sudah tepat. Penilaian empat dimensi awal hanya berdasarkan teks. Program tidak diubah.

### S8 · 3292 ms · 181 token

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
import math

# Task durations
task_a_duration = 4
task_b_duration = 6
task_c_duration = 3
task_d_duration = 2

# Start times
start_time = 0

# Task A finishes at start_time + task_a_duration
finish_a = start_time + task_a_duration

# Tasks B and C start after A finishes
start_b = finish_a
start_c = finish_a

# Task B finishes at start_b + task_b_duration
finish_b = start_b + task_b_duration

# Task C finishes at start_c + task_c_duration
finish_c = start_c + task_c_duration

# Task D starts only after both B and C have finished
start_d = max(finish_b, finish_c)

# Project finishes when D finishes
project_finish = start_d + task_d

result = int(project_finish)
~~~~

**Hasil** `NameError`

Kedua cabang dimulai setelah A dan kode memilih waktu selesai paling akhir dengan benar. Pada penjumlahan terakhir, `task_d` tidak terdefinisi. Durasi yang dideklarasikan bernama `task_d_duration`. Sandbox melaporkan galat saat berjalan. Penyebab diidentifikasi dari kode.

## Kesimpulan sementara

1. **Ketepatan prosedur.** Pada delapan soal ini, 2/8 prosedur benar dan dapat dijalankan. Kecocokan jawaban saja memberi angka lebih tinggi, 3/8.
2. **Komponen paling sering gagal.** Pengaitan data atau variabel (S1, S5, S8) dan pemilihan operasi (S1, S2, S3) sama-sama gagal pada tiga kasus. S1 masuk kedua kategori.
3. **Batas eksekusi eksternal.** Python mengikuti rumus, prioritas, dan pengaitan data yang salah pada S1–S3 dan S5. Python juga tidak memperbaiki sintaks S7 atau rujukan variabel S8.
4. **Kelayakan prototipe.** Ya, sebatas prototipe riset kecil untuk menguji apakah kesalahan prosedur bisa dideteksi, terutama ketika keluaran tampak benar. Hasil ini belum mendukung penggunaan otomatis. Sampel kecil ini tidak mengukur keunggulan terhadap jawaban langsung atau kemampuan di luar delapan soal.
