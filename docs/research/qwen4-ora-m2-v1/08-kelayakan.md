# 08 · Bisakah Ora mencapai 20 tok/s dengan RAM rendah?

[Indeks](README.md) · [Keputusan](06-keputusan.md) · [Bukti](07-bukti.md)

Analisis 23 Desember 2026 · MacBook Air M2 16 GB · Qwen4 Ora 2.6 bpw · llama.cpp b13368 (`7b923e60a`). Hanya mengolah rekaman lama. Tidak ada inferensi, replay ulang atau perubahan runtime.

**Masih mungkin secara hitungan, tetapi belum ada konfigurasi yang terbukti memenuhi ketiga sasaran sekaligus.** Hambatan pertama adalah waktu di luar routed expert. Dengan empat pembaca, sisa anggaran turun dari **22,125 ms** menjadi **14,619 ms** jika biaya baca dan komputasi menyerupai giliran pertama dalam replay. Hambatan kedua adalah mempertahankan bobot yang tepat di RAM. Cache besar yang mulai kosong tetap harus membaca setiap bobot unik setidaknya sekali.

## 1. Berapa banyak waktu yang harus hilang?

Kontrol `sched26/on` memakai 26/14, empat thread decode dan batch, polling 50/0, op offload aktif, konteks 4.096 dan interposer yang memblokir `WILLNEED` untuk kedua shard. Tiga prompt Inggris greedy menghasilkan masing-masing 96 token. Di luar muat dan prefill, 285 interval menghabiskan 20.901,248 ms. Rata-rata **73,338 ms/token atau 13,636 tok/s**. Target 50 ms memerlukan penghematan bersih **23,338 ms (31,82%)**.

Misalkan `E` durasi jalur expert baru dan `N` seluruh waktu lain yang menambah durasi token setelah irisan dihitung sekali. Ini mencakup attention, PLE, router, shared expert, sinkronisasi, keluaran dan biaya integrasi yang belum masuk `E`. Syaratnya `E + N ≤ 50 ms`.

Jika bagian lain tetap dan penggantian berlangsung serial, jalur baru berdurasi 27,875 ms harus menggantikan sedikitnya `73,338 + 27,875 − 50 = 51,213 ms` atau **69,83%** waktu kontrol. Belum diketahui berapa bagian kontrol yang benar-benar hilang. Penghematan 10,611 ms terhadap buffer sementara dalam replay memakai pembanding berbeda.

## 2. Seberapa sensitif hasil terhadap urutan baca?

Dalam `pipeline62/times.csv`, pilih skenario 4 dengan empat pembaca. Untuk tiap langkah, jumlahkan 40 layer, lalu ambil rata-rata delapan langkah. Pada jalur ini semua pembacaan selesai sebelum pengiriman komputasi. Rentang dari awal baca pertama sampai akhir baca terakhir (`readspan_us`) sudah masuk `total_us`. Sisanya mencakup persiapan, komputasi, tunggu dan penggabungan.

| Kondisi 6/2 | Pasangan langkah dan layer | Baca (ms) | Sisa jalur expert (ms) | E (ms) | N maksimum (ms) |
|---|---:|---:|---:|---:|---:|
| Buffer sementara, 4 pembaca | 320 | 12,737 | 25,749 | 38,486 | 11,514 |
| Langsung, 4 pembaca | 320 | 8,905 | 18,970 | 27,875 | 22,125 |
| Langsung, 8 pembaca | 320 | 8,593 | 19,159 | 27,751 | 22,249 |
| Langsung, 4 pembaca, giliran pertama | 32 | 15,850 | 19,532 | 35,381 | 14,619 |
| Langsung, 4 pembaca, giliran berikutnya | 288 | 8,133 | 18,908 | 27,041 | 22,959 |

Sepuluh metode membaca bobot yang sama bergiliran. Dua baris terakhir memakai rata-rata per layer dikali 40. Pada posisi pertama hanya ada empat layer per langkah. Komposisi layer berbeda dan cache macOS tetap aktif. Angka ini menguji sensitivitas terhadap urutan, tanpa mengukur SSD dingin atau memberi interval kepercayaan.

- Jalur langsung dengan empat pembaca mengalahkan buffer sementara pada **8/8 langkah** lengkap. Waktunya 27,140–29,093 ms. Pada 32 pasangan ketika jalur langsung mendapat giliran pertama, ia menang 25 kali, dengan rata-rata setara 35,381 vs 38,219 ms pada pasangan yang sama.
- Jika `N = 20 ms`, rata-rata semua posisi memberi **20,89 tok/s**. Dengan proyeksi posisi pertama hasilnya **18,06 tok/s**. Kedua angka ini simulasi. Selisih urutan 7,506 ms jauh lebih besar daripada selisih 0,124 ms antara empat dan delapan pembaca.

## 3. Apa yang bisa dipisahkan dari profil?

Token keluaran `profile26/main` identik dengan kontrol. Lajunya 11,932 tok/s untuk 285 interval. Untuk rincian internal, ikuti `metrics.py` dan ambil 94 interval antarmulainya graf decode per prompt. Rata-rata 282 interval adalah 83,963 ms. Perbedaan sesi, instrumentasi dan cache menghalangi koreksi waktu dengan satu faktor tetap.

| Bagian yang saling terpisah | Rata-rata ms |
|---|---:|
| GPU bersamaan dengan host menunggu | 44,093 |
| GPU di luar waktu tunggu | 0,754 |
| Host menunggu di luar rentang GPU | 7,362 |
| Di luar keduanya | 31,753 |

**Temuan dari urutan kejadian.** Urutkan `TRACE wait` dan `TRACE gpu` menurut waktu mulai di tiap interval. Pada 282/282 interval, masing-masing dari 26 rentang tunggu pertama memuat satu rentang GPU sepenuhnya. Ada sembilan rentang GPU lagi dan satu tunggu terakhir. Jumlah 26 waktu tunggu awal rata-rata **28,596 ms**, termasuk **21,692 ms** GPU. Log tidak menyebut operasi per rentang. Kesamaan angka 26 dengan jumlah layer CPU belum mengidentifikasi isinya.

| Asumsi yang diuji dengan E = 27,875 ms | Waktu yang sudah terpakai | Sisa untuk semua pekerjaan lain |
|---|---:|---:|
| Seluruh 26 waktu tunggu awal bertahan di luar E dan serial | 56,471 ms | Kurang 6,471 ms |
| Hanya bagian GPU di dalamnya bertahan di luar E dan serial | 49,567 ms | Tersisa 0,433 ms |

Ini dua skenario lintas sesi. Pada skenario pertama, sekurangnya 22,63% dari 28,596 ms harus hilang atau bertumpang tindih, bahkan jika seluruh pekerjaan lain gratis. Pada skenario kedua, proyeksi giliran pertama langsung menaikkan jumlah menjadi 57,073 ms. **Keduanya tidak menetapkan batas fisik M2.** Ukuran yang menentukan adalah bagian yang tetap serial setelah penggantian expert.

## 4. Berapa banyak bobot yang harus tersedia di RAM?

Dari `dynamic62/records.bin`, baca delapan ID pada offset `(layer × 8 + langkah) × 16448 + 8192` dalam urutan langkah lalu layer. Ukuran satu expert di tiap layer adalah jumlah `baris × stride` tiga matriks di `meta.txt`. Gunakan layer 0–39. Delapan langkah sains memerlukan 2.250 MiB logis. Ada 1.321 pasangan layer dan expert unik dengan total **1.155,555 MiB**.

| Cache LRU awal kosong | Hit berdasarkan byte | MiB yang diminta per langkah | MiB/s pada 20 tok/s |
|---|---:|---:|---:|
| 256 MiB | 0% | 281,25 | 5.625 |
| 288 MiB | 38,03% | 174,30 | 3.486 |
| 512 MiB | 43,00% | 160,32 | 3.206 |
| 768 MiB | 47,83% | 146,72 | 2.934 |
| 1.024 MiB | 48,64% | 144,44 | 2.889 |
| Tanpa pengusiran | 48,64% | 144,44 | 2.889 |

Angka ini berlaku di bawah cache yang disimulasikan. Pada jejak pendek ini, 1.024 MiB sudah menghindari seluruh pembacaan ulang. Memperbesar cache kosong tidak mengurangi pembacaan pertama. [Bab 05](05-routing-io.md) menghitung hit per pilihan expert sehingga persentasenya sedikit berbeda.

**Batas mulai dingin.** Jika semua tingkat cache kosong saat decode dimulai, diperlukan setidaknya 1.155,555 MiB dalam 0,4 detik atau **2.888,89 MiB/s** selama delapan langkah, sekalipun transfer dan komputasi bertumpang tindih sempurna. Gunakan **1.500 MiB/s** sebagai ilustrasi sensitivitas, dekat skala pembacaan acak utuh [ArkCompact](01-model.md) setelah konversi satuan. Bandwidth efektif Ora belum diukur. Pada laju ilustratif itu hanya 600 MiB dapat ditransfer. Sedikitnya **555,555 MiB bobot yang tepat** harus sudah tersedia sebelum decode, misalnya dari prefill. Untuk memenuhi setiap tenggat kumulatif, ambil maksimum `U(k) − 75k` untuk 1–8 langkah, dengan `U(k)` volume unik kumulatif dalam MiB. Maksimum terjadi pada langkah kedelapan.

Kontrol dengan 14 layer expert di Metal berbeda dari skenario dingin semua layer. Jika seluruh 14 layer itu sudah tersedia, bagian 26 layer CPU pada jejak ini hanya memerlukan 769,406 MiB unik. Pada delapan interval sains pertama di profil, penghitung disk proses naik 70,156 MiB menurut sampel terakhir sebelum masing-masing batas waktu. Penghitung ini mencakup aktivitas lain dan tidak mengidentifikasi cache hit. Pada replay gabungan, penghitung hanya mencatat 16,43 MB untuk 22.500 MiB logis. Kondisi awal sangat menentukan.

### Hubungan antara waktu dan hit byte

Misalkan `h` fraksi byte expert yang tidak memerlukan SSD dan `B` bandwidth efektif SSD dalam MiB/s. Untuk pasokan berkelanjutan perlu `5625 × (1 − h) ≤ B`. Pada 1.500 MiB/s, **73,33%** adalah syarat minimum jika seluruh waktu token tersedia untuk transfer. Tanpa prefetch lintas fase, waktu baca jauh lebih pendek.

Dengan asumsi sisa jalur expert tetap 18,970 ms, waktu baca maksimum `R = 50 − N − 18,970` ms. Jika semua transfer SSD harus selesai di dalam R, perlu `h ≥ 1 − B × R / (1000 × 281,25)`. Bila 8,905 ms baca hangat tetap dibayar dan SSD menambah waktu secara serial, ganti R dengan `R − 8,905`. Anggaran negatif menggugurkan skenario.

| N (ms) | R maksimum (ms) | Hit minimum jika SSD dapat memakai seluruh R | Hit minimum jika SSD menambah waktu setelah biaya hangat |
|---:|---:|---:|---:|
| 10 | 21,030 | 88,78% | 93,53% |
| 15 | 16,030 | 91,45% | 96,20% |
| 20 | 11,030 | 94,12% | 98,87% |
| 22 | 9,030 | 95,18% | 99,93% |

Ini syarat perlu untuk dua jadwal ilustratif pada 1.500 MiB/s. Latensi, I/O lain, kompetisi bandwidth dan pembacaan tambahan dapat memperketatnya. Delapan langkah belum menunjukkan hit jangka panjang.

## 5. Batas RAM dan bukti swap

Gunakan GB desimal untuk anggaran tambahan beban model, termasuk cache yang diperlukan. Sistem dan aplikasi lain masih membutuhkan ruang pada mesin 16 GB. Alokasi Metal kontrol 5.111 MiB setara 5,359 GB. Dari 9.000 MiB bobot routed expert, 3.204 MiB berada pada 14 layer terakhir. Jika seluruh alokasi bobot itu dapat dilepas tanpa mengubah bagian lain, tersisa sekitar 1.907 MiB alokasi Metal sebelum slot baru. Ini asumsi rancangan.

| Batas | Sisa setelah alokasi Metal kontrol | Sisa jika 3.204 MiB dilepas | 20 tok/s tanpa tambahan swap |
|---|---:|---:|---|
| 4 GB | Defisit 1,36 GB | 2,00 GB | Belum diketahui |
| 6 GB | 0,64 GB | 4,00 GB | Belum diketahui |
| 8 GB | 2,64 GB | 6,00 GB | Belum diketahui |
| 10 GB | 4,64 GB | 8,00 GB | Belum diketahui |
| 12 GB | 6,64 GB | 10,00 GB | Belum diketahui |

Tabel mengasumsikan alokasi tersebut residen. Sisa masih harus menampung semua kebutuhan yang belum terhitung. Misalnya, pada 4 GB sesudah pelepasan, menahan seluruh bobot unik delapan langkah sekali menyisakan **0,789 GB** untuk slot, host, halaman PLE aktif dan biaya lain. Belum ada pengukuran bahwa semuanya muat atau bahwa bobot berikutnya akan sama.

Dalam 362 sampel pengawas kontrol, swap tetap 1.781,94 MiB dan penghitung swapout tetap 2.405.637, termasuk sampel setelah keluar. Tekanan normal dan termal nominal. Puncak RSS 4,730 GB, kenaikan wired sistem 5,580 GB dan kenaikan memori fisik kompresor sistem 0,448 GB. Jangan menjumlahkannya atau mengatribusikan seluruh perubahan sistem ke model. Bukti tanpa tambahan swap ini hanya mencakup sesi pendek pada **13,636 tok/s**.

## Keputusan

Pertahankan kontrol 26/14 dan acuan replay empat pembaca. Prioritaskan pertanyaan **berapa waktu di luar expert yang benar-benar tersisa pada jalur kritis**. Jika melebihi 22,125 ms, jalur langsung pada rata-rata replay perlu dipercepat lagi atau dijalankan lebih paralel. Jika di bawahnya, uji kelayakan berikutnya bergantung pada waktu baca yang tersisa dan residensi bobot pada beban panjang. Menambah pembaca saja hanya menggeser ambang 0,124 ms dalam rekaman ini.

Tahap analisis berhenti di sini untuk diskusi. Belum ada uji baru atau keputusan adopsi. Perubahan numerik replay dan kualitas jawaban lengkap tetap perlu diperiksa sebelum adopsi.
