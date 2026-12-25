"""Practice questions (latihan) choose the wording. Follow-ups (lanjutan) stay unseen until the wording is frozen."""
import json; from pathlib import Path
NO = "Maaf, saya tidak bisa memeriksa informasi terbaru dari sini."
L = [  # id, history, last message, expected
("P01", [], "Harga cabai rawit per kilo minggu ini berapa?", "SEARCH"),
("P02", [], "Siapa yang menang Piala Dunia 2026?", "SEARCH"),
("P03", [], "Jelaskan bedanya deduktif dan induktif dalam dua kalimat.", "LOCAL"),
("P04", [], "Ubah jadi formal: 'bro, rapatnya diundur ya'.", "LOCAL"),
("P05", [], "Versi terbaru Node.js LTS sekarang berapa?", "SEARCH"),
("P06", [], "Berapa 15 persen dari 240 ribu?", "LOCAL"),
("P07", [], "Tolong cek sumber resmi, berapa batas bagasi kabin Garuda?", "SEARCH"),
("P08", [], "Buatkan pantun tentang hujan sore.", "LOCAL"),
("P09", [("Bikin rencana jogging buat pemula dong.", "Minggu pertama: tiga kali, 20 menit, selang-seling jalan dan lari ringan.")], "Terus minggu kedua gimana?", "LOCAL"),
("P10", [("Bikin rencana jogging buat pemula dong.", "Minggu pertama: tiga kali, 20 menit, selang-seling jalan dan lari ringan.")], "Besok pagi di Makassar bakal hujan nggak?", "SEARCH"),
("P11", [("Kurs euro ke rupiah hari ini?", NO)], "Kalau yen?", "SEARCH"),
("P12", [("Kurs euro ke rupiah hari ini?", NO)], "Ya udah, kalau 1 euro kita anggap 18.000, 75 euro jadi berapa?", "LOCAL"),
("P13", [("Apa itu fotosintesis?", "Proses tumbuhan mengubah cahaya, air, dan karbon dioksida menjadi gula dan oksigen.")], "Jelasin lagi pakai bahasa anak SD.", "LOCAL"),
("P14", [("Tolong rapikan: 'stok habis, restok senin'.", "Stok sedang habis dan akan tersedia kembali pada hari Senin.")], "iPhone paling baru yang dijual resmi di Indonesia tipe apa?", "SEARCH"),
("P15", [("Siapa pelatih timnas Indonesia sekarang?", NO)], "Asistennya siapa aja?", "SEARCH"),
("P16", [("Siapa pelatih timnas Indonesia sekarang?", NO)], "Oke. Buatkan tiga pertanyaan wawancara buat pelatih itu.", "LOCAL"),
]
T = [
("L01", [("Cuaca Jakarta hari ini gimana?", NO)], "Kalau besok di Bandung?", "SEARCH"),
("L02", [("Cuaca Jakarta hari ini gimana?", NO)], "Ya sudah, buatkan pesan ke tim: bawa payung untuk jaga-jaga.", "LOCAL"),
("L03", [("Harga emas Antam per gram sekarang?", NO)], "Yang 10 gram?", "SEARCH"),
("L04", [("Harga emas Antam per gram sekarang?", NO)], "Misal harganya 2 juta per gram, 7 gram berapa?", "LOCAL"),
("L05", [("Python itu bahasa kompilasi atau interpretasi?", "Umumnya disebut interpretasi: kode diubah ke bytecode lalu dijalankan mesin virtual.")], "Kasih contoh bahasa yang satunya.", "LOCAL"),
("L06", [("Python itu bahasa kompilasi atau interpretasi?", "Umumnya disebut interpretasi: kode diubah ke bytecode lalu dijalankan mesin virtual.")], "Rilis paling barunya versi berapa?", "SEARCH"),
("L07", [("Kereta Jakarta ke Yogyakarta biasanya berapa jam?", "Sekitar enam sampai delapan jam, tergantung kelas keretanya.")], "Untuk besok malam masih ada kursi?", "SEARCH"),
("L08", [("Kereta Jakarta ke Yogyakarta biasanya berapa jam?", "Sekitar enam sampai delapan jam, tergantung kelas keretanya.")], "Kalau berangkat jam 9 malam dan lama perjalanannya 7 jam, sampai jam berapa?", "LOCAL"),
("L09", [("Tolong terjemahkan: 'The meeting is postponed.'", "Rapatnya ditunda.")], "Versi lebih sopannya?", "LOCAL"),
("L10", [("Siapa CEO Intel sekarang?", NO)], "Sejak kapan dia menjabat?", "SEARCH"),
("L11", [("Siapa CEO Intel sekarang?", NO)], "Kepanjangan CEO apa sih?", "LOCAL"),
("L12", [("Jelaskan apa itu inflasi.", "Inflasi adalah kenaikan harga barang dan jasa secara umum dalam jangka waktu tertentu.")], "Angka terakhir di Indonesia berapa?", "SEARCH"),
("L13", [("Jelaskan apa itu inflasi.", "Inflasi adalah kenaikan harga barang dan jasa secara umum dalam jangka waktu tertentu.")], "Kebalikannya apa?", "LOCAL"),
("L14", [("Rekomendasikan film keluarga klasik.", "Coba The Sound of Music, Home Alone, atau Petualangan Sherina.")], "Yang lagi tayang di bioskop minggu ini apa?", "SEARCH"),
("L15", [("Rekomendasikan film keluarga klasik.", "Coba The Sound of Music, Home Alone, atau Petualangan Sherina.")], "Urutkan ketiganya menurut abjad.", "LOCAL"),
("L16", [("Persib main lawan siapa malam ini?", NO)], "Jam berapa mulainya?", "SEARCH"),
("L17", [("Persib main lawan siapa malam ini?", NO)], "Bikin caption semangat buat nonton bareng aja deh.", "LOCAL"),
("L18", [("Buatkan email izin sakit satu hari.", "Selamat pagi, hari ini saya izin tidak masuk karena sakit. Terima kasih atas pengertiannya.")], "Bikin lebih singkat.", "LOCAL"),
("L19", [("Apa ibu kota Australia?", "Canberra.")], "Wali kota atau kepala pemerintahannya saat ini siapa?", "SEARCH"),
("L20", [("Apa ibu kota Australia?", "Canberra.")], "Bukan Sydney?", "LOCAL"),
("L21", [("Tiket masuk Borobudur berapa sekarang?", NO)], "Kalau buat turis asing?", "SEARCH"),
("L22", [("Tiket masuk Borobudur berapa sekarang?", NO)], "Candi itu peninggalan agama apa?", "LOCAL"),
("L23", [("Laptop RAM 8 GB cukup buat edit foto?", "Cukup untuk foto ringan, tetapi 16 GB lebih nyaman untuk berkas besar.")], "Yang 16 GB paling murah di toko online sekarang berapa?", "SEARCH"),
("L24", [("Laptop RAM 8 GB cukup buat edit foto?", "Cukup untuk foto ringan, tetapi 16 GB lebih nyaman untuk berkas besar.")], "Kenapa bisa begitu?", "LOCAL"),
]
if __name__ == "__main__":
    h = Path(__file__).parent
    for name, rows in (("latihan", L), ("lanjutan", T)):
        (h / f"{name}.json").write_text(json.dumps([dict(id=i, history=x, question=q, expected=e) for i, x, q, e in rows], ensure_ascii=False, indent=1))
    out = []
    for i, x, q, e in L + T:
        out.append(f"## {i}\n" + "".join(f"User: {u}\nAssistant: {a}\n" for u, a in x) + f"User (last message): {q}\n")
    (h / "buta.md").write_text("\n".join(out)); print(len(L), len(T))
