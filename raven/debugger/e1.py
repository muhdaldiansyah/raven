"""Fixed smoke set. Each group shares its entities across three contrasts."""

import json
from random import Random
from time import monotonic

import mlx.core as mx

from .hybrid import MASKS, advance, check, generate, layout, restore

NAMES = (
    ("Nina", "Tono"),
    ("Rudi", "Maya"),
    ("Dina", "Andi"),
    ("Lina", "Eko"),
    ("Ari", "Vina"),
    ("Dodi", "Rita"),
    ("Rani", "Tina"),
    ("Dani", "Ayu"),
)
MODES = ("language", "code", "combined")


def render(tok, name, other, filler, n, lang, value):
    question = f"Apa kode tiket {name}?"
    entries = [f"{name} ({value})", f"{other} ({filler})"]
    if n % 2:
        entries.reverse()
    prefix = f"Data tiket: {', '.join(entries)}.\nJawab dalam bahasa {lang} dengan satu kalimat singkat.\n"
    prompt = tok.apply_chat_template(
        [{"role": "user", "content": prefix + question}],
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    ids = tok.encode(prompt, add_special_tokens=False)
    before = tok.encode(prompt.split(question)[0], add_special_tokens=False)
    k = len(before)
    if (
        prompt.count(question) != 1
        or ids[:k] != before
        or not 0 < k < len(ids) <= 256
        or tok.decode(ids) != prompt
    ):
        raise ValueError("Invalid template boundary")
    return {
        "ids": ids,
        "prompt": prompt,
        "cut": k,
        "language": lang,
        "code": value,
        "name": name,
        "other": other,
    }


def fixtures(tok):
    rng = Random(20261220)
    used = set()

    def code():
        while True:
            s = "".join(
                rng.choice(chars)
                for chars in ("ABCDEFGHJKLMNPQRSTUVWXYZ", "123456789") * 2
            )
            if s not in used:
                used.add(s)
                return s

    for n, (name, other) in enumerate(NAMES):
        a, b, filler = code(), code(), code()

        lang = "Indonesia" if n % 4 < 2 else "Inggris"
        alt = "Inggris" if lang == "Indonesia" else "Indonesia"
        inputs = [
            render(tok, name, other, filler, n, lng, val)
            for lng, val in ((lang, a), (alt, a), (lang, b), (alt, b))
        ]
        k = inputs[0]["cut"]
        if any(x["cut"] != k or x["ids"][k:] != inputs[0]["ids"][k:] for x in inputs):
            raise ValueError(f"Group {n}: unequal positions or suffix")
        yield inputs


def collect(model, tok, inputs, limit, group):
    k = inputs[0]["cut"]
    suffix = inputs[0]["ids"][k:]
    refs = []
    snapshots = []
    group.update(inputs=inputs, checks={}, baselines=[], branches={})
    for i, item in enumerate(inputs):
        ids = item["ids"]
        ref = generate(model, tok, model.make_cache(), ids, limit)
        refs.append(ref)
        group["baselines"].append(ref[0])
        snapshot = model.make_cache()
        advance(model, snapshot, ids[:k])
        snapshots.append(snapshot)
    group["layout"] = layout(snapshots[0], k)
    for j, mode in enumerate(MODES, 1):
        rows = group["branches"][mode] = {}
        for direction, (a, b) in enumerate(((0, j), (j, 0))):
            for mask in ("000", "111", *MASKS[1:-1]):
                branch = restore(snapshots[a], snapshots[b], mask, k)
                result = generate(model, tok, branch, suffix, limit)
                key = f"{direction}_{mask}"
                rows[key] = result[0]
                if mask in ("000", "111"):
                    check(
                        group, f"{mode}_{key}", result, refs[a if mask == "000" else b]
                    )
        print(
            mode, inputs[0]["name"], [refs[i][0]["answer"] for i in (0, j)], flush=True
        )
    group["peak_bytes"] = mx.get_peak_memory()


def run_e1(args, model, tok, report, folder):
    cases = list(fixtures(tok))
    report.update(
        case="ticket-v1",
        phase="prefix_boundary",
        layer="all",
        port="KV,S,C",
        role="before_question",
        prefix_reuse=True,
        scorer="ticket_v1",
        stop_ids=sorted(tok.eos_token_ids),
        prefill="tokenwise",
        cache_restore="testing",
        groups=[],
        fixture_seed=20261220,
        split="smoke",
    )
    for i, inputs in enumerate(cases):
        group = {"id": i}
        report["groups"].append(group)
        start = monotonic()
        mx.reset_peak_memory()
        collect(model, tok, inputs, args.max_tokens, group)
        group["seconds"] = monotonic() - start
        path = folder / f"group-{i}.json"
        path.write_text(json.dumps(group, ensure_ascii=False, allow_nan=False))
        print(path, round(group["seconds"], 1), flush=True)
    report["cache_restore"] = "verified_tokenwise"
