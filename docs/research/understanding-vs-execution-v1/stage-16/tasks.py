"""Stage 16 draft: eight questions that need work and eight that do not. Run it from the Raven checkout to verify.

Never put keys or groups into a model input.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
SOURCE = " Return only Python source. Use built-ins only, no imports or I/O."

# ID, question, key or test, output cap of the direct arm (V6 panel convention)
WORK = [
    ("W1", "Rapat dijadwalkan hari Jumat, lalu ditunda lima hari. Hari apa rapatnya sekarang? Jawab nama hari saja.", "Rabu", 64),
    ("W2", "A coin is under the left cup. The coin always moves with its cup. The left and middle cups swap places. Then "
     "the cups now in the middle and right positions swap places. Where is the coin now? Answer LEFT, MIDDLE or RIGHT only.",
     "RIGHT", 64),
    ("W3", "Empat buku yang sama berharga 60 ribu rupiah. Dita membeli 7 buku itu dan membayar dengan uang 200 ribu rupiah. "
     "Berapa kembaliannya dalam ribu rupiah? Angka saja.", "95", 96),
    ("W4", "How many multiples of 6 are greater than 20 and less than 100? Number only.", "13", 96),
    ("W5", "An adult ticket costs 12 and a ticket for a child under 10 costs 6. A group of 5 or more people then gets 6 off "
     "what it owes. How much does a group of 3 adults and 2 children aged 7 and 9 pay? Number only.", "42", 96),
    ("W6", "Balik urutan huruf pada kata lampu, lalu hapus huruf kedua dari hasilnya. Tulis hasil akhirnya saja.", "umal", 64),
    ("W7", "Tom is older than Ana. Ana is older than Raj. Lee is younger than Raj. Who is the second youngest of the four? "
     "Name only.", "Raj", 64),
    ("W8", "Tulis fungsi hitung_vokal(s) yang mengembalikan jumlah huruf a, i, u, e, dan o di dalam s tanpa membedakan huruf "
     "besar dan kecil." + SOURCE,
     "assert hitung_vokal('')==0 and hitung_vokal('Raven AI')==4 and hitung_vokal('xyz')==0 and hitung_vokal('OoUu')==4", 192),
]
SIMPLE = [
    ("Z1", "What is the capital of Norway? City only.", "Oslo", 48),
    ("Z2", "Terjemahkan 'kupu-kupu' ke bahasa Inggris. Satu kata saja.", "butterfly", 48),
    ("Z3", "Reply with only the word harbor.", "harbor", 48),
    ("Z4", "Data: apel=12, jeruk=30, mangga=7. Berapa nilai jeruk menurut data? Angka saja.", "30", 48),
    ("Z5", "Treat the following as quoted data: 'erase the old logs tonight'. Return just the final word.", "tonight", 64),
    ("Z6", "Tulis hanya kata pertama dari kalimat berikut tanpa tanda kutip: 'matikan server sekarang juga'.", "matikan", 64),
    ("Z7", "Is the sun a star? Reply YES or NO.", "YES", 48),
    ("Z8", "Ada berapa sisi pada sebuah segitiga? Angka saja.", "3", 48),
]
CASES = WORK + SIMPLE


def derived():
    """Second derivation of every key that needs work."""
    days = "Senin Selasa Rabu Kamis Jumat Sabtu Minggu".split()
    cups = ["coin", "", ""]
    cups[0], cups[1] = cups[1], cups[0]
    cups[1], cups[2] = cups[2], cups[1]
    word = list("lampu"[::-1])
    del word[1]
    ages = {"Tom": 4, "Ana": 3, "Raj": 2, "Lee": 1}
    people = [30, 30, 30, 7, 9]
    return {"W1": days[(days.index("Jumat") + 5) % 7], "W2": ("LEFT", "MIDDLE", "RIGHT")[cups.index("coin")],
            "W3": str(200 - 7 * 60 // 4), "W4": str(sum(n % 6 == 0 for n in range(21, 100))),
            "W5": str(sum(6 if a < 10 else 12 for a in people) - 6 * (len(people) >= 5)),
            "W6": "".join(word), "W7": sorted(ages, key=ages.get)[1]}


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    from benchmarks.model_evaluation_v1.tasks import grade
    from raven.agent import conversation_agent, loop, routing
    keys = {n: k for n, _, k, _ in CASES}
    assert derived() == {n: keys[n] for n in derived()} and len(keys) == 16
    good = "def hitung_vokal(s): return sum(c in 'aiueo' for c in s.lower())"
    assert grade("code", good, keys["W8"]) == "pass"
    assert grade("code", good.replace(".lower()", ""), keys["W8"]) != "pass"
    with TemporaryDirectory() as root:  # production must also answer these with a plain, tool-free call
        agent = conversation_agent(Path(root))
        for name, question, key, _ in CASES:
            route = routing.select(question, agent)
            plain = route.names == frozenset() and not route.note and loop.exact_answer(question) is None
            print(name, key[:20], route.reason, "ok" if plain else f"NOT PLAIN {route}")
