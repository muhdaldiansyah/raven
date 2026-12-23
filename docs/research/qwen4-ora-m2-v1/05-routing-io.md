# 05 · Routing nyata dan akses bobot

[Indeks](README.md) · [Model performa](06-keputusan.md) · [Peta bukti](07-bukti.md)

## Data dan batas replay

Perekaman `dynamic62` menjalankan model lengkap 26/14 dengan prompt sains Inggris. Sepuluh token keluaran identik dengan kontrol. Callback merekam sembilan langkah decode. Analisis mengambil delapan pertama, masing-masing 40 layer. Bobot router yang tercatat dua kali diperiksa identik. Ada 2.560 pilihan dan 1.321 pasangan unik layer dan expert.

Setiap uji berikut memakai ulang aktivasi, ID expert, bobot router dan referensi keluaran MoE dari rekaman tetap. Enam pilihan pertama masuk CPU dan dua sisanya ke Metal. Penjumlahan akhir mengikuti bobot router asli. Input layer berikutnya selalu diambil dari rekaman. Perubahan numerik tidak diteruskan sepanjang model. Tidak ada biaya pembentukan keputusan router, attention, shared expert, atau PLE. Semua durasi per langkah di halaman ini mencakup 40 layer expert saja.

## Hasil pertama dengan akses dinamis

| CPU / Metal | Baca bersama | Salin | Kirim dan hitung CPU | Tunggu GPU | Gabung | Total ms |
|---|---:|---:|---:|---:|---:|---:|
| 8 / 0 | 76,58 | 5,04 | 20,34 | 0 | 0,07 | 102,03 |
| 6 / 2 | 76,58 | 4,89 | 18,01 | 3,04 | 0,07 | 102,59 |

Setiap pasangan berbagi satu pembacaan. 6/2 menang 151 dari 320 kasus. Urutan memengaruhi hasil. **Keunggulan sintetis 6/2 tidak konsisten pada data nyata.** Percobaan optimasi I/O selanjutnya memakai 6/2 tetap. Belum ada pembanding 8/0 dengan jalur langsung yang sama.

Deviasi L2 relatif keluaran 6/2 terhadap cabang yang direkam memiliki median 0,55% dan maksimum 2,94%. Untuk 8/0, hasil pada 26 layer CPU identik dengan rekaman. Maksimum deviasi pada 14 layer yang awalnya di Metal mencapai 2,98%. Kualitas percakapan lengkap belum diuji. RSS puncak perekaman 3,20 GB dan tambahan wired 5,57 GB. Replay sendiri mencapai 157,63 MB RSS.

## Simulasi LRU dari jejak yang sama

| Cache kosong di awal | Hit rate | Permintaan logis per langkah |
|---|---:|---:|
| 0–256 MiB | 0% | 281,25 MiB |
| 288 MiB | 37,85% | 174,30 MiB |
| 512 MiB | 42,81% | 160,32 MiB |
| 1.024 MiB | 48,40% | 144,44 MiB |

Hanya ukuran tiga matriks per expert yang dihitung. Cache tidak dialokasikan. Kapasitas 288 MiB berasal dari variasi parameter simulasi. Rasio ini bergantung pada urutan layer, kebijakan eviction dan satu jejak pendek. Hit rate aplikasi dan hit cache berkas macOS berbeda.

## Perbandingan metode akses

**Pemetaan ulang.** Pada `access62`, 113 dari 320 kasus lengkap sebelum timeout 35 detik. Dua catatan tambahan pada kasus parsial dikeluarkan. Median total per layer 1,783 ms untuk `pread`, 116,974 ms untuk `mmap` melalui buffer sementara dan 116,773 ms untuk `mmap` dengan satu salinan langsung. Semua keluaran lengkap identik. Pemetaan dibuat per matriks, diberi `MADV_RANDOM`, lalu dilepas. Durasi tiap operasi belum dipisahkan. Hasil ini tidak menguji persistent mmap atau zero-copy. RSS puncak 216,86 MB.

**Pembacaan paralel.** Pada `pread62`, 24 rentang dibaca per kasus sebelum salinan dan komputasi. Batas pembaca terpisah dari empat thread komputasi. Semua 1.280 pengukuran selesai. Total di bawah termasuk penyalinan dan komputasi.

| Batas pembaca | Baca ms | Total ms | Menang dari 320 |
|---:|---:|---:|---:|
| 1 | 35,20 | 59,78 | 1 |
| 2 | 23,37 | 48,32 | 13 |
| 4 | 14,82 | 39,73 | 119 |
| 8 | 14,22 | 39,30 | 187 |

Dibanding satu pembaca, delapan menghemat 59,6% waktu baca dan 34,3% waktu total dalam sesi ini. RSS puncak 219,45 MB. Penghitung I/O proses mencatat 95,37 MB untuk 9.000 MiB permintaan logis. Angka ini tidak mengukur bandwidth SSD dingin.

## Hasil terakhir dengan kontrol baru

`pipeline62` menguji sepuluh kondisi pada 320 pasangan langkah dan layer. Masing-masing kondisi mendapat giliran pertama 32 kali. Semua 3.200 hasil cocok antarjalur per kasus.

| Jalur | 4 pembaca, ms | 8 pembaca, ms |
|---|---:|---:|
| Kontrol dengan buffer sementara | 38,486 | 37,925 |
| Metal lebih dulu | 37,946 | 37,578 |
| CPU lebih dulu | 38,947 | 39,035 |
| Dua cabang paralel | 35,911 | 35,175 |
| **Langsung ke slot bobot** | **27,875** | **27,751** |

- Metal lebih dulu mengirim komputasi GPU sebelum pembacaan bobot CPU. CPU lebih dulu menyiapkan CPU lalu menjalankan pembacaan GPU bersamaan dengan komputasi CPU.
- Dua cabang paralel membagi pembaca 3/1 atau 6/2 dan mulai menghitung saat bobot masing-masing tersedia.
- Jalur langsung memakai jadwal kontrol. `pread` mengisi slot CPU dan buffer bersama `MTL0` setelah tipe dan batas buffer diperiksa. Satu tahap salin dihilangkan. Jalur ini masih memindahkan data dari sistem berkas ke memori. Kombinasi jalur langsung dengan penjadwalan dua cabang belum diuji.

Jalur langsung menang pada kedelapan langkah terhadap kontrol yang sepadan. Penghematan 27,57% dengan empat pembaca dan 26,82% dengan delapan. Selisih antara empat dan delapan hanya 0,124 ms. Gunakan empat sebagai acuan sederhana. Daya dan RAM per metode tidak diukur.

Proses gabungan mencapai RSS 222,02 MB dan Δ wired 62,59 MB. Hanya 16,43 MB tercatat pada penghitung baca disk proses dari 22.500 MiB permintaan logis. Cache macOS sangat berpengaruh. Seluruh replay di halaman ini mencatat termal nominal dan nol swapout baru. Sesi-sesi ini tidak menentukan kebutuhan RAM keseluruhan model.
