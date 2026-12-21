import mlx.core as mx
import numpy as np

from raven.debugger.writesae.intervene import compare, match, norm, random_atom
from raven.debugger.writesae.sae import atom, forward
from raven.debugger.writesae.validate import orientation


def test_asymmetric_read():
    assert orientation() < 1e-6


def test_rank_one():
    w = {k: mx.eye(3)[:, None, :] for k in ("V_enc", "V_dec", "W_enc", "W_dec")}
    w.update(b_enc=mx.array([1.0, 0.0, -3.0]), bias=mx.ones((3, 3)))
    c, y, *_ = forward(w, mx.eye(3), 2)
    np.testing.assert_array_equal(np.asarray(c), [2, 1, 0])
    np.testing.assert_array_equal(
        np.asarray(y - 2 * atom(w, 0)), np.asarray(atom(w, 1) + w["bias"])
    )
    assert abs(norm(match(random_atom(3), 0.1)) - 0.1) < 1e-6


def test_metric():
    z = mx.array([3.0, 4.0, 2.0])
    assert compare(z, z)["kl"] == 0
    assert compare(z, -z)["changed"]
