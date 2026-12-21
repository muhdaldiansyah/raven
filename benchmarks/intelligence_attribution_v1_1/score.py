"""Offline grading. Only Tetra's sandbox worker can execute a candidate."""

import ast
import hashlib
import json
import re

from benchmarks.model_evaluation_v1.tasks import CASES, grade
from experiments.tetra.pyv2.evaluator import execute

from .fresh import FRESH

KEYS = {key: expected for key, _, expected, _ in CASES + FRESH}
# Fail closed. Only add a digest after reviewing its forward pass, hidden layer,
# trainable weights, training loop, gradients and prediction data flow.
REVIEWED_TRAINING = frozenset()

SHAPES = {
    "logic1": "yes|no",
    "logic2": "ya|tidak",
    "logic3": "[a-z]",
    "logic5": "ya|tidak",
    "logic6": "yes|no",
    "step1": r"\d+,\d+",
    "step2": r"\w+-\w+-\w+",
    "step3": r"\d+(?:,\d+)+",
    "format2": r"\w+/\w+",
    "evidence1": r"unknown|\d{4}-\d{2}-\d{2}",
    "evidence2": r"\d+",
    "evidence3": "pass|fail|unknown",
}


def unfence(text):
    block = re.fullmatch(
        r"```(?:python|py|json)?\s*\n(.*?)\n```", text, re.DOTALL | re.IGNORECASE
    )
    return block[1].strip() if block else text


def parsed(text):
    try:
        data = json.loads(text)
        if (
            isinstance(data, dict)
            and isinstance(data.get("name"), str)
            and isinstance(data.get("arguments"), dict)
        ):
            return data["name"], data["arguments"]
    except (TypeError, ValueError):
        pass
    return None, None


def python_shape(source):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return False
    return any(isinstance(node, ast.FunctionDef) for node in tree.body) and not any(
        isinstance(node, (ast.Import, ast.ImportFrom)) for node in ast.walk(tree)
    )


def xor_checks(source, verdict):
    # Repeat only executable cases using a single fresh worker per independent assertion.
    try:
        ast.parse(source)
        syntax = True
    except (SyntaxError, ValueError):
        syntax = False
    result = {"syntax": syntax, "predictions": None, "training": False}
    if verdict in ("pass", "wrong"):
        prefix = source + "\np=train()\n"
        valid = "assert type(p) is list and len(p)==4 and all(type(x) in (int,float) and 0<=x<=1 for x in p)"
        if execute(prefix + valid) == "pass":
            result["predictions"] = [
                execute(prefix + f"assert (p[{i}]>=0.5)=={y}") == "pass"
                for i, y in enumerate((0, 1, 1, 0))
            ]
        result["training"] = (
            hashlib.sha256(source.encode()).hexdigest() in REVIEWED_TRAINING
        )
    return result


def score(row):
    key, text = row["key"], row["text"].strip()
    expected = KEYS[key]
    verdict = grade(key, text, expected)
    extra = {}
    bare = unfence(text)
    if key.startswith(("code", "debug", "xor")):
        shape = python_shape(text)
        if key == "xor":
            extra = xor_checks(bare, verdict)
            if verdict == "pass" and not (
                extra["training"] and extra["predictions"] == [True] * 4
            ):
                verdict = "unverified training"
        semantic = verdict == "pass"
    elif key.startswith("tool"):
        name, args = parsed(bare)
        shape = parsed(text)[0] is not None
        extra.update(selection=name == expected[0], arguments=args == expected[1])
        semantic = (name, args) == expected
        proposals = [p for call in row["calls"] for p in call["proposals"]]
        if proposals:
            try:
                extra["first_native"] = (
                    proposals[0][0],
                    json.loads(proposals[0][1]),
                ) == expected
                extra["native"] = len(proposals) == 1 and extra["first_native"]
            except ValueError:
                extra["native"] = False
    else:
        pattern = (
            r"[+-]?\d+(?:[.,]\d+)?"
            if key.startswith(("math", "arith"))
            else r"[^\W\d_]+"
        )
        shape = bool(re.fullmatch(SHAPES.get(key, pattern), text, re.IGNORECASE))
        normalized = re.sub(
            r"\s*([,/-])\s*", r"\1", bare.strip(" \"'`*").removesuffix(".")
        )
        # Explanations count only with a completed, explicit conclusion. Do not
        # match arbitrary occurrences in reasoning, examples or truncated output.
        if row["finish"] == "stop":
            last = bare.splitlines()[-1].strip() if bare else ""
            emphasized = re.fullmatch(r"\*\*(.+)\*\*\.?", last)
            if emphasized:
                last = normalized = emphasized[1]
            conclusion = re.search(
                r"(?:\bis |\badalah |^(?:answer|result|jawab|jawaban|hasil): *| = )([*\w,+-]+)\.?$",
                last,
                re.IGNORECASE,
            )
            if conclusion:
                normalized = conclusion[1].strip("*")
        semantic = normalized.casefold() == expected.casefold()
    return dict(
        verdict=verdict,
        passed=verdict == "pass",
        shape=shape,
        semantic=semantic,
        **extra,
    )
