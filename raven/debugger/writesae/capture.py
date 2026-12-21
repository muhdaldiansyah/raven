import time

import numpy as np

from .runtime import emit, require, start, state, step
from .sae import encode, load, stats

TEXTS = [
    "Tina tidak hadir. Budi tidak absen. Siapa yang hadir?",
    "Tina hadir. Budi absen. Siapa yang hadir?",
    "Tina is absent. Budi is not absent. Who is present?",
    "Tina is present. Budi is absent. Who is present?",
    "def square(x):\n    return x * x\n",
    "def square(x): return x * x ",
    '{"tool":"add","arguments":{"a":17,"b":4}}\n',
    "All owls fly. Kai is an owl. Therefore Kai can fly.",
    "Sari tidak hadir. Deni tidak absen. Siapa yang hadir?",
    "Sari hadir. Deni absen. Siapa yang hadir?",
    "Sari is absent. Deni is not absent. Who is present?",
    "Sari is present. Deni is absent. Who is present?",
    "def twice(n):\n    return n + n\n",
    "def twice(n): return n + n ",
    '{"tool":"multiply","arguments":{"a":8,"b":6}}\n',
    "Eight times six is 48. Delapan kali enam adalah 48.",
]
QUESTIONS = [
    ("Tina tidak hadir. Budi tidak absen. Siapa yang hadir? A Tina B Budi", "B"),
    ("Tina hadir. Budi absen. Siapa yang hadir? A Tina B Budi", "A"),
    ("37 * 19 - 46 = ? A 657 B 666", "A"),
    ("All owls fly. Kai is an owl. Does Kai fly? A No B Yes", "B"),
    ("Sari is absent. Deni is not absent. Who is present? A Sari B Deni", "B"),
    ("Sari is present. Deni is absent. Who is present? A Sari B Deni", "A"),
    ("15% of 260 plus 7 = ? A 47 B 46", "B"),
    ("What does Python len([0,0,1]) return? A 3 B 2", "A"),
]


def chat(t, text):
    return t.encode(
        t.apply_chat_template(
            [{"role": "user", "content": text}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        ),
        add_special_tokens=False,
    )


def main():
    r, m, t, check, end, _ = start("capture")
    require((r / "validated.json").exists(), "validate first")
    w = load(r)
    for i, text in enumerate(TEXTS):
        c = m.make_cache()
        ids = t.encode(text, add_special_tokens=False)
        for j, token in enumerate(ids):
            clock = time.perf_counter()
            step(m, c, [token])
            elapsed = time.perf_counter() - clock
            x = state(c)
            a, y = encode(w, x)
            emit(
                r / "features.jsonl",
                prompt=i,
                pos=j,
                token=token,
                piece=t.decode([token]),
                layer=12,
                head=8,
                seconds=elapsed,
                **stats(x, a, y),
            )
        check()
    samples = []
    for i in range(32):
        ids = t.encode(f"Record {i}: add {i + 7} to {i * 5}. The sum is {6 * i + 7}.\n")
        c = m.make_cache()
        step(m, c, ids[:-8])
        for token in ids[-8:]:
            step(m, c, [token])
            samples.append(np.array(state(c)))
        if i % 4 == 0:
            check()
    np.save(r / "train.npy", np.stack(samples))
    end(texts=TEXTS, questions=QUESTIONS)


if __name__ == "__main__":
    main()
