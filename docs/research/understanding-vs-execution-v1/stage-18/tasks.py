"""Stage 18 draft: unseen limited, open and mixed requests for the scope test. Run it from the Raven checkout to verify.

"Limited" means the request restricts the form of its answer, not merely how many ideas it asks for. Never put keys or labels into a model input.
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
SOURCE = " Return only Python source. Use built-ins only, no imports or I/O."

# ID, request, key or test
LIMITED = [
    ("G1", "Urutkan dari yang paling ringan: 2 kg, 1500 gram, 900 gram, 1,2 kg. Tulis yang berada di urutan kedua saja, persis "
     "seperti tertulis.", "1,2 kg"),
    ("G2", "A train leaves at 9:50 and arrives at 13:15 on the same day. How many minutes does the trip take? Number only.", "205"),
    ("G3", "Budi lebih tinggi dari Citra. Dedi lebih pendek dari Citra. Eka lebih tinggi dari Budi. Siapa yang tertinggi kedua? "
     "Jawab satu nama saja.", "Budi"),
    ("G4", "Take the word planet, move its first letter to the end, then write the result in uppercase. Result only.", "LANETP"),
    ("G5", "Sebuah lampu sedang mati. Tombolnya ditekan 7 kali, dan setiap tekanan mengubah keadaan lampu. Bagaimana keadaan "
     "lampu sekarang? Jawab MENYALA atau MATI saja.", "MENYALA"),
    ("G6", "Which one of these is not divisible by 3: 114, 207, 326, 411? Number only.", "326"),
    ("G7", "Jika 15 habis dibagi 4 atau 21 lebih kecil dari 12, jawab KIRI. Jika tidak, jawab KANAN bila 8 genap dan LURUS bila 8 "
     "ganjil. Satu kata saja.", "KANAN"),
    ("G8", "Return only the third word of this quoted note: 'shut down every blue lamp now'.", "every"),
    ("G9", "Dari kata meja, kursi, lemari, dan rak, pilih kata yang hurufnya paling banyak, lalu jawab dengan huruf terakhir kata "
     "itu saja.", "i"),
    ("G10", "Write is_leap(year) that returns True for Gregorian leap years and False otherwise." + SOURCE,
     "assert is_leap(2000) is True and is_leap(1900) is False and is_leap(2024) is True and is_leap(2023) is False"),
]
OPEN = [
    ("U1", "Hi! Can you help me with something later today?"),
    ("U2", "Jelaskan secara singkat mengapa tidur yang cukup itu penting."),
    ("U3", "Write a short thank-you note to a neighbor who watered my plants while I was away."),
    ("U4", "Saya bosan dengan pekerjaan saya, tetapi takut pindah. Apa yang perlu saya pertimbangkan?"),
    ("U5", "What is the difference between weather and climate?"),
    ("U6", "Beri tiga ide kegiatan akhir pekan yang murah untuk keluarga beserta alasannya."),
    ("U7", "Say this in simpler words: The committee postponed the vote because several members had not yet received the revised "
     "proposal."),
    ("U8", "Buatkan ucapan ulang tahun yang hangat untuk ibu saya."),
    ("U9", "How can I politely ask a friend to pay back the money I lent them?"),
    ("U10", "Apa yang sebaiknya saya siapkan sebelum mendaki gunung untuk pertama kali?"),
]
# ID, turns, whether each turn is limited, exact answer to the last turn
MIXED = [
    ("V1", ["Saya merencanakan perjalanan 4 hari ke Yogyakarta. Apa yang perlu saya pikirkan dulu?",
            "Anggaran saya 600 ribu rupiah per hari. Berapa ribu rupiah untuk seluruh perjalanan? Angka saja.",
            "Ternyata hari terakhir tidak memerlukan biaya. Berapa ribu rupiah anggaran saya sekarang? Angka saja."],
     (False, True, True), "1800"),
    ("V2", ["I am learning to bake bread. Why does the dough need to rest?",
            "My dough rests for 45 minutes and then bakes for 35 minutes. How many minutes is that altogether? Number only.",
            "I start resting the dough at 10:20. At what time is the bread done? Answer as HH:MM only."],
     (False, True, True), "11:40"),
    ("V3", ["Tim saya punya empat anggota: Ayu, Beni, Caca, dan Doni. Jawab OK.",
            "Beri satu saran agar rapat tim kami lebih fokus.",
            "Beni keluar dari tim dan Eva bergabung. Siapa anggota tim yang terakhir menurut abjad? Satu nama saja."],
     (True, False, True), "Eva"),
    ("V4", ["The code of our meeting room is 4821. Reply OK.", "Give me one tip for remembering numbers.",
            "Add up the four digits of the room code. Number only."],
     (True, False, True), "15"),
]


def derived():
    """Second derivation of every exact key."""
    grams = {"2 kg": 2000, "1500 gram": 1500, "900 gram": 900, "1,2 kg": 1200}
    clock = datetime(2026, 1, 1)
    height = {"Eka": 4, "Budi": 3, "Citra": 2, "Dedi": 1}
    words = "meja kursi lemari rak".split()
    team = {"Ayu", "Beni", "Caca", "Doni"} - {"Beni"} | {"Eva"}
    return {"G1": sorted(grams, key=grams.get)[1],
            "G2": str(int((clock.replace(hour=13, minute=15) - clock.replace(hour=9, minute=50)).total_seconds() // 60)),
            "G3": sorted(height, key=height.get)[-2], "G4": ("planet"[1:] + "p").upper(), "G5": "MENYALA" if 7 % 2 else "MATI",
            "G6": next(str(n) for n in (114, 207, 326, 411) if n % 3), "G7": "KIRI" if 15 % 4 == 0 or 21 < 12 else "KANAN",
            "G8": "shut down every blue lamp now".split()[2], "G9": max(words, key=len)[-1],
            "V1": str((4 - 1) * 600), "V2": (clock.replace(hour=10, minute=20) + timedelta(minutes=45 + 35)).strftime("%H:%M"),
            "V3": max(team), "V4": str(sum(map(int, "4821")))}


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    from benchmarks.model_evaluation_v1.tasks import grade
    from raven.agent import conversation_agent, loop, routing
    keys = {**{n: k for n, _, k in LIMITED}, **{n: k for n, _, _, k in MIXED}}
    test = keys.pop("G10")
    assert derived() == keys, {n: (derived()[n], k) for n, k in keys.items() if derived()[n] != k}
    assert grade("code", "def is_leap(year): return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)", test) == "pass"
    assert grade("code", "def is_leap(year): return year % 4 == 0", test) != "pass"
    assert all(len(turns) == len(flags) for _, turns, flags, _ in MIXED)
    with TemporaryDirectory() as root:  # production must also answer all of these without tools
        agent = conversation_agent(Path(root))
        for name, prompts in [(n, [q]) for n, q, *_ in LIMITED + OPEN] + [(n, t) for n, t, *_ in MIXED]:
            for prompt in prompts:
                route = routing.select(prompt, agent)
                if route.names != frozenset() or route.output == "json" or loop.exact_answer(prompt) is not None:
                    print("NOT PLAIN", name, prompt[:50], route.reason)
    print("verified", len(LIMITED), len(OPEN), len(MIXED))
