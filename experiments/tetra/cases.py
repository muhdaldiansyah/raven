import json

from bench import PREFIX

# Compact independent smoke suite and disjoint development problems.
CODING = [
    (
        "xs",
        "Return the odd integers in input order, including negative odds.",
        "assert f([-3,0,2,3,3])==[-3,3,3] and f([])==[]",
    ),
    (
        "s",
        "Return the first character that occurs exactly once or None.",
        "assert f('abacb')=='c' and f('xx') is None and f('') is None",
    ),
    (
        "xs",
        "Return a list of adjacent differences, later minus earlier.",
        "assert f([2,7,4])==[5,-3] and f([1])==[] and f([])==[]",
    ),
]
DEV = [
    (
        "xs",
        "Return the sum of strictly positive numbers at odd zero-based indices.",
        "assert f([1,4,8,-1,7,6])==10 and f([])==0",
    ),
    (
        "s",
        "Return a list of distinct characters in order of last occurrence.",
        "assert f('abacb')==['a','c','b'] and f('')==[]",
    ),
    (
        "xs",
        "Return the length of the longest contiguous strictly increasing run. Return zero for an empty list.",
        "assert f([3,2,4,4,5,6])==3 and f([])==0 and f([2])==1",
    ),
]
GROUPS = {
    "logic": [
        (
            "All veks hum. No humming thing is blue. Can any vek be blue? Answer yes or no.",
            "no",
        ),
        ("A is heavier than B. C is lighter than B. Which is lightest?", "C"),
        ("Exactly one of P and Q is true. Q is false. Give the true letter.", "P"),
    ],
    "arithmetic": [
        ("37 * 19 - 46", "657"),
        ("What is 15% of 260 plus 7?", "46"),
        ("Compute (81 - 9) / 6 + 13.", "25"),
    ],
    "negation": [
        ("Which is not a mammal: bat, shark, whale?", "shark"),
        ("Mira did not fail. Did she fail? Answer yes or no.", "no"),
        ("All days except Monday are open. Which day is closed?", "Monday"),
    ],
    "Indonesian": [
        ("Rina meminjam helm dari Budi. Siapa pemberi pinjaman?", "Budi"),
        ("Rapat diundur dua jam dari pukul 09.00. Jawab dengan format HH.MM.", "11.00"),
        ("Kakak ibu saya adalah perempuan. Pilih sebutannya: paman atau bibi.", "bibi"),
    ],
    "English": [
        ("Sam lent Lee a pen. Who borrowed it?", "Lee"),
        ("The lamp was fixed by Noor. Who repaired it?", "Noor"),
        ('In "she deposited cash at the bank", choose river or finance.', "finance"),
    ],
    "instruction": [
        ("Reverse the letters in TETRA.", "ARTET"),
        ('Output just the second word of "red green blue".', "green"),
        ("Join sun and set with a single underscore.", "sun_set"),
    ],
    "selection": [
        (f"Choose one tool from weather, calendar, calculator for this request: {x}", y)
        for x, y in [
            ("Will it rain tomorrow?", "weather"),
            ("Schedule lunch on Friday.", "calendar"),
            ("Find 17 times 31.", "calculator"),
        ]
    ],
    "arguments": [
        (
            "Output only JSON arguments for weather(city, days). Forecast for Bandung for 3 days.",
            ("city", "Bandung", "days", 3),
        ),
        (
            "Output only JSON arguments for multiply(a, b). Multiply 7 by 12.",
            ("a", 7, "b", 12),
        ),
        (
            'Output only JSON arguments for search(query, limit). Find "red kite", top 2.',
            ("query", "red kite", "limit", 2),
        ),
    ],
}


def cases(stage):
    for i, (args, desc, tests) in enumerate(DEV if stage == "D" else CODING):
        prompt = f'def f({args}):\n    """{desc}"""\n'
        yield (
            f"{stage}-py{i}",
            "Python",
            PREFIX + prompt,
            dict(prompt=prompt, entry_point="f", test="def check(f):\n    " + tests),
            160,
        )
    if stage == "D":
        return
    for category, items in GROUPS.items():
        for i, (question, answer) in enumerate(items):
            suffix = (
                " Jawab singkat tanpa penjelasan."
                if category == "Indonesian"
                else " Output only the answer."
            )
            yield f"{category}{i}", category, question + suffix, answer, 48


def score(text, answer):
    text = text.strip()
    if isinstance(answer, tuple):
        expected = dict(zip(answer[::2], answer[1::2]))
        try:
            correct = json.loads(text) == expected
        except ValueError:
            correct = False
    else:
        correct = (
            text == answer
            if answer in ("ARTET", "green", "sun_set")
            else text.casefold() == answer.casefold()
        )
    return "pass" if correct else "failed"
