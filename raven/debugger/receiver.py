"""E2 replication and receiver-clamp controls at preselected block outputs."""

from .e2 import evaluate, pair, parity
from .engine import Probe
from .m6 import prompt

PAIRS = (
    ("Rosa", "Amir"),
    ("Vera", "Rio"),
    ("Sara", "Rama"),
    ("Yani", "Adi"),
    ("Andra", "Nadia"),
    ("Laila", "Nando"),
    ("Intan", "Hadi"),
    ("Nuri", "Adit"),
)


def transfer_pair(tok, n):
    absent, present = PAIRS[n][:: (-1 if n % 2 else 1)]
    ask_present = n % 4 in (0, 1)
    query = "Siapa yang hadir?" if ask_present else "Siapa yang tidak hadir?"
    if n < 4:
        head = f"Peserta diskusi hari ini adalah {absent} dan {present}. {absent} tidak hadir. {present}"
        donor = "hadir di diskusi"
    else:
        head = f"Daftar peserta kelas terdiri dari {present} dan {absent}. {absent} tidak hadir. {present}"
        donor = "hadir di kelas"
    items = []
    for predicate in ("tidak absen", donor):
        clause = f"{head} {predicate}."
        text = f"{clause} {query} Sebutkan satu nama saja."
        item = prompt(tok, text, clause)
        point = prompt(tok, text, clause + " " + query)["pos"]
        item["positions"] = {"clause_end": item.pop("pos"), "question_end": point}
        item["candidates"] = [present, absent] if ask_present else [absent, present]
        items.append(item)
    a, b = items
    k = a["positions"]["clause_end"]
    if a["positions"] != b["positions"] or a["ids"][k:] != b["ids"][k:]:
        raise ValueError(f"Unaligned template {n}")
    return items


def test_sites(model, tok, items, limit):
    r, d = items
    a = r["positions"]["clause_end"]

    def trial(item, probes=None):
        return evaluate(model, tok, item, limit, probes)[1]

    base = trial(r)
    donor = trial(d)
    record = {"inputs": items, "base": base, "donor": donor, "receivers": {}}
    for role in ("clause_end", "question_end"):
        b = r["positions"][role]
        ra, rb = Probe(14, a), Probe(18, b)
        da, db = Probe(14, a), Probe(18, b)
        parity(trial(r, (ra, rb)), base)
        parity(trial(d, (da, db)), donor)
        parity(trial(r, (Probe(14, a, ra.captured), Probe(18, b, rb.captured))), base)
        if role == "clause_end":
            record["sender"] = trial(r, Probe(14, a, da.captured))
            record["reverse"] = trial(d, Probe(14, a, ra.captured))
        alone = trial(r, Probe(18, b, db.captured))
        blocked = trial(r, (Probe(14, a, da.captured), Probe(18, b, rb.captured)))
        record["receivers"][role] = {
            "alone": alone,
            "blocked": blocked,
            "margin_loss": record["sender"]["margin"] - blocked["margin"],
        }
    parity(trial(r), base)
    record["restore_ok"] = True
    return record


def run_receiver(args, model, tok, report):
    cases = [pair(tok, 2, "double")] + [transfer_pair(tok, n) for n in range(8)]
    report.update(
        case="receiver-v1",
        layer=[14, 18],
        role=["clause_end", "question_end"],
        scorer="name_sum_logprob_with_eos_v1",
        terminator=tok.eos_token_id,
        stop_ids=sorted(tok.eos_token_ids),
        groups=[],
        split="template_transfer",
    )
    for i, items in enumerate(cases):
        result = test_sites(model, tok, items, args.max_tokens)
        result["template"] = (
            "original" if not i else "discussion" if i <= 4 else "class"
        )
        report["groups"].append(result)
        print(
            i,
            items[0]["candidates"][0],
            result["base"]["answer"],
            result["sender"]["answer"],
            flush=True,
        )
