"""Replay the equals-minus control and generate six operand-quote treatments."""
from dataclasses import asdict
import json
from pathlib import Path
import platform
import random
import secrets
import subprocess
import sys
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "ir-direction-note-m2"
sys.path.insert(0, str(PRIOR))
import experiment as direction

study = direction.study
digest = direction.digest
FROZEN = ("rubric.md", "quote_probe.py", "inputs.json")
PRIOR_FILES = ("freeze.json", "experiment.py", "inputs.json", "preflight.json", "generations.jsonl", "server.json")


def load(folder, name):
    return json.loads((folder / name).read_text())


def save(name, value):
    study.save(HERE / name, value)


def metadata():
    server = study.ROOT / "bin/llama/llama-server"
    model = study.ROOT / "models" / study.run.MODEL_FILE
    return dict(checkpoint_sha256=digest(model), server_sha256=digest(server),
                platform=platform.platform(), python=platform.python_version(),
                runtime=subprocess.check_output([str(server), "--version"], stderr=subprocess.STDOUT, text=True).strip(),
                settings=study.OPTIONS, context=direction.PROFILE.context,
                profile_args=list(direction.PROFILE.args), reasoning="off", speculation="off")


def matched_receive_config():
    old = load(PRIOR, "inputs.json")
    current = metadata()
    assert current == {key: old[key] for key in current}, "Archive runtime or checkpoint configuration does not match"
    return old, current


def freeze():
    old, current = matched_receive_config()
    archive_freeze = load(PRIOR, "freeze.json")
    assert archive_freeze == {name: digest(PRIOR / name) for name in archive_freeze}
    cfg = study.load("config.json")
    assert study.verify() == cfg["pdfs"] and old["pdf_sha256"] == cfg["pdfs"]["fed2024"]
    source = study.load("evidence.json")["custody"]
    excerpt = direction.diagnostic.transform(source)
    row = next(line for line in excerpt.splitlines() if line.strip().startswith("Federal agency debt and mortgage-backed securities² |"))
    columns = row.split(" | ")
    assert len(columns) == 5 and columns[1].endswith("]] 297,108") and columns[2].endswith("]]] -599")
    quote = ("\n\nTable excerpt (two columns):\n[Physical PDF page 3]\n"
             "1A. Memorandum Items\nMillions of dollars\n" + " | ".join(columns[:3]))
    assert "297,707" not in quote and "297707" not in quote
    plan = []
    for row in old["plan"]:
        if row["arm"] != "treatment":
            continue
        case, wording = row["case"], row["wording"]
        base = direction.diagnostic.request(case, wording, "frozen-alias", True)["messages"]
        expected_user = base[1]["content"] + direction.PREFIX + direction.NOTES["treatment"]
        control = row["messages"]
        assert control == [base[0], dict(base[1], content=expected_user)]
        plan.append(dict(case=case, wording=wording, control=control,
                         treatment=[control[0], dict(control[1], content=control[1]["content"] + quote)]))
    assert {(p["case"], p["wording"]) for p in plan} == {(c, i) for c in direction.CASES for i in (1, 2, 3)}
    random.Random(20261220).shuffle(plan)
    save("inputs.json", dict(**current, commit=study.git("rev-parse", "HEAD"), pdf_sha256=old["pdf_sha256"],
                             archive="ir-direction-note-m2", randomization_seed=20261220,
                             archive_digests={name: digest(PRIOR / name) for name in PRIOR_FILES},
                             treatment_suffix=quote, plan=plan))
    save("freeze.json", {name: digest(HERE / name) for name in FROZEN})
    for name in (*FROZEN, "freeze.json"):
        (HERE / name).chmod(0o444)


def run():
    frozen = load(HERE, "inputs.json")
    assert load(HERE, "freeze.json") == {name: digest(HERE / name) for name in FROZEN}
    assert frozen["archive_digests"] == {name: digest(PRIOR / name) for name in PRIOR_FILES}
    _, current = matched_receive_config()
    assert current == {key: frozen[key] for key in current}
    from_archive = [json.loads(line) for line in (PRIOR / "generations.jsonl").read_text().splitlines()]
    archived = {(r["case"], r["wording"]): r for r in from_archive if r["arm"] == "treatment"}
    assert len(from_archive) == 12 and len(archived) == 6
    settings = frozen["settings"]
    questions = study.load("questions.json")
    blind, key, accepted, planned = [], {}, [], []

    def mask(row, arm, origin):
        ticket = secrets.token_hex(6)
        case, wording = row["case"], row["wording"]
        blind.append(dict(ticket=ticket, case=case, wording=wording,
                          question=questions[case]["questions"][wording-1], answer=row["answer"]))
        key[ticket] = dict(arm=arm, origin=origin, source_ticket=row["ticket"])

    with patch.object(study.run.server, "resolve", return_value=direction.PROFILE):
        with study.run.runtime_for("llama.cpp", None, 4) as running:
            port, alias, child, _ = running.connection
            identity = asdict(running.identity)
            assert identity == load(PRIOR, "server.json")["identity"]
            assert study.run.control._runtime_capabilities(port).context == frozen["context"]
            assert running.profile.args == tuple(frozen["profile_args"])
            for flag, value in {"--threads": "4", "--threads-batch": "4", "--reasoning": "off",
                                "--spec-type": "none", "--cache-ram": "0", "--parallel": "1"}.items():
                assert child.args[child.args.index(flag) + 1] == value
            assert "--no-cache-prompt" in child.args
            assert Path(child.args[0]).resolve() == (study.ROOT / "bin/llama/llama-server").resolve()
            save("server.json", dict(identity=identity, pid=child.pid))
            for row in frozen["plan"]:
                case, wording = row["case"], row["wording"]
                previous = archived[case, wording]
                control = dict(model=alias, **settings, messages=row["control"])
                trace = study.positions(port, control, case)
                assert all(previous[k] == v for k, v in trace.items()), (case, wording, "control digest or positions")
                assert study.run.count_input(port, "llama.cpp", control) == previous["input_tokens"] == trace["token_count"]
                assert previous["finish"] == "stop"
                body = dict(model=alias, **settings, messages=row["treatment"])
                candidate = study.positions(port, body, case)
                count = study.run.count_input(port, "llama.cpp", body)
                assert count == candidate["token_count"] and count + settings["max_tokens"] < frozen["context"]
                assert candidate["landmarks"] == trace["landmarks"]
                accepted.append(dict(case=case, wording=wording, control=trace, treatment=candidate,
                                     control_ticket=previous["ticket"], delta=count-trace["token_count"]))
                planned.append((case, wording, body, candidate))
                mask(previous, "control", "archive")
            save("preflight.json", accepted)
            print(f"Verified all six archived controls. Quote token deltas: {[r['delta'] for r in accepted]}", flush=True)
            with (HERE / "attempts.jsonl").open("x") as attempts, (HERE / "generations.jsonl").open("x") as responses:
                for i, (case, wording, body, trace) in enumerate(planned, 1):
                    ticket = secrets.token_hex(6)
                    print(json.dumps(dict(index=i, ticket=ticket)), file=attempts, flush=True)
                    start = time.monotonic()
                    reply = study.run._stream_completion(port, alias, body, child_poll=child.poll,
                                                         timeout_seconds=running.profile.turn_seconds)
                    record = dict(ticket=ticket, case=case, wording=wording, **trace, finish=reply.finish,
                                  input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                                  seconds=round(time.monotonic() - start, 3), answer=reply.text)
                    print(json.dumps(record, ensure_ascii=False), file=responses, flush=True)
                    assert reply.finish in ("stop", "length") and not reply.tool_calls
                    assert reply.input_tokens == trace["token_count"] and reply.output_tokens is not None
                    mask(record, "treatment", "new")
                    print(f"Completed {i}/6", flush=True)
    secrets.SystemRandom().shuffle(blind)
    save("blind.json", blind)
    save("key.json", key)
    print("Server stopped. Twelve masked responses saved.", flush=True)


if __name__ == "__main__":
    {"freeze": freeze, "run": run}[sys.argv[1]]()
