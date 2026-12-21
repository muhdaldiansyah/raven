"""Rank-one release inference, [key,value] matrices."""

import json

import mlx.core as mx
import numpy as np

from .checkpoint import require, sha


def forward(w, x, k=32):
    v, u = w["V_enc"][:, 0], w["W_enc"][:, 0]
    pre = ((v @ x) * u).sum(-1) + w["b_enc"]
    idx = mx.stop_gradient(mx.argsort(-pre, axis=-1)[..., :k])
    c = mx.put_along_axis(
        mx.zeros_like(pre),
        idx,
        mx.maximum(mx.take_along_axis(pre, idx, axis=-1), 0),
        axis=-1,
    )
    y = (w["V_dec"][:, 0].T * c[..., None, :]) @ w["W_dec"][:, 0] + w["bias"]
    return c, y, idx, pre


def load(r):
    cfg = json.loads((r / "checkpoint.json").read_text())
    require(sha(r / "w.safetensors") == cfg["converted"], "weights")
    return mx.load(str(r / "w.safetensors"))


def atom(w, i):
    return w["V_dec"][i, 0, :, None] * w["W_dec"][i, 0, None, :]


def encode(w, x):
    c, y, _, _ = forward(w, x)
    mx.eval(c, y)
    return c, y


def stats(x, c, y):
    x, c, y = map(np.asarray, (x, c, y))
    d = y - x
    idx = np.flatnonzero(c > 0)
    return {
        "norm": float(np.linalg.norm(x)),
        "mse": float(np.mean(d * d)),
        "relative": float(np.linalg.norm(d) / max(np.linalg.norm(x), 1e-12)),
        "explained": float(1 - d.var() / x.var()) if x.var() > 0 else None,
        "coeff": {int(i): float(c[i]) for i in idx},
        "concentration": float(c.max() / max(c.sum(), 1e-12)),
    }


def overlap(a, b):
    u = set(a) | set(b)
    return len(set(a) & set(b)) / max(1, len(u))
