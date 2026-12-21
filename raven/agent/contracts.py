"""Explicit read, aggregate and save contracts. Only user text determines paths and fields."""
from dataclasses import dataclass
from pathlib import PurePath
import re

from .read_validation import read_target

_PATH = r'(?:"[\w ./-]+"|[\w./-]+)'
_FIELD = r"[a-z_][a-z_0-9]{0,47}"
_READ = re.compile(rf"(?:read|open|baca) (?P<src>{_PATH}) (?:"
                   r"and (?:return|give) (?:(?:just|only) )?(?:its |the )?code(?: only)?|"
                   r"dan (?:jawab|berikan) kodenya saja|"
                   rf"and copy (?:its |the )?code(?: alone)? (?:into|to) (?P<dst>{_PATH}))", re.I)
_SAVE = re.compile(rf"(?:read|using|baca) (?P<src>{_PATH}) (?:and save|save|dan simpan) "
                   r"(?:(?:the )?(?P<op>difference between|sum of|selisih|jumlah) )?"
                   rf"total (?P<a>{_FIELD})(?: (?P<link>and|dan|minus|plus) total (?P<b>{_FIELD}))?"
                   rf"(?: as (?:just )?a number| saja)? (?:in|into|to|ke) (?P<dst>{_PATH})", re.I)
_GROUP = re.compile(rf"(?:using|from) (?P<src>{_PATH})[,]? (?:list|show) total (?P<a>{_FIELD}) by "
                    rf"(?P<key>{_FIELD}) as (?P=key) number, one line (?:each|per group) in "
                    r"(?P<order>calendar|alphabetical) order", re.I)
_MONTHS = ("january february march april may june july august september october november december",
           "januari februari maret april mei juni juli agustus september oktober november desember")
_MONTH = {month: i for language in _MONTHS for i, month in enumerate(language.split())}


@dataclass(frozen=True)
class Request:
    source: str
    destination: str = ""
    view: str = ""
    operator: str = ""
    order: str = ""
    indonesian: bool = False


def recognize(prompt: str, root: str) -> Request | None:
    if len(prompt) > 512:
        return None
    text = prompt.strip().removesuffix(".")
    match = _READ.fullmatch(text) or _SAVE.fullmatch(text) or _GROUP.fullmatch(text)
    if not match:
        return None
    parts = match.groupdict()
    paths = []
    for name in (parts["src"], parts.get("dst")):
        if not name:
            continue
        path = read_target(name.strip('"'), root)
        if path.anchor or ".." in path.parts or not path.name:
            return None
        paths.append(str(path))
    src, dst = paths[0], paths[1] if len(paths) > 1 else ""
    if dst and (not dst.lower().endswith(".txt") or dst.casefold() == src.casefold()):
        return None
    local = text.lower().startswith("baca ")
    if match.re is _READ:
        if PurePath(src).suffix.lower() != ".txt":
            return None
        return Request(src, dst, indonesian=local)
    if not src.lower().endswith(".csv"):
        return None
    a = parts["a"].lower()
    if match.re is _GROUP:
        key = parts["key"].lower()
        return Request(src, view=f"SELECT {key}, SUM({a}) FROM data GROUP BY {key}", order=parts["order"].lower())
    op, link = (parts[k] or "" for k in ("op", "link"))
    view = f"SUM({a})"
    operator = ""
    if op or link:
        if not link or bool(op) != (link.lower() in ("and", "dan")):
            return None
        operator = "-" if (op or link).lower() in ("difference between", "selisih", "minus") else "+"
        view += f", SUM({parts['b'].lower()})"
    return Request(src, dst, f"SELECT {view} FROM data", operator, indonesian=local)


def render_groups(rows, order):
    pairs = []
    for item in rows:
        if len(item.group) != 1 or item.operation != "SUM":
            return None
        name = item.group[0][1]
        if not re.fullmatch(r"[\w -]{1,80}", name) or not name.strip():
            return None
        key = name.casefold()
        if order == "calendar" and key not in _MONTH:
            return None
        pairs.append((_MONTH[key] if order == "calendar" else key, name, item.value))
    if not pairs or len({p[0] for p in pairs}) != len(pairs):
        return None
    return "\n".join(f"{name} {value}" for _, name, value in sorted(pairs))


def execute(request, call):
    """At most one source read, one calculation and one create. A failed dependency stops here."""
    if request.view:
        result, keys = call("query_csv", path=request.source, view=request.view)
    else:
        result, keys = call("read_file", path=request.source)
    if not result.ok or result.truncated or result.target_path != request.source:
        return None
    if request.order:
        return render_groups(result.evidence, request.order)
    if request.operator:
        if len(keys) != 2:
            return None
        result, keys = call("calculate", expression=request.operator.join(keys))
        if not result.ok:
            return None
    if request.view:
        if len(result.evidence) != 1:
            return None
        value = result.evidence[0].value
    else:
        # Accept only a single code, never instructions or arbitrary excerpts.
        line = result.output.partition("\n")[2]
        code = re.fullmatch(r"1: (?:code: |kode: )?([\w-]{1,128})", line, re.I)
        if not code:
            return None
        value = code[1]
    if not request.destination:
        return value
    result, _ = call("write_file", path=request.destination, content=value)
    if not result.ok or not result.source_changed or result.target_path != request.destination:
        return None
    return ("Tersimpan di " if request.indonesian else "Saved to ") + request.destination + "."
