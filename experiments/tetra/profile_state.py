"""Measure fixed-path overhead without checkpoint residency in the first baseline."""

import mlx.core as mx

from s0 import checkpoint, fresh, require


def measure(lab):
    prompt = "Continue this sequence with the next twelve numbers separated by commas. 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 34, 36, 38, 40,"
    lab.infer(prompt, "native", 12)
    mx.synchronize()
    base = mx.get_active_memory()
    cold = lab.infer(prompt, "native", 12)
    mx.synchronize()
    unloaded = mx.get_active_memory()
    lab.raw = checkpoint(lab.args.checkpoint)
    mx.synchronize()
    loaded = mx.get_active_memory()
    c = fresh(lab.model, lab.raw, "trained")
    seeded = mx.get_active_memory()
    del c
    records = []
    for mode in ["trained", "native", "native", "trained", "trained", "native"]:
        records.append(lab.infer(prompt, mode, 12))
    require(
        all(
            r["completion"] == cold["completion"] and r["tokens"] == 12 for r in records
        ),
        "unequal decoding",
    )
    # Compare all logits along an identical greedy path, outside the timed repeats.
    a, z = lab.infer(prompt, "native", 12, trace=True)
    b, w = lab.infer(prompt, "trained", 12, trace=True)
    require(a["ids"] == b["ids"], "trajectory")
    return dict(
        warm=base,
        unloaded=unloaded,
        loaded=loaded,
        seeded=seeded,
        raw_bytes=loaded - unloaded,
        seed_bytes=seeded - loaded,
        baseline=cold,
        repeats=records,
        max_delta_by_step=mx.max(mx.abs(z - w), axis=1).tolist(),
    )
