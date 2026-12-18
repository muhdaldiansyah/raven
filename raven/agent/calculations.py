"""Checked operations in a conversation. No shell, code evaluation or database."""
from collections import Counter
from decimal import Decimal, Inexact, localcontext
import os
import re

from raven.chat.table import MAX_BYTES, conversational_view, mentions, project, read_table
from raven.errors import RavenError
from .registry import MAX_TOOL_OUTPUT_BYTES, Evidence, ToolResult
from .workspace import READ_FLAGS, Workspace, WorkspaceError

_LITERAL = r"(?:0|[1-9][0-9]{0,23})(?:\.[0-9]{1,12})?"
_REFERENCE = r"E[1-9][0-9]{0,5}"
_MAX_EVIDENCE = 12  # values per result, the most calculate can combine
CALCULATION_STEPS = ("For multi-step arithmetic, first call calculate for the intermediate result "
                     "without parentheses. Then use its result ID in the next call.")
# Lex decimal tokens, including precision beyond the input limit. Skip IDs and list markers.
_ANSWER_NUMBER = re.compile(
    r"(?m)^[ \t]*\d+[.)][ \t]+|(?<!\w)([+−-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
    r"(?:[eE][+−-]?\d{1,9})?)"
)


def unsupported_numbers(text, results, consumed, workspace):
    """Check decimal values, without inferring the intended operation from prose."""
    numbers = {Decimal(n.replace(",", "").replace("−", "-")) for n in _ANSWER_NUMBER.findall(text) if n}
    if not numbers:
        return set()
    values = {Decimal(item.value) for item in results
              if all(_unchanged(workspace, path, stamp) for path, stamp in item.sources)}
    # Operands can appear alongside results, but cannot substitute for a result.
    if numbers.isdisjoint(values):
        return numbers
    return numbers - values - {Decimal(n) for n in consumed}


def calculate(args, cancel, question, evidence=None, workspace: Workspace | None = None):
    """Small exact sums of products. The model chooses operators and references, never the values."""
    expression = args["expression"].strip()
    if len(expression) > 512 or len(question.encode()) > 4096:
        raise RavenError("Arithmetic expression or request too long")
    operands = re.findall(r"[0-9]+(?:\.[0-9]+)?", question)
    parts = re.split(r" *([+*-]) *", expression)
    numbers = parts[::2]
    references = [n for n in numbers if re.fullmatch(_REFERENCE, n)]
    literals = [n for n in numbers if not re.fullmatch(_REFERENCE, n)]
    guidance = CALCULATION_STEPS if "(" in expression else ""
    if not references and len(operands) < 2:
        reason = ("Use result IDs like " + ", ".join(evidence) + " instead of copying tool values."
                  if evidence else "Calculation requires at least two numbers in the current request.")
        return ToolResult(False, "", reason, effect_status="error", code="INAPPLICABLE",
                          guidance=guidance if evidence else "")
    grounded = (Counter(literals) <= Counter(operands) if references
                else sorted(literals) == sorted(operands))
    if (not 2 <= len(numbers) <= 12 or not grounded
            or any(not re.fullmatch(_LITERAL, n) for n in literals)):
        raise RavenError("Combine 2 to 12 operands with +, - or * only. Use numbers from the current question "
                         "once each or result IDs like E1. " + (guidance or "Report a single result directly."))
    known = evidence or {}
    if unknown := sorted({r for r in references if r not in known}):
        raise RavenError(f"Unknown result ID {', '.join(unknown)}. Run the query again for a current ID.")
    sources = {source for r in references for source in known[r].sources}
    for path, fingerprint in sources:
        if workspace is None or not _unchanged(workspace, path, fingerprint):
            raise RavenError(f"{path} changed after it was measured. Query it again for a current value.")
    values = [known[n].value if n in references else n for n in numbers]
    # 440 digits hold 12 literals of 36 significant digits. Longer results are an error, never rounded.
    with localcontext(prec=440) as context:
        context.traps[Inexact] = True
        try:
            total, term = Decimal(0), Decimal(values[0])
            for op, n in zip(parts[1::2], values[1:]):
                if op == "*":
                    term *= Decimal(n)
                else:
                    total += term
                    term = Decimal(n) if op == "+" else -Decimal(n)
            value = format(total + term, "f")
        except Inexact:
            raise RavenError("The exact result needs more digits than the calculator keeps") from None
    shown = expression if not references else (
        f"{expression} = {re.sub(_REFERENCE, lambda m: known[m.group()].value, expression)}")
    return ToolResult(True, value, summary=f"{shown} = {value}", references=tuple(references),
                      evidence=(Evidence(value, tuple(sorted(sources)), expression),), consumed=frozenset(literals))


def _unchanged(workspace: Workspace, path: str, fingerprint) -> bool:
    """Compare file identity and change times as the read measured them, without reading the file again."""
    try:
        fd = os.open(workspace.resolve_path(path), READ_FLAGS)
    except (OSError, WorkspaceError):
        return False
    try:
        st = os.fstat(fd)
    finally:
        os.close(fd)
    return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size) == fingerprint[:5]


def query_csv(workspace: Workspace, args, cancel, question):
    path = args["path"]
    if not path.lower().endswith(".csv"):
        raise RavenError("A CSV path is required")
    if len(args.get("view", "")) > 2048 or len(question.encode()) > 4096:
        raise RavenError("CSV view or request too long")
    target = workspace.resolve_path(path)
    raw, metadata = workspace._read_bytes_safe(target, MAX_BYTES)
    table = read_table(raw)
    if cancel is not None and cancel.is_set():
        raise KeyboardInterrupt
    view = args.get("view", "").strip()
    source = workspace.rel(target)
    schema = f"{table.schema}, {len(table.rows)} rows"
    totals = "For separate totals use query_csv with SELECT key, SUM(column) FROM data GROUP BY key."
    guidance = ("For a calculation call query_csv with both path and view. Use only the listed columns. "
                f"{totals} If unsupported, say so instead of guessing.")
    if not view:
        return ToolResult(
            True, schema, target_path=source, summary=f"{source} {schema}", code="CSV_SCHEMA",
            guidance="These are columns only. " + guidance,
        )
    try:
        view = conversational_view(table, path, view)
        # Numbers left for later arithmetic are accounted for at the end of the request.
        answer = project(table, question, view, calculate=None, defer=True)
    except RavenError as exc:
        return ToolResult(False, "", f"{schema}. {exc}", effect_status="error", guidance=guidance)
    summary = f"{source} · {view} · {answer.matched}/{len(table.rows)} rows before grouping"
    output = summary + "\n" + answer.json()
    if len(output.encode()) > MAX_TOOL_OUTPUT_BYTES:
        raise RavenError("Result too large. Ask for a smaller selection or aggregate")
    origin = ((source, Workspace._make_fingerprint(raw, metadata)),)
    row = len(answer.records) > 1
    evidence = tuple(Evidence(format(v, "f") if isinstance(v, Decimal) else str(v), origin,
                              f"{field}{f' row {i}' if row else ''} in {source}")
                     for i, record in enumerate(answer.records, 1) for field, v in record.items()
                     if isinstance(v, (Decimal, int)) and not isinstance(v, bool))
    evidence = evidence if len(evidence) <= _MAX_EVIDENCE else ()
    spare = sorted(mentions(question) - answer.grounded)
    guidance = (f"This view did not use {', '.join(spare)} from the request. If it is a filter, threshold or "
                "limit, query again with it. Otherwise use it in calculate with the result IDs.") if spare else ""
    if row and set(answer.records[0]).issubset(table.names):
        guidance = f"These are individual rows. {totals} {guidance}".rstrip()
    return ToolResult(True, output, target_path=source, summary=summary, evidence=evidence,
                      consumed=answer.grounded, guidance=guidance)
