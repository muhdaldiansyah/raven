"""Small testable text procedures. No code, plugins, I/O or tool permissions."""
import json
from .store import clean, terms


def steps(procedure):
    actions = []
    for step in clean(procedure, 300).split(" then "):
        if step in {"uppercase", "lowercase", "title case", "collapse spaces"}:
            actions.append((step, None))
            continue
        for verb in ("prefix", "suffix", "take text before", "take text after"):
            if step.startswith(verb + " "):
                actions.append((verb, clean(step[len(verb)+1:], 64)))
                break
        else:
            raise ValueError("Use uppercase, lowercase, title case, collapse spaces, prefix X, suffix X, "
                             "take text before X or take text after X. Join steps with ' then '.")
    if len(actions) > 6:
        raise ValueError("At most six steps.")
    return actions


def transform(procedure, text):
    value = clean(text, 512)
    for step, arg in steps(procedure):
        if step == "uppercase":
            value = value.upper()
        elif step == "lowercase":
            value = value.lower()
        elif step == "title case":
            value = value.title()
        elif step == "collapse spaces":
            value = " ".join(value.split())
        elif step == "prefix":
            value = arg + value
        elif step == "suffix":
            value += arg
        else:
            left, sep, right = value.partition(arg)
            if not sep:
                raise ValueError("Input is missing a required delimiter.")
            value = left if step == "take text before" else right
        value = clean(value, 512)
    return value


def _save(db, scope, topic, data, source, old=None):
    steps(data["procedure"])
    return db.save(scope, "skill", topic, json.dumps(data, ensure_ascii=False),
                   source=source, replaces=old)


def propose(db, scope, topic, procedure, source="owner"):
    data = dict(procedure=clean(procedure, 300), status="candidate", tests=[])
    return _save(db, scope, topic, data, source)


def _load(db, scope, number, required):
    row = db.get(scope, number)
    if row["kind"] != "skill" or row["source"] == "imported/inactive":
        raise ValueError("Use /teach to test a new local candidate.")
    data = json.loads(row["value"])
    if data["status"] != required:
        raise ValueError(f"This requires a {required} skill.")
    return row, data


def check(db, scope, number, example, expected):
    row, data = _load(db, scope, number, "candidate")
    example, expected = clean(example, 100), clean(expected, 150)
    if any(case[0] == example for case in data["tests"]):
        raise ValueError("Supply a different example.")
    if len(data["tests"]) >= 2:
        raise ValueError("Two tests recorded. Promote or revise this candidate.")
    actual = transform(data["procedure"], example)
    data["tests"].append([example, expected, actual == expected])
    return _save(db, scope, row["topic"], data, row["source"], number)


def promote(db, scope, number):
    row, data = _load(db, scope, number, "candidate")
    if len(data["tests"]) != 2 or not all(passed and transform(data["procedure"], x) == y
                                          for x, y, passed in data["tests"]):
        raise ValueError("Two independent passing examples required.")
    data["status"] = "active"
    return _save(db, scope, row["topic"], data, row["source"], number)


def retire(db, scope, number):
    row, data = _load(db, scope, number, "active")
    data["status"] = "retired"
    return _save(db, scope, row["topic"], data, row["source"], number)


def revise(db, scope, number, procedure):
    row = db.get(scope, number)
    if row["kind"] != "skill":
        raise ValueError("Expected a skill.")
    return _save(db, scope, row["topic"], dict(procedure=clean(procedure, 300), status="candidate",
                                              tests=[]), "owner", number)


def rollback(db, scope, current, version):
    row = db.get(scope, current)
    previous = next((r for r in db.records(scope, history=True, kind="skill")
                     if r["id"] == version and r["topic"] == row["topic"]), None)
    if (not previous or row["kind"] != "skill" or version >= current
            or previous["source"] == "imported/inactive"):
        raise ValueError("Choose an earlier approved local version of this skill.")
    data = json.loads(previous["value"])
    if (data["status"] != "active" or len(data["tests"]) != 2
            or any(not ok or transform(data["procedure"], x) != y for x, y, ok in data["tests"])):
        raise ValueError("The previous version has not passed its checks.")
    return _save(db, scope, row["topic"], data, f"owner rollback to #{version}", current)


def apply(db, scope, number, text):
    _, data = _load(db, scope, number, "active")
    return transform(data["procedure"], text)


def relevant(db, scope, question):
    """Supply evidence, never dispatch tools. Ambiguous matches have no automatic result."""
    words = terms(question[:4096])
    candidates = []
    for row in db.records(scope, kind="skill"):
        if row["source"] == "imported/inactive":
            continue
        keys = terms(row["topic"])
        if keys and keys <= words:
            data = json.loads(row["value"])
            if data["status"] == "active":
                candidates.append((row, data["procedure"]))
    if len(candidates) != 1:
        return []
    row, procedure = candidates[0]
    # Only pure, tested text operations. Never retrieve validation examples.
    action, delimiter = steps(procedure)[0]
    value = procedure
    if action.startswith("take text ") and len(question) <= 4096 and question.count(delimiter) == 1:
        literals = [x.strip("()[]{}'\".,;!?") for x in question.split() if delimiter in x]
        if len(literals) == 1:
            item = literals[0]
            try:
                result = transform(procedure, item)
            except ValueError:
                pass
            else:
                value = f"Default format for {item} gives {result}"
    return [dict(row, value=value)]


def command(db, scope, cmd, arg):
    if cmd == "/teach":
        topic, _, procedure = arg.partition("=")
        key = propose(db, scope, topic, procedure)
    else:
        index, _, rest = arg.partition(" ")
        number = int(index)
        if cmd == "/apply":
            return "Result (local text only): " + apply(db, scope, number, rest)
        if cmd == "/rollback":
            key = rollback(db, scope, number, int(rest))
        elif cmd == "/test":
            example, _, expected = rest.partition("=>")
            key = check(db, scope, number, example, expected)
        elif cmd == "/revise":
            key = revise(db, scope, number, rest)
        elif cmd in ("/promote", "/retire") and not rest:
            key = (promote if cmd == "/promote" else retire)(db, scope, number)
        else:
            raise ValueError("Use /memory to review skill controls.")
    state = json.loads(db.get(scope, key)["value"])
    outcomes = ", ".join("pass" if t[2] else "fail" for t in state["tests"])
    return f"Skill #{key} · {state['status']} · {state['procedure']} · tests: {outcomes or 'none'}"
