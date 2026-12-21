"""Locked, offline Indonesian revision benchmark. No donor or weight changes."""

import hashlib
import json
import re
import subprocess
from time import perf_counter

RULES = " Gunakan satu huruf untuk entitas. Pertahankan nilai dan satuan asli tanpa konversi. Jangan gunakan Markdown."
ARMS = ("direct", "instruction", "structured", "reader")
POLICY = {
    "version": "revisions-id-v1",
    "limit": 40,
    "n_groups": 16,
    "n_protected": 6,
    "min_gain_direct": 0.03,
    "min_gain_simple": 0.01,
    "max_regressions": 0,
    "mean_limit": 1.15,
    "median_first_limit": 1.05,
    "p95_limit": 1.25,
    "metric": "exact typed object, no duplicate keys, EOS required for generation",
    "fallback": "unchanged input",
    "arms": ARMS,
}
PATTERNS = (
    re.compile(r"(?:Catatan|Pembaruan) ([A-Z]): ([0-9]{1,6}) (juta|ribu)\."),
    re.compile(r"(?:Awal|Revisi) untuk pos ([A-Z]) sebesar ([0-9]{1,6}) (juta|ribu)\."),
)
REQUEST = re.compile(
    r"Berikan catatan terakhir untuk ([A-Z]) dalam satu objek JSON dengan kunci entitas, nilai \(bilangan bulat\), dan satuan\."
)


def parse(text):
    lines = text.splitlines()
    if len(lines) < 2 or not (req := REQUEST.fullmatch(lines[-1])):
        return None
    rows = []
    for line in lines[:-1]:
        match = PATTERNS[0].fullmatch(line) or PATTERNS[1].fullmatch(line)
        if not match:
            return None
        name, value, unit = match.groups()
        rows.append((name, int(value), unit))
    if not any(x[0] == req[1] for x in rows):
        return None
    return rows, req[1]


def prepare(text, arm):
    if arm not in ARMS:
        raise ValueError("Unknown policy")
    if arm == "direct" or not (parsed := parse(text)):
        return text, None
    rows, query = parsed
    if arm == "reader":
        name, value, unit = next(row for row in reversed(rows) if row[0] == query)
        return None, {"entitas": name, "nilai": value, "satuan": unit}
    if arm == "structured":
        data = "\n".join(
            f"Revisi {i} | Entitas {k} | Nilai {v} | Satuan {u}"
            for i, (k, v, u) in enumerate(rows)
        )
        text = data + "\n" + text.splitlines()[-1]
    return text + RULES, None


def fixtures():
    for n in range(16):
        a, b = "CDEFGHJK"[n % 8], "LMNPQRST"[(n + 3) % 8]
        x = 119 + n * 19
        y = 387 + n * 11
        z = 811 - n * 13
        if n % 8 == 2:
            y = x
        if n % 8 == 5:
            z = y
        unit = "ribu" if n % 4 in (1, 2) else "juta"
        other = "juta" if unit == "ribu" else "ribu"
        entries = [(a, x, unit), (b, y, other)]
        if n % 2:
            entries.reverse()
        entries.append((a, z, unit))
        if n % 4 == 3:
            entries.append((a, z + 7, other))
        target = b if n % 4 in (1, 2) else a
        answers = {a: (z + 7, other) if n % 4 == 3 else (z, unit), b: (y, other)}
        val, u = answers[target]
        lines = []
        for i, (k, v, s) in enumerate(entries):
            if n < 8:
                lines.append(f"{'Catatan' if i < 2 else 'Pembaruan'} {k}: {v} {s}.")
            else:
                lines.append(
                    f"{'Awal' if i < 2 else 'Revisi'} untuk pos {k} sebesar {v} {s}."
                )
        lines.append(
            f"Berikan catatan terakhir untuk {target} dalam satu objek JSON dengan kunci entitas, nilai (bilangan bulat), dan satuan."
        )
        yield {
            "id": n,
            "family": "ledger" if n < 8 else "prose",
            "text": "\n".join(lines),
            "target": {"entitas": target, "nilai": val, "satuan": u},
        }
    for n, (text, answer) in enumerate(
        [
            ("Catatan F: 250 ribu.\nTuliskan hanya angkanya.", "250"),
            (
                "Risa datang. Wawan tidak datang. Siapa yang datang? Jawab satu nama.",
                "Risa",
            ),
            ("What is 34 + 29? Reply only with the number.", "63"),
            ("Salin persis kode ini tanpa komentar: V8K7", "V8K7"),
            ('Jawab hanya dengan objek JSON {"aktif":true}.', '{"aktif":true}'),
            (
                "Semua mip adalah lor. Ana adalah mip. Apakah Ana lor? Jawab ya atau tidak.",
                "ya",
            ),
        ],
        16,
    ):
        yield {"id": n, "family": "protected", "text": text, "target": answer}


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate key")
    return dict(pairs)


def grade(row, target):
    if row["stop"] not in ("eos", "parsed"):
        return False
    if isinstance(target, str):
        return row["answer"].casefold() == target.casefold()
    try:
        obj = json.loads(row["answer"], object_pairs_hook=unique)
    except ValueError:
        return False
    return obj == target and type(obj["nilai"]) is int


def execute(model, tok, text, arm, limit=40):
    import mlx.core as mx

    from .m6 import prompt

    mx.reset_peak_memory()
    start = perf_counter()
    content, obj = prepare(text, arm)
    tokens = []
    item = None
    if obj is not None:
        answer = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        stop = "parsed"
        first = perf_counter()
    else:
        item = prompt(tok, content)
        cache = model.make_cache()
        ids = item["ids"]
        stop = "limit"
        for i in range(limit):
            logits = model(mx.array([ids]), cache=cache)[0, -1]
            token = mx.argmax(logits).item()
            if i == 0:
                first = perf_counter()
            tokens.append(token)
            if token in tok.eos_token_ids:
                stop = "eos"
                break
            ids = [token]
        answer = tok.decode(tokens[:-1] if stop == "eos" else tokens).strip()
    return {
        "answer": answer,
        "stop": stop,
        "tokens": tokens,
        "input": item,
        "first_ms": (first - start) * 1000,
        "elapsed_ms": (perf_counter() - start) * 1000,
        "peak_mlx_bytes": mx.get_peak_memory(),
    }


def swap_usage():
    return subprocess.check_output(
        ["/usr/sbin/sysctl", "-n", "vm.swapusage"], text=True
    ).strip()


def run_m7(model, tok, report, folder):
    cases = list(fixtures())
    manifest = {
        "policy": POLICY,
        "cases": cases,
        "code": report["code"],
        "files": report["files"],
        "order": [list(ARMS[i % 4 :] + ARMS[: i % 4]) for i in range(len(cases))],
    }
    lock = json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2).encode()
    (folder / "plan.json").write_bytes(lock)
    report.update(
        case="revisions-id-v1",
        layer=None,
        port=None,
        role=None,
        stop_ids=sorted(tok.eos_token_ids),
        plan_sha256=hashlib.sha256(lock).hexdigest(),
        policy=POLICY,
        scorer="strict_json_v1",
        items=[],
        swap_start=swap_usage(),
    )
    print(folder, report["plan_sha256"], flush=True)
    execute(model, tok, "Jawab satu angka. Berapa 1 + 1?", "direct")
    for case, order in zip(cases, manifest["order"], strict=True):
        rows = {arm: execute(model, tok, case["text"], arm) for arm in order}
        for row in rows.values():
            row["ok"] = grade(row, case["target"])
        replay = execute(model, tok, case["text"], "direct")

        def same(r, base=rows["direct"]):
            return all(
                r[key] == base[key] for key in ("input", "tokens", "stop", "answer")
            )

        rollback = same(replay)
        protected = case["family"] == "protected"
        unchanged = not protected or all(same(r) for r in rows.values())
        data = {
            **case,
            "arms": rows,
            "rollback": rollback,
            "unchanged": unchanged,
            "replay": replay,
        }
        report["items"].append(data)
        if not rollback or not unchanged:
            raise RuntimeError("Rollback or scope failure")
        print(
            case["id"], "".join("+" if rows[k]["ok"] else "-" for k in ARMS), flush=True
        )
    report["swap_end"] = swap_usage()
    if (folder / "plan.json").read_bytes() != lock:
        raise RuntimeError("Plan changed")


def budget_check(model, tok, report, folder):
    """Run direct and structured generation at 64 tokens on the same frozen cases."""
    from .m7_report import verify

    base = json.loads((folder / "run.json").read_text())
    verify(base, (folder / "plan.json").read_bytes())
    if any(base[k] != report[k] for k in ("backend", "device", "files")):
        raise ValueError("Runtime changed")
    report.update(
        case="m7-budget-v1",
        layer=None,
        port=None,
        role=None,
        split="posthoc",
        items=[],
        source_run=base["run_id"],
        scorer=base["scorer"],
        stop_ids=sorted(tok.eos_token_ids),
    )
    for x in base["items"]:
        if x["family"] == "protected":
            continue
        results = {}
        for arm in ("direct", "structured"):
            old = x["arms"][arm]
            row = execute(model, tok, x["text"], arm, limit=64)
            if (
                old["input"] != row["input"]
                or old["tokens"] != row["tokens"][: len(old["tokens"])]
            ):
                raise ValueError("Prefix changed")
            row["ok"] = grade(row, x["target"])
            results[arm] = row
        report["items"].append({"id": x["id"], "target": x["target"], "arms": results})
        print(x["id"], [(v["ok"], v["stop"]) for v in results.values()], flush=True)
