import json
import os
import sys
from types import SimpleNamespace

import mlx.core as mx
import pytest

from raven.debugger.cli import main
from raven.debugger.engine import ForcedStop, Probe, prefill


class Block:
    is_linear = False

    def __call__(self, x):
        return x


class Stub:
    def __init__(self, repeats=1):
        self.model = SimpleNamespace(layers=[Block()])
        self.repeats = repeats

    def __call__(self, ids, cache):
        x = mx.ones((1, ids.shape[1], 3))
        for _ in range(self.repeats):
            x = self.model.layers[0](x)
        return x


def test_single_row_and_capture():
    x = mx.ones((1, 3, 3))
    probe = Probe(0, 1, mx.zeros(3))
    result = probe.apply(x)
    assert result.tolist() == [[[1] * 3, [0] * 3, [1] * 3]]
    probe.captured[0] = 7
    assert x.tolist() == [[[1] * 3] * 3]


@pytest.mark.parametrize("patch", [mx.zeros(2), mx.zeros(3, dtype=mx.float16)])
def test_reject_invalid_patch(patch):
    with pytest.raises(ValueError):
        Probe(0, 0, patch).apply(mx.ones((1, 1, 3)))


@pytest.mark.parametrize("count,error", [(0, RuntimeError), (2, ValueError)])
def test_wrong_hit_count(count, error):
    m = Stub(count)
    original = m.model.layers[0]
    with pytest.raises(error):
        prefill(m, [0], [], Probe(0, 0))
    assert m.model.layers[0] is original


def test_rollback():
    m = Stub()
    baseline = prefill(m, [0], [])
    with pytest.raises(ForcedStop):
        prefill(m, [0], [], Probe(0, 0, mx.zeros(3), abort=True))
    assert mx.array_equal(prefill(m, [0], []), baseline).item()


@pytest.mark.skipif(
    not os.getenv("TARSIER_MODEL"), reason="requires a local MLX checkpoint"
)
def test_local_patch(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["neuraldb", "patch"])
    main()
    report = json.loads(next(tmp_path.glob("runs/*/run.json")).read_text())
    assert report["status"] == "ok"
    assert report["records"]["patched"]["hits"] == 1
    for key in ["repeat", "capture", "self", "rollback", "output_patch", "restore"]:
        assert report["checks"][key]["passed"]
