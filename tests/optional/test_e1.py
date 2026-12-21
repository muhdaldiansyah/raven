import pytest

from raven.debugger.analysis import label, matches, parse, summarize
from raven.debugger.e1 import MODES, fixtures
from raven.debugger.hybrid import MASKS


class CharTokenizer:
    def apply_chat_template(self, messages, **kwargs):
        return messages[0]["content"]

    def encode(self, text, **kwargs):
        return list(text.replace("Inggris", "EnglishXX"))

    def decode(self, ids):
        return "".join(ids).replace("EnglishXX", "Inggris")


def test_design():
    cases = list(fixtures(CharTokenizer()))
    assert len(cases) == 8
    assert cases == list(fixtures(CharTokenizer()))
    for r, language, code, both in cases:
        assert (
            r["language"]
            == code["language"]
            != both["language"]
            == language["language"]
        )
        assert r["code"] == language["code"] != both["code"] == code["code"]
        assert all(
            x["ids"][x["cut"] :] == r["ids"][r["cut"] :] for x in (language, code, both)
        )


def test_misaligned():
    class Misaligned(CharTokenizer):
        def encode(self, text, **kwargs):
            return list(text)

    with pytest.raises(ValueError, match="unequal"):
        list(fixtures(Misaligned()))


@pytest.mark.parametrize(
    "answer,stop,issue",
    [
        ("", "eos", "empty"),
        ("Code is T1K2.", "limit", "cutoff"),
        ("Kode is T1K2.", "eos", "mixed"),
        ("T1K2", "eos", "unclear"),
        ("Code is T1K2 or A2A1", "eos", "multiple_codes"),
        ("Kode Tono T1K2", "eos", "other_entity"),
        ("Code is XT1K2", "eos", "missing_code"),
    ],
)
def test_invalid(answer, stop, issue):
    item = {"language": "Inggris", "code": "T1K2", "other": "Tono"}
    parsed = parse({"answer": answer, "stop": stop}, item)
    assert issue in parsed["issues"]
    assert not matches(parsed, item)
    assert label(parsed, item, item, "code") == "invalid"


def fake_report():
    groups = []
    for i, items in enumerate(fixtures(CharTokenizer())):

        def output(lang, code):
            return {
                "answer": (
                    "Kode tiket adalah "
                    if lang == "Indonesia"
                    else "The ticket code is "
                )
                + code
                + ".",
                "stop": "eos",
            }

        refs = [output(x["language"], x["code"]) for x in items]
        branches = {}
        checks = {}
        for j, mode in enumerate(MODES, 1):
            rows = branches[mode] = {}
            for direction, (a, b) in enumerate(((0, j), (j, 0))):
                for mask in MASKS:
                    k = f"{direction}_{mask}"
                    rows[k] = output(
                        items[b if mask[1] == "1" else a]["language"],
                        items[b if mask[0] == "1" else a]["code"],
                    )
                    if mask in ("000", "111"):
                        checks[f"{mode}_{k}"] = {"passed": True, "max_logit_delta": 0}
        groups.append(
            {
                "id": i,
                "inputs": items,
                "baselines": refs,
                "branches": branches,
                "checks": checks,
            }
        )
    return {
        "case": "ticket-v1",
        "status": "ok",
        "cache_restore": "verified_tokenwise",
        "run_id": "test",
        "groups": groups,
    }


def test_eligibility_and_direction():
    report = fake_report()
    report["groups"][0]["baselines"][3]["stop"] = "limit"
    report["groups"][1]["branches"]["combined"]["1_010"]["stop"] = "limit"
    summary = summarize(report)
    assert summary["baseline_pass"] == 31 and len(summary["details"]) == 384
    assert summary["checks"] == 96
    assert summary["modes"]["language"]["masks"]["010"]["code"] == {"shared": 16}
    both = summary["modes"]["combined"]
    assert both["eligible_pairs"] == 7
    assert both["masks"]["010"]["language"] == {"donor": 13, "invalid": 1}
    assert both["masks"]["100"]["selective_kv"] == 14
    assert both["vs_c"]["language"]["groups"] == 7


def test_reject_broken_control():
    report = fake_report()
    report["groups"][0]["checks"]["language_0_000"]["passed"] = False
    with pytest.raises(ValueError, match="replay"):
        summarize(report)


def test_report_offline(tmp_path):
    from raven.debugger.analysis import save

    report = fake_report()
    report["max_tokens"] = 24
    for g in report["groups"]:
        g.update(seconds=1, peak_bytes=100)
    save(report, tmp_path)
    assert "32/32" in (tmp_path / "report.md").read_text()
    assert (tmp_path / "summary.json").is_file()
