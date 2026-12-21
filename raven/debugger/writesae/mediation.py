"""Exploratory post-prefill mediation. Only sandboxed Python evaluation."""

import gzip
import json
import time
from copy import deepcopy

import mlx.core as mx
import numpy as np

from .capture import chat
from .intervene import compare, match, norm, random_atom, replace
from .runtime import emit, require, sha, start, state, step
from .sae import atom, encode, load


def main():
    r, m, t, check, end, root = start("mediation")
    require((r / "compare_s0.json").exists(), "Stage F required")
    require(
        sha(root / "judge.py")
        == "b41a0bd16ef846e5a94ce3fd0a33b62bf44baeef1e335992a05ab0fdc60ada38"
        and sha(root / "isolated.py")
        == "2925cd870dd6d4bd00b908cf6f5355a5a85cdddbbd85df045f2181176f8ac3c1",
        "sandbox",
    )
    import judge
    import s0

    with gzip.open(root / "artifacts/he.gz") as f:
        problems = {int(d["task_id"].split("/")[1]): d for d in map(json.loads, f)}
    raw = s0.checkpoint(root / "artifacts/s0")
    w = load(r)
    feature = 603
    direction = atom(w, feature)
    for i in (101, 125, 90, 146, 97):
        problem = problems[i]
        ids = chat(
            t,
            "Complete the following Python function. Only output the function body, no explanation. No markdown.\n\n"
            + problem["prompt"],
        )
        branches = []
        for mode in ["native", "trained"]:
            cache = s0.fresh(m, raw, mode)
            for j in range(0, len(ids), 64):
                z = step(m, cache, ids[j : j + 64])
            a = encode(w, state(cache))[0]
            branches.append((cache, a, mx.argmax(z).item()))
            check()
        for j, (cache, a, first) in enumerate(branches):
            x = state(cache)
            shift = (branches[1 - j][1][feature] - a[feature]).item()
            delta = shift * direction
            others = np.flatnonzero(np.asarray(a) > 0)
            unrelated = int(
                np.random.default_rng(42 + i).choice(others[others != feature])
            )
            arms = {
                "base": mx.zeros_like(x),
                "swap": delta,
                "other": match(atom(w, unrelated), norm(delta))
                * (-1 if shift < 0 else 1),
                "random": match(random_atom(42 + i), norm(delta)),
            }
            if j:
                arms["erase"] = -a[feature] * direction
            for tag, edit in arms.items():
                c = deepcopy(cache)
                replace(c, x + edit)
                tokens = [first]
                traces = {}
                started = time.perf_counter()
                for n in range(1, 128):
                    if tokens[-1] in t.eos_token_ids:
                        break
                    logits = step(m, c, tokens[-1:])
                    if n == 1:
                        if tag == "base":
                            baseline = logits
                        diff = compare(baseline, logits)
                    if n in (1, 4, 8, 12, 16, 32):
                        traces[n] = encode(w, state(c))[0][feature].item()
                    tokens.append(mx.argmax(logits).item())
                    if n % 48 == 0:
                        check()
                elapsed = time.perf_counter() - started
                if tag == "base":
                    original = tokens
                completion = t.decode(tokens, skip_special_tokens=True)
                strict, repaired = judge.judge(problem, completion)
                emit(
                    r / "mediation.jsonl",
                    i=i,
                    mode=["native", "trained"][j],
                    tag=tag,
                    feature=feature,
                    other=unrelated,
                    coef=a[feature].item(),
                    shift=shift,
                    norm=norm(edit),
                    first=first,
                    tokens=tokens,
                    trace=traces,
                    seconds=elapsed,
                    strict=strict,
                    repaired=repaired,
                    truncated=tokens[-1] not in t.eos_token_ids,
                    sequence_change=tokens != original,
                    **diff,
                )
                print(
                    i,
                    j,
                    tag,
                    strict,
                    repaired,
                    len(tokens),
                    tokens != original,
                    flush=True,
                )
                check()
            restore = deepcopy(cache)
            replace(restore, x + delta)
            mx.eval(restore[12][1])
            replace(restore, x)
            require(
                compare(baseline, step(m, restore, [first]))["max_logit"] == 0,
                "restore",
            )
    end(rollback=True, feature=603)


if __name__ == "__main__":
    main()
