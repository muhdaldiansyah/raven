"""A bounded CSV view. Only the column names and types go into the prompt.

SELECT is notation for a projection. Never hand model text to a database,
interpreter, file API or tool. Validate the entire view before reading results.
"""
import csv
from dataclasses import dataclass
from decimal import Decimal, localcontext
import io
import json
import operator
import re
from pathlib import Path
from statistics import median

from raven.errors import RavenError

MAX_BYTES = 4 * 1024 * 1024
_MAX_ROWS = 100_000
_MAX_CELLS = 500_000
_MAX_RESULTS = 1_000
_NAME = r"[a-z_][a-z_0-9]{0,47}"
_NUMBER = r"-?(?:0|[1-9][0-9]{0,23})(?:\.[0-9]{1,12})?"
_NUMERIC = re.compile(_NUMBER)
_MENTION = re.compile(rf"(?<![\w.+-]){_NUMBER}(?!\w|\.[0-9])")
_OPERATIONS = {"+": operator.add, "-": operator.sub, "*": operator.mul}
_VALUE = rf"{_NAME}(?: [*+-] {_NAME})?"
_AGG = rf"(?:COUNT\(\*\)|COUNT\(DISTINCT {_NAME}\)|(?:MIN|MAX|AVG|SUM|MEDIAN)\({_VALUE}\))"
_EXPR = rf"(?:{_AGG}|{_NAME})"
_OP = r"=|!=|<=|>=|<|>"
_FILTER = rf"({_NAME}) ({_OP}) ('[^'\r\n]{{1,128}}'|{_NUMBER}|{_NAME})"
_CONDITION = re.compile(_FILTER)
_VIEW = re.compile(
    rf"SELECT (?P<fields>{_EXPR}(?:, {_EXPR}){{0,7}}) FROM data"
    rf"(?: WHERE (?P<filters>{_FILTER}(?: AND {_FILTER}){{0,5}}))?"
    rf"(?: GROUP BY (?P<group>{_NAME}(?:, {_NAME})?)"
    rf"(?: HAVING (?P<metric>{_AGG}) (?P<comparison>{_OP}) (?P<threshold>{_NUMBER}))?)?"
    rf"(?: ORDER BY (?P<order>{_EXPR})(?:, (?P<second>{_NAME}))? (?P<direction>ASC|DESC))?"
    r"(?: LIMIT (?P<limit>[1-9][0-9]{0,5}))?"
)
_COMPARE = {"=": operator.eq, "!=": operator.ne, "<": operator.lt,
            "<=": operator.le, ">": operator.gt, ">=": operator.ge}


@dataclass(frozen=True)
class Table:
    names: tuple[str, ...]
    numeric: frozenset[str]
    rows: list[tuple]

    @property
    def schema(self) -> str:
        fields = [name + (" NUMBER" if name in self.numeric else " TEXT") for name in self.names]
        return "data(" + ", ".join(fields) + ")"

    def index(self, name):
        if name not in self.names:
            raise RavenError(f"Unknown column {name}")
        return self.names.index(name)


def read_table(raw: bytes) -> Table:
    if len(raw) > MAX_BYTES or b"\0" in raw:
        raise RavenError("Expected at most 4 MiB of UTF-8 CSV without NULs")
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        header = next(reader, [])
        names = tuple(name.strip().lower().replace(" ", "_") for name in header)
        if (not 1 <= len(names) <= 32 or len(set(names)) != len(names)
                or any(not re.fullmatch(_NAME, name) for name in names)):
            raise RavenError("Use 1–32 distinct CSV headers, up to 48 ASCII letters, digits, spaces or underscores, starting with a letter or underscore")
        rows = []
        numeric = set(names)
        for row in reader:
            if len(rows) >= min(_MAX_ROWS, _MAX_CELLS // len(names)):
                raise RavenError("CSV exceeds 100,000 rows or 500,000 cells")
            if len(row) != len(names) or any(not value.strip() for value in row):
                raise RavenError(f"Missing or extra CSV fields at line {reader.line_num}")
            for name, value in zip(names, row):
                if name in numeric and not _NUMERIC.fullmatch(value):
                    numeric.remove(name)
            rows.append(tuple(row))
    except (csv.Error, UnicodeError) as exc:
        raise RavenError("Invalid UTF-8 CSV or oversized field") from exc
    if not rows:
        raise RavenError("Expected at least one data row after the CSV header")
    if numeric:
        indexes = [names.index(name) for name in numeric]
        for i, row in enumerate(rows):
            values = list(row)
            for j in indexes:
                values[j] = Decimal(values[j])
            rows[i] = tuple(values)
    return Table(names, frozenset(numeric), rows)


def _predicate(table, question, left, op, right):
    i = table.index(left)
    compare = _COMPARE[op]
    numeric = left in table.numeric
    if not numeric and op not in ("=", "!="):
        raise RavenError(f"Only equality and inequality filters are supported on text ({left})")
    if right.startswith("'"):
        literal = right[1:-1]
        if numeric or not re.search(r"(?<!\w)" + re.escape(literal) + r"(?!\w)", question, re.I):
            raise RavenError("Text filters must quote a value in the question and match the column type")
        if not any(row[i] == literal for row in table.rows):
            raise RavenError(f"No exact match in {left}. Use the spelling and case in the CSV")
        return lambda row: compare(row[i], literal)
    if _NUMERIC.fullmatch(right):
        if not numeric:
            raise RavenError("Numeric thresholds require numeric columns")
        value = Decimal(right)
        return lambda row: compare(row[i], value)
    j = table.index(right)
    if i == j or numeric != (right in table.numeric):
        raise RavenError("Compare two different columns of the same type")
    return lambda row: compare(row[i], row[j])


def _aggregate(table, expr):
    if expr == "COUNT(*)":
        return len
    kind, name = expr[:-1].split("(")
    if kind == "COUNT":
        i = table.index(name.removeprefix("DISTINCT "))
        return lambda rows: len({row[i] for row in rows})
    parts = name.split()
    if any(column not in table.numeric for column in parts[::2]):
        raise RavenError(f"{kind} requires fully numeric columns ({name})")
    i = table.index(parts[0])
    if len(parts) == 1:
        value = operator.itemgetter(i)
    else:
        op, j = _OPERATIONS[parts[1]], table.index(parts[2])

        def value(row):
            return op(row[i], row[j])

    def average(values):
        # Preserve the original precision on single columns.
        with localcontext(prec=50 if len(parts) == 1 else 80):
            return sum(values) / len(values)

    reduce = {"SUM": sum, "MIN": min, "MAX": max, "MEDIAN": median, "AVG": average}[kind]
    return lambda rows: reduce(list(map(value, rows))) if rows else None


def mentions(text: str) -> set[str]:
    """Numbers a person typed, as compared with an interpretation's thresholds and limits."""
    return set(_MENTION.findall(text))


@dataclass(frozen=True)
class Answer:
    view: str
    matched: int
    records: list[dict]
    grounded: frozenset[str] = frozenset()  # numbers of the question this view used

    def json(self) -> str:
        # Decimal strings avoid a lossy binary float conversion.
        return json.dumps(self.records, default=lambda n: format(n, "f"), ensure_ascii=True)


_SUM_PAIR = rf"SUM\(({_NAME})\) ([+-]) SUM\(({_NAME})\)"


def _combine_sums(field: str) -> str:
    # Inputs have no missing cells. Decimal sums of either form are exact
    # within our precision bound, and both yield null on an empty selection.
    match = re.fullmatch(rf"{_SUM_PAIR}( (?i:as) {_NAME})?", field)
    if not match:
        return field
    left, op, right, alias = match.groups()
    return f"SUM({left} {op} {right})" + (alias or "")


def conversational_view(table: Table, path: str, view: str) -> str:
    """Normalize source, column selection, linear sums, aggregate aliases and implicit ascending order.

    Never rewrite quoted values or accept arbitrary SQL. project still validates
    the entire normalized expression and all values against the actual question.
    """
    fields, _, tail = view.strip().removesuffix(";").partition(" FROM ")
    source, _, clauses = tail.partition(" ")
    # The model often names the file it was given: data, revenue, revenue.csv, data/revenue.csv or `revenue.csv`.
    source = source.strip("`'\"[]")
    if (not source or (source != "data" and Path(source).name not in {Path(path).stem, Path(path).name})
            or not fields.startswith("SELECT ")):
        raise RavenError("Use SELECT fields FROM data")
    selected, aliases = [], {}
    for field in (table.names if fields == "SELECT *" else fields[7:].split(", ")):
        field = _combine_sums(field)
        if match := re.fullmatch(rf"({_AGG}) (?i:as) ({_NAME})", field):
            field, alias = match.groups()
            if alias in table.names or alias in aliases:
                raise RavenError("Ambiguous alias. Repeat the aggregate instead")
            aliases[alias] = field
        selected.append(field)
    # Match only a trailing ORDER BY clause, outside single-quoted literals.
    sort = rf"(?:{_EXPR}|{_SUM_PAIR}|{_NAME}, {_NAME})"
    tail_sort = rf"\bORDER BY (?P<key>{sort})(?P<direction> ASC| DESC)?(?P<limit> LIMIT [0-9]+)?\Z"
    if order := re.search(tail_sort, clauses):
        key, direction, limit = order.group("key", "direction", "limit")
        clauses = (clauses[:order.start()] + "ORDER BY " + aliases.get(key, _combine_sums(key))
                   + (direction or " ASC") + (limit or ""))
    return ("SELECT " + ", ".join(selected) + " FROM data " + clauses).rstrip()


def project(table: Table, question: str, view: str, *, calculate: bool | None = False,
            defer: bool = False) -> Answer:
    """Check types, grounding and grouping independently of the decoding grammar.

    With defer, question numbers this view leaves unused are allowed: the caller
    must hold a later checked operation in the same request accountable for them.
    """
    match = _VIEW.fullmatch(view) if len(view) <= 2048 else None
    if not match:
        raise RavenError("No supported CSV view. Try a simpler question with explicit fields and values")
    fields = match["fields"].split(", ")
    keys = match["group"].split(", ") if match["group"] else []
    metric, order = match["metric"], match["order"]
    second = match["second"]
    if second and (calculate is not None or match["direction"] != "ASC"
                   or sorted([order, second]) != sorted(keys)):
        raise RavenError("Two sort fields require both grouping keys in ascending order")
    # Only inspect parsed expressions. Quoted data can contain operators.
    composed = bool(metric) or len(keys) == 2 or any(re.search(r" [*+-] ", f) for f in fields)
    # Interactive proposals expose the exact view for review. Piped callers
    # still require their selected operation, even if the model ignores the grammar.
    if calculate is not None and composed != calculate:
        raise RavenError("Use --csv-calc for arithmetic inside aggregates, two grouping keys or a group "
                         "filter. Use --csv for simpler views. Check the requested operation")
    limit = int(match["limit"]) if match["limit"] else None
    filters = _CONDITION.findall(match["filters"] or "")
    # Reject invented or dropped numeric constraints in either direction. A
    # superlative may imply LIMIT 1. Quoted names may themselves contain digits.
    mentioned = mentions(question)
    used = {rhs for _, _, rhs in filters if _NUMERIC.fullmatch(rhs)}
    if metric:
        used.add(match["threshold"])
    if limit and (limit != 1 or "1" in mentioned):
        used.add(str(limit))
    quoted = {n for _, _, rhs in filters if rhs.startswith("'") for n in _MENTION.findall(rhs)}
    unused = mentioned - used - quoted
    if used - mentioned or (unused and not defer):
        raise RavenError("Numbers in the interpretation differ from the question. State limits and thresholds in digits")
    equalities = [left for left, op, _ in filters if op == "="]
    if len(equalities) != len(set(equalities)):
        raise RavenError("Multiple equalities on one field. Only AND filters are supported")
    if len(set(fields)) != len(fields):
        raise RavenError("Repeated result field")
    plain = [field for field in fields if "(" not in field]
    indexes = {field: table.index(field) for field in plain}
    reductions = {f: _aggregate(table, f) for f in fields if f not in indexes}
    if metric and metric not in reductions:
        reductions[metric] = _aggregate(table, metric)
    if keys or reductions:
        if not reductions or sorted(plain) != sorted(keys) or (order and order not in fields):
            raise RavenError("Grouped results must include the group keys and any sort field")
    elif order:
        sort_index = table.index(order)

    checks = [_predicate(table, question, *args) for args in filters]
    rows = [row for row in table.rows if all(check(row) for check in checks)]
    reverse = match["direction"] == "DESC"
    records = []
    if reductions:
        groups = {}
        if keys:
            group_key = operator.itemgetter(*(indexes[k] for k in keys))
            for row in rows:
                groups.setdefault(group_key(row), []).append(row)
        else:
            groups[None] = rows
        if metric:
            compare, threshold = _COMPARE[match["comparison"]], Decimal(match["threshold"])
        # Each product has at most 72 digits. Summing 100,000 needs up to 77.
        with localcontext(prec=80):
            for members in groups.values():
                if metric:
                    value = reductions[metric](members)
                    if not compare(value, threshold):
                        continue
                if len(records) >= _MAX_RESULTS and (limit is None or limit > _MAX_RESULTS):
                    raise RavenError("More than 1,000 results. Request a smaller selection or aggregate")
                # The first member carries every group key, in any requested order.
                record = {}
                for field in fields:
                    if field in indexes:
                        record[field] = members[0][indexes[field]]
                    elif field == metric:
                        record[field] = value
                    else:
                        record[field] = reductions[field](members)
                records.append(record)
        if order:
            sort_key = operator.itemgetter(order, second) if second else operator.itemgetter(order)
            records.sort(key=sort_key, reverse=reverse)
        records = records[:limit]
    else:
        if min(len(rows), limit or len(rows)) > _MAX_RESULTS:
            raise RavenError("More than 1,000 results. Request a smaller selection or aggregate")
        if order:
            rows.sort(key=operator.itemgetter(sort_index), reverse=reverse)
        records = [{name: row[i] for name, i in indexes.items()} for row in rows[:limit]]
    return Answer(view, len(rows), records, frozenset(mentioned - unused))
