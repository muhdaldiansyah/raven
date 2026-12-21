"""Paired negation study, two names and one meeting per item."""

from .engine import Probe, run

NAMES = (
    ("Rina", "Dodi"),
    ("Maya", "Rudi"),
    ("Tina", "Budi"),
    ("Sari", "Arif"),
    ("Nina", "Dani"),
    ("Rita", "Eko"),
    ("Lina", "Agus"),
    ("Ayu", "Joko"),
)
ROLES = ("subject", "predicate", "clause_end", "question_end")


def case(tok, n, family, side, flip=False, names=None):
    names = names or NAMES[n]
    absent, present = names[:: (-1 if n % 2 else 1)]
    ask_absent = (n % 4 < 2) != flip
    question = "Siapa yang tidak hadir?" if ask_absent else "Siapa yang hadir?"
    if family == "simple":
        subject = absent
        predicate = ("tidak hadir", "absen")[side]
        other = f"{present} hadir."
    else:
        subject = present
        predicate = ("tidak absen", "hadir di rapat")[side]
        other = f"{absent} tidak hadir."
    intro = f"Hanya {' dan '.join(names)} yang terdaftar untuk rapat ini. "
    before = intro + (other + " " if n in (1, 2, 4, 7) else "")
    after = ("" if n in (1, 2, 4, 7) else other + " ") + question
    clause = f"{subject} {predicate}."
    content = before + clause + " " + after
    prompt = tok.apply_chat_template(
        [{"role": "user", "content": content + " Jawab hanya dengan satu nama."}],
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    ids = tok.encode(prompt, add_special_tokens=False)
    if prompt.count(content) != 1 or tok.decode(ids) != prompt or len(ids) > 256:
        raise ValueError("Bad prompt")
    start = prompt.index(content)
    end = start + len(before) + len(clause)
    positions = {}
    for key, offset in zip(
        ROLES,
        (start + len(before) + len(subject), end - 1, end, start + len(content)),
        strict=True,
    ):
        prefix = tok.encode(prompt[:offset], add_special_tokens=False)
        if prefix != ids[: len(prefix)] or tok.decode(prefix) != prompt[:offset]:
            raise ValueError(f"Unaligned role {key}")
        positions[key] = len(prefix) - 1
    return {
        "ids": ids,
        "prompt": prompt,
        "positions": positions,
        "candidates": [absent, present] if ask_absent else [present, absent],
    }


def pair(tok, n, family, flip=False, names=None):
    a, b = (case(tok, n, family, i, flip, names) for i in (0, 1))
    pos = a["positions"]
    if (
        pos != b["positions"]
        or a["ids"][: pos["subject"] + 1] != b["ids"][: pos["subject"] + 1]
        or a["ids"][pos["clause_end"] :] != b["ids"][pos["clause_end"] :]
    ):
        raise ValueError("Not aligned")
    return [a, b]


def evaluate(model, tok, item, limit, probe=None):
    return run(
        model,
        tok,
        item,
        limit,
        probe,
        candidates=item["candidates"],
        terminator=tok.eos_token_id,
    )


def screen(model, tok, limit, report):
    for family in ("simple", "double"):
        for n in range(len(NAMES)):
            inputs = pair(tok, n, family)
            rows = [evaluate(model, tok, x, limit)[1] for x in inputs]
            group = {"family": family, "n": n, "inputs": inputs, "baselines": rows}
            report["groups"].append(group)
            print(
                family,
                n,
                inputs[0]["candidates"][0],
                [(r["answer"], round(r["margin"], 2)) for r in rows],
                flush=True,
            )


LAYERS = tuple(range(3, 32, 4))
FRESH = (("Dina", "Tono"), ("Yuni", "Riko"), ("Putri", "Bayu"), ("Fani", "Ari"))


def parity(row, base):
    if any(row[k] != base[k] for k in ("tokens", "scores", "stop")):
        raise RuntimeError("E2 replay drift")


def eligible(group):
    r, d = group["baselines"]
    return (
        d["correct"]
        and r["stop"] == "eos"
        and r["answer"] == group["inputs"][0]["candidates"][1]
    )


def swap(model, tok, limit, group, layer, role, self_check=False):
    items = group["inputs"]
    base = group["baselines"]
    pos = items[0]["positions"][role]
    probes = [Probe(layer, pos) for _ in items]
    for i, probe in enumerate(probes):
        parity(evaluate(model, tok, items[i], limit, probe)[1], base[i])
    if self_check:
        parity(
            evaluate(
                model, tok, items[0], limit, Probe(layer, pos, probes[0].captured)
            )[1],
            base[0],
        )
    rows = [
        evaluate(
            model, tok, items[i], limit, Probe(layer, pos, probes[1 - i].captured)
        )[1]
        for i in (0, 1)
    ]
    if role == "subject":
        for i, row in enumerate(rows):
            parity(row, base[i])
    return {
        "layer": layer,
        "role": role,
        "pos": pos,
        "forward": rows[0],
        "reverse": rows[1],
        "effect": rows[0]["margin"] - base[0]["margin"],
        "disruption": base[1]["margin"] - rows[1]["margin"],
        "capture_ok": True,
        "self_checked": self_check,
    }


def choose(sites):
    candidates = [
        s for s in sites if s["role"] != "subject" and s["forward"]["correct"]
    ]
    return max(
        candidates,
        key=lambda s: (not s["reverse"]["correct"], s["effect"], s["disruption"]),
        default=None,
    )


def strongest(sites):
    return choose(sites) or max(
        (s for s in sites if s["role"] != "subject"), key=lambda s: s["effect"]
    )


def run_e2(args, model, tok, report):
    limit = args.max_tokens
    layers = (
        (0, 1, 2, 3, 4, 5, 6, 12, 13, 14, 15, 16, 17, 18) if args.refine else LAYERS
    )
    roles = ROLES[1:] if args.refine else ROLES
    if len(model.model.layers) != 32 or tok.eos_token_id not in tok.eos_token_ids:
        raise ValueError("Expected 32 layers and a valid EOS")
    report.update(
        case="negation-v1",
        groups=[],
        layer=layers,
        refine=args.refine,
        role=roles,
        port="block.out",
        stop_ids=sorted(tok.eos_token_ids),
        scorer="name_sum_logprob_with_eos_v1",
        terminator=tok.eos_token_id,
        split="discovery",
        validation=[],
        selection=None,
    )
    screen(model, tok, limit, report)
    failures = [g for g in report["groups"] if eligible(g)]
    report["eligible"] = len(failures)
    for group in failures:
        sites = group["sites"] = []
        for layer in layers:
            for role in roles:
                site = swap(model, tok, limit, group, layer, role, True)
                sites.append(site)
                print(
                    layer,
                    role,
                    site["forward"]["answer"],
                    site["reverse"]["answer"],
                    round(site["effect"], 3),
                    flush=True,
                )
        for i, item in enumerate(group["inputs"]):
            parity(evaluate(model, tok, item, limit)[1], group["baselines"][i])
        group["restore_ok"] = True
    if not failures:
        return
    first = failures[0]
    best = strongest(first["sites"])
    layer, role = best["layer"], best["role"]
    report["selection"] = {
        "recovered": best["forward"]["correct"],
        "layer": layer,
        "role": role,
        "n": first["n"],
        "family": first["family"],
    }
    for group in report["groups"]:
        if not eligible(group):
            group["control"] = swap(model, tok, limit, group, layer, role)
    for names in FRESH:
        for flip in (False, True):
            inputs = pair(tok, first["n"], first["family"], flip, names)
            test = {
                "names": names,
                "flip": flip,
                "inputs": inputs,
                "baselines": [evaluate(model, tok, x, limit)[1] for x in inputs],
            }
            report["validation"].append(test)
            test["control"] = swap(model, tok, limit, test, layer, role, True)
            print(
                names,
                flip,
                [x["answer"] for x in test["baselines"]],
                test["control"]["forward"]["answer"],
                flush=True,
            )


def cross_names(args, model, tok, report, previous):
    """Test whether an old donor changes attendance or simply moves its name."""
    if (
        previous.get("status") != "ok"
        or previous.get("case") != "negation-v1"
        or not previous.get("selection")
    ):
        raise ValueError("A completed E2 run with a selected site is required")
    if any(
        previous[k] != report[k] for k in ("files", "backend", "max_tokens", "device")
    ):
        raise ValueError("Model, tokenizer or execution settings changed")
    selected = previous["selection"]
    n, family, layer, role = (selected[k] for k in ("n", "family", "layer", "role"))
    original = next(
        g for g in previous["groups"] if g["n"] == n and g["family"] == family
    )
    source = pair(tok, n, family)[1]
    if source != original["inputs"][1]:
        raise ValueError("Donor prompt changed")
    report.update(
        case="negation-cross-v1",
        source_run=previous["run_id"],
        source=source,
        layer=layer,
        role=role,
        scorer=previous["scorer"],
        stop_ids=sorted(tok.eos_token_ids),
        terminator=tok.eos_token_id,
        groups=[],
        split="identity_control",
    )
    pos = source["positions"][role]
    probe = Probe(layer, pos)
    baseline = evaluate(model, tok, source, args.max_tokens, probe)[1]
    parity(baseline, original["baselines"][1])
    report["source_baseline"] = baseline
    for names in (("Dara", "Bima"), ("Aria", "Nia"), ("Adam", "Lisa"), ("Dian", "Ali")):
        for order in (names, names[::-1]):
            item = pair(tok, n, family, names=order)[0]
            if (
                item["positions"] != source["positions"]
                or source["ids"][pos + 1 :] != item["ids"][pos + 1 :]
            ):
                raise ValueError("Cross-name transfer requires aligned suffix")
            base = evaluate(model, tok, item, args.max_tokens)[1]
            patched = evaluate(
                model, tok, item, args.max_tokens, Probe(layer, pos, probe.captured)
            )[1]
            parity(evaluate(model, tok, item, args.max_tokens)[1], base)
            row = {
                "input": item,
                "baseline": base,
                "patched": patched,
                "old_name": patched["answer"] in source["candidates"],
                "effect": patched["margin"] - base["margin"],
                "restore_ok": True,
            }
            report["groups"].append(row)
            print(
                order,
                base["answer"],
                patched["answer"],
                round(row["effect"], 3),
                flush=True,
            )
