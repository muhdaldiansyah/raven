"""Verify the published M2 archives without an inference runtime or corpus."""
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
DIRECTION = HERE / "ir-direction-note-m2"
QUOTE = HERE / "ir-operand-quote-m2"
ECB = HERE / "ir-ecb-replication-m2"
RUNTIME_KEYS = ("checkpoint_sha256", "server_sha256", "platform", "python", "runtime",
                "settings", "context", "profile_args", "reasoning", "speculation", "commit")
TRACE_KEYS = ("prompt_sha256", "token_count", "landmarks", "distance")


def read(path):
    return json.loads(path.read_text())


def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def verify_hashes(folder, pins):
    for name, expected in pins.items():
        assert digest(folder / name) == expected, (folder.name, name)


def pair_key(row):
    return row["case"], row["wording"]


def pair_plan(plan):
    pairs = {}
    for row in plan:
        pair = pairs.setdefault(pair_key(row), {})
        assert row["arm"] not in pair
        pair[row["arm"]] = row["messages"]
    assert len(pairs) == 6 and all(set(pair) == {"control", "treatment"} for pair in pairs.values())
    return pairs


def verify_suffix(control, treatment, suffix):
    assert len(control) == len(treatment) == 2
    assert control[0] == treatment[0]
    assert treatment[1] == dict(control[1], content=control[1]["content"] + suffix)


def verify_requests(direction, quote, ecb):
    original = pair_plan(direction["plan"])
    prefix = "\n\nTable convention (diagnostic note): "
    for pair in original.values():
        a, b = pair["control"], pair["treatment"]
        assert len(a) == len(b) == 2 and a[0] == b[0]
        common, a_note = a[1]["content"].rsplit(prefix, 1)
        other, b_note = b[1]["content"].rsplit(prefix, 1)
        assert common == other and "compares" in a_note and "equals" in b_note
        assert a_note.replace("compares", "equals").replace(" with ", " minus ") == b_note
    assert {pair_key(row) for row in quote["plan"]} == original.keys() and len(quote["plan"]) == 6
    for row in quote["plan"]:
        assert row["control"] == original[pair_key(row)]["treatment"]
        verify_suffix(row["control"], row["treatment"], quote["treatment_suffix"])
    for pair in pair_plan(ecb["plan"]).values():
        verify_suffix(pair["control"], pair["treatment"], ecb["treatment_suffix"])
    assert "297,707" not in quote["treatment_suffix"] and "139,001" not in ecb["treatment_suffix"]


def verified_run(folder, plan, traces, count):
    for manifest in ("freeze.json", "review-freeze.json"):
        verify_hashes(folder, read(folder / manifest))
    blind = read(folder / "blind.json")
    assert len(blind) == 12 and all(set(row) == {"ticket", "case", "wording", "question", "answer"} for row in blind)
    actual = records(folder / "generations.jsonl")
    attempts = records(folder / "attempts.jsonl")
    assert len(actual) == len(plan) == len(traces) == len(attempts) == count
    for index, (row, entry, trace, attempt) in enumerate(zip(actual, plan, traces, attempts, strict=True), 1):
        assert pair_key(row) == pair_key(entry) and row.get("arm", "treatment") == entry.get("arm", "treatment")
        assert attempt["ticket"] == row["ticket"] and attempt["index"] == index
        assert {key: row[key] for key in TRACE_KEYS} == trace
        assert row["input_tokens"] == trace["token_count"] and row["finish"] == "stop"
    regenerated = subprocess.check_output([sys.executable, "-B", str(folder / "summarize.py")])
    assert regenerated == (folder / "results.json").read_bytes(), folder.name
    result = json.loads(regenerated)
    print(f"{folder.name}: {count} generations, {len(result['pairs'])} pairs, identical score report")
    return actual


def traces_by_pair(folder):
    pairs = read(folder / "preflight.json")
    assert len(pairs) == 6
    return {pair_key(row): row for row in pairs}


def main():
    direction, quote, ecb = (read(folder / "inputs.json") for folder in (DIRECTION, QUOTE, ECB))
    assert all(direction[key] == quote[key] == ecb[key] for key in RUNTIME_KEYS)
    identities = [read(folder / "server.json")["identity"] for folder in (DIRECTION, QUOTE, ECB)]
    assert identities[0] == identities[1] == identities[2]
    verify_requests(direction, quote, ecb)
    verify_hashes(DIRECTION, quote["archive_digests"])

    direction_traces = read(DIRECTION / "preflight.json")
    assert all(row["delta"] == 0 for row in direction_traces["paired_counts"])
    original = verified_run(DIRECTION, direction["plan"], direction_traces["traces"], 12)
    controls = {pair_key(row): row for row in original if row["arm"] == "treatment"}
    quote_traces = traces_by_pair(QUOTE)
    for key, pair in quote_traces.items():
        archived = controls[key]
        assert pair["control_ticket"] == archived["ticket"] and pair["delta"] == 95
        assert {field: archived[field] for field in TRACE_KEYS} == pair["control"]
    verified_run(QUOTE, quote["plan"], [quote_traces[pair_key(row)]["treatment"] for row in quote["plan"]], 6)

    ecb_traces = traces_by_pair(ECB)
    assert all(row["delta"] == 70 for row in ecb_traces.values())
    verified_run(ECB, ecb["plan"], [ecb_traces[pair_key(row)][row["arm"]] for row in ecb["plan"]], 12)
    print("Frozen requests, review digests, six reused controls and token traces verified.")


if __name__ == "__main__":
    main()
