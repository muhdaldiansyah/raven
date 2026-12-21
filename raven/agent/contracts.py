"""Explicit read, aggregate and save contracts. Only user text determines paths and fields."""
from dataclasses import dataclass
from pathlib import PurePath
import re

from .read_validation import _NAME, read_target

_PATH = r'(?:"[\w ./-]+"|[\w./-]+)'
_FIELD = r"[a-z_][a-z_0-9]{0,47}"
_READ = re.compile(
    rf"(?:read|open|baca|buka) (?P<src>{_PATH})(?:"
    r"(?:,? (?:and|then|dan|lalu)|[.]) (?:return|give|report|reply|jawab|berikan|tampilkan) "
    r"(?:(?:just|only|hanya) )?(?:dengan )?(?:its |the )?(?:code|word|kode|kata)(?:nya)?"
    r"(?: di dalamnya)?(?: only| saja)?(?:\. (?:do not modify anything|jangan ubah apa pun))?|"
    rf" and copy (?:its |the )?code(?: alone)? (?:into|to) (?P<dst>{_PATH}))", re.I)
_VALUE = rf"(?:(?:just |only )?(?:(?:the )?value of|nilai|field) )(?P<field>{_FIELD})(?: only| saja)?"
_DEST = rf"(?:in|into|to|ke) (?P<dst>{_PATH})(?: (?:and|dan) (?P<second>{_PATH}))?"
_TAG = re.compile(rf"(?:read|open|baca|buka) (?P<src>{_PATH})[,]? (?:and|then|dan|lalu) "
                  rf"(?:(?:return|give|jawab|berikan) {_VALUE})", re.I)
_STORE = re.compile(rf"(?:read|open|baca|buka) (?P<src>{_PATH})[,]? (?:and|then|dan|lalu) "
                    rf"(?:save|write|simpan|tulis) {_VALUE} {_DEST}", re.I)
_EXTRACT = re.compile(rf"(?:extract|ambil) {_VALUE} (?:from|dari) (?P<src>{_PATH}) "
                      rf"(?:and|then|dan|lalu) (?:save|write|simpan|tulis)(?: it| hasilnya)? {_DEST}", re.I)
_SUMMARY = re.compile(rf"(?:read|open|baca|buka) (?P<src>{_PATH})[,]? (?:and|then|dan|lalu) "
                      rf"(?:save|write|simpan|tulis) (?:(?:a |the )?(?:short |brief )?summary|"
                      rf"ringkasan(?:nya)?(?: singkat)?) (?:to|into|in|ke) (?P<dst>{_PATH})", re.I)
_SAVE = re.compile(rf"(?:read|using|baca) (?P<src>{_PATH}) (?:and save|save|dan simpan) "
                   r"(?:(?:the )?(?P<op>difference between|sum of|selisih|jumlah) )?"
                   rf"total (?P<a>{_FIELD})(?: (?P<link>and|dan|minus|plus) total (?P<b>{_FIELD}))?"
                   rf"(?: as (?:just )?a number| saja)? (?:in|into|to|ke) (?P<dst>{_PATH})", re.I)
_GROUP = re.compile(rf"(?:using|from) (?P<src>{_PATH})[,]? (?:list|show) total (?P<a>{_FIELD}) by "
                    rf"(?P<key>{_FIELD}) as (?P=key) number, one line (?:each|per group) in "
                    r"(?P<order>calendar|alphabetical) order", re.I)
_BY = re.compile(rf"(?:list|show) total (?P<a>{_FIELD}) by (?P<key>{_FIELD}) (?:from|in) "
                 rf"(?P<src>{_PATH}), one line per (?:(?P=key)|group) in (?P<order>alphabetical|calendar) "
                 r"order, format (?P=key) number", re.I)
_AVERAGE = re.compile(rf"(?:find|calculate|what is|hitung|berapa) (?:the )?(?:average of|mean of|rata-rata) "
                      rf"(?P<a>{_FIELD}) (?:in|from|di|dari) (?P<src>{_PATH})[.?] "
                      r"(?:number only|(?:jawab )?angka saja)", re.I)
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
    field: str = ""
    second: str = ""
    summary: bool = False
    literal: str = ""

    @property
    def outputs(self):
        return tuple(path for path in (self.destination, self.second) if path)


def compound_outputs(direct: str, root: str):
    # Reporting only. Never derive executable instructions from this broader pattern.
    if (len(direct) <= 512
            and re.match(r"(?i)^(?:please |tolong )?(?:read|baca|extract|ambil|calculate|hitung|"
                         r"query|compare|bandingkan|summarize|ringkas)\b", direct)
            and not re.search(r"(?i)\b(?:if|unless|jika|bila|kalau|maybe|optional\w*|boleh|could|"
                              r"or|atau|explain|jelaskan|how|cara|example|contoh)\b", direct)):
        for clause in re.finditer(r"(?i)\b(?:and|then|dan|lalu|kemudian)\s+(?:save|write|create|"
                                  r"export|simpan|tulis|buat|salin)\s+(?:[^.!?;\n]{0,96}?\b"
                                  r"(?:to|in|into|as|ke|di|sebagai)\s+)?", direct):
            if target := _NAME.match(direct, clause.end()):
                yield str(read_target(target[0], root))


_CREATE = re.compile(
    r'(?:please |tolong )?(?:create|buat(?:kan)?) (?:file )?([\w-]+\.txt) '
    r'(?:containing|with content|berisi) (?P<exact>exactly |persis )?'
    r'(?:"([^"\r\n]{1,256})"|([\w-]+(?: [\w-]+){0,7}))\.?', re.I)
_CONDITION = re.compile(
    r"\b(?:if|unless|when|and|then|but|or|except|without|not|don't|no|only|from|previous|"
    r"words?|lines?|characters?|bytes?|copies|digits?|jika|bila|kalau|dan|atau|lalu|kecuali|"
    r"tanpa|jangan|tidak|hanya|dari|sebelumnya|kata|baris|karakter|salinan|angka)\b", re.I)


_COPY = re.compile(
    r"(?:(?:copy|save|write) (?:that|the previous) (?:code|word|value) (?:to|into)|"
    r"(?:salin|simpan|tulis) (?:kode|kata|nilai) (?:itu|tadi) ke) ([\w-]+\.txt)\.?", re.I)


def copy_previous(prompt, last, context):
    """Only a committed single value can supply content. Never infer the destination."""
    if last and context and context.turns and context.turns[-1] is last[0]:
        match = _COPY.fullmatch(prompt.strip())
        if match and re.fullmatch(r"[\w./+-]{1,128}", last[1]):
            return Request("", match[1], literal=last[1],
                           indonesian=bool(re.match(r"(?i)(salin|simpan|tulis) ", prompt.strip())))
    return None


def literal_create(prompt):
    """New local text only. Quotes delimit punctuation. Never interpolate or overwrite."""
    match = _CREATE.fullmatch(prompt.strip()) if len(prompt) <= 512 else None
    if not match:
        return None
    path, exact, quoted, plain = match.groups()
    if plain and (_CONDITION.search(plain) or not exact):
        return None
    if not (quoted or plain).strip():
        return None
    return Request("", path, literal=quoted or plain,
                   indonesian=bool(re.match(r"(?i)(?:tolong |buat)", prompt.strip())))


def recognize(prompt: str, root: str) -> Request | None:
    if len(prompt) > 512:
        return None
    text = prompt.strip().removesuffix(".")
    match = next((m for rule in (_READ, _SAVE, _GROUP, _BY, _AVERAGE, _TAG, _STORE, _EXTRACT, _SUMMARY)
                  if (m := rule.fullmatch(text))), None)
    if not match:
        return None
    parts = match.groupdict()
    paths = []
    for name in (parts["src"], parts.get("dst"), parts.get("second")):
        if not name:
            continue
        path = read_target(name.strip('"'), root)
        if path.anchor or ".." in path.parts or not path.name:
            return None
        paths.append(str(path))
    src, dst = paths[0], paths[1] if len(paths) > 1 else ""
    if (any(not path.lower().endswith(".txt") for path in paths[1:])
            or len({path.casefold() for path in paths}) != len(paths)):
        return None
    local = text.lower().startswith(("baca ", "ambil ", "buka "))
    if parts.get("field") or match.re is _SUMMARY:
        if not src.lower().endswith(".txt"):
            return None
        return Request(src, dst, indonesian=local, field=parts.get("field", ""),
                       second=paths[2] if len(paths) == 3 else "", summary=match.re is _SUMMARY)
    if match.re is _READ:
        if PurePath(src).suffix.lower() != ".txt":
            return None
        return Request(src, dst, indonesian=local)
    if not src.lower().endswith(".csv"):
        return None
    a = parts["a"].lower()
    if match.re is _AVERAGE:
        return Request(src, view=f"SELECT AVG({a}) FROM data", indonesian=text.lower().startswith(("hitung", "berapa")))
    if match.re in (_GROUP, _BY):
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


def field_value(lines, field):
    """Accept a single exact field in a flat assignment list. Never use values as actions."""
    found = []
    for line in lines:
        pair = re.fullmatch(r"\s*([\w-]+)\s*[:=]\s*([^\r\n]*)", line)
        if not pair:
            if line.strip():
                return None
        elif pair[1].casefold() == field.casefold():
            found.append(pair[2].strip())
    if len(found) == 1 and re.fullmatch(r"[\w./+-]{1,128}", found[0]):
        return found[0]
    return None


def execute(request, call):
    """At most one source read, one calculation and two distinct creates. A failed dependency stops here."""
    if request.literal:
        return _save(request, call, request.literal)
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
        if not request.destination:
            if result.evidence[0].operation != "AVG":
                return None
            return value.replace(".", ",") if request.indonesian else value
    elif request.field:
        lines = result.output.splitlines()[1:]
        value = field_value((line.partition(": ")[2] for line in lines), request.field)
        if value is None:
            return None
    else:
        # Accept only a single code, never instructions or arbitrary excerpts.
        line = result.output.partition("\n")[2]
        code = re.fullmatch(r"1: (?:code: |kode: )?([\w-]{1,128})", line, re.I)
        if not code:
            return None
        value = code[1]
    return _save(request, call, value)


def _save(request, call, value):
    if not request.destination:
        return value
    for path in request.outputs:
        result, _ = call("write_file", path=path, content=value)
        if not result.ok or not result.source_changed or result.target_path != path:
            return None
    return ("Tersimpan di " if request.indonesian else "Saved to ") + ", ".join(request.outputs) + "."
