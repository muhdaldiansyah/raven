import mlx.core as mx
import numpy as np
from mlx_lm.models.gated_delta import gated_delta_kernel

from s0 import convert


def test_step():
    # Two distinct value heads per key head, deliberately asymmetric.
    rng = np.random.default_rng(93)
    S, q, k, v = [
        rng.normal(size=s).astype("f") / 8
        for s in [(4, 32, 32), (2, 32), (2, 32), (4, 32)]
    ]
    g = np.array([0.4, 0.5, 0.6, 0.7], "f")
    b = np.array([0.6, 0.3, 0.2, 0.8], "f")
    y, s = gated_delta_kernel(
        *(mx.array(x)[None, None] for x in (q, k, v, g, b)), convert(mx.array(S), 0.07)
    )
    for h in range(4):
        j = h // 2
        A = S[h] * 0.07 * g[h]
        A += np.outer(k[j], b[h] * (v[h] - k[j] @ A))
        np.testing.assert_allclose(np.array(s)[0, h].T, A, atol=1e-6)
        np.testing.assert_allclose(np.array(y)[0, 0, h], q[j] @ A, atol=1e-6)
        assert not np.allclose(A.T, A)


if __name__ == "__main__":
    test_step()
