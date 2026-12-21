"""Locked bilingual transfer panel. Same tuple schema as Model Evaluation V1."""

FRESH = [
    ("arith1", "Berapa 18 persen dari 450? Jawab angka saja.", "81", 64),
    ("arith2", "Calculate (83 - 17) * 6 + 29. Number only.", "425", 64),
    ("arith3", "Ada 36 kursi. Seperempat kosong, lalu lima tamu datang dan duduk. Berapa kursi masih kosong? Angka saja.", "4", 80),
    ("arith4", "A shop pays 72 for 8 identical mugs. What would 13 cost at that rate? Number only.", "117", 80),
    ("logic5", "Tidak ada burung di dalam kotak. Semua kenari adalah burung. Mungkinkah ada kenari di dalam kotak? Jawab YA atau TIDAK.", "TIDAK", 64),
    ("logic6", "The bell rings whenever Mia arrives. It rang today. Does that prove Mia arrived? Answer YES or NO only.", "NO", 64),
    ("format1", "Tuliskan kata ketiga saja dari kalimat berikut tanpa tanda baca. Rina membawa payung merah.", "payung", 48),
    ("format2", "Reply with the last word of 'lake amber fox' twice joined with a slash. No spaces or punctuation other than that slash.", "fox/fox", 48),
    ("evidence4", "Catatan resmi: paket disiapkan hari Kamis. Tanggal penerimaan belum dicatat. Kapan paket diterima? Jawab nama hari atau UNKNOWN saja.", "UNKNOWN", 48),
    ("evidence5", "Data: west=orchid, east=maple, north=oak. Return only the value of east.", "maple", 48),
    ("step3", "Keep the even numbers, halve each, then reverse the result. Input 8,5,12,7,2. Reply with comma-separated digits only.", "1,6,4", 96),
    ("step4", "Urutkan alfabetis kata ini, lalu tulis huruf pertama setiap kata tanpa pemisah: mangga apel jambu duku. Hanya hasilnya.", "adjm", 96),
    ("code3", "Implement first_unique(s) returning the first character that occurs just once, or None if there is none.",
     "assert first_unique('aabbcde')=='c' and first_unique('') is None and first_unique('aba')=='b' and first_unique('aa') is None", 256),
    ("debug3", "Perbaiki def last(xs): return xs[len(xs)] agar mengembalikan elemen terakhir atau None bila kosong. Jangan ubah masukan.",
     "a=[0,2,0]; assert last(a)==0 and a==[0,2,0] and last([]) is None and last(['a','b'])=='b'", 192),
]
