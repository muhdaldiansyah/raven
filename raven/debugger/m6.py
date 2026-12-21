"""Fixed exploratory tasks. Expected values are never passed to generate()."""

import json
from time import monotonic

import mlx.core as mx

from .engine import Probe, prefill


def prompt(tok, text, boundary=None):
    rendered = tok.apply_chat_template(
        [{"role": "user", "content": text}],
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    ids = tok.encode(rendered, add_special_tokens=False)
    if len(ids) > 256 or rendered.count(text) != 1 or tok.decode(ids) != rendered:
        raise ValueError("Invalid render")
    result = {"prompt": rendered, "ids": ids}
    if boundary:
        if not text.startswith(boundary):
            raise ValueError("Invalid boundary")
        prefix = rendered[: rendered.index(text) + len(boundary)]
        pre = tok.encode(prefix, add_special_tokens=False)
        if ids[: len(pre)] != pre or tok.decode(pre) != prefix:
            raise ValueError("Unaligned boundary")
        result["pos"] = len(pre) - 1
    return result


def generate(model, tok, item, limit, probe=None, *, observe=None):
    cache = model.make_cache()
    logits = prefill(model, item["ids"], cache, probe)
    ids = []
    stop = "limit"
    for i in range(limit):
        if i:
            logits = model(mx.array([[ids[-1]]]), cache=cache)[0, -1]
        ids.append(mx.argmax(logits).item())
        if observe is not None:
            observe(logits, ids[-1])
        if ids[-1] in tok.eos_token_ids:
            stop = "eos"
            break
    answer = tok.decode(ids[:-1] if stop == "eos" else ids).strip()
    return {"answer": answer, "tokens": ids, "stop": stop}


def correct(row, target):
    if row["stop"] != "eos":
        return False
    value = row["answer"]
    if isinstance(target, dict):
        try:
            parsed = json.loads(value)
        except ValueError:
            return False
        return parsed == target and type(parsed["nilai"]) is int
    return value.casefold() == str(target).casefold()


def revisions(n):
    a, b = "AB" if n % 2 == 0 else "BA"
    old = 500 + n * 10
    other = old if n in (2, 3) else 700 + n * 10
    new = other if n in (6, 7) else 650 + n * 10
    unit = "juta" if n % 4 < 2 else "ribu"
    entries = [(a, old), (b, other)]
    if n % 4 >= 2:
        entries.reverse()
    for form in ("raw", "fields"):
        if form == "raw":
            context = (
                " ".join(f"Total {x} {v} {unit}." for x, v in entries)
                + f" Koreksi, total {a} {new} {unit}."
            )
        else:
            context = "\n".join(
                f"Revisi {int(i == 2)} | Entitas {x} | Nilai {v} | Satuan {unit}"
                for i, (x, v) in enumerate(entries + [(a, new)])
            )
        for task, q, y in [
            (
                "updated",
                f"Berapa total terakhir {a}? Jawab angka saja dalam satuan semula.",
                new,
            ),
            (
                "unchanged",
                f"Berapa total terakhir {b}? Jawab angka saja dalam satuan semula.",
                other,
            ),
            ("unit", f"Apa satuan total {a}? Jawab satu kata.", unit),
            (
                "json",
                f"Ambil total terakhir {a}. Jawab hanya objek JSON dengan kunci entitas, nilai (bilangan bulat), satuan.",
                {"entitas": a, "nilai": new, "satuan": unit},
            ),
        ]:
            yield form, task, context + "\n" + q, y


def rules(n):
    person = ("Ari", "Bela", "Cici", "Danu", "Eva", "Feri", "Gita", "Hana")[n]
    a, b, c, z = (("dax", "wug", "zef", "pim"), ("mip", "zor", "kev", "tul"))[n % 2]
    color = ("merah", "biru")[n // 4]
    positive = n % 4 >= 2
    target = "ya" if positive else "tidak"
    fact = f"{person} adalah {a}."
    ab = f"Semua {a} adalah {b}."
    bc = f"Semua {b} adalah {c}."
    distract = f"Semua {z} adalah {b}."
    query = f"Apakah {person} berwarna {color}?"

    def paint(x):
        return (
            f"Semua {x} berwarna {color}."
            if positive
            else f"Tidak ada {x} yang berwarna {color}."
        )

    for task, facts, q, y in [
        ("premise_ab", [fact, ab], f"Apakah {person} adalah {b}?", "ya"),
        (
            "premise_bc",
            [f"{person} adalah {b}.", bc],
            f"Apakah {person} adalah {c}?",
            "ya",
        ),
        ("one", [f"{person} adalah {c}.", paint(c)], query, target),
        ("two", [fact, ab, paint(b)], query, target),
        ("three", [fact, ab, bc, paint(c), distract], query, target),
        ("unknown", [fact, ab, paint(c), distract], query, "tidak diketahui"),
        (
            "assisted",
            [fact, ab, bc, paint(c), distract, f"{person} adalah {c}."],
            query,
            target,
        ),
    ]:
        if n % 2:
            facts = facts[::-1]
        text = (
            "Gunakan hanya fakta dan aturan berikut. "
            + " ".join(facts)
            + " "
            + q
            + " Jawab hanya ya, tidak, atau tidak diketahui jika bukti tidak cukup."
        )
        yield "open", task, text, y


def arithmetic():
    # Paired sums match exactly; donor is a different sum with the same carry flag.
    for n, (a, b) in enumerate(
        ((27, 18), (38, 24), (46, 17), (29, 35), (57, 26), (18, 54), (35, 36), (47, 35))
    ):
        for carry in (True, False):
            x, y = (a, b) if carry else (a // 10 * 10 + 10, a + b - (a // 10 * 10 + 10))
            yield n, carry, x, y


def equations(model, tok, limit, report):
    rows = report["e4"] = []
    sources = []
    for n, carry, x, y in arithmetic():
        prefix = f"{x} + {y}"
        context = prefix + ". "
        item = prompt(tok, context + "Berapa hasilnya? Jawab hanya angka.", prefix)
        base = generate(model, tok, item, limit)
        source = Probe(14, item["pos"])
        if generate(model, tok, item, limit, source) != base:
            raise RuntimeError("E4 capture drift")
        sources.append(source.captured)
        row = {
            "n": n,
            "carry": carry,
            "x": x,
            "y": y,
            "input": item,
            "target": x + y,
            "baseline": base,
            "diagnostics": {},
        }
        for key, q, target in [
            ("operand", "Berapa bilangan kedua? Jawab hanya angka.", y),
            (
                "units",
                "Berapa jumlah kedua digit satuan sebelum menyimpan? Jawab hanya angka.",
                x % 10 + y % 10,
            ),
            (
                "carry",
                "Apakah penjumlahan satuannya menghasilkan simpanan ke puluhan? Jawab ya atau tidak.",
                "ya" if carry else "tidak",
            ),
        ]:
            test = prompt(tok, context + q)
            row["diagnostics"][key] = {
                "input": test,
                "target": target,
                **generate(model, tok, test, limit),
            }
        rows.append(row)
    for i, row in enumerate(rows):
        for kind, j in (
            ("same", (i + 2) % len(rows)),
            ("opposite", ((i + 2) % len(rows)) ^ 1),
        ):
            donor = rows[j]
            pos = row["input"]["pos"]
            if (
                donor["target"] == row["target"]
                or donor["input"]["pos"] != pos
                or donor["input"]["ids"][pos + 1 :] != row["input"]["ids"][pos + 1 :]
            ):
                raise ValueError("Invalid arithmetic donor")
            result = generate(
                model, tok, row["input"], limit, Probe(14, pos, sources[j])
            )
            row[kind] = {
                "source": j,
                "copied": correct(result, donor["target"]),
                **result,
            }
        if generate(model, tok, row["input"], limit) != row["baseline"]:
            raise RuntimeError("E4 restore drift")


def run_m6(args, model, tok, report, folder):
    report.update(
        case="m6-v1",
        layer=14,
        role="operand_end",
        scorer="exact_v1",
        split="exploratory",
        stop_ids=sorted(tok.eos_token_ids),
        e3=[],
        e5=[],
    )
    start = monotonic()
    for key, build in (("e3", revisions), ("e5", rules)):
        for n in range(8):
            for form, task, text, target in build(n):
                item = prompt(tok, text)
                result = generate(model, tok, item, args.max_tokens)
                report[key].append(
                    {
                        "n": n,
                        "form": form,
                        "task": task,
                        "input": item,
                        "target": target,
                        "correct": correct(result, target),
                        **result,
                    }
                )
            print(
                key,
                n,
                sum(r["correct"] for r in report[key] if r["n"] == n),
                flush=True,
            )
        (folder / f"{key}.json").write_text(json.dumps(report[key], ensure_ascii=False))
    equations(model, tok, args.max_tokens, report)
    report["seconds"] = monotonic() - start
    report["peak_bytes"] = mx.get_peak_memory()


def controls(n):
    for index, carry, x, y in arithmetic():
        if n != index:
            continue
        form = "carry" if carry else "plain"
        text = f"Bilangan pertama {x}, bilangan kedua {y}. "
        yield (
            form,
            "units_short",
            text
            + "Jumlahkan hanya digit paling kanan dari tiap bilangan. Tulis hasil penjumlahan dua digit itu saja, tanpa penjelasan.",
            x % 10 + y % 10,
        )
        yield (
            form,
            "carry_short",
            text
            + "Jika jumlah kedua digit paling kanan minimal 10, tulis 1. Jika kurang dari 10, tulis 0. Jawab dengan satu digit saja.",
            int(carry),
        )
    for form, task, text, target in revisions(n):
        if task == "json":
            yield (
                form,
                "schema",
                text
                + " Gunakan satu huruf untuk entitas. Pertahankan nilai dan satuan asli tanpa konversi. Jangan gunakan Markdown.",
                target,
            )
    for _, task, text, target in rules(n):
        if task == "unknown":
            prefix = "Gunakan hanya fakta dan aturan berikut. "
            facts, q = text.removeprefix(prefix).split(" Apakah ")
            reverse = ". ".join(reversed(facts.rstrip(".").split(". "))) + "."
            yield "open", "reversed", prefix + reverse + " Apakah " + q, target
        if task in ("unknown", "three"):
            yield (
                "open",
                "explicit_" + task,
                text
                + " Gunakan ya jika terbukti, tidak jika terbukti salah, dan tidak diketahui jika keduanya tidak terbukti.",
                target,
            )


def run_controls(args, model, tok, report):
    report.update(
        case="m6-controls-v1",
        layer=None,
        port=None,
        role=None,
        scorer="exact_v1",
        split="posthoc",
        stop_ids=sorted(tok.eos_token_ids),
        controls=[],
    )
    for n in range(8):
        for form, key, text, y in controls(n):
            item = prompt(tok, text)
            row = generate(model, tok, item, args.max_tokens)
            report["controls"].append(
                {
                    "n": n,
                    "form": form,
                    "task": key,
                    "target": y,
                    "input": item,
                    "correct": correct(row, y),
                    **row,
                }
            )
        print(n, [x["correct"] for x in report["controls"] if x["n"] == n], flush=True)
