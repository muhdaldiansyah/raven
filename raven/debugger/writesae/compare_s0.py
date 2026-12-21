import gzip
import hashlib
import json

import mlx.core as mx

from .capture import chat
from .intervene import compare, norm
from .runtime import emit, require, start, state, step
from .sae import encode, load, overlap, stats

IDS = [101, 83, 94, 108, 80, 118, 125, 90, 136, 129, 87, 115]


def main():
    r, m, t, check, end, root = start("compare_s0")
    import s0

    require((r / "validated.json").exists(), "validate")
    w = load(r)
    raw = s0.checkpoint(root / "artifacts/s0")
    with gzip.open(root / "artifacts/he.gz") as f:
        problems = {int(d["task_id"].split("/")[1]): d for d in map(json.loads, f)}
    past = {}
    for folder in ["B", "expand"]:
        for row in map(
            json.loads,
            (root / "runs" / folder / "results.jsonl").read_text().splitlines(),
        ):
            past[int(row["id"]), row["tag"]] = row
    for i in IDS:
        ids = chat(
            t,
            "Complete the following Python function. Only output the function body, no explanation. No markdown.\n\n"
            + problems[i]["prompt"],
        )
        require(
            hashlib.sha256(str(ids).encode()).hexdigest()
            == past[i, "native"]["input_sha"],
            "prompt",
        )
        ref = {}
        forced = []
        for mode, seed in [
            ("native", 42),
            ("zero", 42),
            ("trained", 42),
            ("random", 42),
            ("random", 43),
            ("random", 44),
        ]:
            cache = s0.fresh(m, raw, mode, seed=seed)
            for j in range(0, len(ids), 64):
                z = step(m, cache, ids[j : j + 64])
            first = None
            for n in range(9):
                if n:
                    z = step(m, cache, [forced[n - 1]])
                if mode == "native" and n < 8:
                    forced.append(mx.argmax(z).item())
                if n not in (0, 1, 4, 8):
                    continue
                x = state(cache)
                c, y = encode(w, x)
                data = stats(x, c, y)
                if n == 0:
                    first = data["coeff"]
                if mode == "native":
                    ref[n] = (z, c, data["coeff"])
                rz, rc, active = ref[n]
                diff = compare(rz, z)
                if mode == "zero":
                    require(diff["max_logit"] == 0 and norm(c - rc) == 0, "zero")
                emit(
                    r / "s0.jsonl",
                    i=i,
                    n=n,
                    mode=mode,
                    seed=seed,
                    forced=forced[:n],
                    pred=mx.argmax(z).item(),
                    past={
                        k: [past[i, k]["status"], past[i, k]["repaired"]]
                        for k in ("native", "trained", "random")
                    },
                    distance=norm(c - rc),
                    overlap=overlap(active, data["coeff"]),
                    persistence=overlap(first, data["coeff"]),
                    **diff,
                    **data,
                )
            check()
        print(i, flush=True)
    end(ids=IDS)


if __name__ == "__main__":
    main()
