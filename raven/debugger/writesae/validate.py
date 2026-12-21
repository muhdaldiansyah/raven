import sys
from pathlib import Path

import mlx.core as mx
import numpy as np
from mlx_lm.models.gated_delta import gated_delta_kernel

from .checkpoint import require
from .runtime import write
from .sae import forward, load


def orientation():
    rng = np.random.default_rng(42)
    S, q, k, v = [
        rng.normal(size=s).astype("f") / 10
        for s in [(4, 128, 128), (2, 128), (2, 128), (4, 128)]
    ]
    g = np.array([0.4, 0.5, 0.6, 0.7], "f")
    b = np.array([0.6, 0.3, 0.2, 0.8], "f")
    y, s = gated_delta_kernel(
        *(mx.array(x)[None, None] for x in (q, k, v, g, b)),
        mx.contiguous(mx.array(S.transpose(0, 2, 1))[None]),
    )
    A = S * g[:, None, None]
    for h in range(4):
        j = h // 2
        A[h] += np.outer(k[j], b[h] * (v[h] - k[j] @ A[h]))
        np.testing.assert_allclose(np.array(s)[0, h].T, A[h], atol=1e-6)
        np.testing.assert_allclose(np.array(y)[0, 0, h], q[j] @ A[h], atol=1e-6)
    return float(abs(np.asarray(s)[0].transpose(0, 2, 1) - A).max())


def validate(r):
    w = load(r)
    a = np.load(r / "oracle.npz")
    out = {"orientation": orientation()}
    for j, name in enumerate(["zero", "random", "asymmetric", "rank1", "qwen"]):
        c, y, idx, _p = map(np.asarray, forward(w, mx.array(a["x"][j])))
        ref = a["y"][j]
        top = len(set(idx) & set(a["top"][j]))
        active = np.array_equal(c > 0, a["c"][j] > 0)
        gap = float(np.diff(np.sort(a["pre"][j])[-33:-31])[0])
        err = float(abs(y - ref).max())
        dc = float(abs(c - a["c"][j]).max())
        out[name] = {
            "max_abs": err,
            "rel": float(np.linalg.norm(y - ref) / np.linalg.norm(ref)),
            "coef_abs": dc,
            "active": active,
            "top": top,
            "boundary_gap": gap,
            "dtypes": [str(y.dtype), str(ref.dtype)],
        }
        print(name, out[name])
        require(
            active and top == 32 and max(dc, err) < 1e-4 and y.dtype == ref.dtype,
            "reference mismatch or ambiguous boundary",
        )
    write(r / "validated.json", out)


if __name__ == "__main__":
    validate(Path(sys.argv[1]))
