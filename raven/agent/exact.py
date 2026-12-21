"""Closed, self-contained requests. Decline anything that needs interpretation."""
from decimal import Decimal, ROUND_HALF_UP
import re

from raven.errors import RavenError
from .calculations import calculate
from .claims import decimal

_NUMBER = r"[0-9]+(?:[.,][0-9]+)*"
_ONLY = re.compile(r"[.?]\s*(?:return (?:a )?|jawab )?(number only|angka saja|percentage only|"
                   r"persen saja|two decimal places|dua desimal)\Z", re.I)
_OPERATOR = {"times": "*", "dikali": "*", "divided by": "/", "dibagi": "/", "plus": "+",
             "tambah": "+", "minus": "-", "dikurangi": "-", "×": "*", "÷": "/"}
_CHANGE = re.compile(
    rf"(?:(?:what is the )?(relative increase|relative decrease|percentage[- ]point difference) )?"
    rf"(?:(?:rate|harga) (?:goes|naik|turun) )?(?:from|dari) ({_NUMBER})(%?) (?:to|ke|menjadi) ({_NUMBER})(%?)"
    r"(?:[.,?] (relative increase|relative decrease|berapa persen kenaikannya|berapa persen penurunannya|"
    r"berapa poin persentase kenaikannya))?", re.I)


def _literal(raw):
    return format(decimal(raw, None), "f")


def _formula(text):
    """Produce a calculator expression and display suffix, using only parsed input."""
    change = _CHANGE.fullmatch(text)
    if change:
        before, start, mark, end, other, after = change.groups()
        if mark != other or bool(before) == bool(after):
            return None
        kind = before or after
        a, b = _literal(start), _literal(end)
        descending = Decimal(a) > Decimal(b)
        if "point" in kind:
            if not mark:
                return None
            return (f"{a}-{b}" if descending else f"{b}-{a}"), " percentage points"
        if descending != (kind in ("relative decrease", "berapa persen penurunannya")):
            return None
        if "poin" in kind:
            return (f"{b}-{a}", " poin persentase") if mark else None
        if not Decimal(a):
            return None
        delta = f"{a}-{b}" if descending else f"{b}-{a}"
        return f"({delta})*100/{a}", "%"

    body = re.sub(r"^(?:calculate|compute|evaluate|what is|hitung|berapa(?: hasil)?) ", "", text)
    if body == text and not re.fullmatch(r"[0-9., ()+*/×÷-]+", text):
        return None
    portion = re.fullmatch(rf"({_NUMBER})\s*(?:%|persen|percent) (?:of|dari) ({_NUMBER})", body)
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
    if len(prompt) > 512 or "\n" in prompt or not (any(c.isdigit() for c in prompt) or "," in prompt):
        return None
    text = prompt.strip().removesuffix(".").removesuffix("?")
    if structured := _structured(text):
        return structured
    text = text.lower()
    style = _ONLY.search(text)
    if style:
        text = text[:style.start()]
    try:
        parsed = _formula(text)
        if not parsed:
            return None
        expr, suffix = parsed
        if style and style[1] in ("percentage only", "persen saja") and suffix != "%":
            return None
        # The closed grammar supplies constants, never arbitrary model literals or result IDs.
        result = calculate({"expression": expr}, None, expr)
        if not result.ok:
            return None
        value = Decimal(result.output)
        if style and style[1] in ("dua desimal", "two decimal places"):
            shown = format(value.quantize(Decimal("0.01"), ROUND_HALF_UP), "f")
        else:
            shown = format(value, "f")
            if "." in shown:
                shown = shown.rstrip("0").rstrip(".")
        if re.search(r"\b(?:berapa|hitung|dari|harga|dikali|dibagi)\b", text):
            shown = shown.replace(".", ",")
        if style and style[1] in ("number only", "angka saja"):
            suffix = ""
        if "≈" in result.summary and not style:
            return "≈ " + shown + suffix
        return shown + suffix
    except RavenError as exc:
        if str(exc) == "Division by zero":
            return "Tidak terdefinisi." if text.startswith(("berapa", "hitung")) else "Undefined."
        return None
    except (ValueError, ArithmeticError):
        return None
