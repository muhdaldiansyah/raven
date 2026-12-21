import json
import os
import sys

import mlx.core as mx
import pytest
from mlx_lm.models.cache import ArraysCache, KVCache

from raven.debugger.cli import main
from raven.debugger.hybrid import MASKS, classify, restore


def snapshot(value):
    kv = KVCache()
    x = mx.full((1, 1, 2, 1), value)
    kv.update_and_fetch(x, x + 10)
    rec = ArraysCache(2)
    rec[0] = mx.array([value + 20])
    rec[1] = mx.array([value + 30])
    return [kv, rec]


@pytest.mark.parametrize("mask", MASKS)
def test_stores(mask):
    r, d = snapshot(0), snapshot(1)
    kv, rec = restore(r, d, mask, 2)
    a, b, c = map(int, mask)
    assert kv.offset == 2
    assert kv.keys[0, 0, 0, 0].item() == a
    assert kv.values[0, 0, 0, 0].item() == a + 10
    assert rec[0].item() == 20 + c
    assert rec[1].item() == 30 + b
    rec[1][0] = 99
    kv.keys[0, 0, 0, 0] = 99
    for i, src in enumerate((r, d)):
        assert src[1][1].item() == 30 + i
        assert src[0].keys[0, 0, 0, 0].item() == i


def test_bad_restore():
    r, d = snapshot(0), snapshot(1)
    with pytest.raises(ValueError):
        restore(r, d, "000", 3)
    with pytest.raises(ValueError):
        restore(r, d, "1000", 2)
    d[1][1] = mx.ones((2,))
    with pytest.raises(ValueError):
        restore(r, d, "010", 2)


def test_mixed_answer():
    result = classify({"answer": "Kode MERAK is N7K2 or V4T9.", "stop": "eos"})
    assert result["language"] == "mixed"
    assert not result["complete"]


@pytest.mark.skipif(
    not os.getenv("TARSIER_MODEL"), reason="local MLX checkpoint required"
)
def test_hybrid(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["neuraldb", "hybrid", "--max-tokens", "2"])
    main()
    report = json.loads(next(tmp_path.glob("runs/*/run.json")).read_text())
    assert len(report["branches"]) == 16
    assert report["cache_restore"] == "verified_tokenwise"
    assert all(c["passed"] for c in report["checks"].values())
