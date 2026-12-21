from types import SimpleNamespace

import mlx.core as mx
import pytest

from raven.debugger.engine import ForcedStop, Probe, prefill
from raven.debugger.m6 import arithmetic, correct, revisions, rules


def test_arithmetic_balanced():
    data = list(arithmetic())
    assert len(data) == 16
    for i, (n, flag, x, y) in enumerate(data):
        assert 10 <= x <= 99 and 10 <= y <= 99
        assert flag == (x % 10 + y % 10 >= 10)
        assert x + y == sum(data[i ^ 1][2:])
        assert x + y != sum(data[(i + 2) % len(data)][2:])


def test_revision_targets():
    for n in range(8):
        items = list(revisions(n))
        assert [x[-1] for x in items[:4]] == [x[-1] for x in items[4:]]
        assert items[3][-1]["nilai"] == items[0][-1]
        assert items[3][-1]["satuan"] == items[2][-1]


def test_json_exact_and_stop():
    target = {"nilai": 2, "entitas": "A"}

    def ok(s, stop="eos"):
        return correct({"stop": stop, "answer": s}, target)

    assert ok('{"entitas":"A","nilai":2}')
    assert not ok('{"entitas":"Total A","nilai":2}')
    assert not ok('{"entitas":"A","nilai":2.0}')
    assert not ok('{"entitas":"A","nilai":2}', "limit")
    assert not ok("not json")


def test_rules_open_world():
    for n in range(8):
        cases = {k: y for _, k, _, y in rules(n)}
        assert cases["unknown"] == "tidak diketahui"
        assert cases["three"] == cases["assisted"] == cases["one"] == cases["two"]


class Layer:
    is_linear = True

    def __call__(self, x):
        return x + 1


class Chain:
    def __init__(self):
        self.model = SimpleNamespace(layers=[Layer(), Layer()])

    def __call__(self, ids, cache):
        x = mx.zeros((1, 1, 2))
        for layer in self.model.layers:
            x = layer(x)
        return x


def test_receiver_clamp_and_exception():
    model = Chain()
    original = model.model.layers.copy()
    a = Probe(0, 0, mx.ones(2) * 8)
    b = Probe(1, 0, mx.ones(2) * 2)
    assert prefill(model, [1], [], (a, b)).tolist() == [2, 2]
    assert b.captured.tolist() == [9, 9]
    assert a.hits == b.hits == 1
    with pytest.raises(ForcedStop):
        prefill(model, [1], [], (Probe(0, 0), Probe(1, 0, mx.zeros(2), abort=True)))
    assert model.model.layers == original
    with pytest.raises(ValueError):
        prefill(model, [1], [], (Probe(0, 0), Probe(0, 0)))


def test_control_balance():
    from raven.debugger.m6 import controls

    for i in range(8):
        rows = list(controls(i))
        assert len(rows) == 9
        assert sorted(
            target for _, task, _, target in rows if task == "carry_short"
        ) == [0, 1]
        rev = next(text for _, task, text, _ in rows if task == "reversed")
        original = next(text for _, task, text, _ in rules(i) if task == "unknown")
        assert rev != original
        assert sorted(rev) == sorted(original)


def test_reject_incomplete_report():
    from raven.debugger.m6_report import render

    with pytest.raises(ValueError):
        render({"case": "wrong"}, {}, {})
