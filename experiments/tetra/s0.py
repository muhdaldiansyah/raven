import hashlib
import json
import math
from pathlib import Path

import mlx.core as mx
from mlx_lm.models.cache import ArraysCache, KVCache

MODEL = Path(__file__).resolve().parents[2] / "models/kapitsa/models/qwen3.5-4b-4bit"
LAYERS = [i for i in range(32) if i % 4 != 3]
HASHES = {
    "states.safetensors": "6596aa3c626c1da9c17352ef67ced2d8be374d37818713bb4c18f4be6bf90017",
    "config.json": "8e50131a4c1118aabfe594ad972b3ca1a73ca6624d2bd1995e275cc758e838cb",
    "meta.json": "7d820e8168b7b7afd45097dfeea82eee7455963de93c42f8c273755156a4379e",
}


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def identity(path):
    c = json.loads((path / "config.json").read_text())
    t = c["text_config"]
    require(
        c["model_type"] == "qwen3_5"
        and c["quantization"]["bits"] == 4
        and [
            t[k]
            for k in (
                "num_hidden_layers",
                "hidden_size",
                "linear_num_key_heads",
                "linear_num_value_heads",
                "linear_key_head_dim",
                "linear_value_head_dim",
            )
        ]
        == [32, 2560, 16, 32, 128, 128]
        and t["layer_types"]
        == ["linear_attention" if i in LAYERS else "full_attention" for i in range(32)],
        "wrong model",
    )
    return {
        str(p.relative_to(path)): [p.stat().st_size, sha(p)]
        for p in sorted(path.rglob("*"))
        if p.is_file()
    }


def norm(x):
    return mx.linalg.norm(x)


def checkpoint(path):
    for name, h in HASHES.items():
        require(sha(path / name) == h, name)
    cfg = json.loads((path / "config.json").read_text())
    require(cfg["alpha"] is None and cfg["normalize"] is False, "activation")
    require(
        json.loads((path / "meta.json").read_text())
        == dict(
            arch="gated_delta_net", recurrent_layers=LAYERS, state_shape=[32, 128, 128]
        ),
        "metadata",
    )
    raw = {int(k): v for k, v in mx.load(str(path / "states.safetensors")).items()}
    require(sorted(raw) == LAYERS, "indices")
    for i, x in raw.items():
        require(
            x.shape == (32, 128, 128)
            and x.dtype == mx.float32
            and 0 < norm(x).item() < math.inf,
            str(i),
        )
    return raw


def convert(x, alpha):
    return mx.contiguous(mx.swapaxes(x, -1, -2)[None] * alpha)


def fresh(model, raw, mode, alpha=0.07, layers=LAYERS, seed=42):
    require(
        mode in ("native", "zero", "trained", "random")
        and math.isfinite(alpha)
        and 0 <= alpha <= 1
        and layers
        and set(layers) <= set(LAYERS)
        and len(set(layers)) == len(layers),
        "configuration",
    )
    cache = model.make_cache()
    require(len(cache) == 32, "block count")
    for i, c in enumerate(cache):
        if i not in LAYERS:
            require(isinstance(c, KVCache) and c.offset == 0, "KV")
            continue
        require(
            isinstance(c, ArraysCache) and c[0] is None and c[1] is None,
            "fresh sequence",
        )
        if mode == "native" or i not in layers:
            continue
        x = raw[i]
        if mode == "random":
            noise = mx.random.normal(x.shape, key=mx.random.key(seed + i))
            x = noise * (norm(x) / norm(noise))
        c[1] = convert(x, 0 if mode == "zero" else alpha)
    mx.eval([cache[i][1] for i in layers if cache[i][1] is not None])
    return cache
