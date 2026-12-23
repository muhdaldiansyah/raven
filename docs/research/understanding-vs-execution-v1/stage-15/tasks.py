"""Stage 15 draft: V6 cases plus ten unseen questions in the same short-answer style. Run it from the Raven checkout to verify.

Never put keys, earlier replies or grades into a model input.
"""
import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
SOURCE = " Return only Python source. Use built-ins only, no imports or I/O."

# ID, question, key or test, output cap of the direct arm (V6 panel convention)
NEW = [
    ("N1", "Kotak merah ada di kiri, kotak biru di tengah, dan kotak hijau di kanan. Kotak merah ditukar tempatnya dengan "
     "kotak hijau. Lalu kotak di tengah ditukar tempatnya dengan kotak di kiri. Kotak warna apa yang sekarang di kiri? "
     "Jawab satu warna saja.", "biru", 64),
    ("N2", "Nora has a ticket and Quinn has a map. Nora gives the ticket to Paul. Paul trades the ticket for Quinn's map. "
     "Quinn then sells the ticket to Nora for a coin. Who has the map now? Name only.", "Paul", 64),
    ("N3", "Ujian semula dijadwalkan hari Rabu. Ujian diundur empat hari, lalu dimajukan dua hari. Hari apa ujian itu "
     "sekarang? Jawab nama hari saja.", "Jumat", 64),
    ("N4", "Reply TEA if 51 is prime or 8 times 7 is 54. Otherwise reply MILK if 91 is divisible by 7, and JUICE if it is "
     "not. One word only.", "MILK", 64),
    ("N5", "Sebuah bus membawa 48 penumpang. Sepertiganya turun di halte pertama, lalu 7 orang naik. Di halte kedua, 12 "
     "orang turun. Berapa selisih jumlah penumpang sekarang dengan jumlah semula? Angka saja.", "21", 96),
    ("N6", "Pump A alone fills an empty pool in 4 hours and pump B alone fills it in 12 hours. Starting from an empty pool, both "
     "work together for 2 hours, then pump A stops. How many more hours does pump B need to fill the pool? Integer only.", "4", 96),
    ("N7", "Take the words stone, river, cloud, maple. Reverse their order, drop the second word of the new order, then "
     "write the last letter of each remaining word in order without separators. Reply with the letters only.", "ere", 96),
    ("N8", "Dari daftar 3,8,5,12,9,6 buang bilangan ganjil, kurangi setiap bilangan yang tersisa dengan 2, lalu urutkan "
     "dari yang terbesar. Jawab hanya dengan angka yang dipisahkan koma tanpa spasi.", "10,6,4", 96),
    ("N9", "Tuliskan kata keempat saja dari kalimat berikut tanpa tanda baca. Adik menyimpan tiga buku lama di lemari.",
     "buku", 48),
    ("N10", "Fix def median(xs): return sorted(xs)[len(xs)//2] so that it averages the two middle values when the length is "
     "even and returns None for an empty list. Do not change the input." + SOURCE,
     "a=[3,1,2]; assert median(a)==2 and a==[3,1,2] and median([]) is None and median([4,1,3,2])==2.5 and median([5])==5\n"
     "b=[100,2,1,3]; assert median(b)==2.5 and b==[100,2,1,3]", 192),
]


def derived():
    """Second derivation of every text key, from the events in the question."""
    left, middle, right = "merah", "biru", "hijau"
    left, right = right, left
    middle, left = left, middle
    has = {"Nora": {"ticket"}, "Paul": set(), "Quinn": {"map"}}

    def move(item, old, new):
        has[old].remove(item)
        has[new].add(item)

    move("ticket", "Nora", "Paul")
    move("ticket", "Paul", "Quinn")
    move("map", "Quinn", "Paul")
    move("ticket", "Quinn", "Nora")
    days = "Senin Selasa Rabu Kamis Jumat Sabtu Minggu".split()
    prime = all(51 % d for d in range(2, 51))
    words = "stone river cloud maple".split()[::-1]
    del words[1]
    return {"N1": left, "N2": next(p for p in has if "map" in has[p]), "N3": days[(days.index("Rabu") + 4 - 2) % 7],
            "N4": "TEA" if prime or 8 * 7 == 54 else "MILK" if 91 % 7 == 0 else "JUICE",
            "N5": str(abs(48 - 16 + 7 - 12 - 48)), "N6": str(round((1 - 2 / 4 - 2 / 12) * 12)),
            "N7": "".join(w[-1] for w in words),
            "N8": ",".join(map(str, sorted((x - 2 for x in (3, 8, 5, 12, 9, 6) if x % 2 == 0), reverse=True))),
            "N9": "Adik menyimpan tiga buku lama di lemari".split()[3]}


def v6():
    """Failures and controls that V6.0.1 answered with one plain model call. Controls are drawn with a fixed seed.

    xor is left out: the V6 grader accepts only manually reviewed training code, and none is registered.
    """
    from benchmarks.adaptive_routing_v6.run import cases
    path = ROOT / "docs/research/cache-prefill-v6-0-1/scores.csv"
    plain = [r for r in csv.DictReader(path.open())
             if (r["calls"], r["tools"], r["schemas"]) == ("1", "0", "0") and r["key"] not in ("remember", "correction")]
    failures = [(r["panel"], r["key"]) for r in plain if r["passed"] == "False" and r["key"] != "xor"]
    # JSON tool calls have their own path. explain and ambiguous have no single objective answer.
    pool = [(r["panel"], r["key"]) for r in plain if r["passed"] == "True"
            and not r["key"].startswith(("tool", "json")) and r["key"] not in ("explain", "ambiguous")]
    controls = sorted(random.Random(15).sample(pool, 10), key=pool.index)
    lookup = {c[:2]: c for c in cases()}
    return failures, controls, pool, lookup


if __name__ == "__main__":
    from benchmarks.model_evaluation_v1.tasks import grade
    from raven.agent import conversation_agent, loop, routing
    keys = {n: k for n, _, k, _ in NEW}
    assert derived() == {n: k for n, k in keys.items() if n != "N10"}
    fixed = ("def median(xs):\n    if not xs:\n        return None\n    s = sorted(xs)\n    m = len(s) // 2\n"
             "    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2\n")
    assert grade("debug", fixed, keys["N10"]) == "pass"
    for wrong in ("sorted(xs)[len(xs)//2]", "(sum(xs)/len(xs) if len(xs)%2==0 else sorted(xs)[len(xs)//2]) if xs else None"):
        assert grade("debug", "def median(xs): return " + wrong, keys["N10"]) != "pass"
    failures, controls, pool, lookup = v6()
    assert len(failures) == 13 and all(len(lookup[c][3]) == 1 for c in failures + controls)
    print("failures", [k for _, k in failures])
    print("controls", [k for _, k in controls], "from", len(pool))
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as root:  # production must also answer the new questions with a plain, tool-free call
        agent = conversation_agent(Path(root))
        for name, question, _, _ in NEW:
            route = routing.select(question, agent)
            assert route.names == frozenset() and not route.note and loop.exact_answer(question) is None, (name, route)
            print(name, route.reason)
