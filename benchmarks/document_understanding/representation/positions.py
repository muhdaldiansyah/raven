"""Replay input tokenization only. Check whether layout moved any content word."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import time

import study
import review
from raven.engine.context import _context_post


def tokenize(port: int, alias: str, row: dict) -> tuple[list[int], list[tuple[str, int]]]:
    def post(route: str, body: dict) -> dict:
        return _context_post(port, route, body, deadline=time.monotonic() + 30, cancel_event=None)

    messages = study.messages(row["case"], row["wording"], row["arm"])
    body = dict(model=alias, messages=messages, **study.OPTIONS)
    del body["stream"]
    prompt = post("/apply-template", body)["prompt"]
    if sha256(prompt.encode()).hexdigest() != row["prompt_sha256"]:
        raise ValueError("Template replay changed the prompt")
    tokens = post("/tokenize", dict(content=prompt, add_special=True, parse_special=True, with_pieces=True))["tokens"]
    pieces = [t["piece"].encode() if isinstance(t["piece"], str) else bytes(t["piece"]) for t in tokens]
    if len(tokens) != row["input_tokens"] or b"".join(pieces) != prompt.encode():
        raise ValueError("Tokenization changed since inference")
    token_at = [i for i, piece in enumerate(pieces) for _ in piece]
    start = prompt.encode().index(b"[Physical PDF page ")
    end = start + len(messages[-1]["content"].split("evidence follows.\n", 1)[1].encode())
    words = [(m[0].decode(), token_at[start + m.start()]) for m in re.finditer(rb"\S+", prompt.encode()[start:end])]
    return [token["id"] for token in tokens], words


def compare(a: list[tuple[str, int]], b: list[tuple[str, int]]) -> dict:
    if [word for word, _ in a] != [word for word, _ in b]:
        raise ValueError("Evidence sequence changed")
    shifts = [j - i for (_, i), (_, j) in zip(a, b)]
    return dict(fields=len(a), moved=sum(s != 0 for s in shifts), min_shift=min(shifts), max_shift=max(shifts))


def replay(folder: Path) -> list[dict]:
    rows = review.load(folder / "rows.jsonl")
    if [(r["case"], r["wording"], r["arm"]) for r in rows] != study.schedule():
        raise ValueError("Incomplete run")
    result = []
    with study.run.runtime_for("llama.cpp", None, 4) as running:
        port, alias, _, _ = running.connection
        for x, y in zip(rows[::2], rows[1::2]):
            a, b = (x, y) if x["arm"] == "A" else (y, x)
            ids_a, words_a = tokenize(port, alias, a)
            ids_b, words_b = tokenize(port, alias, b)
            if ids_a == ids_b:
                raise ValueError("Tokenizer erased the intervention")
            changed = sum(i != j for i, j in zip(ids_a, ids_b)) if len(ids_a) == len(ids_b) else None
            result.append(dict(case=a["case"], wording=a["wording"], prompt_delta=len(ids_b) - len(ids_a),
                               different_ids_at_equal_length=changed, **compare(words_a, words_b)))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=study.BASE)
    print(json.dumps(replay(parser.parse_args().folder), indent=2))
