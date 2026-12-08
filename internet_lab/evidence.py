"""Iteration 006: turn-local evidence, provenance and temporal acceptance.

Authorization is granted by the controller, never from raw model output.
A registered source is NOT automatically exposed or factually verified.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import hashlib
import re
from internet_lab.fetch import parse_url, Denied
from internet_lab.extract import Document, DateSignal, clean
from internet_lab.find import Index, Passage, build_index

MAX_SOURCES=20
MAX_DOCS=6
MAX_FRAGMENTS=80
MAX_DOCUMENT_CHARS=300_000

class EvidenceError(ValueError):
    pass

@dataclass(frozen=True)
class Source:
    id: int
    url: str
    title: str
    origin: str
    discovered_at: datetime
    document_id: str | None = None
    final_url: str | None = None

@dataclass(frozen=True)
class Fragment:
    id: str
    source_id: int
    kind: str
    text: str
    document_id: str | None = None
    start: int | None = None
    end: int | None = None
    heading: str = ""

def _utc(value):
    if value.tzinfo is None or value.utcoffset() is None:
        raise EvidenceError("naive_clock")
    return value.astimezone(timezone.utc)

def _date(value):
    # Require an explicit offset and at least minute precision. Date-only
    # signals are unresolved, never guessed as midnight.
    if not isinstance(value,str) or "T" not in value:
        return None
    try:
        return _utc(datetime.fromisoformat(value.replace("Z","+00:00")))
    except ValueError:
        return None

def publication_status(signals: tuple[DateSignal,...], start: datetime, end: datetime):
    start,end=_utc(start),_utc(end)
    if start>end: raise EvidenceError("invalid_window")
    raw=[s.raw for s in signals if s.kind=="published"]
    if not raw: return "undated"
    instants=[_date(v) for v in raw]
    if any(v is None for v in instants): return "ambiguous"
    if len(set(instants))!=1: return "conflicting"
    stamp=instants[0]
    if stamp>end: return "future_or_outside_window"
    return "eligible" if start<=stamp else "stale"

class Store:
    def __init__(self, now: datetime, *, user_urls=(), named_hn: str | None=None):
        self.now=_utc(now)
        self._sources={}
        self._keys={}
        self._docs={}
        self._indices={}
        self._fragments={}
        self._failed=set()
        self._next=1
        self._closed=False
        self._evidence_seen=False
        # Caller has already established original user intent and privacy.
        for url in user_urls:
            self._register(url,"","user_url")
        aliases={"newest":"https://news.ycombinator.com/newest",
                 "top":"https://news.ycombinator.com/"}
        if named_hn is not None:
            if named_hn not in aliases: raise EvidenceError("unknown_alias")
            self._register(aliases[named_hn],"Hacker News","trusted_alias")

    def _active(self):
        if self._closed: raise EvidenceError("turn_closed")

    def _register(self, raw, title, origin):
        self._active()
        url=parse_url(raw).url
        if url in self._keys:
            return self._sources[self._keys[url]]
        if len(self._sources)>=MAX_SOURCES: raise EvidenceError("source_capacity")
        source=Source(self._next,url,clean(title)[:160],origin,self.now)
        self._next+=1
        self._sources[source.id]=source
        self._keys[url]=source.id
        return source

    def search_allowed(self, query, authorize):
        self._active()
        # Strict candidate: all arbitrary fresh model search after any evidence
        # exposure is prohibited. Controller-owned fallback occurs before exposure.
        return not self._evidence_seen and authorize(query)

    def register_search_hit(self, hit):
        self._active()
        if self._evidence_seen: raise EvidenceError("post_evidence_search_denied")
        source=self._register(hit.url,hit.title,"search_hit")
        return self._fragment(source.id,"search_snippet",clean(hit.snippet)[:500])

    def source(self, target):
        self._active()
        if not isinstance(target,str): raise EvidenceError("invalid_target")
        if re.fullmatch(r"[1-9][0-9]{0,5}",target):
            sid=int(target)
        else:
            # Exact registered URL only; no model-generated URL mutation.
            sid=self._keys.get(target)
        if sid not in self._sources: raise EvidenceError("unknown_source")
        return self._sources[sid]

    def sources(self):
        self._active()
        return tuple(self._sources.values())

    def network_url(self, target):
        source=self.source(target)
        if source.document_id is not None: raise EvidenceError("cached_source")
        if source.id in self._failed: raise EvidenceError("previous_fetch_failed")
        return source.url

    def mark_failed(self,target):
        self._failed.add(self.source(target).id)

    def attach_document(self,target,doc:Document,final_url):
        source=self.source(target)
        if source.document_id is not None: raise EvidenceError("immutable_document")
        final=parse_url(final_url)
        if final.origin!=parse_url(source.url).origin: raise EvidenceError("redirect_denied")
        identity=hashlib.sha256(repr(doc).encode("utf-8")).hexdigest()
        if identity not in self._docs:
            if len(self._docs)>=MAX_DOCS: raise EvidenceError("document_capacity")
            size=sum(len(b.text)+len(b.heading) for d in self._docs.values() for b in d.blocks)
            size+=sum(len(b.text)+len(b.heading) for b in doc.blocks)
            if size>MAX_DOCUMENT_CHARS: raise EvidenceError("document_capacity")
            index=build_index(doc)
            self._docs[identity]=doc
            self._indices[identity]=index
        self._sources[source.id]=replace(source,document_id=identity,final_url=final.url)
        return self._sources[source.id]

    def cached(self,target):
        source=self.source(target)
        if source.document_id is None: return None
        return self._docs[source.document_id],self._indices[source.document_id]

    def _fragment(self,sid,kind,text,document_id=None,start=None,end=None,heading=""):
        if not text.strip(): raise EvidenceError("empty_fragment")
        key=hashlib.sha256(repr((sid,kind,text,document_id,start,end,heading)).encode("utf-8")).hexdigest()
        if key not in self._fragments:
            if len(self._fragments)>=MAX_FRAGMENTS: raise EvidenceError("fragment_capacity")
            self._fragments[key]=Fragment(key,sid,kind,text,document_id,start,end,heading)
        return self._fragments[key]

    def passage(self,target,p:Passage):
        source=self.source(target)
        cached=self.cached(target)
        if cached is None: raise EvidenceError("not_cached")
        _,index=cached
        if p not in index.passages or index.text[p.start:p.end]!=p.text:
            raise EvidenceError("unknown_passage")
        return self._fragment(source.id,"document_passage",p.text,
                              source.document_id,p.start,p.end,p.heading)

    def expose(self, fragment_ids):
        """Controller calls this with IDs actually selected for model context.

        Recompute allowed IDs on every final inference, including compaction.
        """
        self._active()
        fragments=tuple(self._fragments[fid] for fid in dict.fromkeys(fragment_ids))
        if fragments: self._evidence_seen=True
        return fragments

    def citation_map(self, final_fragment_ids):
        fragments=self.expose(final_fragment_ids)
        return {f.source_id:self._sources[f.source_id].url for f in fragments}

    def close(self):
        self._sources.clear()
        self._keys.clear()
        self._docs.clear()
        self._indices.clear()
        self._fragments.clear()
        self._failed.clear()
        self._closed=True

def validate_citations(text, source_map):
    # Match Raven-style numeric citation groups. Reject invalid groups, not
    # silently present a model-invented Sources section.
    if re.search(r"(?im)^\s*(?:#{1,6}\s*)?sources\s*:",text):
        raise EvidenceError("model_generated_sources")
    ids=[]
    for group in re.findall(r"\[(\d+(?:\s*,\s*\d+)*)\]",text):
        for raw in group.split(","):
            sid=int(raw)
            if sid not in source_map: raise EvidenceError("unexposed_citation")
            if sid not in ids: ids.append(sid)
    return tuple((sid,source_map[sid]) for sid in ids)
