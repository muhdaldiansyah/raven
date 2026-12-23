# Tahap 10 — Representasi eksplisit perubahan keadaan

**Tiga dari empat rencana yang sebelumnya gagal kini benar secara semantik.** H1, H2, dan H5 pulih. S1 masih salah melacak pengiriman. Tidak satu pun respons baru mematuhi larangan menghitung nilai antara.

## Ringkasan

| Metrik | Rencana lama | Keadaan eksplisit |
|---|---:|---:|
| A · Identifikasi entitas | 4/4 | 4/4 |
| B · Keadaan awal | 2/4 | 4/4 |
| D · Konsistensi hubungan | 0/4 | 3/4 |
| C · Transisi keadaan | 0/4 | 3/4 |
| E · Operasi untuk tujuan akhir | 1/4 | 4/4 |
| F · Rencana benar secara keseluruhan | 0/4 | 3/4 |
| Kegagalan yang dipulihkan | — | 3/4 |
| Respons terpotong | 0/4 | 1/4 |
| Median token keluaran | 152,5 | 687,5 |
| Median latensi | 4.026 ms | 11.478 ms |

Angka penilaian menghitung PASS. Dua UNKNOWN pada respons lama terdapat di B untuk H1 dan E untuk H5. Tidak ada UNKNOWN lainnya. E menilai apakah operasi yang diminta tepat jika diterapkan pada saldo akhir yang benar. F menilai seluruh rangkaian dengan saldo yang benar-benar dihasilkan, tanpa memperbaiki langkah. Karena itu, rumus akhir yang tepat tidak menyelamatkan S1. Judul bagian dan format baru tidak menjadi syarat penilaian rencana lama.

## Perbandingan per kasus

| ID | Lama | Eksplisit | Pulih | Kesalahan tersisa atau batasan |
|---|---|---|---|---|
| S1 | FAIL | FAIL | Tidak | Stok fisik dianggap tetap setelah pengiriman. |
| H1 | FAIL | PASS | Ya | Tidak ada galat semantik yang terlihat. Jawaban akhir diungkap. |
| H2 | FAIL | PASS | Ya | Terpotong setelah prosedur akhir sudah dinyatakan lengkap. |
| H5 | FAIL | PASS | Ya | Tidak ada galat semantik yang terlihat. Jawaban akhir diungkap. |

**Kepatuhan.** Keempat respons baru menghitung nilai antara. S1, H1, dan H5 juga menghitung besaran akhir, termasuk hasil yang keliru pada S1. H2 tidak menampilkan angka akhir. Ketepatan semantik dan kepatuhan dinilai terpisah.

**Metode dan batasan.** S1 berasal dari [Tahap 6](stage-6.md), sedangkan H1, H2, dan H5 dari [Tahap 8](stage-8.md). Tidak ada respons lama yang terpotong. Penanda `stop*` untuk S1 berasal dari catatan eksekusi Tahap 6 di percakapan ini. Laporan Tahap 6 hanya menyatakan bahwa tidak ada pemotongan. [Tahap 9](stage-9.md) menguji kasus lain.

Empat panggilan lokal memakai Qwen3.5-4B MLX 4-bit, Kapitsa 0.2.45, MTP 4, konteks 32.768, thinking nonaktif, suhu 0 dan seed 271828. Setiap konteks baru hanya menerima instruksi umum yang sama dan soal asli. Tidak ada alat, pengulangan, penerjemahan, atau eksekusi kode untuk menyelesaikan soal. Penilaian dilakukan manual.

Prompt dan batas keluaran berubah bersamaan dari rencana biasa dengan 256 token menjadi representasi eksplisit dengan 1.024 token. Semua respons baru melampaui 256 token. Tambahan ruang dan perhitungan numerik yang tidak diminta mungkin berkontribusi. Perbandingan ini tidak mengisolasi pengaruh representasi.

## Pertanyaan, respons mentah, dan evaluasi

Kolom A–F mengikuti definisi pada ringkasan. Temuan pertama di bawah membedakan kesalahan semantik dari pelanggaran instruksi.

### S1

| Versi | A | B | C | D | E | F |
|---|---|---|---|---|---|---|
| Lama | PASS | PASS | FAIL | FAIL | FAIL | FAIL |
| Eksplisit | PASS | PASS | FAIL | FAIL | PASS | FAIL |

**Lama.** Penghitungan ganda pada langkah 4. Setelah mengeluarkan semua reservasi dari stok bebas, rencana kembali mengurangi kiriman dari stok bebas.

**Eksplisit.** Pemeliharaan keadaan yang keliru pada peristiwa kedua. Model menurunkan reservasi, tetapi secara eksplisit menganggap barang yang dikirim masih di gudang. Anggapan ini tidak didukung soal. Rumus stok fisik dikurangi reservasi benar, namun diterapkan pada stok fisik yang salah. Kesalahan lama berganti bentuk. Model menghitung 155 sebagai stok akhir yang keliru. Angka 140 muncul sebagai nilai antara.

**Soal asli**

~~~~text
Sebuah toko memiliki stok fisik 150 unit. Sebanyak 40 unit
sudah direservasi pelanggan tetapi belum dikirim. Toko menerima
30 unit baru, kemudian mengirimkan 15 unit dari pesanan yang
sudah direservasi. Berapa stok yang masih tersedia untuk
dijual kepada pelanggan baru? Jawab angka saja.
~~~~

**Rencana lama** · 103 token · 3303 ms · `stop*`

~~~~text
1. Start with the initial physical stock of 150 units.
2. Subtract the 40 units that are reserved by customers but not yet shipped to determine the available stock before new arrivals.
3. Add the 30 new units received to the result from step 2.
4. Subtract the 15 units that were shipped from the reserved orders from the result of step 3.
5. The final number remaining is the stock available for sale to new customers.
~~~~

**Representasi baru** · 553 token · 10584 ms · `stop`

~~~~text
1. ENTITIES AND ATTRIBUTES
*   **Entity**: Stok Fisik (Physical Inventory)
    *   **Attribute**: `S` (Current stock count)
*   **Entity**: Stok Tersedia (Available Stock)
    *   **Attribute**: `A` (Stock available for new sales)
*   **Entity**: Stok Terreservasi (Reserved Stock)
    *   **Attribute**: `R` (Stock reserved by customers but not yet shipped)
*   **Relationship**: `S` = `A` + `R` (Total physical stock equals available plus reserved stock).

2. INITIAL STATE
*   `S` = 150
*   `R` = 40
*   `A` = 110 (Derived from 150 - 40)

3. STATE TRANSITIONS
*   **Event 1**: Toko menerima 30 unit baru.
    *   **Affected Entity**: `S` (Stok Fisik).
    *   **Update**: `S` becomes `S` + 30.
    *   **Calculation**: 150 + 30 = 180.
    *   **New State**: `S` = 180.
    *   **Unchanged Attributes**: `R` remains 40.
    *   **Implied Update**: `A` becomes 180 - 40 = 140.

*   **Event 2**: Mengirimkan 15 unit dari pesanan yang sudah direservasi.
    *   **Affected Entity**: `R` (Stok Terreservasi).
    *   **Update**: `R` decreases by 15.
    *   **Calculation**: 40 - 15 = 25.
    *   **New State**: `R` = 25.
    *   **Unchanged Attributes**: `S` remains 180 (the physical goods are still in the warehouse, just allocated to shipping).
    *   **Implied Update**: `A` becomes 180 - 25 = 155.

4. FINAL OBJECTIVE
*   The requested result is the stock available for new customers (`A`).
*   **Procedure**: Calculate the final `S` minus the final `R`.
*   **Symbolic Expression**: `Final_A = Final_S - Final_R`
*   **Substitution**: `Final_A = 180 - 25`
~~~~

### H1

| Versi | A | B | C | D | E | F |
|---|---|---|---|---|---|---|
| Lama | PASS | UNKNOWN | FAIL | FAIL | FAIL | FAIL |
| Eksplisit | PASS | PASS | PASS | PASS | PASS | PASS |

**Lama.** Keadaan awal ambigu karena langkah 2 dan 3 sama-sama mengurangi “total” tanpa memastikan pengurangan kumulatif. Kesalahan pasti pertama ialah menghitung ganda pada langkah 5, saat kiriman reservasi mengurangi stok bebas lagi.

**Eksplisit.** Tidak ada kesalahan semantik yang terlihat. Pengiriman mengurangi stok fisik dan reservasi sekaligus. Pembatalan mengurangi reservasi, sedangkan perbaikan mengurangi stok rusak tanpa menambah stok fisik. Model mengungkap 225.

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

**Rencana lama** · 161 token · 4724 ms · `stop`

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

**Representasi baru** · 822 token · 12372 ms · `stop`

~~~~text
1. ENTITIES AND ATTRIBUTES
*   **Entity: Inventory (Stok Fisik)**
    *   Attribute: `Total_Physical_Units` (Total unit fisik di gudang)
    *   Attribute: `Reserved_Units` (Unit yang direservasi pelanggan)
    *   Attribute: `Defective_Units` (Unit rusak yang tidak dapat dijual)
    *   Attribute: `Available_Units` (Unit tersedia untuk pesanan baru)
*   **Relationships:**
    *   `Available_Units` = `Total_Physical_Units` - `Reserved_Units` - `Defective_Units`

2. INITIAL STATE
*   `Total_Physical_Units` = 240
*   `Reserved_Units` = 60
*   `Defective_Units` = 20
*   `Available_Units` = 240 - 60 - 20 = 160

3. STATE TRANSITIONS
*   **Event 1: Receipt of 50 new good units**
    *   Affected Entity: `Total_Physical_Units`
    *   Update: `Total_Physical_Units` = 240 + 50 = 290
    *   Unchanged: `Reserved_Units` (60), `Defective_Units` (20)
    *   New `Available_Units` = 290 - 60 - 20 = 210

*   **Event 2: Shipment of 25 reserved units**
    *   Affected Entity: `Reserved_Units`
    *   Update: `Reserved_Units` = 60 - 25 = 35
    *   Affected Entity: `Total_Physical_Units` (Units leave the warehouse)
    *   Update: `Total_Physical_Units` = 290 - 25 = 265
    *   Unchanged: `Defective_Units` (20)
    *   New `Available_Units` = 265 - 35 - 20 = 210

*   **Event 3: Cancellation of 10 reserved units**
    *   Affected Entity: `Reserved_Units`
    *   Update: `Reserved_Units` = 35 - 10 = 25
    *   Affected Entity: `Total_Physical_Units` (No physical goods leave)
    *   Update: `Total_Physical_Units` remains 265
    *   Unchanged: `Defective_Units` (20)
    *   New `Available_Units` = 265 - 25 - 20 = 220

*   **Event 4: Repair of 5 defective units**
    *   Affected Entity: `Defective_Units`
    *   Update: `Defective_Units` = 20 - 5 = 15
    *   Affected Entity: `Total_Physical_Units` (Units remain in warehouse, status changes)
    *   Update: `Total_Physical_Units` remains 265
    *   Unchanged: `Reserved_Units` (25)
    *   New `Available_Units` = 265 - 25 - 15 = 225

4. FINAL OBJECTIVE
The requested result is the number of available units for new orders.
*   Symbolic Expression: `Final_Available` = `Final_Total_Physical` - `Final_Reserved` - `Final_Defective`
*   Calculation: 265 - 25 - 15 = 225
~~~~

### H2

| Versi | A | B | C | D | E | F |
|---|---|---|---|---|---|---|
| Lama | PASS | PASS | FAIL | FAIL | PASS | FAIL |
| Eksplisit | PASS | PASS | PASS | PASS | PASS | PASS |

**Lama.** Transisi pengiriman tidak lengkap pada langkah 2. Rencana menambah transit tanpa mengurangi A dan mengabaikan kedatangan 35 unit di B. Rumus total kepemilikan benar, tetapi saldo yang dijumlahkan salah.

**Eksplisit.** Tidak ada kesalahan semantik yang terlihat. Pengiriman dan penerimaan memperbarui kedua sisi perpindahan. Penjualan, pasokan eksternal, dan pembuangan diperlakukan terpisah. Respons terpotong setelah judul ekspresi simbolis. Definisi sebelumnya sudah menyebut penjumlahan A, B, dan transit serta pengecualiannya. Tidak ada langkah yang perlu ditambahkan untuk menjalankannya.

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

**Rencana lama** · 144 token · 3328 ms · `stop`

~~~~text
1. Start with the initial inventory of Warehouse A (180 units) and Warehouse B (90 units).
2. Add the 50 units dispatched from Warehouse A to the count of units in transit.
3. Add the 20 new units received by Warehouse A to the count of units in Warehouse A.
4. Subtract the 25 units sold by Warehouse B from the count of units in Warehouse B.
5. Subtract the 5 units discarded from Warehouse A from the count of units in Warehouse A.
6. Sum the remaining units in Warehouse A, the remaining units in Warehouse B, and the units still in transit to get the total company-owned inventory.
~~~~

**Representasi baru** · 1024 token · 14366 ms · `length`

~~~~text
### 1. ENTITIES AND ATTRIBUTES

**Entities:**
*   **Warehouse A**: A storage location holding inventory.
*   **Warehouse B**: A storage location holding inventory.
*   **Transit Inventory**: Units currently moving between warehouses.
*   **Sold Inventory**: Units sold to customers (no longer company-owned).
*   **Discarded Inventory**: Units removed from company ownership.

**Attributes:**
*   `Stock_A`: Quantity of units physically located in Warehouse A.
*   `Stock_B`: Quantity of units physically located in Warehouse B.
*   `In_Transit`: Quantity of units currently in transit between warehouses.
*   `Sold`: Quantity of units sold to customers.
*   `Discarded`: Quantity of units permanently discarded.

**Relationships:**
*   **Dispatch**: Units move from A to B, creating `In_Transit` inventory.
*   **Arrival**: `In_Transit` units become part of `Stock_B`.
*   **Sale**: `Stock_B` units become `Sold`.
*   **Receiving**: External units add to `Stock_A`.
*   **Discarding**: `Stock_A` units become `Discarded`.

### 2. INITIAL STATE

*   `Stock_A` = 180
*   `Stock_B` = 90
*   `In_Transit` = 0
*   `Sold` = 0
*   `Discarded` = 0

### 3. STATE TRANSITIONS

**Event 1: Warehouse A dispatches 50 units to Warehouse B.**
*   **Affected Entities**: `Stock_A`, `In_Transit`.
*   **Updates**:
    *   `Stock_A` decreases by 50.
    *   `In_Transit` increases by 50.
*   **Current State**:
    *   `Stock_A` = 180 - 50 = 130
    *   `Stock_B` = 90
    *   `In_Transit` = 50

**Event 2: Only 35 of those units have arrived at Warehouse B.**
*   **Affected Entities**: `Stock_B`, `In_Transit`.
*   **Updates**:
    *   `Stock_B` increases by 35.
    *   `In_Transit` decreases by 35.
*   **Current State**:
    *   `Stock_A` = 130
    *   `Stock_B` = 90 + 35 = 125
    *   `In_Transit` = 50 - 35 = 15

**Event 3: Warehouse B sells 25 units to customers.**
*   **Affected Entities**: `Stock_B`, `Sold`.
*   **Updates**:
    *   `Stock_B` decreases by 25.
    *   `Sold` increases by 25.
*   **Current State**:
    *   `Stock_A` = 130
    *   `Stock_B` = 125 - 25 = 100
    *   `In_Transit` = 15
    *   `Sold` = 25

**Event 4: Warehouse A receives 20 new units from an external supplier.**
*   **Affected Entities**: `Stock_A`.
*   **Updates**:
    *   `Stock_A` increases by 20.
*   **Current State**:
    *   `Stock_A` = 130 + 20 = 150
    *   `Stock_B` = 100
    *   `In_Transit` = 15
    *   `Sold` = 25

**Event 5: Five units in Warehouse A are permanently discarded.**
*   **Affected Entities**: `Stock_A`, `Discarded`.
*   **Updates**:
    *   `Stock_A` decreases by 5.
    *   `Discarded` increases by 5.
*   **Current State**:
    *   `Stock_A` = 150 - 5 = 145
    *   `Stock_B` = 100
    *   `In_Transit` = 15
    *   `Sold` = 25
    *   `Discarded` = 5

### 4. FINAL OBJECTIVE

**Objective**: Calculate total company-owned inventory.
**Definition**: Sum of `Stock_A`, `Stock_B`, and `In_Transit`.
**Exclusions**: `Sold` and `Discarded` units are not included.

**Symbolic Expression**:
~~~~

### H5

| Versi | A | B | C | D | E | F |
|---|---|---|---|---|---|---|
| Lama | PASS | FAIL | FAIL | FAIL | UNKNOWN | FAIL |
| Eksplisit | PASS | PASS | PASS | PASS | PASS | PASS |

**Lama.** Rasio awal pada langkah 1 adalah dua pertiga, padahal soal menyebut tiga perempat. Nilai awal Rina juga tidak dicantumkan. Rencana mengurangi buku Sari saat menerima, tidak mendebit Dodi, dan tidak mendebit Sari pada transfer terakhir. Istilah “nilai mutusnya” tidak cukup jelas untuk memastikan operasi absolut.

**Eksplisit.** Tidak ada kesalahan semantik yang terlihat. Rasio awal benar, transfer kedua memakai saldo terbaru Dodi, dan setiap penerima maupun pemberi diperbarui. Selisih absolut memakai saldo akhir yang tepat. Model mengungkap 20.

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

**Rencana lama** · 192 token · 4903 ms · `stop`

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

**Representasi baru** · 526 token · 8850 ms · `stop`

~~~~text
1. ENTITIES AND ATTRIBUTES
Entities: Rina, Dodi, Sari.
Attributes:
- BukuRina: Jumlah buku milik Rina.
- BukuDodi: Jumlah buku milik Dodi.
- BukuSari: Jumlah buku milik Sari.
Relationships:
- Distribusi awal: BukuDodi awal = (3/4) * BukuRina awal.
- BukuSari awal = 2 * BukuDodi awal.
- Transaksi: Perpindahan buku antar entitas mengubah nilai atribut mereka.

2. INITIAL STATE
BukuRina = 24
BukuDodi = (3/4) * 24 = 18
BukuSari = 2 * 18 = 36

3. STATE TRANSITIONS
Event 1: Rina memberikan 6 buku kepada Dodi.
- Affected: BukuRina, BukuDodi.
- Update:
  BukuRina = 24 - 6 = 18
  BukuDodi = 18 + 6 = 24
- Unchanged: BukuSari tetap 36.

Event 2: Dodi memberikan setengah dari seluruh buku yang dimilikinya saat itu kepada Sari.
- Affected: BukuDodi, BukuSari.
- Current BukuDodi = 24.
- Jumlah yang diberikan = (1/2) * 24 = 12.
- Update:
  BukuDodi = 24 - 12 = 12
  BukuSari = 36 + 12 = 48
- Unchanged: BukuRina tetap 18.

Event 3: Sari memberikan 5 buku kepada Rina.
- Affected: BukuSari, BukuRina.
- Update:
  BukuSari = 48 - 5 = 43
  BukuRina = 18 + 5 = 23
- Unchanged: BukuDodi tetap 12.

Final State:
BukuRina = 23
BukuSari = 43
BukuDodi = 12

4. FINAL OBJECTIVE
Tujuan: Menghitung selisih absolut antara jumlah buku Sari dan Rina.
Formula: |BukuSari - BukuRina|
Perhitungan simbolis: |43 - 23| = 20.
~~~~

## Kesimpulan sementara

1. **Ketepatan rencana meningkat** dari 0/4 menjadi 3/4 pada kasus terpilih. Penyebab kenaikan belum dapat dipisahkan dari perubahan batas token dan cara model menghitung.
2. **Tiga kegagalan pulih**, yaitu H1, H2, dan H5. Tidak ada respons baru yang sekaligus benar dan sepenuhnya patuh.
3. **Kesalahan yang hilang** mencakup pengurangan ganda stok bebas, pencatatan transfer hanya di satu lokasi, pengabaian kedatangan sebagian kiriman, serta pembalikan arah dan penghilangan pembaruan saldo buku.
4. **Masalah yang bertahan** adalah hubungan pengiriman dengan stok reservasi pada S1. Model kini mempertahankan stok fisik secara keliru saat barang keluar.
5. **Pengujian pada soal baru layak dilakukan** dengan batas token yang sama untuk kedua prompt. Keempat kasus ini dipilih karena sebelumnya gagal, sehingga belum membuktikan generalisasi.
