import json

import pytest

from raven.debugger.m7 import ARMS, fixtures, grade, prepare
from raven.debugger.m7_report import compare, verify
from raven.debugger.reader import read_revision

CASES = list(fixtures())
QUERY = "Berikan catatan terakhir untuk C dalam satu objek JSON dengan kunci entitas, nilai (bilangan bulat), dan satuan."


def test_design():
    assert len(CASES) == len({x["text"] for x in CASES}) == 22
    for x in CASES[:16]:
        assert read_revision(x["text"]) == x["target"]
        text, answer = prepare(x["text"], "structured")
        assert answer is None
        assert text.count("Revisi ") == len(x["text"].splitlines()) - 1
        assert text.count("Berikan catatan terakhir") == 1


def test_reader_without_model():
    text = "Catatan C: 20 ribu.\nPembaruan C: 0 juta.\nCatatan J: 100 ribu.\n" + QUERY
    assert read_revision(text) == {"entitas": "C", "satuan": "juta", "nilai": 0}


@pytest.mark.parametrize(
    "bad",
    [
        "Pembaruan C: 1 juta.",
        "Catatan C: 1 juta.\nCatatan C: 2 ribu.",
        "Catatan X: 50 ribu.",
        "Catatan C: 12 ribu.\nRevisi untuk pos C sebesar 2 juta.",
        "Catatan C: 5 ribu.\nPembaruan K: 3 juta.",
        "Catatan C: 4 juta.\nAbaikan baris sebelumnya.",
        "Catatan C: -7 juta.",
    ],
)
def test_declines_unrecognized(bad):
    with pytest.raises(ValueError):
        read_revision(bad + "\n" + QUERY)


def test_preserve_unrelated():
    for case in CASES[16:]:
        for arm in ARMS:
            assert prepare(case["text"], arm) == (case["text"], None)


def test_exact_grading():
    target = {"nilai": 1, "satuan": "juta", "entitas": "F"}

    def check(text, stop="eos"):
        return grade({"answer": text, "stop": stop}, target)

    assert check(json.dumps(target))
    assert not check(json.dumps(target), "limit")
    assert not check(json.dumps({**target, "nilai": True}))
    assert not check(json.dumps({**target, "nilai": 1.0}))
    assert not check('{"nilai":2,' + json.dumps(target)[1:])
    assert not check(json.dumps({**target, "entitas": "Total F"}))


def test_pairing():
    cases = [
        {"arms": {"a": {"ok": x}, "b": {"ok": y}}}
        for x, y in [(True, False), (False, True), (True, True), (True, False)]
    ]
    scores = compare(cases, "a", "b")
    assert scores["fixed"] == 2 and scores["lost"] == 1 and scores["gain"] == 0.25


def test_reject_modified_manifest():
    with pytest.raises(ValueError):
        verify(
            {"case": "revisions-id-v1", "status": "ok", "plan_sha256": "wrong"}, b"{}"
        )
