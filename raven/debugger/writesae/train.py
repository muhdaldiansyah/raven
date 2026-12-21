"""Offline technical smoke test without a language model."""

import sys
import time
from pathlib import Path

import mlx.core as mx
import numpy as np

from .runtime import MON, TETRA, require, sha, write
from .sae import forward


def train(r):
    require(
        (r / "validated.json").exists() and not (r / "train.json").exists(),
        "validate or use fresh run",
    )
    require(sha(TETRA / "monitor.py") == MON, "monitor")
    sys.path.insert(0, str(TETRA))
    import monitor

    guard = monitor.Monitor(r)
    mx.random.seed(42)
    mx.reset_peak_memory()
    start = time.perf_counter()
    x, v = [mx.array(np.load(r / name)) for name in ("train.npy", "held.npy")]
    require(x.shape == (256, 128, 128) and v.shape == (8, 128, 128), "data")
    mean = x.mean(axis=0)
    x, v = x - mean, v - mean

    def unit(z):
        return z / mx.linalg.norm(z, axis=-1, keepdims=True)

    w = {
        name: unit(mx.random.normal((128, 1, 128)))
        for name in ("V_enc", "W_enc", "V_dec", "W_dec")
    }
    w.update(b_enc=mx.zeros(128), bias=mx.zeros((128, 128)))

    def loss(params, b):
        _, y, _, _ = forward(params, b, 8)
        return mx.mean((b - y) ** 2)

    def metrics():
        c = mx.concatenate([forward(w, x[j : j + 16], 8)[0] for j in range(0, 256, 16)])
        active = int(mx.sum(mx.any(c > 0, axis=0)).item())
        return {
            "train": sum(loss(w, x[j : j + 16]).item() for j in range(0, 256, 16)) / 16,
            "validation": loss(w, v).item(),
            "active": active,
            "dead": 128 - active,
        }

    before = metrics()
    grad = mx.value_and_grad(loss)
    rng = np.random.default_rng(42)
    trace = []
    for j in range(24):
        batch = x[mx.array(rng.choice(256, 16, replace=False))]
        value, g = grad(w, batch)
        gn = mx.sqrt(sum(mx.sum(p * p) for p in g.values())).item()
        require(0 < gn < float("inf"), "gradient")
        trace.append([value.item(), gn])
        w = {k: p - 50 * g[k] for k, p in w.items()}
        for k in ["V_dec", "W_dec"]:
            w[k] = unit(w[k])
        mx.eval(w)
        guard.check()
    after = metrics()
    write(
        r / "train.json",
        {
            "before": before,
            "after": after,
            "trace": trace,
            "seconds": time.perf_counter() - start,
            "health": guard.check(True),
            "seed": 42,
            "lr": 50,
            "batch": 16,
        },
    )


if __name__ == "__main__":
    train(Path(sys.argv[1]))
