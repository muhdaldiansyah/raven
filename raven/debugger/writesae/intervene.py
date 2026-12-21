import time
from copy import deepcopy

import mlx.core as mx
import numpy as np

from .capture import QUESTIONS, chat
from .runtime import emit, require, start, state, step
from .sae import atom, encode, load, overlap, stats


def norm(x):
    return float(np.linalg.norm(np.asarray(x)))


def match(a, n):
    require(norm(a) > 0, "degenerate direction")
    return a * (n / norm(a))


def random_atom(seed):
    g = np.random.default_rng(seed)
    return mx.array(np.outer(g.normal(size=128), g.normal(size=128)).astype("f"))


def replace(c, x):
    head = c[12][1]
    c[12][1] = mx.concatenate([head[:, :8], x.T[None, None], head[:, 9:]], axis=1)


def compare(base, z):
    a, b = [np.asarray(q, dtype=np.float64) for q in (base, z)]
    a -= np.logaddexp.reduce(a)
    b -= np.logaddexp.reduce(b)
    return {
        "kl": float(np.sum(np.exp(a) * (a - b))),
        "reverse": float(np.sum(np.exp(b) * (b - a))),
        "max_logit": float(mx.max(mx.abs(base - z)).item()),
        "changed": bool(a.argmax() != b.argmax()),
    }


def score(z, goal, other):
    return {
        "prob": float(mx.softmax(z)[goal].item()),
        "margin": float((z[goal] - z[other]).item()),
        "correct": mx.argmax(z).item() == goal,
    }


def choices(w, x, a, y, i):
    top = mx.argmax(a).item()
    others = np.flatnonzero(np.asarray(a) > 0)
    rand = int(np.random.default_rng(42 + i).choice(others[others != top]))
    direction = a[top] * atom(w, top)
    for mode, gamma in [
        ("native", 1),
        ("capture", 1),
        ("sham", 1),
        ("reconstruct", None),
        ("erase", 0),
        ("half", 0.5),
        ("amplify", 2),
        ("random", None),
        ("other", 0),
        ("rollback", 1),
    ]:
        v = x
        if mode == "reconstruct":
            v = y
        elif mode == "random":
            v = x + match(random_atom(42 + i), norm(direction))
        elif mode == "other":
            v = x - a[rand] * atom(w, rand)
        elif mode not in ("native", "capture", "rollback"):
            v = x + (gamma - 1) * direction
        yield mode, gamma, rand if mode == "other" else top, v


def main():
    r, m, t, check, end, _ = start("intervene")
    require((r / "validated.json").exists(), "validate first")
    w = load(r)
    val = []
    for i, (prompt, key) in enumerate(QUESTIONS):
        ids = chat(t, prompt + " Reply only A or B.")
        (goal,), (other,) = [
            t.encode(s, add_special_tokens=False)
            for s in (key, "A" if key == "B" else "B")
        ]
        cache = m.make_cache()
        step(m, cache, ids[:-1])
        x = state(cache)
        val.append(np.array(x))
        a, y = encode(w, x)
        emit(r / "answers.jsonl", i=i, ids=ids, goal=goal, **stats(x, a, y))
        for mode, gamma, f, v in choices(w, x, a, y, i):
            c = deepcopy(cache)
            if mode == "rollback":
                replace(c, y)
                mx.eval(c[12][1])
                replace(c, x)
            elif mode not in ("native", "capture"):
                replace(c, v)
            if mode == "capture":
                encode(w, state(c))
            now = time.perf_counter()
            z = step(m, c, ids[-1:])
            dt = time.perf_counter() - now
            if mode == "native":
                base = z
            diff = compare(base, z)
            if mode in ("capture", "sham", "rollback"):
                require(diff["max_logit"] == 0, "control")
            require(norm(state(cache) - x) == 0, "alias")
            emit(
                r / "edits.jsonl",
                i=i,
                mode=mode,
                gamma=gamma,
                feature=f,
                coef=a[f].item(),
                perturb=norm(v - x),
                answer=t.decode([mx.argmax(z).item()]),
                seconds=dt,
                dp=score(z, goal, other)["prob"] - score(base, goal, other)["prob"],
                **score(z, goal, other),
                **diff,
            )
        check()
        if i < 2:
            persistence(r, m, t, w, cache, ids[-1], x, a, goal, other, i, check)
    np.save(r / "held.npy", np.stack(val))
    end()


def persistence(r, m, t, w, cache, last, x, a, goal, other, i, check):
    top = mx.argmax(a).item()
    for mode in ["fixed", "free"]:
        b, c = deepcopy(cache), deepcopy(cache)
        replace(c, x - a[top] * atom(w, top))
        u = v = last
        native = []
        edited = []
        for n in range(1, 33):
            z = step(m, b, [u])
            q = step(m, c, [v])
            u = mx.argmax(z).item()
            candidate = mx.argmax(q).item()
            v = u if mode == "fixed" else candidate
            native.append(u)
            edited.append(candidate)
            if n in (1, 4, 8, 12, 16, 32):
                left, right = state(b), state(c)
                l, rhs = [encode(w, s)[0] for s in (left, right)]
                emit(
                    r / "persistence.jsonl",
                    i=i,
                    mode=mode,
                    n=n,
                    feature=top,
                    state=norm(left - right),
                    coeff=norm(l - rhs),
                    overlap=overlap(
                        np.flatnonzero(np.asarray(l)), np.flatnonzero(np.asarray(rhs))
                    ),
                    base=score(z, goal, other),
                    edit=score(q, goal, other),
                    native_tokens=native,
                    edited_predictions=edited,
                    first_correct=edited[0] == goal,
                    **compare(z, q),
                )
                check()


if __name__ == "__main__":
    main()
