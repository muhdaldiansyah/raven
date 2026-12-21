"""Closed, self-contained requests. Decline anything that needs interpretation."""
from decimal import Decimal
import re

from raven.errors import RavenError
from .calculations import calculate
from .claims import decimal
from .output import literal, numeric_request
from .contracts import field_value

_NUMBER = r"[0-9]+(?:[.,][0-9]+)*"
_OPERATOR = {"times": "*", "dikali": "*", "divided by": "/", "dibagi": "/", "plus": "+",
             "tambah": "+", "minus": "-", "dikurangi": "-", "×": "*", "÷": "/"}
_UNIT = r"(?:kg|g|km|m|cm|mm|ml|l|hours?|jam|units?|buah)"
_CHANGE = re.compile(
    rf"(?:(?:what is the )?(relative increase|relative decrease|percentage[- ]point difference) )?"
    rf"(?:(?:\w+) (goes|rose|fell|changed|naik|turun|berubah) )?(?:from|dari) "
    rf"({_NUMBER})(%| {_UNIT})? (?:to|ke|menjadi) ({_NUMBER})(%| {_UNIT})?"
    r"(?:[.,?] (?:what is the )?(relative increase|relative decrease|berapa persen kenaikannya|"
    r"berapa persen penurunannya|berapa (?:kenaikan|penurunan) relatifnya|berapa poin persentase kenaikannya))?")



def _literal(raw):
    return format(decimal(raw, None), "f")


_RATE = r"(?:rises|increases|falls|decreases|drops|naik|turun)(?: by)? "
_STEP = rf"{_RATE}{_NUMBER} ?%"
_NEXT = r",? (?:then|and then|lalu|kemudian) "
_SERIES = rf"{_STEP}(?:{_NEXT}{_STEP}){{0,2}}"
_QUANTITY = r"(?:price|value|amount|balance|harga|nilai|saldo)"
_FINAL = rf"(?:what is the|berapa) (?:final |ending )?(?P=subject)(?: akhir(?:nya)?)?"


def _compound(text):
    """Translate a closed chain of percentage changes into exact calculator input."""
    match = re.fullmatch(
        rf"(?:a |the )?(?P<subject>{_QUANTITY}) ({_SERIES})[.] (?:starting at|starting from|awalnya|mulai dari) "
        rf"({_NUMBER}), {_FINAL}", text)
    if match:
        _, steps, start = match.groups()
    else:
        match = re.fullmatch(rf"(?:a |the )?(?P<subject>{_QUANTITY}) (?:of )?({_NUMBER}) ({_SERIES})(?:[.] {_FINAL})?", text)
        if not match:
            return None
        _, start, steps = match.groups()
    expression = _literal(start)
    for step in re.split(_NEXT, steps):
        direction = "-" if step.startswith(("falls", "drops", "decreases", "turun")) else "+"
        rate = _literal(re.sub("^" + _RATE, "", step).rstrip(" %"))
        expression += f"*(100{direction}{rate})/100"
    return expression, ""


def _formula(text):
    """Produce a calculator expression and display suffix, using only parsed input."""
    text = re.sub(r"^(?:what is the )?percentage (?:increase|growth) from ", "relative increase from ", text)
    text = text.replace("from zero to ", "from 0 to ")
    text = text.replace("−", "-")
    if "%" in text and (compound := _compound(text)):
        return compound
    change = _CHANGE.fullmatch(text)
    if change:
        before, direction, start, mark, end, other, after = change.groups()
        if mark != other or bool(before) == bool(after):
            return None
        kind = before or after
        a, b = _literal(start), _literal(end)
        descending = Decimal(a) > Decimal(b)
        if (direction in ("fell", "turun") and not descending) or (direction in ("rose", "naik") and descending):
            return None
        if "point" in kind:
            if mark != "%":
                return None
            return (f"{a}-{b}" if descending else f"{b}-{a}"), " percentage points"
        if descending != (kind in ("relative decrease", "berapa persen penurunannya", "berapa penurunan relatifnya")):
            return None
        if "poin" in kind:
            return (f"{b}-{a}", " poin persentase") if mark == "%" else None
        if not Decimal(a):
            raise RavenError("Division by zero")
        delta = f"{a}-{b}" if descending else f"{b}-{a}"
        return f"({delta})*100/{a}", "%"

    body = re.sub(r"^(?:calculate|compute|evaluate|find|what is|hitung|berapa(?: hasil)?) ", "", text)
    if body == text and not re.fullmatch(r"[0-9., ()+*/×÷-]+", text):
        return None
    measured = re.fullmatch(rf"(-?{_NUMBER}) ({_UNIT}) ([+-]|plus|minus|ditambah|dikurangi) "
                            rf"({_NUMBER}) \2", body)
    if measured:
        a, unit, op, b = measured.groups()
        sign = "-" if op in ("-", "minus", "dikurangi") else "+"
        return f"{_literal(a)}{sign}{_literal(b)}", " " + unit
    portion = re.fullmatch(rf"({_NUMBER})\s*(?:%|persen|percent) (?:of|dari) ({_NUMBER})", body)
    adjusted = re.fullmatch(rf"({_NUMBER}) ([+-]) ({_NUMBER})% (?:of|dari) ({_NUMBER})", body)
    if adjusted:
        a, op, rate, base = adjusted.groups()
        return f"{_literal(a)}{op}({_literal(rate)}*{_literal(base)}/100)", ""
    if portion:
        return f"{_literal(portion[1])}*{_literal(portion[2])}/100", ""
    average = re.fullmatch(r"(?:the average of|average of|rata-rata(?: dari)?) (.+)", body)
    if average:
        parts = re.split(r",? (?:and|dan) |, ", average[1])
        if 2 <= len(parts) <= 11 and all(re.fullmatch(_NUMBER, x) for x in parts):
            return f"({'+'.join(map(_literal, parts))})/{len(parts)}", ""
        return None
    if (re.fullmatch(r"\d{1,4}[-/]\d{1,2}[-/]\d{1,4}", body)
            or re.search(r",\s|\.\s|[.,](?!\d)", body)):
        return None
    expression = re.sub(r"\b(?:times|dikali|divided by|dibagi|plus|tambah|minus|dikurangi)\b|[×÷]",
                        lambda m: _OPERATOR[m[0]], body)
    if not re.fullmatch(r"[0-9., ()+*/-]+", expression):
        return None
    return re.sub(_NUMBER, lambda m: _literal(m[0]), expression), ""


def _structured(text):
    fields = re.fullmatch(r"(?:(?:keys|map|data|assignments): )?([\w.+/ -]+=[\w.+/;, =-]+)[.] "
                          r"(?:output|return|ambil|berikan) (?:only )?(?:(?:the )?value of|nilai) "
                          r"([\w-]+)(?: only| alone| saja)?", text, re.I)
    if fields:
        return field_value(re.split(r"[,;]\s*", fields[1]), fields[2])

    weights = re.fullmatch(rf"(\w+) ([\w-]+) weighs ({_NUMBER}) ({_UNIT})[.] \1 ([\w-]+) weighs "
                           rf"({_NUMBER}) \4[.] (?:return|give) (?:just )?the ID of the "
                           r"(lighter|heavier) \1(?: only)?", text, re.I)
    if weights:
        _, a, left, unit, b, right, order = weights.groups()
        if unit.lower() not in ("kg", "g") or a.casefold() == b.casefold():
            return None
        x, y = decimal(left, None), decimal(right, None)
        if x != y:
            return a if (x < y) == (order.lower() == "lighter") else b
        return None

    choice = re.fullmatch(r"(?:give|return|select) the (first|second|third|fourth|last) of "
                          r"([\w-]+(?:, [\w-]+)+)(?:\. one word)?", text, re.I)
    if choice:
        words = choice[2].split(", ")
        i = ("first", "second", "third", "fourth", "last").index(choice[1].lower())
        if choice[1].lower() == "last":
            return words[-1]
        return words[i] if i < len(words) else None

    dates = re.fullmatch(r"((?:\w+ \w+ due [a-z]+ \d{1,2}\. ){2,8})return (\w+)'s date(?: as ([a-z]+) dd)?",
                         text, re.I)
    if dates:
        pairs = re.findall(r"(\w+) due ([a-z]+ \d{1,2})", dates[1], re.I)
        values = [v for k, v in pairs if k == dates[2]]
        if len(values) == 1 and (not dates[3] or dates[3].lower() in ("month", values[0].split()[0].lower())):
            return values[0]
        return None

    scores = re.fullmatch(r"((?:\w+ mendapat -?\d+[,\.] ){2,12})siapa mendapat (lebih|paling) "
                          r"(sedikit|banyak)\?(?: (huruf|nama) saja)?", text, re.I)
    if scores:
        pairs = re.findall(r"(\w+) mendapat (-?\d+)", scores[1], re.I)
        values = {name: int(value) for name, value in pairs}
        if len(values) != len(pairs) or (len(values) > 2 and scores[2].lower() == "lebih"):
            return None
        best = (min if scores[3].lower() == "sedikit" else max)(values.values())
        winners = [k for k, v in values.items() if v == best]
        if len(winners) == 1 and ((scores[4] or "").lower() != "huruf" or len(winners[0]) == 1):
            return winners[0]
    return None


def exact_answer(prompt: str) -> str | None:
    if len(prompt) > 512 or "\n" in prompt:
        return None
    text = prompt.strip().removesuffix(".")
    if copied := literal(text):
        return copied
    if not (any(c.isdigit() for c in text) or "," in text or "=" in text):
        return None
    text = text.removesuffix("?")
    try:
        if structured := _structured(text):
            return structured
        text, output = numeric_request(text)
        parsed = _formula(text)
        if not parsed:
            return None
        expr, suffix = parsed
        # The existing engine has binary operators only. Bind unary minus before multiplication.
        expr = re.sub(r"(^|[(*+/])\s*-\s*(\d+(?:\.\d+)?)", r"\1(0-\2)", expr)
        result = calculate({"expression": expr}, None, expr)
        if result.ok:
            return output.number(Decimal(result.output), suffix, "≈" in result.summary)
    except RavenError as exc:
        if str(exc) == "Division by zero":
            return output.undefined or ("Tidak terdefinisi." if output.local else "Undefined.")
    except (ValueError, ArithmeticError):
        return None
    return None
