# Tahap 4 — Simulasi Python dengan nilai antara

**Pencatatan nilai antara memulihkan G2 dan G7.** Pada lima program lainnya, hasil simulasi tetap berbeda dari keluaran Python.

## Perbandingan G2–G8

| Metrik | Arm C | Arm D |
|---|---:|---:|
| Kecocokan dengan hasil Python | 0/7 | 2/7 |
| Jawaban benar terhadap soal asli | 0/7 | 2/7 |
| Kegagalan simulasi C yang dipulihkan | — | 2/7 |
| Median latensi | 872 ms | 1.886 ms |
| Median token keluaran | 3 | 77 |

Median C dihitung ulang dari [Tahap 3](stage-3.md) tanpa G1 karena waktu sistemnya tidak tercatat. D memakai tujuh program asli [Tahap 2](stage-2.md), termasuk komentar dan kesalahan kode. Hanya pagar Markdown yang dilepas. Setiap panggilan menerima instruksi pencatatan nilai dan kode saja, dalam konteks baru. Tidak ada inferensi lama atau eksekusi Python yang diulang.

Qwen3.5-4B MLX 4-bit lokal, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0, seed 271828. Tujuh panggilan D tanpa alat atau percobaan ulang menggunakan batas 384 token, naik dari 128 pada C.

## Hasil per kasus

Nilai setelah `RESULT:` dibandingkan persis dengan keluaran Python untuk menilai simulasi dan dengan kunci soal untuk menilai jawaban. Pada G4 dan G5, simulasi yang tepat harus mengikuti kesalahan program. Nilai antara diperiksa manual. Daftar hasil transformasi diterima sebagai catatan ringkas iterasi.

| ID | Python | Arm C | Arm D | Cocok dengan Python | Kesalahan pertama yang terlihat |
|---|---|---|---|---|---|
| G2 | `14` | `15` | `14` | Ya | Tidak ada. Semua nilai sesuai. |
| G3 | `48` | `40` | `40` | Tidak | Hitungan `total_barang` salah. Laju dan waktu benar, tetapi 4 × 8 + 2 × 8 = 48, bukan 40. |
| G4 | `712` | `67` | `812` | Tidak | Filter `num >= 6` membuang 7. Daftar seharusnya `[7, 8, 9, 12]`. |
| G5 | `i_i_i` | `su` | `pofok_uskays_otir_ibmalem_aid_isan_kamak_imak` | Tidak | Ekstraksi `line[-1]` seharusnya menghasilkan tiga huruf i. Jejak tidak lengkap dan menampilkan ekspresi alih-alih nilai konkret. |
| G6 | `ree` | `e` | `r` | Tidak | Filter benar. Saat mengambil huruf terakhir dan menggabungkannya, hanya r tercatat berulang. Dua e hilang. |
| G7 | `27,15,9` | `9,8,6` | `27,15,9` | Ya | Tidak ada. Seleksi, perkalian, urutan menurun, dan pemisah benar. |
| G8 | `EMPTY` | `11,8,5` | `9,6,0` | Tidak | Filter `x % 3 != 0` mempertahankan 0, 6, 9. Semua elemen habis dibagi 3 sehingga daftar seharusnya kosong. |

G2 dan G7 memiliki jejak serta hasil yang benar. G5 tidak mencatat hasil ekstraksi dan pembalikan secara konkret. Pada G6, jejak tidak memisahkan ekstraksi dari penggabungan sehingga sumber persis hilangnya dua huruf tidak dapat dipastikan. Tidak ada kasus dengan semua nilai antara benar lalu hanya salah menyalin hasil akhir. Ketujuh respons memiliki baris akhir sesuai format, tanpa pemotongan token.

## Jejak mentah Arm D

### G2 · 2515 ms · 77 token

```text
total_notebooks = 80
sold_notebooks = 24.0
remaining_after_sale = 56.0
new_notebooks = 14
total_after_receiving = 70.0
shelves = 5
notebooks_per_shelf = 14.0
result = 14

RESULT: 14
```

### G3 · 1872 ms · 56 token

```text
mesin_a_laju_per_menit = 4.0
mesin_b_laju_per_menit = 2.0
waktu = 8
total_barang = 40.0
result = 40

RESULT: 40
```

### G4 · 1855 ms · 80 token

```text
data = [12, 5, 8, 3, 12, 9, 5, 7]
unique_data = [3, 5, 7, 8, 9, 12]
filtered_data = [8, 9, 12]
result = 812

RESULT: 812
```

### G5 · 2357 ms · 71 token

```text
lines = ["saya suka kopi", "dia membeli roti", "kami makan nasi"]
result = "_".join(["pofok uskays", "otir ibmalem aid", "isan kamak imak"])
RESULT: pofok_uskays_otir_ibmalem_aid_isan_kamak_imak
```

### G6 · 1623 ms · 56 token

```text
words = ["river", "stone", "apple", "cloud"]
filtered_words = ["river", "stone", "apple"]
result = 'r'
result = 'r'
result = 'r'
result = 'r'
RESULT: r
```

### G7 · 1894 ms · 86 token

```text
data = [3, 8, 5, 2, 9, 4]
odd_numbers = [3, 5, 9]
multiplied = [9, 15, 27]
multiplied = [27, 15, 9]
result = 27,15,9
RESULT: 27,15,9
```

### G8 · 1886 ms · 85 token

```text
start_list = [2, 5, 8, 11, 14]
start_list = [0, 3, 6, 9, 12]
start_list = [0, 6, 9]
start_list = [9, 6, 0]
result = 9,6,0

RESULT: 9,6,0
```

## Kesimpulan sementara

1. Kecocokan naik dari 0/7 menjadi 2/7 pada sampel ini. Tujuh kasus dan perubahan batas token belum cukup untuk mengisolasi pengaruh pencatatan nilai.
2. Kesalahan pertama terlihat saat menghitung total (G3), menyaring angka (G4, G8), serta mengambil atau menggabungkan karakter (G5, G6).
3. Kelima kasus itu tetap gagal. Pada G3 dan G6, langkah awal yang benar tidak menjamin hasil akhir yang benar.
4. Median latensi bertambah sekitar 1.014 ms per program, dari 872 menjadi 1.886 ms (2,16 kali). Angka ini membandingkan dua median inferensi tanpa waktu pembuatan program.
