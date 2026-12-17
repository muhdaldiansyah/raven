"""Checked operations in a conversation. No shell, code evaluation or database."""
from decimal import Decimal, localcontext
import re

from raven.chat.table import MAX_BYTES, conversational_view, project, read_table
from raven.errors import RavenError
from .registry import MAX_TOOL_OUTPUT_BYTES, ToolResult
from .workspace import Workspace


def calculate(args, cancel, question):
    """Small exact sums of products. The model chooses operators, never the values."""
    expression = args["expression"].strip()
    if len(expression) > 512 or len(question.encode()) > 4096:
        raise RavenError("Arithmetic expression or request too long")
    operands = re.findall(r"[0-9]+(?:\.[0-9]+)?", question)
    if len(operands) < 2:
        return ToolResult(False, "", "Calculation requires at least two numbers in the current request.",
                          effect_status="error", code="INAPPLICABLE")
    parts = re.split(r" *([+*-]) *", expression)
    numbers = parts[::2]
    if (not 2 <= len(numbers) <= 12
            or any(not re.fullmatch(r"(?:0|[1-9][0-9]{0,23})(?:\.[0-9]{1,12})?", n) for n in numbers)
            or sorted(numbers) != sorted(operands)):
        raise RavenError("Use the numbers from the current question exactly once and only +, - or *. For CSV values use query_csv with an aggregate view.")
    # At most 12 factors with 36 significant digits each, plus carry.
    with localcontext(prec=440):
        total, term = Decimal(0), Decimal(parts[0])
        for op, n in zip(parts[1::2], numbers[1:]):
            if op == "*":
                term *= Decimal(n)
            else:
                total += term
                term = Decimal(n) if op == "+" else -Decimal(n)
        value = format(total + term, "f")
    return ToolResult(True, value, summary=f"{expression} = {value}")


def query_csv(workspace: Workspace, args, cancel, question):
    path = args["path"]
    if not path.lower().endswith(".csv"):
        raise RavenError("A CSV path is required")
    if len(args.get("view", "")) > 2048 or len(question.encode()) > 4096:
        raise RavenError("CSV view or request too long")
    target = workspace.resolve_path(path)
    raw, _ = workspace._read_bytes_safe(target, MAX_BYTES)
    table = read_table(raw)
    if cancel is not None and cancel.is_set():
        raise KeyboardInterrupt
    view = args.get("view", "").strip()
    source = workspace.rel(target)
    schema = f"{table.schema}, {len(table.rows)} rows"
    if not view:
        return ToolResult(
            True, schema, target_path=source, summary=f"{source} {schema}", code="CSV_SCHEMA",
            guidance=("These are columns only. For a calculation call query_csv with both path and view. "
                      "Use SELECT ... FROM data. If unsupported, say so instead of guessing."),
        )
    try:
        view = conversational_view(table, path, view)
        answer = project(table, question, view, calculate=None)
    except RavenError as exc:
        raise RavenError(f"{schema}. {exc}") from exc
    summary = f"{source} · {view} · {answer.matched}/{len(table.rows)} rows before grouping"
    output = summary + "\n" + answer.json()
    if len(output.encode()) > MAX_TOOL_OUTPUT_BYTES:
        raise RavenError("Result too large. Ask for a smaller selection or aggregate")
    return ToolResult(True, output, target_path=source, summary=summary)
