"""Iteration 004: bounded, explicit extraction candidates; no network I/O."""
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import re
import unicodedata

MAX_BYTES = 1024*1024
MAX_TEXT = 100_000
MAX_BLOCKS = 1000
MAX_DEPTH = 48
MAX_NODES = 20_000

@dataclass(frozen=True)
class Block:
    kind: str
    text: str
    heading: str = ""

@dataclass(frozen=True)
class DateSignal:
    kind: str
    raw: str
    provenance: str

@dataclass(frozen=True)
class Document:
    content_sha256: str
    blocks: tuple[Block, ...]
    dates: tuple[DateSignal, ...]
    method: str
    partial: bool = False

class ExtractionError(ValueError):
    pass

def clean(text):
    return "".join(c for c in text if c in "\n\t" or not unicodedata.category(c).startswith("C"))

def pairs(items):
    result = {}
    for k,v in items:
        if k in result:
            raise ExtractionError("duplicate_key")
        result[k] = v
    return result

def reject_constant(value):
    raise ExtractionError("nonfinite_number")

def bounded_json(text):
    depth, count, quoted, escaped = 0, 0, False, False
    for c in text:
        if quoted:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
        elif c in "[{":
            depth += 1
            count += 1
            if depth > MAX_DEPTH:
                raise ExtractionError("depth_limit")
        elif c in "]}":
            depth -= 1
        elif c in ",:":
            count += 1
        if count > MAX_NODES:
            raise ExtractionError("node_limit")
    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=reject_constant, parse_float=Decimal)
    except (ValueError, RecursionError) as exc:
        raise ExtractionError("invalid_json") from exc

def _project_json(value, path="$"):
    if isinstance(value, dict):
        for k,v in value.items():
            yield from _project_json(v, path+"["+json.dumps(k,ensure_ascii=False)+"]")
    elif isinstance(value, list):
        for i,v in enumerate(value):
            yield from _project_json(v, path+"["+str(i)+"]")
    else:
        raw = str(value) if isinstance(value, Decimal) else json.dumps(value, ensure_ascii=False)
        yield Block("json", path+" = "+raw)

def _xml(text):
    from defusedxml import ElementTree
    try:
        root = ElementTree.fromstring(text, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except Exception as exc:
        raise ExtractionError("invalid_xml") from exc
    stack = [(root,1)]
    count = 0
    while stack:
        node, depth = stack.pop()
        count += 1
        if depth > MAX_DEPTH or count > MAX_NODES:
            raise ExtractionError("xml_limit")
        stack.extend((child,depth+1) for child in node)
    blocks, dates = [], []
    for item in root.iter():
        tag = item.tag.rsplit("}",1)[-1]
        if tag not in ("item","entry"):
            continue
        fields = []
        for child in item:
            name = child.tag.rsplit("}",1)[-1]
            if name not in ("title","link","description","summary","content","pubDate","published","updated","author"):
                continue
            value = "".join(child.itertext()).strip() or child.get("href","")
            fields.append(name+": "+value)
            if name in ("pubDate","published","updated") and value:
                dates.append(DateSignal("item_updated" if name=="updated" else "item_published",value,"feed_"+name))
        blocks.append(Block("feed_item","\n".join(fields)))
    return blocks, dates

def _html_structural(text):
    from lxml import html, etree
    parser = html.HTMLParser(no_network=True, huge_tree=False, recover=True)
    try:
        root = html.fromstring(text, parser=parser)
    except (etree.ParserError, ValueError) as exc:
        raise ExtractionError("invalid_html") from exc
    nodes = list(root.iter())
    if len(nodes)>MAX_NODES:
        raise ExtractionError("node_limit")
    dates = []
    for node in root.xpath("//meta[@content]"):
        key = (node.get("property") or node.get("name") or "").lower()
        kind = {"article:published_time":"published","datepublished":"published",
                "article:modified_time":"modified","datemodified":"modified"}.get(key)
        if kind:
            dates.append(DateSignal(kind,node.get("content"),"html_meta:"+key))
    for node in root.xpath("//script[@type='application/ld+json']"):
        try:
            data = bounded_json(node.text or "")
        except ExtractionError:
            continue
        # Only direct article records (including @graph); not arbitrary generic dates.
        records = data if isinstance(data,list) else [data]
        for record in records[:100]:
            if not isinstance(record,dict): continue
            group = record.get("@graph",[])
            items = [record]+(group[:100] if isinstance(group,list) else [])
            for item in items:
                if not isinstance(item,dict): continue
                typ = item.get("@type")
                types = [typ] if isinstance(typ,str) else typ if isinstance(typ,list) else []
                if not any(x in ("Article","NewsArticle","BlogPosting") for x in types): continue
                for field,kind in (("datePublished","published"),("dateModified","modified")):
                    if isinstance(item.get(field),str):
                        dates.append(DateSignal(kind,item[field],"jsonld:"+field))
    for node in root.xpath("//script|//style|//template|//noscript|//iframe|//svg"):
        node.drop_tree()
    blocks, heading = [], ""
    for node in root.iter():
        tag = node.tag
        if not isinstance(tag,str): continue
        if tag in ("h1","h2","h3","h4","h5","h6"):
            heading = " ".join(node.text_content().split())
            blocks.append(Block("heading",heading,heading))
        elif tag == "table":
            headers = []
            for row in node.xpath(".//tr"):
                cells = [" ".join(cell.text_content().split()) for cell in row.xpath("./th|./td")]
                if not cells: continue
                if row.xpath("./th"):
                    headers = cells
                blocks.append(Block("table_row"," | ".join(headers+cells if headers and cells!=headers else cells),heading))
        elif tag in ("p","li","pre","blockquote","title"):
            if any(a.tag in ("table","li","pre","blockquote") for a in node.iterancestors()):
                continue
            value = node.text_content()
            if tag != "pre": value = " ".join(value.split())
            blocks.append(Block("code" if tag=="pre" else tag,value,heading))
    return blocks, dates

def _html_trafilatura(text):
    import trafilatura
    output = trafilatura.extract(text, output_format="txt", include_tables=True, include_links=False)
    if not output:
        raise ExtractionError("empty_content")
    # Date signals independently extracted by structural candidate, not invented.
    _, dates = _html_structural(text)
    return [Block("paragraph",p) for p in output.splitlines() if p.strip()], dates

def extract(body: bytes, content_type: str, *, html_method="structural") -> Document:
    if not isinstance(body,bytes) or len(body)>MAX_BYTES:
        raise ExtractionError("byte_limit")
    try:
        text = body.decode("utf-8-sig",errors="strict")
    except UnicodeDecodeError as exc:
        raise ExtractionError("unsupported_charset") from exc
    media = content_type.split(";",1)[0].strip().lower()
    dates = []
    if media == "application/json" or media.endswith("+json"):
        blocks, method = _project_json(bounded_json(text)), "json"
    elif media in ("application/rss+xml","application/atom+xml","application/xml","text/xml"):
        blocks, dates = _xml(text)
        method = "feed"
    elif media in ("text/html","application/xhtml+xml"):
        fn = {"structural":_html_structural,"trafilatura":_html_trafilatura}.get(html_method)
        if fn is None: raise ExtractionError("unknown_extractor")
        blocks, dates = fn(text)
        method = html_method
    elif media in ("text/plain","text/markdown"):
        blocks, method = (Block("line",line) for line in text.splitlines()), "text"
    else:
        raise ExtractionError("unsupported_content")
    result, remaining, partial = [], MAX_TEXT, False
    for block in blocks:
        value = clean(block.text)
        heading = clean(block.heading)[:300]
        if not value.strip(): continue
        if len(result)>=MAX_BLOCKS or len(value)>remaining:
            partial = True
            break
        result.append(Block(block.kind,value,heading))
        remaining -= len(value)
    if not result:
        raise ExtractionError("empty_content")
    if len(dates)>128: partial=True
    bounded_dates = tuple(DateSignal(d.kind,clean(d.raw)[:200],d.provenance) for d in dates[:128])
    return Document(hashlib.sha256(body).hexdigest(),tuple(result),bounded_dates,method,partial)
