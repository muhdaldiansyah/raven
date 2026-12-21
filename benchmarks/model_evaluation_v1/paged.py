"""Read only routed expert rows into MLX. Local Nemotron-H affine checkpoint only."""

import json
from math import prod
from pathlib import Path
from unittest.mock import patch

import mlx.core as mx
import numpy as np
from mlx_lm import load
from safetensors import safe_open

TYPES = {"U32": ("<u4", mx.uint32), "F32": ("<f4", mx.float32), "BF16": ("<u2", mx.bfloat16)}


def array(data):
    x = mx.array(data)
    return x.view(mx.bfloat16) if data.dtype == np.uint16 else x


class Routed:
    def __init__(self, weights, prefix, layer, check):
        self.rows = [weights.pop(prefix + "." + key) for key in ("weight", "scales", "biases")]
        self.bits = layer.bits
        self.check = check
        if layer.mode != "affine" or layer.group_size != 64 or "bias" in layer:
            raise ValueError("Unsupported expert layout")

    def __call__(self, x, indices, sorted_indices=False):
        self.check()
        ids, remap = np.unique(np.asarray(indices), return_inverse=True)
        index = mx.array(remap.reshape(indices.shape), dtype=indices.dtype)
        w, s, b = [array(t[ids]) for t in self.rows]
        return mx.gather_qmm(
            x,
            w,
            s,
            b,
            rhs_indices=index,
            transpose=True,
            group_size=64,
            bits=self.bits,
            sorted_indices=sorted_indices,
        )


def paged_load(folder, check):
    experts = {}

    def read(path):
        # Let safetensors validate the header and offsets before mapping.
        with safe_open(path, framework="numpy") as f, Path(path).open("rb") as raw:
            size = int.from_bytes(raw.read(8), "little")
            meta = json.loads(raw.read(size))
            result = {}
            for k in f.keys():
                check()
                tensor = f.get_slice(k)
                dtype, target = TYPES[tensor.get_dtype()]
                shape = tuple(tensor.get_shape())
                start, end = meta[k]["data_offsets"]
                if end - start != prod(shape) * np.dtype(dtype).itemsize:
                    raise ValueError(k)
                data = np.memmap(path, mode="r", offset=8 + size + start, dtype=dtype, shape=shape)
                if ".switch_mlp." in k:
                    experts[k] = data
                    # Shape-only placeholders for strict mlx-lm loading, removed before evaluation.
                    result[k] = mx.broadcast_to(mx.array(0, dtype=target), shape)
                else:
                    result[k] = array(data)
            return result

    with patch.object(mx, "load", read):
        model, tok = load(str(folder), lazy=True, tokenizer_config={"local_files_only": True})
    for i, block in enumerate(model.layers):
        if block.block_type == "E":
            switch = block.mixer.switch_mlp
            for key in ("fc1", "fc2"):
                prefix = f"backbone.layers.{i}.mixer.switch_mlp.{key}"
                setattr(switch, key, Routed(experts, prefix, getattr(switch, key), check))
    if experts:
        raise ValueError("Unused mapped tensors")
    return model, tok


def verify(model):
    """Compare compact routing with one full projection at a time, without a second model."""
    count = 0
    for layer in (1, 51):
        for key in ("fc1", "fc2"):
            routed = getattr(model.layers[layer].mixer.switch_mlp, key)
            w, s, b = map(array, routed.rows)
            for ordered in (False, True):
                ids = [127, 5, 0, 5, 63, 9]
                idx = mx.array(sorted(ids) if ordered else ids, dtype=mx.uint32)
                x = mx.random.normal((6, 1, s.shape[-1] * 64)).astype(mx.bfloat16)
                expected = mx.gather_qmm(
                    x,
                    w,
                    s,
                    b,
                    rhs_indices=idx,
                    transpose=True,
                    group_size=64,
                    bits=routed.bits,
                    sorted_indices=ordered,
                )
                got = routed(x, idx, sorted_indices=ordered)
                if not mx.array_equal(expected, got).item():
                    raise ValueError("routed result mismatch")
                count += 1
            del w, s, b, got, expected
    return count
