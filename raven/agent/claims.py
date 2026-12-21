"""Check small, explicit claims against the current turn's exact measurements."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext
import re

from .registry import Evidence

_SCALE = {"base": 1, "juta": 10**6, "million": 10**6, "miliar": 10**9, "billion": 10**9}
_CURRENCY = {"rp": "IDR", "idr": "IDR", "$": "USD", "usd": "USD"}
_SKIP = re.compile(
    r"```[\s\S]*?```|`[^`\n]*`|“[^”]*”|\b(?:port|account|id)\s*#?\d+|"
    r"\b(?:in|tahun|pada) (?:19|20)\d{2}\b|\b\d{4}-\d\d-\d\d\b|\b(?=[\w.-]*\d)[\w.-]+\.(?:csv|txt|py|pdf)\b|"
    r"\b(?!rp|idr|usd)[a-z][a-z_]*\d+(?:\.\d+)+(?:-\w+)?|^[ \t]*\d+[.)][ \t]+", re.I | re.M)
_NUMBER = re.compile(
    r"(?<![\w.])(?P<open>\()?(?:(?P<currency>Rp|IDR|USD|\$)[ \t]*)?"
    r"(?P<number>[+−-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:e[+−-]?\d+)?)"
    r"(?:[ \t]*(?P<unit>percentage points?|poin persentase|%|percent|persen|juta|miliar|million|billion|kg|km|g|m)(?!\w)"
    r")?(?:[ \t]*(?P<suffix>IDR|USD|Rp)\b)?(?P<close>\))?", re.I)
_OPS = {"sum": "SUM", "total": "SUM", "average": "AVG", "rata-rata": "AVG", "count": "COUNT"}


@dataclass(frozen=True)
class Issue:
    status: str
    reason: str
    observed: str
    expected: str = ""


@dataclass(frozen=True)
class Assessment:
    issues: tuple[Issue, ...]
    checked: int

    @property
    def status(self) -> str:
        if self.issues:
            return self.issues[0].status
        return "verified" if self.checked else "not_applicable"


def decimal(raw: str, currency: str | None) -> Decimal:
    mantissa, sep, power = raw.lower().replace("−", "-").partition("e")
    if len(raw) > 460 or (sep and (len(power) > 4 or abs(int(power)) > 440)):
        raise ValueError
    last = max(mantissa.rfind("."), mantissa.rfind(","))
    if last >= 0:
        mark = mantissa[last]
        other = "," if mark == "." else "."
        if other in mantissa or mantissa.count(mark) > 1:
            if not re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", mantissa):
                if not re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+(?:,\d+)?", mantissa):
                    raise ValueError
                mantissa = mantissa.replace(".", "").replace(",", ".")
            else:
                mantissa = mantissa.replace(",", "")
        elif re.fullmatch(r"[+-]?[1-9]\d{0,2}[.,]\d{3}", mantissa):
            if not currency:
                raise ValueError
            mantissa = mantissa.replace(mark, "" if (currency == "IDR") == (mark == ".") else ".")
        else:
            mantissa = mantissa.replace(",", ".")
    return Decimal(mantissa + sep + power)


def shows(shown: Decimal, value: Decimal, percent: bool = False) -> bool:
    if shown == value:
        return True
    places = max(0, -shown.as_tuple().exponent)
    if -value.as_tuple().exponent <= places or (not percent and len(shown.normalize().as_tuple().digits) < 3):
        return False
    with localcontext(prec=960):
        return value.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP) == shown


def entity(item: Evidence) -> str:
    if item.group:
        return " ".join(v for _, v in item.group)
    return item.label if not item.metric and not re.search(r"\d|[+*/]", item.label) else ""


def mentions(prefix, candidates):
    return [x for x in candidates if x and re.search(r"(?<!\w)" + re.escape(x) + r"(?!\w)", prefix, re.I)]


def change(text, rows):
    """A stated direction supplies the baseline. Never infer chronology from row order."""
    m = re.fullmatch(r"(?:from|dari) (.+?) (?:to|ke) (.+?)[,:]? (increase|decrease|naik|turun|difference|selisih)"
                     r"(?: by)? (.+)", text.strip(" ."), re.I)
    if not m:
        return None
    left, right, direction, amount = m.groups()
    pair = [[r for r in rows if entity(r).casefold() == key.casefold()] for key in (left, right)]
    if any(len(items) != 1 for items in pair):
        return Issue("ambiguous", "missing or conflicting baseline", "change")
    (a,), (b,) = pair
    if (a.metric, a.unit, a.currency, a.scale, a.operation) != (b.metric, b.unit, b.currency, b.scale, b.operation):
        return Issue("ambiguous", "incompatible measurements", "change")
    with localcontext(prec=960):
        start = Decimal(a.value)
        delta = Decimal(b.value) - start
        direction = direction.casefold()
        if direction in ("decrease", "turun"):
            delta = -delta
        elif direction in ("difference", "selisih"):
            delta = abs(delta)
        if delta < 0 or (not delta and direction not in ("difference", "selisih")):
            return Issue("contradicted", "comparison direction", direction)
        unit = a.unit
        if amount.endswith("%"):
            if start <= 0:
                return Issue("unsupported", "nonpositive baseline", "change")
            delta, unit = delta / start, "ratio"
        elif amount.lower().endswith(("percentage points", "poin persentase")):
            if unit not in ("percent", "ratio"):
                return Issue("unsupported", "rate required", "change")
            delta, unit = delta * (100 if unit == "ratio" else 1), "pp"
        number = _NUMBER.fullmatch(amount)
        if number:
            try:
                shown = decimal(number["number"], None)
            except (ArithmeticError, ValueError):
                return Issue("ambiguous", "number format", "change")
            if matches(Evidence(str(delta), unit=unit), shown, None, (number["unit"] or "").lower(), ""):
                return False
        return Issue("contradicted", "change amount", "change")


def relation(text, rows):
    """Only explicit binary comparisons and extrema over one comparable series."""
    match = re.fullmatch(r"(.+?)\s+(?:is )?(higher than|lower than|greater than|less than|equal to|lebih tinggi dari|"
                         r"lebih rendah dari|>|<|=|highest|lowest|tertinggi|terendah)(?: (.+))?", text.strip(" ."), re.I)
    if not match:
        return None
    left, op, right = match.groups()
    if op == "=" and right and _NUMBER.fullmatch(right):
        return None  # entity = amount, not two entities
    values = {entity(r).casefold(): Decimal(r.value) for r in rows}
    if left.casefold() not in values:
        if right and right.casefold() in values and op != "=":
            return Issue("unsupported", "missing comparison", op)
        return None
    if (len(values) < 2 or len(values) != len(rows) or "" in values or
            len({(r.metric, r.operation, r.currency, r.scale, r.unit, r.sources) for r in rows}) != 1):
        return Issue("ambiguous", "incompatible series", op)
    a = values[left.casefold()]
    op = op.lower()
    if op in ("highest", "lowest", "tertinggi", "terendah") and not right:
        ok = a == (max if op in ("highest", "tertinggi") else min)(values.values())
    elif right and right.casefold() in values:
        b = values[right.casefold()]
        if op in ("=", "equal to"):
            ok = a == b
        else:
            ok = a > b if op in (">", "higher than", "greater than", "lebih tinggi dari") else a < b
    else:
        return Issue("unsupported", "missing comparison", op)
    return False if ok else Issue("contradicted", "comparison direction", op)


def assess(text: str, rows: list[Evidence], operands, stated, *, stale=False) -> Assessment:
    comparison = change(text, rows)
    if comparison is None:
        comparison = relation(text, rows)
    if comparison is not None:
        return Assessment((comparison,) if comparison else (), 1)
    text = _SKIP.sub(" ", text)
    issues, checked, end, inputs = [], 0, 0, []
    for match in _NUMBER.finditer(text):
        prefix = re.split(r"[,;\n]", text[end:match.start()])[-1].strip().casefold()
        end = match.end()
        raw = match["number"]
        currency = _CURRENCY.get((match["currency"] or match["suffix"] or "").lower())
        unit = (match["unit"] or "").lower()
        try:
            shown = decimal(raw, currency)
        except (ArithmeticError, ValueError):
            issues.append(Issue("ambiguous", "number format", raw[:64]))
            continue
        # Accounting notation for standalone amounts. In prose a parenthesis can be an aside.
        if match["open"] and match["close"] and (currency or not prefix or prefix.endswith(":")):
            shown = shown.copy_negate()
        if match["currency"] and match["suffix"] and _CURRENCY[match["suffix"].lower()] != currency:
            issues.append(Issue("ambiguous", "conflicting currencies", raw))
            continue
        names = mentions(prefix, {entity(r).casefold() for r in rows})
        name = max(names, key=len, default="")
        if name and any(n not in name for n in names):
            issues.append(Issue("ambiguous", "multiple entities", raw))
            continue
        pool = [r for r in rows if not name or entity(r).casefold() == name]
        metrics = mentions(prefix, {r.metric for r in rows} | {"sales", "expenses", "cost", "revenue"})
        ops = mentions(prefix, _OPS)
        sources = mentions(prefix, {source for r in rows for source, _ in r.sources})
        if (not name and not metrics and not ops and len(rows) > 1 and all(entity(r) for r in rows)
                and re.fullmatch(r"[^\W\d_]+[:=]?", prefix)):
            issues.append(Issue("unsupported", "unknown group", raw))
            continue
        if sources:
            pool = [r for r in pool if any(path in sources for path, _ in r.sources)]
        if metrics:
            pool = [r for r in pool if r.metric in metrics or (not r.metric and not name)]
        if ops:
            pool = [r for r in pool if not r.operation or r.operation == _OPS[ops[0]]]
        if unit in ("%", "percent", "persen") and any(r.unit in ("ratio", "percent") for r in pool):
            pool = [r for r in pool if r.unit in ("ratio", "percent")]
        elif name:
            pool = [r for r in pool if r.unit != "percent"]
        if name and not ops and any(r.operation for r in pool):
            # An aggregate supersedes the same raw group only when there is one aggregate.
            pool = [r for r in pool if r.operation]
        derived = (shown, unit == "%") in stated.get(name, ())
        if (derived and not currency and unit not in _SCALE and pool
                and len({(r.metric, r.sources, r.view, r.unit, r.scale, r.currency) for r in pool}) == 1):
            checked += 1
            continue
        if name and len({(r.metric, r.operation, r.sources, Decimal(r.value), r.unit, r.currency, r.scale, r.view)
                         for r in pool}) > 1:
            issues.append(Issue("ambiguous", "conflicting measurements", raw))
            continue
        with localcontext(prec=960):
            if any(matches(r, shown, currency, unit, prefix) for r in pool):
                checked += 1
            elif not name and not currency and not metrics and unit not in _SCALE and derived:
                checked += 1
            elif not name and not unit and not currency and not metrics and shown in operands:
                inputs.append(raw)
            else:
                reason = "stale evidence" if stale else "entity or metric mismatch" if name else "unsupported value"
                issues.append(Issue("contradicted" if name and pool else "unsupported", reason, raw[:64],
                                    pool[0].value if name and len(pool) == 1 else ""))
    if stale and not checked and not issues:
        issues.append(Issue("unsupported", "stale evidence", "stale result"))
    if not checked:
        issues.extend(Issue("unsupported", "input only", raw) for raw in inputs)
    return Assessment(tuple(issues), checked)


def matches(row: Evidence, shown: Decimal, currency, unit, prefix):
    if currency and row.currency and currency != row.currency:
        return False
    value = Decimal(row.value)
    if unit in ("%", "percent", "persen"):
        if (row.currency or row.scale or row.unit not in ("", "ratio", "percent")
                or (not row.unit and abs(value) > 1)):
            return False
        if re.search(r"\b(decreased?|turun|menurun)\b", prefix):
            if value >= 0:
                return False
            value = -value
        if re.search(r"\b(increased?|naik)\b", prefix) and value < 0:
            return False
        return shows(shown, value if row.unit == "percent" else value * 100, True)
    if unit.startswith(("percentage point", "poin persentase")):
        return row.unit == "pp" and shows(shown, value)
    if unit in _SCALE:
        if row.unit and row.unit not in ("currency", "amount"):
            return False
        if row.scale:
            if row.scale not in _SCALE:
                return False
            value = value * _SCALE[row.scale] / _SCALE[unit]
    elif unit and row.unit and row.unit != unit:
        return False
    return shows(shown, value)


def restore_groups(prompt: str, draft: str, rows: list[Evidence]) -> str | None:
    """Rebuild a complete simple grouped sum only. Never edit free prose."""
    if not rows or not re.search(r"\b(total|sum|jumlah)\b", prompt, re.I):
        return None
    first = rows[0]
    if len(first.group) != 1 or first.operation != "SUM" or not first.sources:
        return None
    key = first.group[0][0]
    view = f"SELECT {key}, SUM({first.metric}) FROM data GROUP BY {key}"
    if (first.view != view or first.metric not in prompt.casefold() or key not in prompt.casefold()
            or first.sources[0][0] not in prompt):
        return None
    amounts = {}
    for row in rows:
        name = entity(row)
        if (row.view != view or row.sources != first.sources or not re.fullmatch(r"[^\W\d_]{1,40}", name)
                or name.casefold() in amounts):
            return None
        amounts[name.casefold()] = (name, row.value)
    pairs = re.split(r",\s+|\n", draft.strip().removesuffix("."))
    order = []
    for pair in pairs:
        match = re.fullmatch(r"([^\W\d_]+):? +[+-]?\d+(?:[.,]\d+)?", pair)
        if not match or match[1].casefold() not in amounts:
            return None
        order.append(match[1].casefold())
    if len(order) == len(amounts) and set(order) == amounts.keys():
        return "\n".join(" ".join(amounts[k]) for k in order)
