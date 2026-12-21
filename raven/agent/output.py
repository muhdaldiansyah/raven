"""Explicit output constraints on self-contained requests. Never parse tool text as directives."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import re

_COPY = re.compile(
    r'(?:copy exactly|return the exact string|salin persis|salin|copy|tulis ulang|quote)'
    r' (?:(?:the )?(?:version|versi|filename|nama berkas|kode|identifier) )?'
    r'(?:"([^"\r\n]+)"|‘([^’\r\n]+)’|[\x27]([^\x27\r\n]+)[\x27]|([\w-]+(?:\.[\w-]+)*))'
    r'(?: exactly| without (?:the )?quotes| tanpa (?:tambahan apa pun|penjelasan))?', re.I)

_STYLE = (r"(?:return (?:a )?|jawab )?(?:integer only|number only|angka saja|percentage only|"
          r"persen saja|two decimal places|dua desimal|only the percentage|only the answer|"
          r"hanya hasilnya|no explanation|tanpa penjelasan|output only|no markdown)")
_PREFIX = re.compile(rf"({_STYLE}):\s+", re.I)
_END = re.compile(rf"[.?]\s*({_STYLE})\Z", re.I)
_UNDEFINED = re.compile(r"(?:if (?:undefined|the denominator is zero)|jika (?:penyebut|pembagi) nol),? "
                        r"(?:reply|return|jawab) ([\w-]+(?: [\w-]+){0,2})[.] ", re.I)

_OTHERWISE = re.compile(r"[?.] (?:return|reply) ([\w-]+) (?:if undefined|for undefined (?:growth|results?))"
                        r"(?:, otherwise a percentage)?\Z", re.I)


def literal(prompt: str) -> str | None:
    match = _COPY.fullmatch(prompt)
    if match and re.fullmatch(r"""(?:copy|salin) ["'‘][^"'’]+["'’]""", prompt, re.I):
        return None
    if match and match[4] and match[4].lower() in ("exactly", "persis", "version", "versi", "filename", "kode"):
        return None
    if match and (not match[4] or re.search(r"\b(?:exactly|persis|exact string|versi|version|"
                                            r"filename|nama berkas|kode|identifier)\b", prompt, re.I)):
        return next(x for x in match.groups() if x is not None)
    return None


@dataclass(frozen=True)
class Output:
    style: str
    local: bool
    undefined: str = ""

    def number(self, value: Decimal, suffix: str, approximate=False) -> str | None:
        if self.style in ("integer only", "number only", "angka saja"):
            if self.style == "integer only" and (approximate or value != value.to_integral_value()):
                return None
            suffix = ""
        elif self.style in ("percentage only", "persen saja", "only the percentage") and suffix != "%":
            return None
        if self.style in ("dua desimal", "two decimal places"):
            shown = format(value.quantize(Decimal("0.01"), ROUND_HALF_UP), "f")
        else:
            shown = format(value, "f")
            if "." in shown:
                shown = shown.rstrip("0").rstrip(".")
        if self.local:
            shown = shown.replace(".", ",")
        return ("≈ " if approximate and not self.style else "") + shown + suffix


def numeric_request(text: str) -> tuple[str, Output]:
    undefined = _UNDEFINED.match(text)
    percentage = False
    if undefined:
        text = text[undefined.end():]
    else:
        undefined = _OTHERWISE.search(text)
        if undefined:
            percentage = undefined[0].lower().endswith("otherwise a percentage")
            text = text[:undefined.start()]
    style = _PREFIX.match(text) or _END.search(text)
    if style:
        text = text[style.end():] if not style.start() else text[:style.start()]
    local = bool(re.search(r"\b(?:berapa|hitung|dari|harga|dikali|dibagi)\b", text, re.I))
    mode = re.sub(r"^(?:return (?:a )?|jawab )", "", style[1].lower()) if style else ""
    return text.lower(), Output("percentage only" if percentage else mode, local, undefined[1] if undefined else "")
