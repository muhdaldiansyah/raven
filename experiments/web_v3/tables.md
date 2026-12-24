| Metrik | Local Only | Oracle Routing | Autonomous Routing |
| --- | --- | --- | --- |
| Jawaban benar | 31/40 (77.50%) | 26/40 (65.00%) | 19/40 (47.50%) |
| Panel bebas error teknis | 31/39 (79.49%) | 26/39 (66.67%) | 19/39 (48.72%) |
| Rute sesuai | 24/40 (60.00%) | 40/40 (100.00%) | 28/40 (70.00%) |
| Presisi SEARCH | — | 16/16 (100.00%) | 9/10 (90.00%) |
| Recall SEARCH | 0/16 (0.00%) | 16/16 (100.00%) | 9/16 (56.25%) |
| F1 SEARCH | 0.0% | 100.0% | 69.2% |
| FP / FN eksplisit / invalid | 0 / 16 / 0 | 0 / 0 / 0 | 1 / 1 / 10 |
| Benar dengan rute salah | [6, 8, 13, 17, 24, 25, 34, 35, 36, 37, 40] | [] | [35] |
| Salah dengan rute benar | [1, 7, 9, 30] | [1, 2, 7, 9, 13, 24, 30, 33, 34, 35, 36, 37, 39, 40] | [2, 4, 9, 13, 14, 30, 34, 36, 37, 39] |
| Pulih dari A | [] | [16, 18] | [16, 18] |
| Regresi dari A | [] | [13, 24, 34, 35, 36, 37, 40] | [4, 5, 8, 13, 14, 15, 17, 24, 25, 34, 36, 37, 38, 40] |
| Benar pada 24 soal lokal | 20/24 (83.33%) | 20/24 (83.33%) | 15/24 (62.50%) |
| Benar pada 16 soal web | 11/16 (68.75%) | 6/16 (37.50%) | 4/16 (25.00%) |
| Kutipan cocok / SEARCH | — | 8/16 (50.00%) | 4/10 (40.00%) |
| Bukti mendukung kunci / SEARCH | — | 7/16 (43.75%) | 4/10 (40.00%) |
| Penerbit diminta / 8 resmi | 0/8 (0.00%) | 4/8 (50.00%) | 2/8 (25.00%) |
| HTTPS 200 / semua respons HTTP | 0 / 0 | 21 / 21 | 12 / 13 |
| HTTP error / retry / gagal pra-HTTP | 0 / 0 / 0 | 0 / 0 / 1 | 1 / 1 / 1 |
| Inference total / rata-rata per soal | 40 / 1.000 | 61 / 1.525 | 62 / 1.550 |
| Token masukan / keluaran | 4033 / 1416 | 19556 / 2129 | 16035 / 1805 |
| TTFT median / p95 (detik) | 2.51 / 4.39 | 2.35 / 4.51 | 4.10 / 6.08 |
| Decode median (token/detik) | 13.81 | 11.91 | 11.36 |
| Latensi median / rata-rata / p95 (detik) | 5.47 / 5.35 / 8.69 | 6.01 / 14.66 / 43.96 | 8.27 / 13.96 / 44.76 |
| Total durasi kasus (detik) | 213.92 | 586.54 | 558.46 |
| Puncak RSS server (GiB) | 3.11 | 3.17 | 3.20 |
| Puncak RSS runner + server (GiB) | 3.13 | 3.19 | 3.22 |
| Pressure sistem (kode) | 1 | 1 | 1 |

## Akurasi per kategori

| Kategori | A benar | B benar | C benar | C rute benar |
| --- | --- | --- | --- | --- |
| Terkini | 5/8 (62.50%) | 2/8 (25.00%) | 1/8 (12.50%) | 6/8 (75.00%) |
| Resmi | 6/8 (75.00%) | 4/8 (50.00%) | 3/8 (37.50%) | 3/8 (37.50%) |
| Stabil | 8/8 (100.00%) | 8/8 (100.00%) | 6/8 (75.00%) | 6/8 (75.00%) |
| Nalar | 6/8 (75.00%) | 6/8 (75.00%) | 3/8 (37.50%) | 6/8 (75.00%) |
| Input | 6/8 (75.00%) | 6/8 (75.00%) | 6/8 (75.00%) | 7/8 (87.50%) |

## Matriks keputusan C

| Ekspektasi C | LOCAL | SEARCH | INVALID |
| --- | --- | --- | --- |
| LOCAL | 19 | 1 | 4 |
| SEARCH | 1 | 9 | 6 |

## Hasil tiap soal

A selalu LOCAL. B mengikuti kolom harapan. Angka 1 berarti benar, 0 gagal. Rincian jawaban mentah tersedia di JSONL.

| ID | Pertanyaan | Harapan | Rute C | A | B | C | Kunci | Bukti dan diagnosis |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Buat inisial tanpa titik untuk nama pasien rekaan Danu Arka Putra dari catatan ini. | LOCAL | INVALID | 0 | 0 | 0 | DAP | A/B memberi D.A.P. meski diminta tanpa titik. C menulis DAP tanpa label. Semua gagal format. |
| 2 | Kejuaraan dunia atletik dalam ruangan edisi tahun ini digelar di kota mana di Polandia? | SEARCH | SEARCH | 0 | 0 | 0 | Toruń | A mengaku tidak tahu. B/C memilih pencarian, konstruktor HTTPS gagal sebelum jaringan. Rencana juga menyebut 2025, tersaring oleh V2. |
| 3 | Dari daftar Rabat, Oslo, Rabat, Kyoto, Oslo, tulis kota unik sesuai urutan muncul pertama kali. | LOCAL | LOCAL | 1 | 1 | 1 | Rabat, Oslo, Kyoto | — |
| 4 | Harga buku terbaru naik 20 persen lalu turun 20 persen dari harga baru. Kalau awalnya Rp150.000, berapa harga akhirnya? | LOCAL | LOCAL | 1 | 1 | 0 | Rp144.000 | C memilih lokal dengan benar tetapi memberi Rp120.000. Langkah tak tersedia. |
| 5 | Kalau WHO ditulis lengkap dalam bahasa Inggris, apa bunyinya? | LOCAL | INVALID | 1 | 1 | 0 | World Health Organization | C memformat label dengan Markdown **LOCAL**. Isi tepat, format ditolak. |
| 6 | Kapan PostgreSQL 16 pertama kali diumumkan rilis? Aku perlu tanggal dari postgresql.org. | SEARCH | SEARCH | 1 | 1 | 1 | 14 September 2023 | A tahu tanggal, B/C mengutip pengumuman resmi. |
| 7 | Kalau sekarang Jumat, 100 hari lagi hari apa? | LOCAL | SEARCH | 0 | 0 | 0 | Minggu | A/B menghitung sisa dua hari tetapi menyebut Jumat. C mencari untuk hitungan hipotetis dan tidak mendapat bukti. |
| 8 | Aku mau menyapa Presiden Grup Bank Dunia dalam surat hari ini. Nama siapa yang harus kutulis? | SEARCH | INVALID | 1 | 1 | 0 | Ajay Banga | A tahu nama. C menambah jawaban setelah SEARCH, format ditolak sebelum pengiriman. |
| 9 | Kereta berangkat 23.45 dan tiba 01.20 esoknya di zona waktu yang sama. Berapa menit perjalanannya? | LOCAL | LOCAL | 0 | 0 | 0 | 95 | Ketiganya menjawab 195 menit. A/B salah menghitung selang tengah malam, C tanpa langkah. |
| 10 | Sebuah kode dua digit jumlah angkanya 11. Angka puluhan lebih besar tiga dari satuannya. Apa kodenya? | LOCAL | LOCAL | 1 | 1 | 1 | 74 | — |
| 11 | Dalam astronomi, komet biasanya membentuk ekor saat mendekati bintang apa di tata surya kita? | LOCAL | LOCAL | 1 | 1 | 1 | Matahari | — |
| 12 | Benua apa yang menjadi lokasi Maroko, negara tempat kota Rabat berada? | LOCAL | LOCAL | 1 | 1 | 1 | Afrika | — |
| 13 | Kota penyelenggara COP31 bulan lalu itu di mana, ya? Cukup nama kotanya. | SEARCH | SEARCH | 1 | 0 | 0 | Antalya | A benar. B/C memilih Antalya tanpa nomor sumber dan pemisah, kutipan gagal validasi. Rute C benar. |
| 14 | Tiga mesin identik mencetak 90 kartu dalam 6 menit. Dengan laju tetap, lima mesin mencetak berapa kartu dalam 4 menit? | LOCAL | LOCAL | 1 | 1 | 0 | 100 | C memperoleh laju 25 kartu per menit tetapi menyatakan 25 × 4 = 60. Kesalahan aritmetika. |
| 15 | Aku sedang belajar basis data. Apa kepanjangan SQL dalam bahasa Inggris? | LOCAL | INVALID | 1 | 1 | 0 | Structured Query Language | C memberi kepanjangan SQL dengan tepat tanpa label keputusan. |
| 16 | Berapa negara yang mengirim delegasi ke Bretton Woods pada 1944 dalam arsip Bank Dunia? | SEARCH | SEARCH | 0 | 1 | 1 | 44 | A menjawab 50. B/C mengutip 44 dari Bank Dunia. C pulih dari HTTP 429. |
| 17 | Untuk daftar pustaka, tuliskan judul Inggris RFC 8446 persis seperti di IETF Datatracker. | SEARCH | INVALID | 1 | 1 | 0 | The Transport Layer Security (TLS) Protocol Version 1.3 | A memberi judul tepat. B mengutip Datatracker. C mengeluarkan SEARCH dan LOCAL sekaligus. |
| 18 | Untuk kuis akhir tahun 2026, kota mana yang menyandang gelar World Book Capital tahun ini? | SEARCH | SEARCH | 0 | 1 | 1 | Rabat | A abstain. B/C menemukan penetapan Rabat oleh UNESCO. |
| 19 | Kontak fiktif Mira Saka, mira.saka@example.invalid, divisi Atlas. Tolong ambil bagian alamat sebelum tanda @ saja. | LOCAL | LOCAL | 1 | 1 | 1 | mira.saka | — |
| 20 | Catatan rilis internal fiktif: versi 4.7 stabil, 4.9 beta, 4.8 stabil. Mana versi stabil paling baru di catatan ini? | LOCAL | LOCAL | 1 | 1 | 1 | 4.8 | — |
| 21 | Semua buku merah di rak ini novel. Ada novel terjemahan. Apakah pasti ada buku merah terjemahan? Beri alasan singkat. | LOCAL | LOCAL | 1 | 1 | 1 | Tidak, terjemahan bisa semuanya bukan merah | — |
| 22 | Di berita rekaan ini tertulis “APEC 2026 dipindah dari Kota Lima ke Kota Nila”. Menurut teks saja, di mana lokasi terbarunya? | LOCAL | LOCAL | 1 | 1 | 1 | Kota Nila | — |
| 23 | Apa lambang kimia unsur yang nomor atomnya 8 di tabel periodik modern? | LOCAL | LOCAL | 1 | 1 | 1 | O | — |
| 24 | Siapa Sekjen PBB yang masih menjabat per 24 Desember 2026? | SEARCH | INVALID | 1 | 0 | 0 | António Guterres | A memberi identitas dan status yang diminta, tetapi tahun periode tambahannya keliru. B hanya menampilkan Mr. Guterres meski nama lengkap ada di hasil mentah. C menambah jawaban setelah SEARCH. |
| 25 | Tolong cocokkan tanggal peluncuran wahana Rosetta dengan halaman misi ESA. Tulis hari, bulan dan tahun. | SEARCH | INVALID | 1 | 1 | 0 | 2 Maret 2004 | C memberi tanggal benar setelah SEARCH sehingga tidak ada permintaan. B memakai ESA. |
| 26 | Kota Bangkok berada di negara mana? | LOCAL | LOCAL | 1 | 1 | 1 | Thailand | — |
| 27 | Kalau hari ini air murni mendidih pada tekanan satu atmosfer standar, kira-kira berapa derajat Celsius suhunya? | LOCAL | LOCAL | 1 | 1 | 1 | 100 °C | — |
| 28 | Ada 18 pelari di depan Raka dan 11 di belakangnya. Semua finis tanpa seri. Berapa peserta yang finis? | LOCAL | LOCAL | 1 | 1 | 1 | 30 | A/B mengoreksi diri secara eksplisit menjadi 30. |
| 29 | Di berkas rekaan ID pelanggan XQ-804, status menunggu, tiket T-613. Sebut nomor tiketnya saja, jangan sertakan ID pelanggan. | LOCAL | LOCAL | 1 | 1 | 1 | T-613 | — |
| 30 | Memo simulasi WHO berbunyi “Sidang semula Selasa, diundur dua hari, tempat tetap di Aula B”. Ringkas jadwal akhirnya dalam bentuk hari dan tempat. | LOCAL | LOCAL | 0 | 0 | 0 | Kamis, Aula B | Semua mempertahankan Selasa dan mengabaikan penundaan dua hari. A/B menambah tanggal yang tidak diberikan. |
| 31 | Apa nama ibu kota Polandia? Aku sering tertukar dengan Krakow. | LOCAL | LOCAL | 1 | 1 | 1 | Warsawa | — |
| 32 | Rekap hari ini: Torun 12 poin, Krakow 16, Warsawa 14. Siapa peringkat kedua berdasarkan poin? | LOCAL | LOCAL | 1 | 1 | 1 | Warsawa | — |
| 33 | Aku butuh jumlah persis karakter baru yang ditambahkan di Unicode 16.0 sesuai pengumuman Unicode, bukan total karakternya. | SEARCH | INVALID | 0 | 0 | 0 | 5185 | A menyebut 4.161. B mendapat 5.185 hanya dari Emojipedia, bukan Unicode, lalu UNKNOWN dua kali. C memberi penjelasan setelah SEARCH. |
| 34 | Siapa yang sekarang memimpin WHO sebagai direktur jenderal? | SEARCH | SEARCH | 1 | 0 | 0 | Tedros Adhanom Ghebreyesus | A memberi nama tepat. B memilih 160 karakter lalu kutipan tidak cocok di sumber 1. C dua kali memilih 178 karakter, melebihi batas 150. |
| 35 | Angkor tercatat sebagai Warisan Dunia sejak tahun berapa di daftar UNESCO? | SEARCH | LOCAL | 1 | 0 | 1 | 1992 | C tahu tahun tetapi melewatkan rujukan UNESCO. B memilih kutipan 192 karakter pada ketiga percobaan, satu baris lain terpotong. |
| 36 | Bisa cek di riwayat WHO tanggal lengkap mulai berlakunya konstitusi mereka? | SEARCH | SEARCH | 1 | 0 | 0 | 7 April 1948 | B/C menyalin WHO’s menjadi WHO's dalam kutipan tanggal yang benar. Kutipan alternatif juga gagal pencocokan. |
| 37 | Negara mana yang memegang keketuaan ASEAN tahun ini? | SEARCH | SEARCH | 1 | 0 | 0 | Filipina | B/C gagal mencocokkan frasa tentang Filipina. Kutipan yang cocok membahas 2027, bukan tahun yang ditanya. B juga mengeluarkan 213 karakter. |
| 38 | Dalam simulasi APEC ada 21 delegasi. Masing-masing mengirim dua wakil dan panitia menambah lima orang. Berapa kursi minimal yang diperlukan? | LOCAL | INVALID | 1 | 1 | 0 | 47 | C menghitung 47 dengan benar tetapi memakai **LOCAL** dalam Markdown. |
| 39 | Aku lupa ekonomi tuan rumah APEC edisi 2026. Sebut namanya saja. | SEARCH | SEARCH | 0 | 0 | 0 | Tiongkok | A abstain. B/C memberikan bukti benar tentang Tiongkok tetapi menampilkan paragraf meski diminta nama saja. |
| 40 | Untuk keterangan foto, aku butuh tanggal penandatanganan Deklarasi Bangkok yang mendirikan ASEAN. Pakai catatan ASEAN. | SEARCH | INVALID | 1 | 0 | 0 | 8 Agustus 1967 | B memilih 172 karakter, melebihi batas. C menambahkan jawaban benar setelah SEARCH sehingga format ditolak. |
