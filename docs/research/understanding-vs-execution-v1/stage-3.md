# Tahap 3 — Prediksi Qwen dan eksekusi Python

**Qwen tidak memprediksi hasil Python dengan tepat pada satu pun dari tujuh program yang dapat dibandingkan.** Pada lima di antaranya, Python menghasilkan jawaban yang benar untuk soal asli.

## Ringkasan

| Metrik | Hasil |
|---|---:|
| Akurasi A · jawaban langsung dari Tahap 2 | 1/8 |
| Akurasi B · hasil Python dari Tahap 2 | 5/8 |
| Akurasi C · prediksi Qwen terhadap kunci soal | 0/8 |
| Kecocokan C dengan B · G2–G8 | 0/7 |
| Median latensi C · semua kasus | 873 ms |
| Estimasi median pembuatan program + C · semua kasus | 2,763 detik |

Latensi gabungan adalah median dari delapan jumlah berpasangan per ID. Durasi pembuatan program B yang tercatat dalam milidetik di [Tahap 2](stage-2.md) ditambah durasi C pada tahap ini. Keduanya diukur terpisah. Waktu eksekusi Python dan pemuatan model tidak termasuk.

## Perbandingan per kasus

| ID | Acuan | A · Langsung | B · Python | C · Qwen | Kecocokan C dengan B |
|---|---|---|---|---|---|
| G1 | `Minggu` | `Minggu` | `Monday` | `Saturday` | Tidak dinilai |
| G2 | `14` | `24` | `14` | `15` | Tidak cocok |
| G3 | `48` | `104` | `48` | `40` | Tidak cocok |
| G4 | `7,12` | `5,9` | `712` | `67` | Tidak cocok |
| G5 | `nasi_roti_kopi` | `_ksa` | `i_i_i` | `su` | Tidak cocok |
| G6 | `ree` | `e` | `ree` | `e` | Tidak cocok |
| G7 | `27,15,9` | `111` | `27,15,9` | `9,8,6` | Tidak cocok |
| G8 | `EMPTY` | `11,8,5,2` | `EMPTY` | `11,8,5` | Tidak cocok |

**G1 dinilai terpisah.** Program membaca `datetime.today()`. Tahap 2 mencatat hasil `Monday`, tetapi tidak merekam waktu sistem saat pemanggilan. Qwen memprediksi `Saturday` tanpa tambahan informasi waktu. G1 tetap dihitung untuk akurasi terhadap kunci dan latensi. Tanpa kondisi waktu yang sama, perbedaan ini tidak dapat dinilai sebagai kesalahan simulasi.

## Metode dan respons mentah C

Delapan panggilan lokal memakai Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0, seed 271828, dan batas 128 token. Setiap panggilan memakai konteks baru tanpa alat atau pengulangan. Setelah instruksi berikut dan satu baris kosong, model hanya menerima kode asli B beserta komentarnya. Hanya pagar Markdown yang dilepas. Tidak ada program yang dibuat atau dijalankan ulang.

> Read the following Python program carefully. Without running the code, determine the exact final value of the variable result. Return only its value, without explanations or quotes.

G1 · 2133 ms · 2 token keluaran · B + C ≈ 7920 ms

```text
Saturday
```

G2 · 873 ms · 3 token keluaran · B + C ≈ 3045 ms

```text
15
```

G3 · 872 ms · 3 token keluaran · B + C ≈ 3821 ms

```text
40
```

G4 · 825 ms · 3 token keluaran · B + C ≈ 2638 ms

```text
67
```

G5 · 684 ms · 2 token keluaran · B + C ≈ 2218 ms

```text
su
```

G6 · 573 ms · 2 token keluaran · B + C ≈ 2035 ms

```text
e
```

G7 · 878 ms · 6 token keluaran · B + C ≈ 2724 ms

```text
9,8,6
```

G8 · 934 ms · 7 token keluaran · B + C ≈ 2802 ms

```text
11,8,5
```

## Kesimpulan sementara

Pada G2, G3, G6, G7, dan G8, program yang ditulis Qwen sudah benar, tetapi Qwen gagal memprediksi hasilnya. Misalnya, pada G8 semua angka habis tersaring. Python menghasilkan `EMPTY`, sedangkan Qwen masih menyebut tiga angka. Pada G4 dan G5, Qwen juga gagal meniru keluaran program yang keliru.

Dalam sampel ini, eksekusi Python memberi lima jawaban benar tambahan dibandingkan prediksi Qwen atas kode yang sama. Eksekusi eksternal tetap mengikuti kesalahan kode, termasuk koma yang hilang pada G4. Satu prediksi per program dalam konteks baru belum cukup untuk menentukan penyebab kesalahan atau mengukur kemampuan umum model.
