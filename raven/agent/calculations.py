"""Checked operations in a conversation. No shell, code evaluation or database."""
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal, Inexact, localcontext
from itertools import islice
import json
import re

from raven.chat.table import MAX_BYTES, conversational_view, mentions, project, read_table
from raven.errors import RavenError
from .claims import assess, entity, shows as _shows
from .registry import MAX_TOOL_OUTPUT_BYTES, Evidence, ToolResult
from .workspace import Workspace, WorkspaceError

_LITERAL = r"(?:0|[1-9][0-9]{0,23})(?:\.[0-9]{1,12})?"
_REFERENCE = r"E[1-9][0-9]{0,5}"
_PIECE = re.compile(rf" *(?:({_REFERENCE}|[0-9]+(?:\.[0-9]+)?)|([-+*/()]))")
_TOKEN = re.compile(r"(?<![\w.])[0-9]+(?:\.[0-9]+)?(?![\w.])")
# Conversion constants a request implies without typing them: 100 for a percentage.
_PERCENT = re.compile(r"%|\b(?:percent\w*|persen\w*|prosen\w*)", re.I)
_ROUNDED_DIGITS = 12  # significant digits kept when a quotient does not terminate
_CLAIM_NUMBER = r"[0-9]+(?:\.[0-9]+)?"
_CLAIM_EXPRESSION = rf"{_CLAIM_NUMBER}(?:\s*(?:[-+*/×÷]| x )\s*{_CLAIM_NUMBER})+"
_CLAIM = re.compile(
    rf"(?<![\w.,])(?P<left>{_CLAIM_EXPRESSION})\s*=\s*(?P<right>{_CLAIM_NUMBER})(?![\w.,]*[0-9])\s*(?P<pct>%)?"
    rf"|(?<![\w.,])(?P<outer>{_CLAIM_NUMBER})\s*(?P<pct2>%)?(?:\s*[^\W\d]+){{0,2}}\s*\(\s*(?P<inner>{_CLAIM_EXPRESSION})\s*\)")
_MAX_EVIDENCE = 12  # values per result, the most calculate can combine
CALCULATION_STEPS = ("Write one expression: result IDs for tool values, request numbers once each, "
                     "+ - * / and parentheses, e.g. E1 / (E1 + E2) * 100.")


def verify_answer(text, results, consumed, workspace):
    """Recheck each distinct file version once per draft."""
    results = tuple(results)
    fresh = {source: workspace is not None and _unchanged(workspace, *source)
             for source in {s for item in results for s in item.sources}}
    current = [item for item in results if all(fresh[s] for s in item.sources)]
    operands = {Decimal(n) for n in consumed}
    known = {Decimal(item.value) for item in current} | operands
    stated = {"": _stated_results(text, known)}
    if stated[""]:
        # A calculation attributed to a group needs operands from that group.
        for name in {entity(item).casefold() for item in current} - {""}:
            local = {Decimal(item.value) for item in current if entity(item).casefold() == name}
            stated[name] = _stated_results(text, local | operands)
    return assess(text, current, operands, stated, stale=len(current) != len(results))


def unsupported_numbers(text, results, consumed, workspace):
    return {issue.observed for issue in verify_answer(text, results, consumed, workspace).issues}


def _stated_results(text: str, known: set[Decimal]) -> set[tuple[Decimal, bool]]:
    """Check the arithmetic a reply states ("2700 / 6250 = 43.2%", "0.3 (0.1 + 0.2)") over verified numbers."""
    found = set()
    for match in _CLAIM.finditer(text):
        expression, result, percent = ((match["left"], match["right"], match["pct"]) if match["left"]
                                       else (match["inner"], match["outer"], match["pct2"]))
        parts = re.split(r"\s*([-+*/×÷])\s*", expression.replace(" x ", " × "))
        try:
            operands = [Decimal(n) for n in parts[::2]]
            if not all(n in known or (n, False) in found for n in operands):
                continue
            with localcontext(prec=440):
                value = _evaluate(operands, ["*" if o == "×" else "/" if o == "÷" else o for o in parts[1::2]], [])
        except (ArithmeticError, RavenError, ValueError):
            continue
        stated = Decimal(result)
        scaled = percent and not re.search(r"[*×]\s*100$", expression)
        with localcontext(prec=960):
            if _shows(stated, value * 100 if scaled else value, bool(percent)):
                found.add((stated, bool(percent)))
    return found


def _parse(expression):
    """(operands, operators, text) with nested groups as operands; None unless the syntax is exact.

    Redundant parentheses are dropped. text is a group's own source, None for the whole expression."""
    stack, pos, operand = [[[], [], 0]], 0, True
    while pos < len(expression):
        piece = _PIECE.match(expression, pos)
        if piece is None:
            return None
        atom, symbol, pos = piece[1], piece[2], piece.end()
        if operand and atom:
            stack[-1][0].append(atom)
            operand = False
        elif operand and symbol == "(":
            stack.append([[], [], piece.end()])
        elif not operand and symbol in tuple("+-*/"):
            stack[-1][1].append(symbol)
            operand = True
        elif not operand and symbol == ")" and len(stack) > 1:
            atoms, operators, start = stack.pop()
            text = expression[start:piece.start(2)].strip()
            stack[-1][0].append((atoms, operators, text) if operators else atoms[0])
        else:
            return None
    if operand or len(stack) != 1:
        return None
    atoms, operators, _ = stack[0]
    while not operators and len(atoms) == 1 and not isinstance(atoms[0], str):
        atoms, operators, _ = atoms[0]
    return atoms, operators, None


def _operands(node) -> list[str]:
    return [node] if isinstance(node, str) else [n for atom in node[0] for n in _operands(atom)]


def _evaluate(values: list[Decimal], operators: list[str], rounded: list[bool]) -> Decimal:
    total, term = Decimal(0), values[0]
    for op, n in zip(operators, values[1:], strict=True):
        if op == "*":
            term *= n
        elif op == "/":
            term = _divide(term, n, rounded)
        else:
            total += term
            term = n if op == "+" else -n
    return total + term


def _divide(a: Decimal, b: Decimal, rounded: list[bool]) -> Decimal:
    """Exact where the quotient terminates; otherwise rounded to 12 significant digits and reported."""
    if b == 0:
        raise RavenError("Division by zero")
    with localcontext(prec=440) as context:
        context.traps[Inexact] = False
        context.clear_flags()
        quotient = a / b
        if not context.flags[Inexact]:
            return quotient.normalize() if quotient == quotient.to_integral_value() else quotient
    rounded.append(True)
    with localcontext(prec=_ROUNDED_DIGITS) as context:
        context.traps[Inexact] = False
        return +quotient


def calculate(args, cancel, question, evidence=None, workspace: Workspace | None = None):
    """Small exact sums of products. The model chooses operators and references, never the values."""
    expression = args["expression"].strip()
    if len(expression) > 512 or len(question.encode()) > 4096:
        raise RavenError("Arithmetic expression or request too long")
    operands = re.findall(r"[0-9]+(?:\.[0-9]+)?", question)
    if _PERCENT.search(question):
        operands.append("100")
    known = evidence or {}
    expression, ambiguous = _bind_values(expression, operands, known, workspace)
    if ambiguous:
        literal, keys = next(iter(ambiguous.items()))
        raise RavenError(f"{literal} matches more than one current result: "
                         + "; ".join(f"{k} = {known[k].value} ({known[k].label})" for k in keys)
                         + ". Write the result ID you mean.")
    if re.fullmatch(_REFERENCE, expression) and expression in known:
        # Naming one result is reporting it, not an error.
        for path, stamp in known[expression].sources:
            if workspace is None or not _unchanged(workspace, path, stamp):
                raise RavenError(f"{path} changed after it was measured. Query it again for a current value.")
        value = known[expression].value
        return ToolResult(True, value, summary=f"{expression} = {value}", references=(expression,))
    # Validate all operands together, at every depth of parentheses.
    tree = _parse(expression)
    numbers = _operands(tree) if tree else [n for n in re.split(r"[ ()+*/-]+", expression) if n]
    references = [n for n in numbers if re.fullmatch(_REFERENCE, n)]
    literals = [n for n in numbers if not re.fullmatch(_REFERENCE, n)]
    guidance = CALCULATION_STEPS if "(" in expression else ""
    if not references and len(operands) < 2:
        reason = ("Use result IDs like " + ", ".join(list(evidence)[-8:]) + " instead of copying tool values."
                  if evidence else "Calculation requires at least two numbers in the current request.")
        return ToolResult(False, "", reason, effect_status="error", code="INAPPLICABLE",
                          guidance=guidance if evidence else "")
    grounded = (Counter(literals) <= Counter(operands) if references
                else sorted(literals) == sorted(operands))
    if (tree is None or not 2 <= len(numbers) <= _MAX_EVIDENCE or not grounded
            or any(not re.fullmatch(_LITERAL, n) for n in literals)):
        listed = "; ".join(f"{k} = {v.value} ({v.label})" if v.label else f"{k} = {v.value}"
                           for k, v in list(known.items())[-8:])
        raise RavenError("Combine 2 to 12 operands with +, -, * or / only. Use numbers from the current question "
                         "once each or result IDs. " + (f"Available: {listed}. " if listed else "")
                         + (guidance or "Report a single result directly."))
    if unknown := sorted({r for r in references if r not in known}):
        raise RavenError(f"Unknown result ID {', '.join(unknown)}. Run the query again for a current ID.")

    def origins(ids):
        return tuple(sorted({source for r in ids for source in known[r].sources}))

    sources = origins(references)
    for path, fingerprint in sources:
        if workspace is None or not _unchanged(workspace, path, fingerprint):
            raise RavenError(f"{path} changed after it was measured. Query it again for a current value.")
    results, rounded = [], []

    def value_of(node):
        """Evaluate one level; each parenthesized step is recorded as a result of its own."""
        if isinstance(node, str):
            return Decimal(known[node].value if node in references else node)
        atoms, operators, text = node
        value = _evaluate([value_of(a) for a in atoms], operators, rounded)
        if text is not None:
            group = _operands(node)
            group_ids = tuple(n for n in group if n in references)
            results.append(Evidence(format(value, "f"), origins(group_ids), text, parents=group_ids))
        return value

    # 440 digits hold 12 literals of 36 significant digits. Longer results are an error, never rounded.
    with localcontext(prec=440) as context:
        context.traps[Inexact] = True
        try:
            value = format(value_of(tree), "f")
        except Inexact:
            raise RavenError("The exact result needs more digits than the calculator keeps") from None
    shown = expression if not references else (
        f"{expression} = {re.sub(_REFERENCE, lambda m: known[m.group()].value, expression)}")
    if rounded:
        value = value.rstrip("0").rstrip(".") if "." in value else value
    compact = expression.replace(" ", "")
    percent = "/" in compact and compact.endswith("*100") and _PERCENT.search(question)
    numerator = re.fullmatch(r"(E[0-9]+)/(?:E[0-9]+|[(]E[0-9]+(?:[+]E[0-9]+)+[)])(?:[*]100)?", compact)
    group = known[numerator[1]].group if numerator else ()
    results.append(Evidence(value, sources, expression, group=group, parents=tuple(references),
                            unit="percent" if percent else "ratio" if numerator else ""))
    summary = f"{shown} ≈ {value} (quotient rounded to {_ROUNDED_DIGITS} digits)" if rounded else f"{shown} = {value}"
    return ToolResult(True, value, summary=summary, references=tuple(references),
                      evidence=tuple(results), consumed=frozenset(literals),
                      arguments=json.dumps({"expression": expression}))


def _bind_values(expression, operands, known, workspace):
    """Bind a typed copy of a current verified result to its ID; numbers the person typed come first.

    The value is identical, so nothing unverified enters the calculation. A literal binds only when
    the meaning is certain too: one current result has that value, or every one that has it is the
    same measurement (same label and sources). Otherwise it stays, listed as ambiguous, and the
    model must write the ID it means. A matching number alone never picks between measurements.
    """
    if not known:
        return expression, {}
    available = list(operands)
    fresh, used, ambiguous = {}, set(), {}
    def lookup(literal, value):
        matches = []
        for key in reversed(known):
            item = known[key]
            if Decimal(item.value) != value:
                continue
            if key not in fresh:
                fresh[key] = not item.sources or (workspace is not None and all(
                    _unchanged(workspace, path, stamp) for path, stamp in item.sources))
            if fresh[key]:
                matches.append(key)
        if len({known[k] for k in matches}) > 1:
            ambiguous.setdefault(literal, list(reversed(matches))[:6])
            return None
        key = next((k for k in matches if k not in used), matches[0] if matches else None)
        used.add(key)
        return key

    def bind(match):
        literal = match.group()
        if literal in available:
            available.remove(literal)
            return literal
        return lookup(literal, Decimal(literal)) or literal
    return _TOKEN.sub(bind, expression), ambiguous


def _unchanged(workspace: Workspace, path: str, fingerprint) -> bool:
    """Equal size and timestamps can hide a same-length rewrite."""
    try:
        scoped = workspace.for_operation(path)
        raw, metadata = scoped._read_bytes_safe(scoped.resolve_path(path), MAX_BYTES)
        return scoped._make_fingerprint(raw, metadata) == fingerprint
    except (OSError, WorkspaceError):
        return False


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

    def measurements():
        for i, record in enumerate(answer.records, 1):
            group = tuple((k, v) for k, v in record.items() if isinstance(v, str))
            for field, v in record.items():
                if not isinstance(v, (Decimal, int)) or isinstance(v, bool):
                    continue
                value = format(v, "f") if isinstance(v, Decimal) else str(v)
                op, _, column = field.partition("(")
                label = f"{field}{f' row {i}' if row else ''} in {source}"
                yield Evidence(value, origin, label, group, column.rstrip(")") or field,
                               op if column else "", view=view)

    evidence = tuple(islice(measurements(), _MAX_EVIDENCE + 1))
    if len(evidence) > _MAX_EVIDENCE:
        evidence = ()
    spare = sorted(mentions(question) - answer.grounded)
    guidance = (f"This view did not use {', '.join(spare)} from the request. If it is a filter, threshold or "
                "limit, query again with it. Otherwise use it in calculate with the result IDs.") if spare else ""
    group_rows = ()
    if row and set(answer.records[0]).issubset(table.names):
        guidance = f"These are individual rows. {totals} {guidance}".rstrip()
    elif (row and spare and len(evidence) == len(answer.records) < _MAX_EVIDENCE
          and any(k.startswith("SUM(") for k in answer.records[0])):
        # Exactly one total per group, with no numeric keys or other measures.
        group_rows = tuple(answer.records)
    return ToolResult(True, output, target_path=source, summary=summary, evidence=evidence, group_rows=group_rows,
                      consumed=answer.grounded, guidance=guidance)
