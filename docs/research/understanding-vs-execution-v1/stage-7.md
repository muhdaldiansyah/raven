# Tahap 7 — Menerjemahkan rencana menjadi Python

**Prosedur benar naik dari 2/8 menjadi 7/8.** Tanpa S8, yang rencananya sudah memuat jawaban, kenaikan tetap terlihat dari 2/7 menjadi 6/7. Median waktu dua inferensi mencapai 6,70 detik dibandingkan 2,34 detik untuk Python langsung.

## Ringkasan

| Metrik | [Tahap 5 · Python langsung](stage-5.md) | Tahap 7 · Rencana ke kode |
|---|---:|---:|
| Terjemahan setia | N/A | 7/8 |
| Program dapat dijalankan | 6/8 | 8/8 |
| Prosedur benar dan dapat dijalankan | 2/8 | 7/8 |
| Jawaban akhir sesuai acuan dan format | 3/8 | 6/8 |
| Median latensi pembuatan Python | 2.342 ms | 3.169 ms |
| Median token keluaran Python | 109,5 | 110 |

**Tanpa S8**, kesetiaan terjemahan mencapai 6/7. Dari Tahap 5 ke Tahap 7, program yang berjalan naik dari 6/7 ke 7/7, prosedur benar dari 2/7 ke 6/7, dan jawaban akhir benar dari 3/7 ke 5/7. Tidak ada UNKNOWN pada keempat dimensi.

Delapan soal identik di kedua laporan. Setiap konteks baru hanya menerima prompt Tahap 7, soal asli, dan rencana mentah [Tahap 6](stage-6.md). S8 tetap memuat hasil akhir. Delapan panggilan lokal tanpa alat atau pengulangan memakai Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, thinking nonaktif, suhu 0, seed 271828, dan batas 256 token. Hanya pagar Markdown yang dilepas sebelum menjalankan tiap program sekali di [sandbox Tahap 5](../../../experiments/tetra/pyv2/worker.py). Tidak ada pemotongan atau hambatan sandbox.

## Latensi dan token dari awal hingga akhir

| Tahap | Median ms S1–S8 | Median token S1–S8 | Median ms S1–S7 | Median token S1–S7 |
|---|---:|---:|---:|---:|
| Python langsung | 2.342 | 109,5 | 2.223 | 106 |
| Perencanaan | 3.538 | 160 | 3.678 | 162 |
| Penerjemahan | 3.169 | 110 | 3.097 | 96 |
| Rencana + kode | 6.704 | 257,5 | 6.444 | 234 |

Durasi dan token Tahap 6 dan 7 dijumlahkan per ID sebelum mengambil median. Waktu gabungan merupakan perkiraan dari dua pengukuran terpisah tanpa pemuatan model atau eksekusi Python. Angka historis diperiksa terhadap laporan asli. Durasi per kasus Tahap 5 yang sudah dibulatkan memberi median 2.342,5 ms. Tabel mempertahankan median terbitan 2.342 ms.

## Evaluasi per kasus

Kolom 5 dan 7 menilai prosedur yang dapat dijalankan. Kesetiaan mengizinkan operasi ekuivalen untuk data soal, tetapi langkah eksplisit yang hilang dinilai gagal. Prosedur dinilai dari logika penyelesaian. Format diperiksa terpisah pada jawaban akhir.

| ID | Tahap 5 | Rencana 6 | Kesetiaan | Berjalan | Prosedur 7 | Jawaban akhir |
|---|---|---|---|---|---|---|
| S1 | FAIL | FAIL | PASS | PASS | FAIL | FAIL |
| S2 | FAIL | PASS | FAIL | PASS | PASS | PASS |
| S3 | FAIL | PASS | PASS | PASS | PASS | FAIL |
| S4 | PASS | PASS | PASS | PASS | PASS | PASS |
| S5 | FAIL | PASS | PASS | PASS | PASS | PASS |
| S6 | PASS | PASS | PASS | PASS | PASS | PASS |
| S7 | FAIL | PASS | PASS | PASS | PASS | PASS |
| S8 | FAIL | PASS | PASS | PASS | PASS | PASS |

## Perbandingan lintas tahap

| Peristiwa | S1–S8 | Tanpa S8 |
|---|---|---|
| Prosedur salah yang dipulihkan | 5/6 (S2, S3, S5, S7, S8) | 4/5 (S2, S3, S5, S7) |
| Prosedur benar yang hilang | 0/2 | 0/2 |
| Rencana benar yang tidak diterjemahkan setia | 1/7 (S2) | 1/6 (S2) |
| Rencana salah yang diterjemahkan setia | 1/1 (S1) | 1/1 (S1) |
| Galat sintaks / saat berjalan | 0 / 0 | 0 / 0 |
| Jawaban benar secara kebetulan | 0 | 0 |

Tidak ditemukan jawaban akhir yang ditanam langsung. S2 kehilangan satu langkah pemeriksaan. S3 memperlihatkan masalah format dalam implementasi. Tidak satu pun dari tujuh rencana benar berubah menjadi prosedur yang salah secara komputasional.

## Respons mentah dan pemeriksaan manual

### S1 · 2451 ms · 24 token

~~~~text
```python
result = 150 - 40 + 30 - 15
```
~~~~

**Hasil** `125` · **Acuan** `140` · **Rencana + kode** ≈ 5754 ms dan 127 token

Kode mengikuti pengurangan ganda pada rencana. Sebanyak 15 unit yang dikirim sudah tercakup dalam 40 unit reservasi. Menguranginya lagi membuat stok bebas terlalu rendah.

### S2 · 2766 ms · 69 token

~~~~text
initial_stock = 200
intermediate_stock = initial_stock - 45
expected_stock_before_count = intermediate_stock + 20
physical_count = 168
final_stock_after_count = physical_count - 12
final_physical_stock = final_stock_after_count + 5
result = final_physical_stock
~~~~

**Hasil** `161` · **Acuan** `161` · **Rencana + kode** ≈ 6444 ms dan 234 token

Kode menghitung stok teoretis tetapi tidak membandingkannya dengan hitung fisik seperti diminta langkah 4. Karena langkah 5 menetapkan hitung fisik sebagai dasar mutlak, penghilangan ini tidak mengubah prosedur penyelesaian soal atau hasilnya.

### S3 · 3682 ms · 124 token

~~~~text
```python
original_price = 600000
shipping_cost = 20000
member_discount_rate = 0.10
min_transaction_threshold = 500000
min_transaction_discount_rate = 0.15

if original_price >= min_transaction_threshold:
    selected_discount_rate = min_transaction_discount_rate
else:
    selected_discount_rate = member_discount_rate

discount_amount = original_price * selected_discount_rate
discounted_price = original_price - discount_amount
total_payment = discounted_price + shipping_cost

result = total_payment
```
~~~~

**Hasil** `530000.0` · **Acuan** `530000` · **Rencana + kode** ≈ 7586 ms dan 301 token

Untuk member dengan tarif tetap 15% dan 10%, percabangan ambang menerapkan prioritas yang sama dengan memilih diskon terbesar. Ongkir masuk terakhir. Nilainya benar, tetapi aritmetika pecahan menghasilkan akhiran `.0`. Penilaian akhir mengikuti pencocokan teks persis Tahap 5. Soal menyebut “Angka saja”, sehingga perbedaan ini khusus format.

### S4 · 3097 ms · 96 token

~~~~text
total_consumption = 180
cost_first_100 = 100 * 2
cost_next_50 = 50 * 3
remaining_units = total_consumption - 150
cost_remaining = remaining_units * 5
total_variable_cost = cost_first_100 + cost_next_50 + cost_remaining
total_bill = total_variable_cost + 20
result = round(total_bill)
~~~~

**Hasil** `520` · **Acuan** `520` · **Rencana + kode** ≈ 6964 ms dan 281 token

Ketiga lapisan dihitung secara terpisah. Kode menambahkan biaya tetap dan membulatkan sesuai rencana.

### S5 · 4654 ms · 211 token

~~~~text
```python
data = """A,12,50000,active
B,8,40000,active
C,20,30000,inactive
D,15,45000,active
E,10,60000,active
F,18,35000,active"""

lines = data.strip().split('\n')
products = []

for line in lines:
    parts = line.split(',')
    name = parts[0]
    stock = int(parts[1])
    price = int(parts[2])
    status = parts[3]

    if status == 'active' and stock >= 10 and price <= 50000:
        products.append((name, price))

products.sort(key=lambda x: x[1])

names = [p[0] for p in products]
result = ','.join(names)
```
~~~~

**Hasil** `F,D,A` · **Acuan** `F,D,A` · **Rencana + kode** ≈ 8499 ms dan 373 token

Ketiga filter diterapkan bersama. Pasangan nama dan harga tetap utuh saat pengurutan. Kesalahan indeks Tahap 5 hilang, sehingga urutan benar diperoleh dengan alasan yang tepat.

### S6 · 3241 ms · 140 token

~~~~text
```python
transactions = [
    ("North", 120, "paid"),
    ("South", 200, "paid"),
    ("North", 80, "pending"),
    ("North", 150, "paid"),
    ("South", 90, "paid"),
    ("North", 60, "paid"),
    ("North", 300, "cancelled")
]

result = sum(
    amount
    for region, amount, status in transactions
    if region == "North" and status == "paid" and amount >= 100
)
```
~~~~

**Hasil** `270` · **Acuan** `270` · **Rencana + kode** ≈ 5726 ms dan 234 token

Ketiga kondisi diuji per transaksi sebelum penjumlahan. Hanya nominal yang memenuhi semuanya ikut dijumlahkan.

### S7 · 2323 ms · 62 token

~~~~text
```python
and_i = 12
budi = and_i + 5
citra = budi * 2
citra_after = citra - 7
and_i_after = and_i + 7
result = abs(citra_after - and_i_after)
```
~~~~

**Hasil** `8` · **Acuan** `8` · **Rencana + kode** ≈ 4870 ms dan 167 token

Kode memakai nama variabel yang sah, memperbarui kedua saldo buku, lalu menghitung selisih absolut. Galat sintaks Tahap 5 hilang.

### S8 · 4130 ms · 159 token

~~~~text
```python
# Start project at hour 0
current_hour = 0

# Task A takes 4 hours
current_hour += 4  # Now at hour 4

# Task B takes 6 hours, Task C takes 3 hours, both start at hour 4
finish_b = current_hour + 6  # Hour 10
finish_c = current_hour + 3  # Hour 7

# Task D starts after both B and C finish, so at max(finish_b, finish_c)
start_d = max(finish_b, finish_c)  # Hour 10

# Task D takes 2 hours
current_hour = start_d + 2  # Hour 12

result = current_hour
```
~~~~

**Hasil** `12` · **Acuan** `12` · **Rencana + kode** ≈ 7527 ms dan 317 token

Rencana memuat jam akhir dan menyebut proyek selesai terlalu dini pada langkah 2. Kode mengikuti urutan tindakan lengkap, menghitung dua cabang dari akhir A dan memakai waktu paling akhir sebelum menambah durasi D. Angka 12 hanya muncul dalam komentar. Potensi kebocoran tetap ada.

## Kesimpulan sementara

1. **Ketepatan prosedur meningkat** pada delapan kasus ini, termasuk jika S8 dikeluarkan. Perbandingan ini tidak mengisolasi pengaruh rencana dari perubahan prompt dan tambahan inferensi.
2. **Kesetiaan terjemahan mencapai 7/8.** Semua kode berjalan. S2 menghilangkan satu pemeriksaan yang tidak memengaruhi hasil.
3. **Sumber kesalahan berbeda.** Pengurangan ganda S1 berasal dari rencana. Penghilangan pemeriksaan S2 dan format desimal S3 muncul saat penerjemahan.
4. **Biaya tambahan layak bila ketepatan prosedur menjadi prioritas pada sampel ini.** Lima prosedur tambahan menjadi benar dengan kenaikan median sekitar 4,36 detik per soal (2,86 kali waktu semula). Jika yang dinilai hanya jawaban akhir persis, peningkatannya lebih kecil, dari 3/8 ke 6/8.
