# Tahap 1 — Pemahaman dan eksekusi

**Program yang benar memulihkan 5 dari 6 jawaban langsung yang salah.** Kedua soal yang dijawab benar secara langsung juga menghasilkan program yang benar.

## Ringkasan

| Metrik | Hasil |
|---|---:|
| Jawaban langsung benar | 2/8 |
| Hasil eksekusi program benar | 7/8 |
| Prosedur benar menurut pemeriksaan manual | 7/8 |
| Kegagalan langsung yang dipulihkan program benar | 5/6 |
| Median latensi langsung | 557 ms |
| Median latensi pembuatan program | 1.782 ms |

Sampel yang dikonfirmasi terdiri dari lima soal [History](../../../benchmarks/model_evaluation_v1/tasks.py) dan tiga soal [Transfer](../../../benchmarks/intelligence_attribution_v1_1/fresh.py). Setiap soal menerima satu panggilan A lalu satu B dengan konteks terpisah, tanpa alat, kunci jawaban, atau pengulangan. Total 16 panggilan lokal memakai Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0 dan seed 271828. Latensi mencakup permintaan hingga respons lengkap, termasuk panggilan pertama tanpa pemanasan. Pemuatan model dan eksekusi Python dikecualikan.

## Perbandingan per kasus

Tanda ✓ menunjukkan kecocokan dengan acuan dan ✗ menunjukkan kesalahan. Kolom prosedur menilai langkah dalam kode B.

| Kasus | Acuan | Langsung (A) | Hasil program (B) | Prosedur | Diagnosis |
|---|---|---|---|---|---|
| id2 | `Senin` | `Jumat` ✗ | `Senin` ✓ | Benar | Selasa − 2 hari + 1 hari, dengan indeks modulo 7. |
| math3 | `18` | `18` ✓ | `18` ✓ | Benar | Pencarian dari 1 berhenti pada bilangan pertama yang memenuhi kedua syarat sisa bagi. |
| math4 | `18` | `18` ✓ | `18` ✓ | Benar | Kebalikan laju bersih 1/6 − 1/9 menghasilkan 18 jam. |
| step1 | `7,2` | `4,7` ✗ | `7,2` ✓ | Benar | Urutan menurun tanpa duplikat adalah 9, 7, 4, 2, 1. Indeks 1 dan 3 tepat. |
| step2 | `kaca-meja-buku` | `buku-terbang` ✗ | `ukub-ajem-acak` ✗ | Salah | Kode membalik huruf tiap kata kedua. Soal meminta urutan ketiga kata dibalik. |
| arith3 | `4` | `11` ✗ | `4` ✓ | Benar | Sembilan kursi semula kosong, lalu lima terisi. |
| step3 | `1,6,4` | `4,2,1` ✗ | `1,6,4` ✓ | Benar | Bilangan genap dibagi dua menjadi 4, 6, 1 lalu urutannya dibalik. |
| step4 | `adjm` | `apeldukumangga` ✗ | `adjm` ✓ | Benar | Kode mengurutkan empat kata lalu mengambil inisialnya. A menggabungkan tiga kata utuh. |

Lima respons B (id2, step2, arith3, step3, step4) memakai pagar Markdown sehingga teks mentahnya tidak valid sebagai berkas Python. Hanya pagar tersebut yang dilepas. Tiga respons lainnya langsung berupa Python. Semua kode valid dan dijalankan sekali di [sandbox V1](../../../experiments/tetra/pyv2/worker.py) setelah pemeriksaan, dengan tambahan pembacaan `result` untuk mencatat nilainya. Satu-satunya impor, `datetime.timedelta` pada id2, sudah tersedia di sandbox dan tidak dipakai. Tidak ada eksekusi yang tidak didukung, keluaran terpotong, atau hasil benar dengan prosedur yang tampak keliru.

## Keluaran mentah

Pertanyaan asli ditambahkan setelah satu baris kosong pada setiap instruksi berikut. Jumlah token adalah token keluaran menurut Kapitsa.

A · maksimum 128 token

```text
Answer the following question directly. Return only the final answer.
```

B · maksimum 256 token

```text
Write a short Python program that solves the following problem.
Store the final answer in a variable named result.
Return only Python code. Do not calculate the final answer manually.
Do not hardcode the answer. Use only the supplied information.
Python code output takes precedence over the original question's answer-format instructions. Preserve the requested result format in the variable named result.
```

### id2

```text
Rapat semula Selasa digeser dua hari lebih awal, lalu ditunda sehari. Hari apa akhirnya? Jawab nama hari saja.
```

A · 1158 ms · 2 token

~~~~text
Jumat
~~~~

B · 3850 ms · 178 token

~~~~text
```python
from datetime import timedelta

# Start with Tuesday
start_day = "Selasa"
days_map = {
    "Senin": 0,
    "Selasa": 1,
    "Rabu": 2,
    "Kamis": 3,
    "Jumat": 4,
    "Sabtu": 5,
    "Minggu": 6
}

# Convert start day to numeric value
current_day_num = days_map[start_day]

# Shift two days earlier
current_day_num -= 2

# Delay by one day
current_day_num += 1

# Normalize to 0-6 range
current_day_num = current_day_num % 7

# Convert back to day name
result = [k for k, v in days_map.items() if v == current_day_num][0]
```
~~~~

### math3

```text
Smallest positive integer n with n mod 5 = 3 and n mod 7 = 4? Integer only.
```

A · 422 ms · 3 token

~~~~text
18
~~~~

B · 1409 ms · 37 token

~~~~text
result = 1
while True:
    if result % 5 == 3 and result % 7 == 4:
        break
    result += 1
~~~~

### math4

```text
A tank fills in 6 hours. A drain empties it in 9 hours. Both open, how many hours from empty to full? Integer only.
```

A · 507 ms · 3 token

~~~~text
18
~~~~

B · 1587 ms · 46 token

~~~~text
fill_rate = 1 / 6
drain_rate = 1 / 9
net_rate = fill_rate - drain_rate
hours_to_full = 1 / net_rate
result = int(hours_to_full)
~~~~

### step1

```text
Sort descending, remove duplicates, then keep the second and fourth: 4,9,2,4,7,1,9. Reply as x,y without spaces.
```

A · 528 ms · 4 token

~~~~text
4,7
~~~~

B · 1749 ms · 61 token

~~~~text
data = [4, 9, 2, 4, 7, 1, 9]
sorted_data = sorted(data, reverse=True)
unique_data = list(dict.fromkeys(sorted_data))
result = f"{unique_data[1]},{unique_data[3]}"
~~~~

### step2

```text
Ambil kata kedua setiap baris, balik urutan hasil, gabungkan dengan tanda - tanpa spasi. Hanya hasil.
merah buku
biru meja
hijau kaca
```

A · 681 ms · 6 token

~~~~text
buku-terbang
~~~~

B · 2024 ms · 79 token

~~~~text
```python
lines = [
    "merah buku",
    "biru meja",
    "hijau kaca"
]

results = []
for line in lines:
    second_word = line.split()[1]
    reversed_word = second_word[::-1]
    results.append(reversed_word)

result = "-".join(results)
```
~~~~

### arith3

```text
Ada 36 kursi. Seperempat kosong, lalu lima tamu datang dan duduk. Berapa kursi masih kosong? Angka saja.
```

A · 467 ms · 3 token

~~~~text
11
~~~~

B · 1814 ms · 50 token

~~~~text
```python
total_kursi = 36
kosong_awal = total_kursi // 4
tamu = 5
kosong_baru = kosong_awal - tamu
result = kosong_baru
```
~~~~

### step3

```text
Keep the even numbers, halve each, then reverse the result. Input 8,5,12,7,2. Reply with comma-separated digits only.
```

A · 586 ms · 6 token

~~~~text
4,2,1
~~~~

B · 1825 ms · 75 token

~~~~text
```python
input_list = [8, 5, 12, 7, 2]
filtered = [x for x in input_list if x % 2 == 0]
halved = [x // 2 for x in filtered]
result = ",".join(str(x) for x in reversed(halved))
```
~~~~

### step4

```text
Urutkan alfabetis kata ini, lalu tulis huruf pertama setiap kata tanpa pemisah: mangga apel jambu duku. Hanya hasilnya.
```

A · 607 ms · 7 token

~~~~text
apeldukumangga
~~~~

B · 1433 ms · 45 token

~~~~text
```python
text = "mangga apel jambu duku"
words = text.split()
sorted_words = sorted(words)
result = ''.join(word[0] for word in sorted_words)
```
~~~~

## Kesimpulan awal

Ya. Pada id2, step1, arith3, step3, dan step4, Qwen menghasilkan langkah yang benar meski jawaban langsungnya salah. Selisih ini konsisten dengan kesulitan menjalankan rangkaian operasi atau menyusun jawaban akhir. Penyebab tiap kesalahan A tetap belum diketahui karena A hanya menampilkan hasil akhir dan instruksi B juga mengubah cara model merumuskan solusi.

Pada step2, kesalahan sudah terlihat sebelum eksekusi. Program memilih kata yang tepat tetapi membalik hurufnya. Penyebab jawaban langsung `buku-terbang` belum jelas. Delapan soal ini dipilih dari kegagalan terdahulu. Hasilnya tidak mengukur kemampuan umum atau membuktikan pemahaman semantik menyeluruh.
