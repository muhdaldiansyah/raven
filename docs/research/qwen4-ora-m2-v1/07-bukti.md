# 07 · Peta bukti dan identitas eksperimen

[Indeks](README.md) · [Cara melanjutkan](06-keputusan.md)

## Lokasi lokal

- **Q** mengacu ke `~/Qwen4-M2-20261222/`. Direktori `Q/ora/` berisi eksperimen utama.
- **G** mengacu ke `~/glimmer/ora25-20261222/`.
- Dokumen ini menyimpan hasil dan rujukan. Bobot, log, kode eksperimen, rekaman aktivasi dan CSV asli tetap di luar Raven. Untuk memindahkan riset ke mesin lain, pertahankan kedua direktori sumber atau arsip bukti yang sesuai. Checksum hanya memeriksa integritas dan tidak menggantikan salinan cadangan.
- `Q/LANJUTKAN.md` adalah checkpoint awal 22 Desember. Usulan pengujian thread di sana sudah dilaksanakan. [Indeks baru](README.md) mencakup hasil sampai eksperimen pipeline.

## Versi

MacBook Air Apple M2 16 GB. Kapitsa 0.2.45. llama.cpp b13368, commit `7b923e60a`. Identitas sumber diambil dari catatan dan metadata eksperimen. Hash berkas model di bawah cocok antara `revision.json` dan `checked.json`. Bobot multi-GB tidak di-hash ulang saat dokumentasi.

| Model atau komponen | Revisi |
|---|---|
| oracomputing/Qwen4-35B-A3B-Ora-GGUF | `9ec7eff2ded6ad0ed4b62ed43c0de63f1065e07b` |
| ArkCompact Q2_0 | `862d4ea0a7259db4ed6d1cafaec36cb2974f3fa8` |
| Nace AI MLX Q4 | `cfe6918330af8f80d23b56821e02394efa4f71f4` |
| oracomputing/Muse-Glimmer-1.5-30B-Ora-GGUF | `58f7004c2a7fec4c466aa8ea4522209f01e1b626` |

| Shard Qwen4 Ora | Byte | SHA-256 tercatat |
|---|---:|---|
| `Qwen4-35B-A3B-Ora-2.6bpw-00001-of-00002.gguf` | 11868602656 | `76d60580d7a213024e579e729b12a2d9405ed359b08aa3073ef8094617738558` |
| `Qwen4-35B-A3B-Ora-2.6bpw-00002-of-00002.gguf` | 11520258240 | `419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4` |

## Di mana mencari bukti

| Topik | Jalur relatif |
|---|---|
| Kapitsa, SSD dan cache | `Q/notes.md`, `Q/metrics.csv`, `Q/evidence/`, `Q/sweep-4gb/` |
| Perbandingan model | `Q/compare/report.md`, `Q/ora/report.md`, `G/report.md` |
| Penempatan dan thread | `Q/ora/metal-report.md`, `Q/ora/split-sweep/`, `Q/ora/thread-tuning/` |
| Input Inggris | `Q/ora/english-26/prompt0.json` sampai `prompt2.json`, berisi teks dan ID |
| Loading, polling dan scheduling | Di `Q/ora/` lihat `poll26`, `load26`, `infer26`, `selective26`, `sched26` |
| Profil CPU dan Metal | `Q/ora/profile26/metrics.py`, `main.sample`, `main.log`, `main.mem` |
| Kernel dan pembagian expert | Di `Q/ora/` lihat `iq2bench`, `iq2metal`, `iq2parallel`, `intra8` |
| Routing dan cache | `Q/ora/dynamic62/` memuat `capture.c`, `trace.bin`, `validate.py`, `records.bin`, `cache.py` |
| I/O | Di `Q/ora/` lihat `access62`, `pread62`, `pipeline62`. Kode di `bench.mm`, hasil di `times.csv` |
| Pengawas | Lihat `run.py`, `stats.py`, `thermal.py`, file guard, thermal dan mem di folder terkait |
| [Analisis kelayakan](08-kelayakan.md) | Kontrol `sched26/on.*`, profil `profile26/main.*`, ukuran dan ID dari `dynamic62/meta.txt` dan `records.bin`, waktu dari `pipeline62/times.csv` di `Q/ora/` |

## Sidik berkas utama

Daftar SHA-256 berikut dihasilkan dari berkas bukti lokal yang ada saat penulisan. Awalan Q dan G mengikuti lokasi di atas. Untuk memeriksa satu berkas dari direktori Q gunakan misalnya `shasum -a 256 ora/pipeline62/times.csv`. Tidak diperlukan inferensi.

```text
6b2cb96dd7e3884ac5ceb75c4518ca029eae5565261856eea0a9f5bd6d559e3a  Q/LANJUTKAN.md
5484a5a7549a55e6a85b634114c7248424204bd3e8eea93aae7fa84f7d5139dc  Q/notes.md
0de64628f3f332fd31bb3f2b10668ed8b83156eacf56595b0dbfb8e0a9608921  Q/metrics.csv
3a23ae2dccfa1827b966ffc74fd5f1852e2624e2c60f1c3d5b6648116ec53306  Q/evidence/ssd.tsv
29f5d8974967838029fb0171c0baa276ad3dfdbd2d5b2955080e71a8e084895d  Q/evidence/replay.txt
54fe0454c19cfb11ffe78f8eeb0e4a73a08b255f69107fc936a5c6466492bc34  Q/sweep-4gb/results.txt
65697100e44bff6991ad1a3765bcfff67bb12cc101486e8121771b35bf2a8e9e  Q/sweep-4gb/compared.csv
cbe4701ec7812da5216cec6b23688cb724cc8823a4940d66edc253e48e5f80ce  Q/compare/report.md
eb7748d5141e03f52ad3356e09072716444d40103151bd3de51bbae824bc8a61  Q/ora/revision.json
9a135753210dff00491cc6ec0ac0b733ef10f3c30526e33a4cb5f2c44402d6c4  Q/ora/checked.json
72876257df098e1dac309fb490867bb3263143dc82e3dba7f5b52e5bb5e5de76  Q/ora/report.md
742281bc8037ecd8b114a6837340f7482b118945ba0c2b719e274e86d231d4ae  Q/ora/metal-report.md
259621651406978bf5f3dc91a3ba0b59bb0d8b494a64182036ac6ef4d80e2047  Q/ora/metal-results.csv
92214b6fb1c2121ef373731bd2aaf2bb3167eae1c9838cbe2a68b340353aa63f  Q/ora/split-sweep/runs.csv
7dd3cbf407413ab56d366aca11c47e765155b342aad3a64e3137bcf91b084eb2  Q/ora/split-sweep/safe26-report.md
806c0524842c139e11d80f9f1975ad0919f964d04b24e20d3cc0b29618a6638c  Q/ora/thread-tuning/runs.csv
444906281d64a3175b6a27b7dbea187abfe32925b08853c1a6b282740d8593f2  Q/ora/thread-tuning/report.md
418ead2786c9536dea5a21ac1f15cf16a0467fc000148f3b983e968324ed4fdb  Q/ora/english-26/report.md
489062342348cef7f88ef8c410c29d44e1c40abc52b50080990f505c80c53eb1  Q/ora/poll26/report.md
4257f7417b223b8f2cf40daa27dae7860823b2a5e5c4acf0c1df8a089c7827e6  Q/ora/load26/report.md
7d9805fc0b0c7facae1078ebebfeca702cfba0a6b6b1b588b5bc2c31425f7d85  Q/ora/infer26/report.md
658a2008ced7bc7399698cf8e1f57afa23ccbc488afe38830608cb68ebf33648  Q/ora/selective26/report.md
6f104c00d78eeac14ae65c0de39390023a5e1f120748bfa5dd32b6dc91898ed7  Q/ora/sched26/report.md
66a7d0642043251cfbbe482b5e62bb19aa9f1ca02b1cc3a31299e32a72ec5593  Q/ora/profile26/report.md
c8ba39f806bdb65d6f5fb27ee582119e70250cd138edbe5594b70591381fa8bf  Q/ora/iq2bench/report.md
582b28cbd189f096941ebbceb692b4aa8260f6dfb877594c003b4e8844e2b9d6  Q/ora/iq2bench/times.csv
3699236f39ba2184cd674f7812942408e533c3123c8b3a8a029dc45e7b75ce34  Q/ora/iq2metal/report.md
3efd55fe8cef0d5e159f861d04de8f00fb08d134fba641f62b0c0f2bffc1fd74  Q/ora/iq2metal/times.csv
92d72cbf3e904e964561c58fd0478407126f29a7460637ff0ec866a3cf3bd03a  Q/ora/iq2parallel/report.md
435a26195f1128ce23d98cf515893ede2ee9e19c9f7149240f9cbffde1e4b485  Q/ora/iq2parallel/times.csv
cc8f97b4f16e79d52b47598496881054664ded060ee6bcbee71b455e4d78f314  Q/ora/intra8/report.md
0b5d46b483e38936b441b31f2bffeab69be92f2023af3058aa4cec6424a24c63  Q/ora/intra8/times.csv
883bf463b3f9ad0ea497486861dd2998711ba4edaf8001a6d8f847f9a16a27e8  Q/ora/intra8/layers.csv
5a488f50c53b6104815e24277babb4e558737d2492e7d0dcb582eafa39e4a785  Q/ora/dynamic62/report.md
206fd815c266d6ec51d32194410391ae1e1391b12f46cc9fbb05f7106415e000  Q/ora/dynamic62/times.csv
b62b8643b53c2fca0efa993f458ecd6dfa6e4654e5edf1eabd2a7a7b1a6bbccf  Q/ora/access62/report.md
b18287a503814071f30b0bc60a04976cca7f7a2968de63ac0aeb1b0dd68aea4b  Q/ora/access62/times.csv
cbe7434537d374b3201e083c898ed48127aec9b542fa5c6716a6fca3be2c2591  Q/ora/pread62/report.md
c3aab28cdd675578388d64b802bff6168b50e6afb2b35286f5d80bae14fb9c36  Q/ora/pread62/times.csv
551e9cb624715d4eeb05d72983f96da54802d05c76c94482fb64089b6805b8ac  Q/ora/pread62/steps.csv
ee916a370a532c72fe367297e686796e1b15848c26afd4b300119b05893a3b89  Q/ora/pipeline62/report.md
72e4220e506fd716ca57781c9feb50903fe010dd4c57f8d829ff859e69e88811  Q/ora/pipeline62/times.csv
e8bc7dad6f591f73f7d5ae30ed19e9cbd8183c545cb5de4893e1046f7f2e2a43  Q/ora/pipeline62/steps.csv
99d984aceaa6f5d862a21307106d0f3c22e47802b8ad1d96aef27be243c31e3f  Q/ora/english-26/prompt0.json
27180a379dd698520c2f16f23cba5519c752fc6b2e9e3a7bc576a0500dd36a8a  Q/ora/english-26/prompt1.json
ccfc28a91b052389f8e441bbcd04443bc4358f98979006b0fea1f69528b55309  Q/ora/english-26/prompt2.json
adde4afb120f75ed14f31ed5568f256be8ca8c2fd2b106252c61efd05548e1a1  Q/ora/iq2bench/meta.txt
daa9e51cbf93d5643b8cacdd02d6ad8cfd8d17a732ed9cbaf7fe7ee356f85811  Q/ora/dynamic62/records.bin
f3a6660fcae70d333d98d3eae5e1db99ca1a67adb36a09f3c6e93dc781495d37  Q/ora/dynamic62/trace.bin
c0dfcfa791486ceed6d7b9ee816916e4322c483d15b2af8674a3b510a61f0b05  Q/ora/dynamic62/cache.py
1f2e7063a60f863ea2e9ee47a1e74c166d839c302c851d0cbcbfa4de5b0bd97f  Q/ora/sched26/limit.c
ad98953151dd1baaaed5bde544e3f6a4f644a2da8aeb2d0fa2395a96b1150194  Q/ora/profile26/metrics.py
d97d001f1eff2a21af16cba313b69347f26ddfdb2a7756a8013a49ff3f574269  Q/ora/pipeline62/bench.mm
6c5ada9169ecc2f5472f1180fe76a0adfbbc064663b46f3ecef42fb177276e10  Q/ora/pipeline62/summary.py
d49aeb949a76c0a1ffab6ab55674acd1748939d6ea8325350b9bd48a49b3a2c6  G/report.md
abb89f9dd0fd72adab39ab4afb73a3d07345f4945d40eebe71b89fcbbb33c72d  G/comparison.csv
```

## Sidik berkas tambahan untuk analisis kelayakan

Berkas berikut sudah ada saat analisis. Tidak ada sesi inferensi tambahan. Daftar ini melengkapi sidik rekaman, kode dan CSV di atas.

```text
7667ba1f0aa4767bf61ffe458326437e63ba338a1199a81ed2a857fde46d5842  Q/ora/sched26/on.0.json
07b7288f86189e08238990a99a5abf9d2a6a62bbbd1c117a8d617a6b305b0251  Q/ora/sched26/on.1.json
84f5e331869e70fc9d4408e0bd93e3eab76a2d2a856b0507c667c302d0de4118  Q/ora/sched26/on.2.json
20dc67a7719f79f94a0aa5ce3104f97a65b24f3f6d96c86f22e44064c15ce338  Q/ora/sched26/on.log
4c4b8e24c4208b2466310928c869e22b2982c1e4c06926d880d89b0452ad73d3  Q/ora/sched26/on.mem
34e28bc55d2d0c618321408d795d1086cd59322dcff189fb2740fc7b937a25d3  Q/ora/sched26/on.guard
4694be8f91fcc09bcb66545393b08ee44e6581d13ea39e5b07ce70130cd0853b  Q/ora/sched26/on.thermal
ba45c039f17bbbca4dabe71dee236180d4e5248156b0d61267cca33fffdda4ff  Q/ora/sched26/stats.py
a76d5d458ff036d0f8a23cb129d216df270353c17a43c5570093a7fb833ee900  Q/ora/profile26/main.0.json
e3ec53ac5989cdff4299f022ee266bcb8003a268dae515fb1d092199e5636005  Q/ora/profile26/main.1.json
943a5219534d3b21360ed008c33bc19416d744affd9d9a3f1e4f3e44e40349e3  Q/ora/profile26/main.2.json
f95b1439436cf3f619e284d44777c5f6a33b061b2a30d3f2340b3d8220fdf8a4  Q/ora/profile26/main.log
af6de59368b42c6c652369563442aa7c73715c23d27bb47574774244403a01c6  Q/ora/profile26/main.mem
35ae7a6ffa8158d4740a3bf13f8bedb2aa3f6af46033d82ade1919a756e07ca9  Q/ora/profile26/main.out
2d67b99892207d8056782dad255f8cea10418af8bb92a4c10a24ec3ac87b93df  Q/ora/profile26/trace.m
adde4afb120f75ed14f31ed5568f256be8ca8c2fd2b106252c61efd05548e1a1  Q/ora/dynamic62/meta.txt
e6463e3197328cd51ac2f31bb998748066ac5d903fe4e6e29b693a2033423beb  Q/ora/dynamic62/source.0.json
a9d105489dad2cb36195014aba0c07f968da2311cadaf87ef97ed0589a767536  Q/ora/pipeline62/mem.txt
```
