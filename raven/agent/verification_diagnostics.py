"""Bounded observations and deterministic next-action guidance for verification."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from .registry import bound_tool_output

_KIND = re.compile(r"[A-Za-z_]\w{0,58}(?:Error|Exception)|shape_mismatch|Exception|Error")
_TRACE_FRAME = re.compile(r'^\s*File "([^"]+)", line ([0-9]{1,8})(?:, in .*)?$')
_EXCEPTION_LINE = re.compile(r"^([A-Za-z_]\w{0,70})(?:: (.*))?$")
_IDENTIFIER = r"[A-Za-z_]\w{0,63}"
_TYPE = rf"'(?:{_IDENTIFIER}\.)?{_IDENTIFIER}'"
_SAFE_EXCEPTION_MESSAGES = {
    "TypeError": re.compile(rf"unsupported operand type\(s\) for [^\w\s]{{1,3}}: {_TYPE} and {_TYPE}"
                            rf"|can only concatenate {_IDENTIFIER} \(not {_TYPE}\) to {_IDENTIFIER}"
                            rf"|{_TYPE} object is not (?:subscriptable|iterable|callable)"
                            rf"|can't multiply sequence by non-int of type {_TYPE}"),
    "NameError": re.compile(rf"name '{_IDENTIFIER}' is not defined"),
    "UnboundLocalError": re.compile(rf"cannot access local variable '{_IDENTIFIER}' where it is not associated with a value"
                                   rf"|local variable '{_IDENTIFIER}' referenced before assignment"),
    "IndexError": re.compile(r"(?:list|tuple|string) index out of range"),
    "ZeroDivisionError": re.compile(r"(?:float |integer )?(?:division|modulo) by zero"),
    "ModuleNotFoundError": re.compile(r"No module named '[A-Za-z_][\w.]{0,63}'"),
}
_ABSOLUTE_PATH = re.compile(r"(?<![\w./\\])(?:[A-Za-z]:[\\/]|/(?=[A-Za-z0-9_.~-]))[^\s<>'\"]+")
_CREDENTIAL = re.compile(
    r"(?i)\b(?:api[-_ ]?key|access[-_ ]?token|token|password|secret|authorization)\s*[:=]\s*[^\r\n]+"
    r"|\bbearer\s+\S+|\b(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_\-]{10,}"
)
_PEM = re.compile(r"-----BEGIN [^\r\n]*PRIVATE KEY-----.*", re.DOTALL)
_GUIDANCE = {
    "NameError": "Inspect the definition, spelling, and scope of the referenced name.",
    "UnboundLocalError": "Inspect where the local variable is assigned before it is used.",
    "TypeError": "Inspect the operand types in the reported expression. Trace their values to the enclosing operation.",
    "IndexError": "Inspect collection lengths and index boundaries at the reported expression.",
    "ImportError": "Check the dependency requirements and permitted imports.",
    "ModuleNotFoundError": "Check the dependency requirements and permitted imports.",
    "IndentationError": "Check the block indentation at the reported line and its enclosing statement.",
    "TabError": "Use consistent indentation in the affected block.",
    "FileNotFoundError": "Check the required input path before retrying. Do not invent missing data.",
    "SyntaxError": "Inspect the reported source region and its syntax structure.",
    "AssertionError": "Compare the observed behavior with the failed assertion.",
    "shape_mismatch": "Compare the expected and observed dimensions and inspect where the shape changes.",
    "ZeroDivisionError": "Inspect how the divisor is computed and when it can be zero.",
    "NO_CHANGE": "Propose a targeted edit that changes the source.",
}


@dataclass(frozen=True)
class Diagnostic:
    kind: str
    message: str = ""
    path: str = ""
    line: int | None = None
    check: str = ""
    expected: str = ""
    observed: str = ""


def safe_detail(text: str, limit: int) -> str:
    safe = _PEM.sub("[redacted key]", text)
    safe = _CREDENTIAL.sub("[redacted credential]", safe)
    safe = _ABSOLUTE_PATH.sub("[external path]", safe)
    safe = "".join(char if char.isprintable() or char in "\n\t" else " " for char in safe)
    return bound_tool_output(safe, max_bytes=limit)[0]


def _safe_python_message(kind: str, message: str) -> str:
    rule = _SAFE_EXCEPTION_MESSAGES.get(kind)
    return message if rule is not None and rule.fullmatch(message) else ""


def python_failure(stderr: str, root: Path | None, target: str) -> Diagnostic | None:
    """Recognize a Python traceback and expose only its target frame and safe exception text."""
    lines = stderr.strip().splitlines()
    if not lines:
        return None
    exception = _EXCEPTION_LINE.fullmatch(lines[-1])
    if exception is None or not _KIND.fullmatch(exception[1]):
        return None
    frames = []
    for line in reversed(lines[:-1]):
        frame = _TRACE_FRAME.fullmatch(line)
        if frame:
            frames.append(frame)
        elif line == "Traceback (most recent call last):":
            break
    if not frames and "Traceback (most recent call last):" not in lines:
        return None
    for frame in frames:
        observed = Path(frame[1])
        if (observed == Path(target) or root is not None and (observed == root / target)):
            return Diagnostic(exception[1], _safe_python_message(exception[1], exception[2] or ""),
                              target, int(frame[2]))
    return Diagnostic(exception[1], _safe_python_message(exception[1], exception[2] or ""))


def declared_failure(raw: object, checks: dict[str, str], target: str) -> Diagnostic:
    if not isinstance(raw, dict) or set(raw) - Diagnostic.__dataclass_fields__.keys():
        raise ValueError("Invalid failure observation.")
    kind = raw.get("kind", "")
    text_fields = [raw.get(key, "") for key in ("message", "path", "check", "expected", "observed")]
    if not isinstance(kind, str) or not _KIND.fullmatch(kind) or not all(isinstance(item, str) for item in text_fields):
        raise ValueError("Invalid failure kind or text.")
    message, path, check, expected, observed = text_fields
    line = raw.get("line")
    if ((line is not None and (type(line) is not int or not 1 <= line <= 99999999))
            or (check and checks.get(check) != "FAIL")):
        raise ValueError("Failure must refer to a failed check and valid line number.")
    return Diagnostic(kind, safe_detail(message, 160), target if path and path == target else "",
                      line if path and path == target else None, check,
                      safe_detail(expected, 100), safe_detail(observed, 100))


def describe_failure(failure: Diagnostic, source: bytes | None, *, rejected: bool) -> str:
    path = safe_detail(failure.path, 150).replace("\n", " ")
    location = f" at {'candidate' if rejected else 'workspace'} {path}:{failure.line}" if failure.line else ""
    check = f" [{failure.check}]" if failure.check else ""
    text = f"Observed{check}: {failure.kind}{location}"
    if failure.message:
        text += f" — {failure.message}"
    if failure.line and source is not None:
        lines = source.decode("utf-8", errors="replace").splitlines()
        if failure.line <= len(lines):
            text += f"\nFailing source: {safe_detail(lines[failure.line - 1].strip(), 140)}"
    if failure.expected:
        text += f"\nExpected: {failure.expected}"
    if failure.observed:
        text += f"\nObserved behavior: {failure.observed}"
    return text


def next_action(kind: str = "", progress: str = "", attempts: int = 0) -> str:
    advice = _GUIDANCE.get(kind, "")
    if not advice and progress == "REGRESSED":
        advice = "Inspect the edit's effect on checks that passed before."
    if not advice and progress == "UNCHANGED":
        advice = "Reconsider the hypothesis behind this edit before changing more code."
    if attempts == 2:
        return f"{advice} Propose a materially different targeted edit.".strip()
    if attempts == 3:
        return (f"{advice} Use a different diagnostic approach. Read only the relevant lines "
                "and trace the inputs to the failed operation before editing.").strip()
    if attempts >= 4:
        return "Stop editing and report the unresolved failure. The accepted source is unchanged by this candidate."
    if attempts == 1 and advice:
        return f"{advice} Use that evidence to choose your next edit."
    return advice
