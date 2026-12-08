"""Bounded, untrusted page extraction: HTML, feeds, JSON and text to ordered blocks.

Also splits extracted text into passages and selects those matching a query.
Pure functions; lxml is imported lazily inside the isolated fetch worker.
"""
import codecs
from contextlib import suppress
from dataclasses import dataclass
import json
import math
import re
from unicodedata import category, normalize


class Denied(ValueError):
    """A policy or resource refusal; the message is a fixed status code."""


MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 100_000
MAX_BLOCKS = 2000
MAX_JSON_DEPTH = 48
MAX_JSON_NODES = 50_000
MAX_XML_NODES = 20_000
PASSAGE_CHARS = 900

_SPECIAL_TAG_RE = re.compile(r"(?i)<(/?(?:tool_call|tool_response|think|s)\b)|\[(\/?INST)\]")


def neutralize(text: str) -> str:
    """Drop invisible control characters and break chat-template control tokens."""
    text = "".join(c for c in text if c in "\n\t" or not category(c).startswith("C"))
    text = text.replace("<|", "< |").replace("|>", "| >")
    return _SPECIAL_TAG_RE.sub(
        lambda m: f"< {m.group(1)}" if m.group(1) is not None else f"[ {m.group(2)}]", text)


def _squash(text: str) -> str:
    return " ".join(text.split())


def _decode(body: bytes, content_type: str) -> str:
    match = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", content_type or "", re.I)
    if not match:
        match = re.search(rb"<meta[^>]{0,200}?charset\s*=\s*[\"']?([\w.:-]+)", body[:4096], re.I)
    name = "utf-8"
    if match:
        declared = match.group(1)
        declared = declared.decode("ascii") if isinstance(declared, bytes) else declared
        with suppress(LookupError, ValueError):
            info = codecs.lookup(declared)
            # Only ordinary text codecs; never transforms such as zlib or rot13.
            if getattr(info, "_is_text_encoding", True) and info.name not in ("utf-7", "undefined"):
                name = info.name
    if name == "utf-8":
        name = "utf-8-sig"
    return body.decode(name, errors="replace")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Denied("parse_error")
        result[key] = value
    return result


def _no_constant(_value):
    raise Denied("parse_error")


def bounded_json(text: str):
    depth = count = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            count += 1
            if depth > MAX_JSON_DEPTH:
                raise Denied("resource_limit")
        elif char in "]}":
            depth -= 1
        elif char in ",:":
            count += 1
        if count > MAX_JSON_NODES:
            raise Denied("resource_limit")
    try:
        # Numbers keep their source spelling.
        return json.loads(text, object_pairs_hook=_unique_pairs, parse_constant=_no_constant,
                          parse_float=str, parse_int=str)
    except (ValueError, RecursionError):
        raise Denied("parse_error") from None


def _json_blocks(value, path: str, blocks: list) -> None:
    """One block per object keeps an item's fields together."""
    if len(blocks) >= MAX_BLOCKS:
        return
    if isinstance(value, (dict, list)):
        items = value.items() if isinstance(value, dict) else enumerate(value)
        scalars, nested = [], []
        for key, item in items:
            (nested if isinstance(item, (dict, list)) else scalars).append((key, item))
        if scalars:
            text = "; ".join(f"{key}: {item if isinstance(item, str) else json.dumps(item)}"
                             for key, item in scalars)
            blocks.append(("json", f"{path} {text}".strip() if path else text))
        for key, item in nested:
            _json_blocks(item, f"{path}.{key}" if path else str(key), blocks)
    else:
        blocks.append(("json", f"{path}: {value}" if path else str(value)))


def _feed(text: str):
    from xml.etree import ElementTree
    from xml.parsers import expat

    def refuse(*_args):
        raise Denied("parse_error")

    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    guard = expat.ParserCreate()
    guard.StartDoctypeDeclHandler = refuse  # no DTD means no entity declarations at all
    guard.EntityDeclHandler = refuse
    try:
        guard.Parse(text, True)
        root = ElementTree.fromstring(text)
    except (expat.ExpatError, ElementTree.ParseError, ValueError):
        raise Denied("parse_error") from None
    if sum(1 for _ in root.iter()) > MAX_XML_NODES:
        raise Denied("resource_limit")
    title, blocks, dates = "", [], []
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "title" and not title:
            title = _squash("".join(node.itertext()))
        if tag not in ("item", "entry"):
            continue
        lines = []
        for child in node:
            name = child.tag.rsplit("}", 1)[-1]
            if name not in ("title", "link", "description", "summary", "content", "pubDate",
                            "published", "updated", "author"):
                continue
            value = _squash("".join(child.itertext())) or child.get("href", "")
            value = _squash(re.sub(r"<[^>]{0,500}>", " ", value))[:600]
            if not value:
                continue
            lines.append(f"{name}: {value}")
            if name in ("pubDate", "published", "updated"):
                dates.append(("item_updated" if name == "updated" else "item_published", value, name))
        if lines:
            blocks.append(("item", "\n".join(lines)))
    return title, blocks, dates

_DROP_XPATH = (
    "//script|//style|//template|//noscript|//iframe|//svg|//nav|//footer|//aside|//button|//select"
    "|//*[@hidden]|//*[@aria-hidden='true']|//*[@role='navigation']"
    "|//*[contains(translate(@style,' ',''),'display:none')]"
)
_BLOCK_TAGS = frozenset((
    "address", "article", "blockquote", "body", "br", "caption", "center", "dd", "div", "dl", "dt",
    "figcaption", "figure", "form", "header", "hr", "li", "main", "ol", "p", "section", "table",
    "tbody", "td", "tfoot", "th", "thead", "tr", "ul", "details", "summary",
))
_HEADINGS = frozenset(("h1", "h2", "h3", "h4", "h5", "h6"))


def _html_dates(root) -> list:
    dates = []
    keys = {"article:published_time": "published", "og:article:published_time": "published",
            "datepublished": "published", "article:modified_time": "modified", "datemodified": "modified"}
    for node in root.xpath("//meta[@content]|//time[@datetime]"):
        key = (node.get("property") or node.get("name") or node.get("itemprop") or "").lower()
        if key in keys:
            dates.append((keys[key], node.get("content") or node.get("datetime"), f"meta:{key}"))
    for node in root.xpath("//script[@type='application/ld+json']")[:20]:
        try:
            data = bounded_json(node.text or "")
        except Denied:
            continue
        queue = data[:100] if isinstance(data, list) else [data]
        for record in queue:
            if not isinstance(record, dict):
                continue
            if isinstance(record.get("@graph"), list) and len(queue) < 200:
                queue.extend(record["@graph"][:100])
            kinds = record.get("@type")
            kinds = kinds if isinstance(kinds, list) else [kinds]
            if not any(isinstance(k, str) and k.endswith(("Article", "BlogPosting")) for k in kinds):
                continue
            for name, kind in (("datePublished", "published"), ("dateModified", "modified")):
                if isinstance(record.get(name), str):
                    dates.append((kind, record[name], f"jsonld:{name}"))
    return dates


def _table_blocks(table, add) -> None:
    rows = table.xpath("./tr|./thead/tr|./tbody/tr|./tfoot/tr")
    header: list[str] = []
    for row in rows:
        cells = [_squash(cell.text_content()) for cell in row.xpath("./th|./td")]
        if not any(cells):
            continue
        if not header and not row.xpath("./td"):
            header = cells
            add("row", " | ".join(cells))
            continue
        if header and len(cells) == len(header):
            text = " | ".join(f"{h}: {c}" if h else c for h, c in zip(header, cells) if c)
        else:
            text = " | ".join(c for c in cells if c)
        add("row", text)


def _html(text: str):
    from lxml import etree, html

    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    parser = html.HTMLParser(no_network=True, huge_tree=False, recover=True, remove_comments=True)
    try:
        root = html.document_fromstring(text, parser=parser)
    except (etree.ParserError, ValueError):
        raise Denied("parse_error") from None
    title = _squash(root.findtext(".//title") or "")
    dates = _html_dates(root)
    for node in root.xpath(_DROP_XPATH):
        if node.getparent() is not None:
            node.drop_tree()
    body = root.find("body")
    scope = body if body is not None else root
    total = len(_squash(scope.text_content()))
    for path, share in ((".//main|.//*[@role='main']", 0.25), (".//article", 0.4)):
        found = scope.xpath(path)
        if len(found) == 1 and len(_squash(found[0].text_content())) >= share * total:
            scope = found[0]
            break

    blocks: list = []
    buffer: list[str] = []

    def add(kind: str, value: str) -> None:
        if value.strip() and len(blocks) <= MAX_BLOCKS:
            blocks.append((kind, value))

    def flush(kind: str = "paragraph") -> None:
        add(kind, _squash("".join(buffer)))
        buffer.clear()

    def walk(node, depth: int) -> None:
        tag = node.tag
        if not isinstance(tag, str) or depth > 200:
            return
        if tag in _HEADINGS:
            flush()
            add("heading", _squash(node.text_content()))
            return
        if tag == "pre":
            flush()
            add("code", node.text_content().strip("\n"))
            return
        if tag == "table" and node.find(".//table") is None:
            flush()
            _table_blocks(node, add)
            return
        block = tag in _BLOCK_TAGS
        if block:
            flush()
        buffer.append(node.text or "")
        for child in node:
            walk(child, depth + 1)
            buffer.append(child.tail or "")
        if tag == "time" and (stamp := node.get("datetime")):
            buffer.append(f" ({stamp})")
        if block:
            flush("item" if tag == "li" else "paragraph")

    walk(scope, 0)
    flush()
    return title, blocks, dates


def _plain(text: str):
    blocks: list = []
    current: list[str] = []
    fenced = False

    def flush(kind: str) -> None:
        if any(line.strip() for line in current):
            blocks.append((kind, "\n".join(current).strip("\n")))
        current.clear()

    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            if not fenced:
                flush("paragraph")
            current.append(line)
            if fenced:
                flush("code")
            fenced = not fenced
        elif fenced:
            current.append(line)
        elif re.match(r"#{1,6}\s", line):
            flush("paragraph")
            blocks.append(("heading", line.lstrip("#").strip()))
        elif not line.strip():
            flush("paragraph")
        else:
            current.append(line)
    flush("code" if fenced else "paragraph")
    return "", blocks, []


def extract(body: bytes, content_type: str) -> dict:
    """Normalise a fetched document into ordered (kind, text) blocks plus date signals."""
    if len(body) > MAX_BODY_BYTES:
        raise Denied("resource_limit")
    media = (content_type or "").split(";", 1)[0].strip().lower()
    text = _decode(body, content_type)
    if media in ("", "application/octet-stream"):
        if b"\0" in body[:4096]:
            raise Denied("unsupported_content")
        head = text.lstrip()[:512].lower()
        media = ("text/html" if head.startswith(("<!doctype html", "<html")) else
                 "application/xml" if head.startswith(("<?xml", "<rss", "<feed")) else
                 "application/json" if head.startswith(("{", "[")) else "text/plain")
    if media == "application/json" or media.endswith("+json"):
        title, blocks, dates, method = "", [], [], "json"
        _json_blocks(bounded_json(text), "", blocks)
    elif media in ("application/rss+xml", "application/atom+xml", "application/xml", "text/xml"):
        (title, blocks, dates), method = _feed(text), "feed"
    elif media in ("text/html", "application/xhtml+xml"):
        (title, blocks, dates), method = _html(text), "html"
    elif media in ("text/plain", "text/markdown", "text/x-markdown"):
        (title, blocks, dates), method = _plain(text), "text"
    else:
        raise Denied("unsupported_content")

    kept, room, partial = [], MAX_TEXT_CHARS, "�" in text
    for kind, value in blocks:
        value = neutralize(value)
        if not value.strip():
            continue
        if len(kept) >= MAX_BLOCKS or len(value) > room:
            partial = True
            if len(kept) < MAX_BLOCKS and room > 500:
                kept.append((kind, value[:room]))
            break
        kept.append((kind, value))
        room -= len(value)
    title = neutralize(title)[:200]
    if not kept:
        raise Denied("empty_content")
    if re.search(r"(?i)^(just a moment|attention required|access denied|are you a robot)", title) \
            and sum(len(v) for _, v in kept) < 2000:
        raise Denied("blocked")
    return {"title": title, "blocks": kept, "method": method, "partial": partial,
            "dates": [(k, neutralize(str(raw))[:100], p) for k, raw, p in dates[:32]]}


# ---------------------------------------------------------------------------
# Passages and lexical search
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"--?\w[\w-]*|\w+(?:[._-]\w+)*")
_STOPWORDS = frozenset((
    "a an and are as at be by can do does for from how i in is it its of on or that the this to was "
    "what when where which who why will with you your me my about tell please "
    "ada adalah akan apa apakah atau bagaimana berapa dan dari dengan di ini itu ke pada saya "
    "tentang tolong untuk yang bagi boleh ialah kepada mana siapa"
).split())


_UNSPACED_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]{2,}")


def terms(text: str) -> set[str]:
    found: set[str] = set()
    folded = normalize("NFKC", text).casefold()
    for token in _WORD_RE.findall(folded):
        found.add(token)
        found.update(part for part in re.split(r"[-_.]+", token) if len(part) > 1)
    # Scripts written without spaces: character bigrams stand in for words.
    for run in _UNSPACED_RE.findall(folded):
        found.update(run[i:i + 2] for i in range(len(run) - 1))
    return found - _STOPWORDS


@dataclass(frozen=True)
class Passage:
    start: int
    end: int
    text: str
    heading: str


def passages(blocks, size: int = PASSAGE_CHARS) -> tuple[str, tuple[Passage, ...]]:
    """Slice the immutable normalised text at block boundaries; offsets index that text."""
    text = "\n".join(value for _, value in blocks)
    spans: list[tuple[int, int, str]] = []
    heading, offset, start, end = "", 0, None, 0

    def close() -> None:
        nonlocal start
        if start is not None:
            spans.append((start, end, heading))
            start = None

    for kind, value in blocks:
        stop = offset + len(value)
        if kind == "heading":
            close()
            heading = value[:200]
        if start is not None and stop - start > size:
            close()
        if len(value) > size:
            close()
            position = offset
            while position < stop:
                cut = min(position + size, stop)
                if cut < stop:
                    boundary = max(text.rfind("\n", position, cut), text.rfind(" ", position, cut))
                    if boundary > position + size // 2:
                        cut = boundary + 1
                spans.append((position, cut, heading))
                position = cut
        else:
            if start is None:
                start = offset
            end = stop
        offset = stop + 1
    close()
    return text, tuple(Passage(a, b, text[a:b], h) for a, b, h in spans)


def rank(items: tuple[Passage, ...], query: str) -> list[int]:
    """Indices of matching passages, best first: exact phrase, identifiers, term coverage."""
    wanted = terms(query)
    if not wanted:
        return []
    phrase = _squash(normalize("NFKC", query).casefold())
    identifiers = {t for t in wanted if re.search(r"[-_.\d]", t)}
    sets = [terms(p.text) for p in items]
    count = len(items)
    # Rare words say more about a passage than words that occur everywhere in the document.
    weight = {t: math.log(1 + count / (1 + sum(t in s for s in sets))) for t in wanted}
    total = sum(weight.values())
    scored = []
    for index, passage in enumerate(items):
        matched = wanted & sets[index]
        heading = wanted & terms(passage.heading)
        if not matched and not heading:
            continue
        score = sum(weight[t] for t in matched) / total + 0.35 * sum(weight[t] for t in heading) / total
        score += len(identifiers & sets[index])
        if len(wanted) > 1 and phrase in _squash(normalize("NFKC", passage.text).casefold()):
            score += 2
        scored.append((-score, index))
    return [index for _, index in sorted(scored)]


def select(items: tuple[Passage, ...], query: str, budget_chars: int) -> list[Passage]:
    """Best passages within a character budget, returned in document order.

    Without a query match the leading passages are returned; the caller reports that.
    """
    order = rank(items, query) or range(len(items))
    chosen, used = [], 0
    for index in order:
        size = len(items[index].text)
        if used + size > budget_chars:
            if not chosen and budget_chars >= 200:
                p = items[index]
                return [Passage(p.start, p.start + budget_chars, p.text[:budget_chars], p.heading)]
            continue
        chosen.append(index)
        used += size
    return [items[index] for index in sorted(chosen)]

