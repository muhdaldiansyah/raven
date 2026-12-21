"""Small, frozen-model supervised experiments. S0 parameters are effective MLX states."""

import json
import math
import sys
import time
from contextlib import contextmanager

import mlx.core as mx
import mlx.nn as nn
import numpy as np
from mlx.utils import tree_flatten

from .lab import dump, emit, generate, render, require, setup, sha
from .sensitivity import style


def example(t, p, fmt):
    prefix = render(t, p, fmt)
    solution = p["canonical_solution"]
    if fmt not in ("raw", "body"):
        solution = p["prompt"].split('"""')[0].strip() + "\n" + solution
    ids = t.encode(solution, add_special_tokens=False) + [t.eos_token_id]
    return mx.array([prefix + ids[:-1]]), mx.array(ids)


def state_cache(m, spec, params):
    cache = m.make_cache()
    for layer, heads in spec.items():
        x = params[str(layer)]
        if len(heads) == 32:
            full = x
        else:
            index = {h: j for j, h in enumerate(heads)}
            zero = mx.zeros((128, 128))
            full = mx.stack([x[index[h]] if h in index else zero for h in range(32)])
        cache[int(layer)][1] = mx.contiguous(full[None])
    return cache


@contextmanager
def adapter(m, params):
    proj = m.layers[31].mlp.down_proj

    def wrapped(x):
        return proj(x) + (4 * ((x @ params["a"]) @ params["b"])).astype(x.dtype)

    m.layers[31].mlp.down_proj = wrapped
    try:
        yield
    finally:
        m.layers[31].mlp.down_proj = proj


def ce(m, spec, params, example):
    inputs, labels = example

    def run(cache):
        h = m.model(inputs, cache=cache)[:, -labels.size :]
        logits = m.model.embed_tokens.as_linear(h)[0].astype(mx.float32)
        return nn.losses.cross_entropy(logits, labels, reduction="mean")

    if spec is None:
        with adapter(m, params):
            return run(m.make_cache())
    return run(state_cache(m, spec, params))


def frozen(m):
    return {k: id(x) for k, x in tree_flatten(m.parameters())}


def suggest(env, fmt):
    root, path, db, split, m, t, w, guard, end = env
    from .lab import read

    select = [
        r
        for r in read(root / "E/rows.jsonl")
        if r["style"] == fmt and r["id"] in ["dev0", "dev1", "101", "146"]
    ]
    grouped = []
    details = []
    base = {"30": mx.zeros((32, 128, 128))}
    m.layers[30].linear_attn.train(True)
    try:
        for r in select:
            k = r["id"]
            prefix = render(t, db[k], fmt)
            # Probe next-token CE at the first return keyword of a verified reference.
            body = db[k]["canonical_solution"]
            pre, sep, tail = body.partition("return")
            prefix += t.encode(pre, add_special_tokens=False)
            target = t.encode(sep + tail, add_special_tokens=False)[:1]
            pair = mx.array([prefix]), mx.array(target)
            mx.reset_peak_memory()
            loss, g = mx.value_and_grad(
                lambda p: ce(m, {30: list(range(32))}, p, pair)
            )(base)
            v = np.array(g["30"]).reshape(32, -1)
            norms = np.linalg.norm(v, axis=1)
            grouped.append(v / np.maximum(norms[:, None], 1e-12))
            details.append(
                dict(
                    id=k,
                    correct=r["normalized"] == "pass",
                    norms=norms.tolist(),
                    ce=loss.item(),
                    health=guard.check(True),
                )
            )
    finally:
        m.layers[30].linear_attn.eval()
    consistency = np.linalg.norm(np.mean(grouped, axis=0), axis=1)
    chosen = np.argsort(-consistency)[:4].tolist()
    control = (
        np.random.default_rng(42)
        .choice([h for h in range(32) if h not in chosen], 4, replace=False)
        .tolist()
    )
    dump(
        path / "probe.json",
        dict(
            tasks=details,
            consistency=consistency.tolist(),
            chosen=chosen,
            control=control,
        ),
    )
    return chosen, control


def train(env, fmt, label, spec, initial, steps):
    root, path, db, split, m, t, w, guard, end = env
    mx.random.seed(42)
    assert not tree_flatten(m.trainable_parameters())
    before = frozen(m)
    examples = {k: example(t, db[k], fmt) for k in split["train"] + split["val"]}
    if spec is None:
        params = dict(
            a=mx.random.uniform(low=-0.01, high=0.01, shape=(9216, 2)),
            b=mx.zeros((2, 2560)),
        )
        lr = 0.001
    else:
        params = {
            str(layer): mx.stack(
                [
                    0.07 * w[layer][h].T
                    if initial == "published"
                    else mx.zeros((128, 128))
                    for h in heads
                ]
            )
            for layer, heads in spec.items()
        }
        lr = 0.0003
        for layer in spec:
            m.layers[layer].linear_attn.train(True)

    def loss(p, k):
        return ce(m, spec, p, examples[k])

    def metrics(p, keys):
        return [loss(p, k).item() for k in keys]

    keys = split["train"][:steps]

    def measure():
        return dict(
            train=metrics(params, keys), validation=metrics(params, split["val"])
        )

    mx.reset_peak_memory()
    start = time.perf_counter()
    try:
        pre = measure()
        guard.check(True)
        first = {k: mx.zeros_like(u) for k, u in params.items()}
        second = first.copy()
        for n, key in enumerate(keys, 1):
            tick = time.perf_counter()
            l, g = mx.value_and_grad(lambda p: loss(p, key))(params)
            gn = mx.sqrt(sum(mx.sum(u * u) for u in g.values())).item()
            require(0 < gn < math.inf and math.isfinite(l.item()), "invalid gradient")
            by_head = {}
            for k, u in params.items():
                grad = g[k] * min(1.0, 1.0 / gn)
                if spec is not None:
                    by_head[k] = mx.sqrt(mx.sum(g[k] ** 2, axis=(1, 2))).tolist()
                first[k] = 0.9 * first[k] + 0.1 * grad
                second[k] = 0.999 * second[k] + 0.001 * grad**2
                direction = (first[k] / (1 - 0.9**n)) / (
                    mx.sqrt(second[k] / (1 - 0.999**n)) + 1e-8
                )
                params[k] = u * (1 - lr * 0.01) - lr * direction
            mx.eval(params, first, second)
            health = guard.check(True)
            emit(
                path / "curves.jsonl",
                label=label,
                step=n,
                key=key,
                loss=l.item(),
                grad=gn,
                by_head=by_head,
                seconds=time.perf_counter() - tick,
                **health,
            )
            if n == 1:
                require(health["peak"] < 6 * 2**30, "profile stop")
        post = measure()
    finally:
        for layer in spec or {}:
            m.layers[layer].linear_attn.eval()
    require(
        frozen(m) == before and not tree_flatten(m.trainable_parameters()),
        "base mutation",
    )
    require(all(math.isfinite(v) for group in post.values() for v in group), "loss")
    dest = path / (label + ".safetensors")
    mx.save_safetensors(str(dest), params)
    info = dict(
        label=label,
        spec=spec,
        initial=initial,
        style=fmt,
        lr=lr,
        steps=steps,
        parameters=sum(v.size for v in params.values()),
        pre=pre,
        post=post,
        sha=sha(dest),
        seconds=time.perf_counter() - start,
        health=guard.check(True),
    )
    dump(path / (label + ".json"), info)
    print(
        label,
        spec,
        [(np.mean(pre[k]), np.mean(post[k])) for k in pre],
        info["health"]["peak"],
        flush=True,
    )
    return info


def evaluate(env, fmt, path, label, keys):
    info = json.loads((path / (label + ".json")).read_text())
    dest = path / (label + ".safetensors")
    require(sha(dest) == info["sha"], "adapter")
    params = mx.load(str(dest))
    mx.eval(params)
    m = env[4]
    if info["spec"] is None:
        with adapter(m, params):
            return [generate(env, k, fmt, label, m.make_cache) for k in keys]
    return [
        generate(env, k, fmt, label, lambda: state_cache(m, info["spec"], params))
        for k in keys
    ]


def main():
    stage = sys.argv.pop(2)
    env = setup(stage)
    root, path, db, split, m, t, w, guard, end = env
    fmt = style(root)
    if stage == "H1":
        for init in ("zero", "published"):
            train(env, fmt, "one_" + init, {30: [0]}, init, 8)
    elif stage == "H2":
        heads, control = suggest(env, fmt)
        for label, selection in [("targeted", heads), ("control", control)]:
            train(env, fmt, label, {30: selection}, "zero", 16)
    elif stage == "H3":
        heads = json.loads((root / "H2/probe.json").read_text())["chosen"]
        train(env, fmt, "multi", {29: heads[:2], 30: heads[:2]}, "zero", 16)
    elif stage == "J":
        train(env, fmt, "lora", None, "zero", 16)
    else:
        raise ValueError(stage)
    end()


if __name__ == "__main__":
    main()
