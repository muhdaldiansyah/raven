"""Stage 14 draft: eight unrelated problem types. Each key is derived twice by different methods. Run it to verify them.

Never put keys or derivations into a model input.
"""
from itertools import permutations, product

QUESTIONS = {
    "L1": """Sebuah gudang menyimpan 260 printer. Dari jumlah itu, 75 printer sudah dipesan pelanggan dan 18 printer rusak. Tidak ada printer rusak yang dipesan.

Gudang menerima 90 printer baru. Dari kiriman ini, 12 rusak. Dari yang layak jual, 30 langsung dipesan pelanggan baru dan sisanya belum dipesan.
Gudang mengirimkan 52 printer yang sudah dipesan kepada pelanggan.
Pelanggan mengembalikan 9 dari printer yang dikirim itu dan membatalkan pesanannya. Dari printer yang dikembalikan, 4 rusak dan sisanya layak jual.
Pesanan atas 11 printer yang belum dikirim dibatalkan. Semua printer itu layak jual.
Sebanyak 7 printer yang masih dipesan ternyata rusak. Gudang langsung menggantinya dengan printer layak jual yang belum dipesan.
Teknisi memperbaiki 10 printer rusak sehingga layak jual dan belum dipesan.
Tidak ada perubahan lain.

Berapa printer layak jual yang belum dipesan sekarang?""",
    "L2": """A workshop has one paint booth that handles one job at a time. A job cannot be interrupted once it starts.

Five jobs arrive on the same morning:
Job A arrives at 9:00 and needs 50 minutes in the booth.
Job B arrives at 9:10 and needs 30 minutes.
Job C arrives at 9:20 and needs 45 minutes.
Job D arrives at 9:35 and needs 20 minutes.
Job E arrives at 10:40 and needs 25 minutes.

Whenever the booth is ready, it takes the waiting job that needs the least booth time.
After every second job, the booth is cleaned for 15 minutes and is not ready until cleaning ends.
After leaving the booth, each job dries for 40 minutes in a separate room that has space for all jobs.

How many minutes after 9:00 does job C finish drying?""",
    "L3": """Sebuah perusahaan air menghitung tagihan bulanan dengan aturan berikut.

Pemakaian normal dikenai Rp3.000 per meter kubik untuk 10 meter kubik pertama, Rp4.500 per meter kubik untuk 10 meter kubik berikutnya, dan Rp7.000 per meter kubik untuk selebihnya.
Air yang terbuang karena kebocoran yang sudah dilaporkan tidak dihitung sebagai pemakaian normal. Air itu dikenai setengah dari tarif tertinggi.
Jika pemakaian normal kurang dari 30 meter kubik, biaya pemakaian normal mendapat potongan 10 persen. Potongan tidak berlaku untuk biaya lain.
Setiap tagihan ditambah biaya tetap Rp12.000.
Keterlambatan dikenai denda Rp5.000 untuk setiap minggu yang sudah dimulai.

Meteran seorang pelanggan mencatat 37 meter kubik bulan ini. Dari jumlah itu, 8 meter kubik terbuang karena kebocoran yang sudah dilaporkan.
Pelanggan membayar terlambat 17 hari dan memakai voucher yang mengurangi jumlah akhir sebesar Rp20.000.

Berapa rupiah yang harus dibayar pelanggan?""",
    "L4": """A company surveyed 200 employees about how they travel to work.

110 use the bus, 85 use a bicycle and 60 use the train.
35 use both the bus and a bicycle, 28 use both the bus and the train, and 22 use both a bicycle and the train. Each of these three numbers includes the people who use all three.
15 employees use none of the three.

Later, 12 of the employees who used only the bus also start using a bicycle.
In addition, 5 of the employees who used all three stop using the train.
Nobody else changes.

How many employees now use exactly two of the three?""",
    "L5": """Seven runners, Ava, Ben, Cleo, Dan, Eve, Finn and Gia, finish a race in positions 1 to 7. There are no ties.

Dan finishes exactly three places after Ava.
Ben finishes immediately before Finn.
Cleo does not finish first or last.
Gia finishes after Dan.
Exactly two runners finish between Eve and Ben.
Cleo finishes after Finn.
Eve finishes after Dan.

In what position does Cleo finish?""",
    "L6": """Bendahara sebuah organisasi mencatat saldo kas akhir bulan sebesar 1.265 ribu rupiah. Pemeriksaan menemukan kesalahan berikut dalam catatannya.

Pemasukan 145 ribu rupiah dicatat sebagai pemasukan 415 ribu rupiah.
Pengeluaran 90 ribu rupiah dicatat sebagai pemasukan 90 ribu rupiah.
Satu pemasukan 75 ribu rupiah dicatat dua kali.
Pengeluaran 60 ribu rupiah belum dicatat.
Pengeluaran 130 ribu rupiah dicatat sebagai pengeluaran 103 ribu rupiah.
Pengeluaran 40 ribu rupiah dicatat, padahal pembeliannya batal dan uangnya tidak pernah keluar.
Tidak ada kesalahan lain.

Berapa saldo kas yang benar, dalam ribu rupiah?""",
    "L7": """Panitia acara harus membeli sedikitnya 83 kursi dari satu toko dengan biaya serendah mungkin.

Paket kecil berisi 10 kursi seharga 240 ribu rupiah. Toko hanya memiliki 4 paket kecil.
Paket sedang berisi 15 kursi seharga 330 ribu rupiah. Toko hanya memiliki 2 paket sedang.
Paket besar berisi 25 kursi seharga 520 ribu rupiah. Toko hanya memiliki 2 paket besar.
Kursi satuan berharga 27 ribu rupiah per kursi dan persediaannya tidak terbatas.
Ongkos kirim 60 ribu rupiah untuk seluruh pesanan. Ongkos ini gratis jika harga semua kursi mencapai 1.850 ribu rupiah atau lebih.
Panitia boleh membeli lebih dari 83 kursi.

Berapa biaya total terendah, termasuk ongkos kirim, dalam ribu rupiah?""",
    "L8": """Two guards, Ana and Ben, work at a museum that is open every day.

Ana repeats a cycle of 4 working days followed by 2 days off.
Ben repeats a cycle of 3 working days followed by 2 days off.
Both start the first working day of their cycles on day 1.
Ana is on leave from day 15 to day 20, including both of those days, and does not work then. Her cycle keeps counting during the leave as if nothing had changed.

On how many of the days from day 1 to day 45 does exactly one of the two guards work?""",
}


def l1():
    free, ordered, broken = 260 - 75 - 18, 75, 18
    free, ordered, broken = free + 90 - 12 - 30, ordered + 30, broken + 12
    ordered -= 52
    free, broken = free + 9 - 4, broken + 4
    free, ordered = free + 11, ordered - 11
    free, broken = free - 7, broken + 7
    free, broken = free + 10, broken - 10
    assert min(free, ordered, broken) >= 0
    total = 260 + 90 - 52 + 9
    return free, total - (75 + 30 - 52 - 11) - (18 + 12 + 4 + 7 - 10)


def l2():
    jobs = {"A": (0, 50), "B": (10, 30), "C": (20, 45), "D": (35, 20), "E": (100, 25)}
    clock, done, end = 0, 0, {}
    while jobs:
        waiting = [(need, name) for name, (arrive, need) in jobs.items() if arrive <= clock]
        if not waiting:
            clock += 1
            continue
        need, name = min(waiting)
        clock, done = clock + need, done + 1
        end[name] = clock + 40
        del jobs[name]
        clock += 15 * (done % 2 == 0)
    return end["C"], (50 + 20) + 15 + (30 + 25) + 15 + 45 + 40  # order A D | B E | C


def l3():
    normal = 37 - 8
    usage = sum(3000 if m < 10 else 4500 if m < 20 else 7000 for m in range(normal))
    bill = usage * (90 if normal < 30 else 100) // 100 + 8 * 3500 + 12000 + 5000 * -(-17 // 7) - 20000
    return bill, 27000 + 40500 + 9 * 6300 + 28000 + 12000 + 15000 - 20000


def l4():
    found = set()
    for three in range(23):  # sizes of the Venn regions
        bus_bike, bus_train, bike_train = 35 - three, 28 - three, 22 - three
        bus = 110 - bus_bike - bus_train - three
        bike, train = 85 - bus_bike - bike_train - three, 60 - bus_train - bike_train - three
        if min(bus, bike, train) >= 0 and bus + bike + train + bus_bike + bus_train + bike_train + three == 185:
            assert bus >= 12 and three >= 5
            found.add(bus_bike + 12 + 5 + bus_train + bike_train)
    three = 185 - (110 + 85 + 60) + (35 + 28 + 22)
    assert len(found) == 1
    return found.pop(), (35 + 28 + 22) - 3 * three + 12 + 5


def l5():
    names = "Ava Ben Cleo Dan Eve Finn Gia".split()
    fits = []
    for order in permutations(range(1, 8)):
        ava, ben, cleo, dan, eve, finn, gia = order
        if (dan == ava + 3 and finn == ben + 1 and 1 < cleo < 7 and gia > dan and abs(eve - ben) == 3 and cleo > finn
                and eve > dan):
            fits.append(dict(zip(names, order)))
    assert len(fits) == 1
    # By hand: Dan = Ava + 3 and Gia, Eve after Dan leave Ava 1 or 2; Ava 2 puts Ben at 2 or 3 with Eve, so Ava is 1.
    return fits[0]["Cleo"], 6


def l6():
    recorded = [415, 90, 75, 75, -103, -40]
    actual = [145, -90, 75, -60, -130]
    return 1265 - sum(recorded) + sum(actual), 1265 - 270 - 180 - 75 - 60 - 27 + 40


def l7():
    def total(price):
        return price + (60 if price < 1850 else 0)

    options = {(a, b, c, s): total(240 * a + 330 * b + 520 * c + 27 * s)
               for a, b, c, s in product(range(5), range(3), range(3), range(84))
               if 10 * a + 15 * b + 25 * c + s >= 83}
    best = min(options.values())
    table = {0: 0}  # second method: cheapest seat price per seat count
    for size, price, stock in ((10, 240, 4), (15, 330, 2), (25, 520, 2), (1, 27, 120)):
        table = {n + size * k: min(table.get(m, 10**9) + price * j for j in range(stock + 1)
                                  if (m := n + size * k - size * j) in table)
                 for n in table for k in range(stock + 1)}
    cheapest = min(total(p) for n, p in table.items() if n >= 83)
    return best, cheapest


def l8():
    ana = [d % 6 < 4 and not 14 <= d <= 19 for d in range(45)]
    ben = [d % 5 < 3 for d in range(45)]
    both = sum(a and b for a, b in zip(ana, ben))
    return sum(a != b for a, b in zip(ana, ben)), sum(ana) + sum(ben) - 2 * both


def keys():
    out = {}
    for name, derive in zip(QUESTIONS, (l1, l2, l3, l4, l5, l6, l7, l8)):
        first, second = derive()
        assert first == second, name
        out[name] = first
    return out


if __name__ == "__main__":
    print(keys())
