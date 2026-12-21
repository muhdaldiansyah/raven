import re

import pytest

from raven.debugger.e2 import choose, eligible, pair, parity


class Tokenizer:
    def apply_chat_template(self, messages, **kwargs):
        return messages[0]["content"]

    def encode(self, text, **kwargs):
        return re.findall(r" ?ab(?=sen)| ?\w+|\W", text)

    def decode(self, ids):
        return "".join(ids)


def test_eligibility():
    g = {
        "inputs": [{"candidates": ["Budi", "Tina"]}],
        "baselines": [{"stop": "eos", "answer": "Tina"}, {"correct": True}],
    }
    assert eligible(g)
    g["baselines"][0]["stop"] = "limit"
    assert not eligible(g)
    g["baselines"][0].update(stop="eos", answer="Tina.")
    assert not eligible(g)
    g["baselines"][0]["answer"] = "Tina"
    g["baselines"][1]["correct"] = False
    assert not eligible(g)


def test_select():
    def site(effect, forward, reverse, role="predicate"):
        return {
            "effect": effect,
            "forward": {"correct": forward},
            "reverse": {"correct": reverse},
            "role": role,
            "disruption": 0,
        }

    assert choose([site(12, False, False), site(15, True, False, "subject")]) is None
    best = site(1, True, False)
    assert choose([site(10, True, True), best, site(0.1, True, False)]) is best


@pytest.mark.parametrize("field", ["scores", "tokens", "stop"])
def test_parity(field):
    row = {"tokens": [1], "scores": [1, 2], "stop": "limit"}
    with pytest.raises(RuntimeError):
        parity(row, {**row, field: None})


@pytest.mark.parametrize("family", ["simple", "double"])
def test_design(family):
    for n in range(8):
        normal = pair(Tokenizer(), n, family)
        opposite = pair(Tokenizer(), n, family, True)
        assert (
            normal[0]["candidates"]
            == normal[1]["candidates"]
            == opposite[0]["candidates"][::-1]
        )
        assert normal[0]["prompt"] != normal[1]["prompt"]


def test_fallback_is_not_recovery():
    from raven.debugger.e2 import strongest

    sites = [
        {"role": "predicate", "effect": v, "forward": {"correct": False}}
        for v in (0.2, 0.4)
    ]
    assert choose(sites) is None
    assert strongest(sites) is sites[1]


def test_cross_bad_checkpoint():
    from raven.debugger.e2 import cross_names

    previous = {
        "status": "ok",
        "case": "negation-v1",
        "selection": {"n": 2},
        "files": {"model": "old"},
    }
    with pytest.raises(ValueError, match="changed"):
        cross_names(None, None, None, {"files": {"model": "new"}}, previous)
