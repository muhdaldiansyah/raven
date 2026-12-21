"""Single-token L12 replay. Apply replacement inside the GDN op before output gating."""

from copy import deepcopy
from unittest.mock import patch

import mlx.core as mx
import numpy as np
from mlx_lm.models import qwen3_5
from mlx_lm.models.gated_delta import compute_g, gated_delta_update

from .capture import TEXTS
from .intervene import compare, match, norm, random_atom
from .runtime import emit, require, start, state, step
from .sae import atom, encode, load


def maximum(x):
    return mx.max(mx.abs(x)).item()


def replay(m, cache, token, info, delta=None):
    c = deepcopy(cache)
    target = c[12][1]
    calls = []

    def hook(q, k, v, a, b, A_log, dt_bias, prior, mask, **kwargs):
        y, s = gated_delta_update(q, k, v, a, b, A_log, dt_bias, prior, mask, **kwargs)
        if prior is not target:
            return y, s
        calls.append(True)
        require(
            q.shape == (1, 1, 16, 128) and v.shape == (1, 1, 32, 128), "single step"
        )
        query = q[0, 0, 4].astype(mx.float32)
        native = s[0, 8]
        if delta is None:
            key = k[0, 0, 4].astype(mx.float32)
            value = v[0, 0, 8].astype(mx.float32)
            g = compute_g(A_log, a, dt_bias)[0, 0, 8]
            beta = mx.sigmoid(b)[0, 0, 8]
            decay = prior[0, 8] * g
            write = beta * value[:, None] * key[None, :]
            erase = -beta * (decay @ key)[:, None] * key[None, :]
            predicted = decay + erase + write
            read = (native @ query).astype(y.dtype)
            se = maximum(predicted - native)
            re = maximum(read.astype(mx.float32) - y[0, 0, 8].astype(mx.float32))
            info.update(
                write=write.T,
                decay=g.item(),
                beta=beta.item(),
                erasure=norm(erase),
                innovation=norm(erase + write),
                full_change=norm(native - prior[0, 8]),
                state_error=se,
                read_error=re,
            )
            require(se < 1e-4 and re < 1e-4, str((se, re)))
            return y, s
        modified = native + delta.T
        read = (modified @ query).astype(y.dtype)
        s = mx.concatenate([s[:, :8], modified[None, None], s[:, 9:]], axis=1)
        y = mx.concatenate([y[:, :, :8], read[None, None, None], y[:, :, 9:]], axis=2)
        return y, s

    with patch.object(qwen3_5, "gated_delta_update", hook):
        z = step(m, c, [token])
    require(len(calls) == 1, "target not isolated")
    return z, state(c)


def main():
    r, m, t, check, end, _ = start("substitute")
    require((r / "validated.json").exists(), "validate")
    w = load(r)
    for i, text in enumerate(TEXTS):
        ids = t.encode(text, add_special_tokens=False)
        cache = m.make_cache()
        # Use the same tokenwise trajectory as capture.
        for token in ids[:-2]:
            step(m, cache, [token])
        for j in [len(ids) - 2, len(ids) - 1]:
            token = ids[j]
            info = {}
            z, x = replay(m, cache, token, info)
            control = deepcopy(cache)
            raw = step(m, control, [token])
            require(maximum(raw - z) == 0 and norm(state(control) - x) == 0, "native")
            sham, s = replay(m, cache, token, {}, mx.zeros_like(x))
            require(maximum(sham - z) == 0 and norm(s - x) == 0, "read replay")
            write = info.pop("write")
            a, _ = encode(w, x)
            f = mx.argmax(a).item()
            require(a[f].item() > 0, "inactive")
            learned = a[f] * atom(w, f)
            seed = 42 + i * 100 + j
            inactive = int(
                np.random.default_rng(seed).choice(np.flatnonzero(np.asarray(a) == 0))
            )
            choices = {
                "delete": mx.zeros_like(x),
                "atom": learned,
                "random": match(random_atom(seed), norm(learned)),
                "scaled": match(learned, norm(write)),
                "inactive": match(atom(w, inactive), norm(write)),
            }
            conditions = {"native": compare(raw, z), "sham": compare(raw, sham)}
            for tag, v in choices.items():
                delta = v - write
                q, s = replay(m, cache, token, {}, delta)
                require(maximum(s - (x + delta)) < 1e-6, "modified state")
                conditions[tag] = dict(
                    insert=norm(v), perturb=norm(delta), **compare(z, q)
                )
            emit(
                r / "writes.jsonl",
                prompt=i,
                pos=j,
                token=token,
                feature=f,
                coefficient=a[f].item(),
                inactive=inactive,
                native_norm=norm(write),
                seed=seed,
                conditions=conditions,
                **info,
            )
            cache = control
            check()
        print(i, flush=True)
    end()


if __name__ == "__main__":
    main()
