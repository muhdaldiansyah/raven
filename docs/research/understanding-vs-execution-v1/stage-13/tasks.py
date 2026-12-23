"""Stage 13 draft: four narratives, two goals each, exact keys and hidden variants. Run it to verify them.

Never put keys, variants or sensitivities into a model input.
"""
import random

FINANCE = """Sebuah koperasi memiliki kas 640 juta rupiah, peralatan senilai 410 juta rupiah, dan utang 275 juta rupiah.
Koperasi tidak memiliki aset atau kewajiban lain.

Koperasi menerima pinjaman baru sebesar 180 juta rupiah yang seluruhnya masuk ke kas.
Koperasi membeli peralatan seharga 150 juta rupiah. Sebanyak 60 juta rupiah dibayar tunai dan sisanya menjadi utang.
Koperasi menerima pendapatan jasa 95 juta rupiah secara tunai.
Koperasi membayar pokok utang sebesar 120 juta rupiah dari kas.
Koperasi menjual peralatan yang tercatat senilai 70 juta rupiah dengan harga 85 juta rupiah secara tunai.
Koperasi membayar biaya operasional 40 juta rupiah secara tunai.
Tidak ada bunga, pajak, penyusutan, atau transaksi lain."""

GENERATORS = """A rental firm keeps generators at two sites, North and River.
North holds 130 generators and River holds 85 generators, all owned by the firm.
River also holds 20 generators that belong to customers and are there for repair.

The firm sends 45 of its generators from North to River. So far 28 have arrived and the rest are still on the road.
The firm lends 16 of its own generators from River to a client, who takes them away. They remain the firm's property.
A supplier delivers 24 generators to River on consignment. They remain the supplier's property until the firm buys them.
The firm then buys 10 of the consigned generators, which stay at River.
The firm returns 12 repaired generators from River to the customers who own them.
Of the generators still on the road, 6 are destroyed in an accident.
The firm sells 19 of its own generators from River, and the buyer takes them away.
Nothing else changes."""

SERVERS = """Sebuah pusat data memiliki 96 server.
Pada awal hari, 34 server aktif, 22 server direservasi, dan 5 server rusak. Kelompok ini tidak tumpang tindih.
Semua server lainnya tersedia.

Sebanyak 14 server yang direservasi mulai digunakan dan menjadi aktif.
Sebanyak 9 server aktif menyelesaikan pekerjaannya. Dari jumlah itu, 3 server ternyata rusak dan sisanya menjadi tersedia.
Sebanyak 6 reservasi yang belum dimulai dibatalkan, masing-masing untuk satu server.
Sebanyak 4 server yang rusak sejak awal hari selesai diperbaiki dan menjadi tersedia.
Pelanggan baru mereservasi 8 server yang tersedia, tetapi belum menggunakannya.
Terakhir, 2 server aktif rusak dan pekerjaannya langsung dipindahkan ke server tersedia dengan jumlah yang sama, sehingga server pengganti itu menjadi aktif.
Tidak ada perubahan lain."""

CLUB = """A diving club has 120 members. Of these, 46 are certified and the rest are trainees.

The club admits 18 new members, 7 of whom are certified. The others join as trainees.
During the season, 15 trainees become certified.
Then 11 members leave the club, 4 of whom are certified.
The certification of 6 remaining certified members expires. They stay in the club as trainees.
A group of 5 certified divers from another club attends an event without joining.
Finally, 3 of the people who left rejoin the club as trainees.
Nothing else changes."""

FINANCE_ARGS = "cash, equipment, debt, loan, purchase_price, purchase_cash, income, principal_paid, sold_book_value, sale_price, expenses"
GENERATOR_ARGS = "north, river, customer_units, sent, arrived, lent, consigned, bought, returned, destroyed, sold"
SERVER_ARGS = "total, active, reserved, broken, started, finished, finished_broken, cancelled, repaired, newly_reserved, failed"
CLUB_ARGS = "members, certified, joined, joined_certified, newly_certified, left, left_certified, expired, visitors, rejoined"

VALUES = {
    "finance": [(640, 410, 275, 180, 150, 60, 95, 120, 70, 85, 40), (920, 355, 510, 240, 210, 130, 145, 95, 80, 62, 78),
                (485, 690, 160, 75, 95, 20, 210, 135, 125, 160, 115), (1310, 240, 720, 90, 330, 205, 60, 310, 45, 45, 150)],
    "generators": [(130, 85, 20, 45, 28, 16, 24, 10, 12, 6, 19), (210, 64, 33, 70, 41, 22, 35, 14, 25, 11, 27),
                   (95, 140, 12, 38, 9, 47, 18, 18, 5, 17, 31), (176, 103, 41, 52, 43, 8, 60, 3, 30, 7, 44)],
    "servers": [(96, 34, 22, 5, 14, 9, 3, 6, 4, 8, 2), (150, 48, 37, 12, 21, 17, 5, 9, 7, 13, 4),
                (210, 95, 40, 18, 11, 32, 14, 23, 16, 19, 7), (128, 27, 51, 9, 30, 12, 1, 15, 2, 26, 6)],
    "club": [(120, 46, 18, 7, 15, 11, 4, 6, 5, 3), (205, 88, 34, 19, 27, 23, 14, 12, 9, 8),
             (74, 21, 26, 5, 18, 16, 9, 3, 13, 11), (310, 142, 45, 45, 38, 52, 17, 29, 21, 6)],
}


# Full bookkeeping in event order. Each function returns (first goal, second goal) and rejects impossible worlds.
def finance(cash, equipment, debt, loan, price, down, income, principal, book, sale, expenses):
    cash, debt = cash + loan, debt + loan
    assert down < price and down <= cash
    cash, equipment, debt = cash - down, equipment + price, debt + price - down
    cash += income
    assert principal <= min(cash, debt)
    cash, debt = cash - principal, debt - principal
    assert book <= equipment
    cash, equipment = cash + sale, equipment - book
    assert expenses <= cash
    cash -= expenses
    return cash + equipment - debt, cash


def generators(north, river, customers, sent, arrived, lent, consigned, bought, returned, destroyed, sold):
    assert arrived < sent <= north
    north, road, river = north - sent, sent - arrived, river + arrived
    assert lent <= river
    river, loaned = river - lent, lent
    assert bought <= consigned
    river, supplier = river + bought, consigned - bought
    assert returned <= customers and destroyed <= road and sold <= river
    customers, road, river = customers - returned, road - destroyed, river - sold
    return north + river + road + loaned, river + customers + supplier


def servers(total, active, reserved, broken, started, finished, bad, cancelled, repaired, booked, failed):
    free = total - active - reserved - broken
    assert free >= 0 and started <= reserved
    active, reserved = active + started, reserved - started
    assert bad <= finished <= active and cancelled <= reserved and repaired <= broken
    active, broken, free = active - finished, broken + bad, free + finished - bad
    reserved, free = reserved - cancelled, free + cancelled
    broken, free = broken - repaired, free + repaired
    assert booked <= free
    reserved, free = reserved + booked, free - booked
    assert failed <= min(active, free)
    broken, free = broken + failed, free - failed  # active: failed servers out, replacements in
    assert free + active + reserved + broken == total
    return free, active


def club(members, certified, joined, joined_c, passed, left, left_c, expired, visitors, rejoined):
    assert certified <= members and joined_c <= joined
    trainees, certified = members - certified + joined - joined_c, certified + joined_c
    assert passed <= trainees
    trainees, certified = trainees - passed, certified + passed
    assert left_c <= min(left, certified) and left - left_c <= trainees and rejoined <= left
    trainees, certified = trainees - (left - left_c), certified - left_c
    assert expired <= certified
    trainees, certified = trainees + expired + rejoined, certified - expired
    return trainees + certified, certified


def worlds(ledger, original, count=200):
    """Reproducible random valid inputs. They cost no inference and expose formulas that only fit the chosen values."""
    source, found = random.Random(13), []
    while len(found) < count:
        values = tuple(source.randint(1, 2 * v) for v in original)
        try:
            ledger(*values)
        except AssertionError:
            continue
        found.append(values)
    return found


PAIRS = [  # narrative, text, arguments, bookkeeping, short independent formulas, (id, question) x2
    ("finance", FINANCE, FINANCE_ARGS, finance,
     (lambda c, e, d, l, p, q, i, r, b, s, x: c + e - d + i + s - b - x,
      lambda c, e, d, l, p, q, i, r, b, s, x: c + l - q + i - r + s - x),
     ("K1", "Berapa kekayaan bersih koperasi sekarang, yaitu seluruh aset dikurangi seluruh utang, dalam juta rupiah?"),
     ("K2", "Berapa saldo kas koperasi sekarang, dalam juta rupiah?")),
    ("generators", GENERATORS, GENERATOR_ARGS, generators,
     (lambda n, v, k, s, a, t, g, b, r, d, z: n + v + b - d - z,
      lambda n, v, k, s, a, t, g, b, r, d, z: v + k + a - t + g - r - z),
     ("K3", "How many generators does the firm own now, wherever they are?"),
     ("K4", "How many generators are physically at River now, whoever owns them?")),
    ("servers", SERVERS, SERVER_ARGS, servers,
     (lambda t, a, r, b, s, f, x, c, p, n, y: t - a - r - b + f - x + c + p - n - y,
      lambda t, a, r, b, s, f, x, c, p, n, y: a + s - f),
     ("K5", "Berapa server yang tersedia sekarang?"), ("K6", "Berapa server yang aktif sekarang?")),
    ("club", CLUB, CLUB_ARGS, club,
     (lambda m, c, j, k, p, l, q, e, v, r: m + j - l + r, lambda m, c, j, k, p, l, q, e, v, r: c + k + p - q - e),
     ("K7", "How many members does the club have now?"), ("K8", "How many certified members does the club have now?")),
]


def tasks():
    """One record per question: prompt text, signature, inputs (original first), keys and unit sensitivities."""
    out = {}
    for name, text, args, ledger, formulas, *goals in PAIRS:
        names, inputs = args.split(", "), VALUES[name]
        for index, (case, question) in enumerate(goals):
            keys = [ledger(*v)[index] for v in inputs]
            assert len(set(keys)) == len(keys)
            stress = [(v, ledger(*v)[index]) for v in worlds(ledger, inputs[0])]
            assert all(formulas[index](*v) == key for v, key in [*zip(inputs, keys), *stress])
            base = formulas[index](*inputs[0])
            effect = {n: formulas[index](*(x + (i == j) for j, x in enumerate(inputs[0]))) - base
                      for i, n in enumerate(names)}
            out[case] = {"question": f"{text}\n\n{question}", "signature": f"solve({args})", "inputs": inputs,
                         "keys": keys, "stress": stress, "effect": effect}
    for number in range(1, 9, 2):  # every pair needs quantities that matter to exactly one goal, both ways
        first, second = out[f"K{number}"]["effect"], out[f"K{number + 1}"]["effect"]
        assert any(first[n] and not second[n] for n in first) and any(second[n] and not first[n] for n in first)
    return out


if __name__ == "__main__":
    for case, task in tasks().items():
        neutral = [n for n, e in task["effect"].items() if not e]
        print(case, task["keys"], "| neutral:", ", ".join(neutral))
