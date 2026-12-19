"""Paired, question-independent layout experiment on frozen public excerpts."""
import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
import re
import secrets
import subprocess
import sys
import time

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent))
import run
from audit import HERE, ROOT, checked_pdf, manifest
from raven.engine.context import _context_post

OPTIONS = dict(stream=True, stream_options={"include_usage": True}, max_tokens=512,
               temperature=0, seed=271828, n=1, cache_prompt=False)
FILES = ("evidence.json", "questions.json", "sources.md", "protocol.md", "study.py")
# Substrings used by the tokenizer analysis only, never by the renderer.
LANDMARKS = {
    "order": ("MUST NOT be greater", "H3_ID_ERROR"),
    "codes": ("a second stream", "0x0103"),
    "treaty": ("deposits its instrument", "each of the Parties"),
    "prior": ("Dec 11, 2024", "-599"),
    "bonds": ("Other securities³", "corporate bonds"),
    "bleu": ("41.8", "41.0"),
}


def load(name: str) -> dict:
    return json.loads((BASE / name).read_text())


def save(path: Path, value: object) -> None:
    with path.open("x") as stream:
        print(json.dumps(value, ensure_ascii=False, indent=2), file=stream)


def table(rows: list[list[str]], aligned: bool) -> str:
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    lines = []
    for cells in rows:
        if any("|" in cell or "\n" in cell for cell in cells):
            raise ValueError("Ambiguous cell boundary")
        fields = [s.ljust(w) for s, w in zip(cells, widths)] if aligned else cells
        lines.append(" | ".join(fields).rstrip())
    if aligned:
        lines.insert(1, "")
    return "\n".join(lines)


def render(source: dict, arm: str) -> str:
    """A and B share every content field, in source order."""
    if arm not in ("A", "B"):
        raise ValueError("Unknown arm")
    aligned = arm == "B"
    result = []
    for number, blocks in source["pages"].items():
        parts = []
        for block in blocks:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, list):
                parts.append(("\n" if aligned else " ").join(block))
            else:
                parts.append(table(block["rows"], aligned))
        result.append(f"[Physical PDF page {number}]\n" + ("\n\n" if aligned else "\n").join(parts))
    return "\n\n".join(result)


def verify() -> dict:
    sources = load("evidence.json")
    cases = load("questions.json")
    docs = {d["id"]: d for d in manifest() if d["split"] == "development"}
    if set(cases) != set(LANDMARKS) or set(sources) != {q["source"] for q in cases.values()}:
        raise ValueError("Unexpected design")
    for case in cases.values():
        if len(case["questions"]) != 3 or len(set(case["questions"])) != 3:
            raise ValueError("Need three distinct wordings")
    pdfs = {}
    for source in sources.values():
        doc = docs[source["document"]]
        checked_pdf(HERE / "corpus", doc)
        pdfs[doc["id"]] = doc["sha256"]
        pages = list(map(int, source["pages"]))
        if pages != sorted(set(pages)) or min(pages) < 1 or max(pages) > doc["pages"]:
            raise ValueError("Bad physical pages")
        a, b = (render(source, arm) for arm in "AB")
        if a == b or a.split() != b.split() or any(run.neutralize(s) != s for s in (a, b)):
            raise ValueError("Invalid layout contrast")
    return pdfs


def schedule() -> list[tuple[str, int, str]]:
    rng = random.Random(OPTIONS["seed"])
    pairs = [(case, i) for case in load("questions.json") for i in (1, 2, 3)]
    rng.shuffle(pairs)
    return [(case, i, arm) for j, (case, i) in enumerate(pairs) for arm in ("AB" if j % 2 else "BA")]


def messages(case: str, index: int, arm: str) -> list[dict]:
    task = load("questions.json")[case]
    source = load("evidence.json")[task["source"]]
    text = run.document_prompt(source["document"] + ".pdf", task["questions"][index - 1])
    text += " Be concise (aim for 80 words or fewer).\n\nAvailable PDF evidence follows.\n"
    return [dict(role="system", content=run.SYSTEM), dict(role="user", content=text + render(source, arm))]


def positions(port: int, payload: dict, case: str) -> dict:
    """Locate source bytes in the actual templated token sequence, including split UTF-8."""
    def post(route: str, body: dict) -> dict:
        return _context_post(port, route, body, deadline=time.monotonic() + 30, cancel_event=None)

    text = post("/apply-template", {k: v for k, v in payload.items() if k != "stream"})["prompt"]
    tokens = post("/tokenize", dict(content=text, add_special=True, parse_special=True, with_pieces=True))["tokens"]
    parts = [t["piece"].encode() if isinstance(t["piece"], str) else bytes(t["piece"]) for t in tokens]
    if b"".join(parts) != text.encode():
        raise ValueError("Token pieces did not round-trip")
    start = text.encode().index(b"[Physical PDF page ")
    spans = []
    for s in LANDMARKS[case]:
        offset = text.encode().index(s.encode(), start)
        end = 0
        for i, part in enumerate(parts):
            end += len(part)
            if end > offset:
                spans.append(i)
                break
    return dict(token_count=len(parts), landmarks=spans, distance=spans[1] - spans[0],
                prompt_sha256=sha256(text.encode()).hexdigest())


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def experiment(folder: Path) -> None:
    pdfs = verify()
    if git("status", "--porcelain"):
        raise ValueError("Record the experiment from a clean commit")
    folder.mkdir(parents=True)
    meta = dict(commit=git("rev-parse", "HEAD"), pdfs=pdfs, inputs={n: run.digest(BASE / n) for n in FILES},
                settings=OPTIONS, threads=4, reasoning="off", speculative="off", system=run.SYSTEM,
                checkpoint_sha256=run.MODEL_SHA256, platform=platform.platform(), python=platform.python_version(),
                harness_sha256=run.digest(HERE / "run.py"), server_sha256=run.digest(ROOT / "bin/llama/llama-server"))
    with run.runtime_for("llama.cpp", None, 4) as running:
        port, alias, child, _ = running.connection
        cap = run.control._runtime_capabilities(port)
        if cap.context != 32768 or running.identity.runtime != "llama.cpp b13041":
            raise ValueError("Unexpected runtime")
        meta.update(identity=asdict(running.identity), context=cap.context)
        save(folder / "config.json", meta)
        plan = []
        for case, index, arm in schedule():
            body = dict(model=alias, **OPTIONS, messages=messages(case, index, arm))
            measured = run.count_input(port, "llama.cpp", body)
            trace = positions(port, body, case)
            if measured != trace["token_count"] or measured + OPTIONS["max_tokens"] + run.CONTEXT_MARGIN > cap.context:
                raise ValueError("Token accounting failed")
            plan.append((case, index, arm, body, trace))
        print(f"Preflight verified for {len(plan)} prompts", flush=True)
        blind = []
        with (folder / "rows.jsonl").open("x") as stream:
            for j, (case, index, arm, body, trace) in enumerate(plan, 1):
                start = time.monotonic()
                reply = run._stream_completion(port, alias, body, child_poll=child.poll,
                                               timeout_seconds=running.profile.turn_seconds)
                ticket = secrets.token_hex(6)
                row = dict(case=case, wording=index, arm=arm, ticket=ticket, **trace, finish=reply.finish,
                           input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                           seconds=round(time.monotonic() - start, 3), answer=reply.text)
                print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
                if (reply.finish not in ("stop", "length") or reply.tool_calls
                        or reply.input_tokens != trace["token_count"] or reply.output_tokens is None):
                    raise ValueError("Invalid generation, retain the partial run")
                blind.append(dict(ticket=ticket, case=case, wording=index, answer=reply.text))
                print(f"Completed {j}/{len(plan)}", flush=True)
    secrets.SystemRandom().shuffle(blind)
    save(folder / "masked.json", blind)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", help="New folder name below the ignored runs directory")
    args = parser.parse_args()
    if args.run:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run):
            parser.error("Invalid run name")
        experiment(HERE / "runs" / args.run)
    else:
        print(verify())
