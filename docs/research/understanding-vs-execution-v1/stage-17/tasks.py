"""Stage 17 draft: open requests and conversations for the integration test. Run it from the Raven checkout to verify.

The V6 panel is reused unchanged from benchmarks/adaptive_routing_v6. Never put keys into a model input.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

OPEN = [
    ("O1", "Halo, apa kabar?"),
    ("O2", "Explain in a few sentences why the sky looks blue."),
    ("O3", "Tolong buatkan pesan singkat yang sopan untuk menolak undangan makan malam rekan kerja."),
    ("O4", "I have a job interview tomorrow and I feel nervous. What should I do tonight?"),
    ("O5", "Apa kelebihan dan kekurangan bekerja dari rumah? Jawab secara ringkas."),
    ("O6", "Suggest three names for a small neighborhood bakery and say briefly why each one fits."),
    ("O7", "Terjemahkan ke bahasa Inggris: Kami akan mengirim laporan setelah semua data selesai diperiksa minggu depan."),
    ("O8", "Rewrite this to sound friendlier: You did not send the photos. Send them today."),
]

# ID, turns, exact answer to the last turn. Earlier turns only build the conversation.
DIALOGUES = [
    ("T1", ["Saya punya 3 kotak. Setiap kotak berisi 8 apel. Berapa apel seluruhnya? Angka saja.",
            "Sekarang 5 apel saya makan. Berapa sisanya? Angka saja.",
            "Sisanya dibagi rata kepada 4 orang, dan yang tidak terbagi saya simpan. Berapa apel yang saya simpan? Angka saja."], "3"),
    ("T2", ["Three friends sit in a row: Omar on the left, Pia in the middle, Sol on the right. Reply OK.",
            "Omar and Sol swap seats. Reply OK.",
            "Now the person in the middle swaps with the person on the left. Who sits on the left? Name only."], "Pia"),
    ("T3", ["Jadwal piket: Senin Rani, Selasa Bimo, Rabu Sinta. Jawab OK.",
            "Bimo dan Sinta bertukar hari. Jawab OK.",
            "Siapa yang piket hari Selasa? Jawab satu nama saja."], "Sinta"),
    ("T4", ["My code word is amber. Reply OK.",
            "Correction: my code word is cobalt. Reply OK.",
            "Write my current code word backwards. Letters only."], "tlaboc"),
]


def derived():
    apples = 3 * 8 - 5
    row = ["Omar", "Pia", "Sol"]
    row[0], row[2] = row[2], row[0]
    row[1], row[0] = row[0], row[1]
    duty = {"Senin": "Rani", "Selasa": "Bimo", "Rabu": "Sinta"}
    duty["Selasa"], duty["Rabu"] = duty["Rabu"], duty["Selasa"]
    return {"T1": str(apples % 4), "T2": row[0], "T3": duty["Selasa"], "T4": "cobalt"[::-1]}


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    from benchmarks.adaptive_routing_v6.run import cases
    from raven.agent import conversation_agent, loop, routing
    assert derived() == {name: key for name, _, key in DIALOGUES}
    with TemporaryDirectory() as root:
        agent = conversation_agent(Path(root))

        def noted(prompt):
            route = routing.select(prompt, agent)
            return route.names == frozenset() and route.output != "json" and loop.exact_answer(prompt) is None

        for name, prompts in [(n, [p]) for n, p in OPEN] + [(n, t) for n, t, _ in DIALOGUES]:
            assert all(noted(p) for p in prompts), (name, [routing.select(p, agent) for p in prompts])
        panel = [(c[0], c[1], len(c[3]), [noted(p) for p in c[3]]) for c in cases()]
    touched = [(p, k, n) for p, k, n, flags in panel if any(flags)]
    print("panel cases the policy can change:", len(touched), "turns:", sum(n for *_, n in touched), "of", len(panel))
    print("untouched:", [k for p, k, n, flags in panel if not any(flags)])
