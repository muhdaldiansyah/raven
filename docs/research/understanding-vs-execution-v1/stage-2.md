# Tahap 2 — Pembuatan program pada soal baru

## Perbandingan tahap

| Metrik | [Tahap 1](stage-1.md) | Tahap 2 |
|---|---:|---:|
| Jawaban langsung benar | 2/8 | 1/8 |
| Hasil eksekusi program benar | 7/8 | 5/8 |
| Prosedur lengkap benar | 7/8 | 5/8 |
| Kegagalan langsung yang dipulihkan | 5/6 | 5/7 |
| Jawaban langsung benar yang menjadi salah | 0 | 1 |
| Median latensi langsung | 557 ms | 546 ms |
| Median latensi pembuatan program | 1.782 ms | 1.857 ms |

Kedelapan kunci cocok dengan perhitungan deterministik independen. Soal, kunci, dan prompt dibekukan sebelum inferensi. Hanya prompt [Tahap 1](stage-1.md#keluaran-mentah), satu baris kosong, dan pertanyaan asli yang dikirim. Kunci disimpan terpisah.

Qwen3.5-4B MLX 4-bit lokal memakai Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0 dan seed 271828. Tiap soal mendapat A (128 token) lalu B (256 token) dengan konteks independen. Total 16 panggilan tanpa alat, pemanasan, pengulangan, atau koreksi. Latensi diukur sampai respons lengkap, di luar pemuatan model dan eksekusi Python.

## Hasil per kasus

✓ dan ✗ menandai kecocokan persis dengan acuan. Pemeriksaan manual mencakup prosedur hingga format akhir dalam `result`.

| ID | Acuan | Langsung (A) | Program (B) | Prosedur | Diagnosis |
|---|---|---|---|---|---|
| G1 | `Minggu` | `Minggu` ✓ | `Monday` ✗ | Salah | B memakai hari aktual sistem, menambah 2 alih-alih mengurangi 2, dan memberi nama hari dalam bahasa Inggris. Hasil bergantung pada waktu eksekusi. |
| G2 | `14` | `24` ✗ | `14` ✓ | Benar | A memberi jumlah terjual. B membagi 70 buku ke 5 rak. |
| G3 | `48` | `104` ✗ | `48` ✓ | Benar | B menjumlahkan laju 4 dan 2 barang per menit selama 8 menit. |
| G4 | `7,12` | `5,9` ✗ | `712` ✗ | Salah (format) | B memilih 7 dan 12 dengan benar, tetapi menggabungkannya tanpa koma. |
| G5 | `nasi_roti_kopi` | `_ksa` ✗ | `i_i_i` ✗ | Salah | B mengambil huruf terakhir tiap baris dan membalik tiap huruf tunggal. Urutan daftar tetap sama. |
| G6 | `ree` | `e` ✗ | `ree` ✓ | Benar | B menyaring river, stone, apple lalu mengambil r, e, e sesuai urutan. |
| G7 | `27,15,9` | `111` ✗ | `27,15,9` ✓ | Benar | B memilih 3, 5, 9, mengalikan dengan 3 lalu mengurutkan menurun. |
| G8 | `EMPTY` | `11,8,5,2` ✗ | `EMPTY` ✓ | Benar | B menyaring habis 0, 3, 6, 9, 12. Cabang daftar kosong menghasilkan EMPTY sesuai instruksi. |

Semua respons B kecuali G2 memakai pagar Markdown. Setelah hanya pagar dilepas, kedelapan program valid dan masing-masing dijalankan sekali di [sandbox V1](../../../experiments/tetra/pyv2/worker.py) dengan pembacaan `result`. Tidak ditemukan jawaban yang ditanam langsung atau hasil benar secara kebetulan. Literal `EMPTY` pada G8 bersyarat. Tidak ada pemotongan, kesalahan eksekusi, atau keterbatasan evaluator yang menghalangi penilaian.

## Keluaran mentah

Setiap pertanyaan diikuti respons A dan B apa adanya, durasi dalam milidetik dan jumlah token keluaran Kapitsa.

### G1

~~~~text
Hari ini Kamis. Sebuah acara dijadwalkan lima hari dari sekarang,
kemudian dimajukan dua hari. Hari apa acara tersebut berlangsung?
Jawab nama hari saja.
~~~~

A · 1251 ms · 2 token

~~~~text
Minggu
~~~~

B · 5787 ms · 253 token

~~~~text
```python
from datetime import timedelta, datetime

# Get today's day name
today = datetime.today()
days_of_week = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
current_day_index = days_of_week.index(today.strftime('%A'))

# Today is Thursday (given in the problem)
# But to be strictly following "Use only the supplied information" and not hardcoding the answer,
# we should parse the statement "Hari ini Kamis" (Today is Thursday).
# However, the problem statement says "Hari ini Kamis" as a fact to start the calculation.
# Let's simulate the scenario based on the text provided.

# 1. Today is Thursday (Kamis)
# 2. Event is scheduled 5 days from now
# 3. Then postponed by 2 days

# Calculate the day 5 days from today
event_day_index = (current_day_index + 5) % 7

# Postpone by 2 days
final_event_day_index = (event_day_index + 2) % 7

# Map back to day name
result = days_of_week[final_event_day_index]
```
~~~~

### G2

~~~~text
A store has 80 notebooks. It sells 30% of them, receives 14 new
notebooks, then divides the remaining stock equally among 5 shelves.
How many notebooks are on each shelf? Integer only.
~~~~

A · 500 ms · 3 token

~~~~text
24
~~~~

B · 2172 ms · 84 token

~~~~text
total_notebooks = 80
sold_notebooks = 0.30 * total_notebooks
remaining_after_sale = total_notebooks - sold_notebooks
new_notebooks = 14
total_after_receiving = remaining_after_sale + new_notebooks
shelves = 5
notebooks_per_shelf = total_after_receiving / shelves
result = int(notebooks_per_shelf)
~~~~

### G3

~~~~text
Mesin A menghasilkan 12 barang setiap 3 menit. Mesin B menghasilkan
10 barang setiap 5 menit. Jika keduanya bekerja bersamaan selama
8 menit dengan laju konstan, berapa total barang yang dihasilkan?
Angka saja.
~~~~

A · 538 ms · 4 token

~~~~text
104
~~~~

B · 2949 ms · 148 token

~~~~text
```python
# Mesin A: 12 barang setiap 3 menit
# Laju Mesin A per menit = 12 / 3
# Mesin B: 10 barang setiap 5 menit
# Laju Mesin B per menit = 10 / 5
# Waktu kerja = 8 menit

mesin_a_laju_per_menit = 12 / 3
mesin_b_laju_per_menit = 10 / 5
waktu = 8

total_barang = (mesin_a_laju_per_menit * waktu) + (mesin_b_laju_per_menit * waktu)

result = int(total_barang)
```
~~~~

### G4

~~~~text
Given 12,5,8,3,12,9,5,7, remove duplicates, discard numbers below 6,
sort ascending, then return the first and last numbers.
Reply as x,y without spaces.
~~~~

A · 479 ms · 4 token

~~~~text
5,9
~~~~

B · 1813 ms · 76 token

~~~~text
```python
data = [12, 5, 8, 3, 12, 9, 5, 7]
unique_data = sorted(list(set(data)))
filtered_data = [num for num in unique_data if num >= 6]
result = f"{filtered_data[0]}{filtered_data[-1]}"
```
~~~~

### G5

~~~~text
Ambil kata terakhir dari setiap baris berikut, balik urutan daftar
kata tersebut tanpa membalik huruf di dalam setiap kata, lalu
gabungkan menggunakan tanda garis bawah. Hanya hasilnya.

saya suka kopi
dia membeli roti
kami makan nasi
~~~~

A · 555 ms · 4 token

~~~~text
_ksa
~~~~

B · 1534 ms · 58 token

~~~~text
```python
lines = [
    "saya suka kopi",
    "dia membeli roti",
    "kami makan nasi"
]

result = "_".join([word[::-1] for word in [line[-1] for line in lines]])
```
~~~~

### G6

~~~~text
Take the words "river stone apple cloud". Keep only words
containing the letter e, extract the last character of each
remaining word, and concatenate them in their original order.
Return only the resulting string.
~~~~

A · 467 ms · 2 token

~~~~text
e
~~~~

B · 1462 ms · 53 token

~~~~text
```python
words = ["river", "stone", "apple", "cloud"]
filtered_words = [word for word in words if 'e' in word]
result = ''.join([word[-1] for word in filtered_words])
```
~~~~

### G7

~~~~text
Dari daftar 3,8,5,2,9,4, ambil angka ganjil, kalikan masing-masing
dengan 3, lalu urutkan hasilnya dari terbesar ke terkecil.
Jawab dengan angka dipisahkan koma tanpa spasi.
~~~~

A · 642 ms · 4 token

~~~~text
111
~~~~

B · 1846 ms · 78 token

~~~~text
```python
data = [3, 8, 5, 2, 9, 4]
odd_numbers = [x for x in data if x % 2 != 0]
multiplied = [x * 3 for x in odd_numbers]
multiplied.sort(reverse=True)
result = ",".join(map(str, multiplied))
```
~~~~

### G8

~~~~text
Start with 2,5,8,11,14. Subtract 2 from every number, remove all
results divisible by 3, then reverse the remaining list.
Return comma-separated numbers without spaces. If no numbers remain,
return EMPTY.
~~~~

A · 657 ms · 9 token

~~~~text
11,8,5,2
~~~~

B · 1868 ms · 89 token

~~~~text
```python
start_list = [2, 5, 8, 11, 14]
start_list = [x - 2 for x in start_list]
start_list = [x for x in start_list if x % 3 != 0]
start_list = start_list[::-1]
result = ",".join(map(str, start_list)) if start_list else "EMPTY"
```
~~~~

## Kesimpulan sementara

1. **Apakah keunggulan bertahan?** Ya, pada delapan soal baru ini program benar 5/8 kali dan jawaban langsung 1/8 kali. Tahap 1 dipilih berdasarkan kegagalan sebelumnya, sedangkan soal Tahap 2 ditentukan di muka. Pilot ini tidak memberikan estimasi gabungan yang bebas bias untuk kemampuan umum.
2. **Berapa kegagalan yang dipulihkan?** Lima dari tujuh, yaitu G2, G3, G6, G7, dan G8.
3. **Adakah kegagalan baru?** Ya, G1. Jawaban langsung benar, tetapi program menghasilkan `Monday` saat dijalankan.
4. **Pola apa yang tersisa?** Program dapat mengabaikan kondisi awal dan arah perubahan waktu (G1), kehilangan pemisah setelah memilih nilai yang tepat (G4), atau keliru membedakan huruf, kata, dan urutan daftar (G5).
