"""Iteration 005. Pure passage retrieval; exact, lexical and BM25 comparators.

The caller supplies an actual model-token counter and evidence budget. No
network, inference, embeddings or persistence. Byte limits are independent.
"""
from dataclasses import dataclass
from collections import Counter
import math
import re
import unicodedata
from typing import Callable
from internet_lab.extract import Document

WORD = re.compile(r"[\w]+(?:[.\-][\w]+)*|--[\w-]+", re.UNICODE)
MAX_PASSAGES = 1000

def normalize(value):
    return unicodedata.normalize("NFKC",value).casefold()

def terms(value):
    tokens = set()
    for match in WORD.findall(normalize(value)):
        tokens.add(match)
        tokens.update(t for t in re.split(r"[-_.]+",match) if t)
    return tokens

@dataclass(frozen=True)
class Passage:
    id: int
    start: int
    end: int
    text: str
    heading: str
    kind: str

@dataclass(frozen=True)
class Index:
    text: str
    passages: tuple[Passage,...]
    term_sets: tuple[frozenset,...]
    frequencies: tuple[tuple[tuple[str,int],...],...]
    document_frequency: tuple[tuple[str,int],...]
    lengths: tuple[int,...]

def build_index(doc: Document, *, max_chars=1800):
    if not 100 <= max_chars <= 10000:
        raise ValueError("invalid segmentation size")
    text = "\n".join(b.text for b in doc.blocks)
    passages, offset = [], 0
    for block in doc.blocks:
        # Preserve rows and code blocks rather than splitting their associations.
        # Oversize blocks can be excluded by the subsequent hard token budget.
        chunks = [block.text]
        if block.kind not in ("code","table_row","feed_item") and len(block.text)>max_chars:
            chunks = []
            position = 0
            while position<len(block.text):
                end = min(position+max_chars,len(block.text))
                if end<len(block.text):
                    split = block.text.rfind(" ",position,end)
                    if split>position: end=split+1
                chunks.append(block.text[position:end])
                position=end
        inner=0
        for chunk in chunks:
            if len(passages)>=MAX_PASSAGES:
                raise ValueError("passage_capacity")
            passages.append(Passage(len(passages)+1,offset+inner,
                offset+inner+len(chunk),chunk,block.heading,block.kind))
            inner+=len(chunk)
        offset+=len(block.text)+1
    freq = [Counter(WORD.findall(normalize(p.text))) for p in passages]
    sets = tuple(frozenset(terms(p.text)) for p in passages)
    df = Counter(t for f in freq for t in f)
    return Index(text,tuple(passages),sets,tuple(tuple(f.items()) for f in freq),
                 tuple(df.items()),tuple(sum(f.values()) for f in freq))

def find(index: Index, query: str, *, token_budget: int,
         count_tokens: Callable[[str],int], method="lexical", max_items=5):
    if method not in ("exact","lexical","bm25") or not 1<=max_items<=10:
        raise ValueError("invalid ranking policy")
    if token_budget<=0 or not isinstance(query,str) or len(query)>300 or not query.strip():
        return ()
    q=normalize(query).strip()
    qterms=terms(query)
    qwords=set(WORD.findall(q))
    if not qterms: return ()
    n=len(index.passages)
    df=dict(index.document_frequency)
    avg=sum(index.lengths)/max(1,n)
    ranked=[]
    for i,p in enumerate(index.passages):
        exact=q in normalize(p.text) or q in normalize(p.heading)
        score=10.0 if exact else 0.0
        if method=="lexical":
            score+=len(qterms & index.term_sets[i])/len(qterms)
            score+=.35*len(qterms & terms(p.heading))/len(qterms)
        elif method=="bm25":
            counts=dict(index.frequencies[i])
            for term in qwords:
                f=counts.get(term,0)
                if f:
                    idf=math.log(1+(n-df[term]+.5)/(df[term]+.5))
                    score+=idf*f*2.2/(f+1.2*(.25+.75*index.lengths[i]/max(avg,1)))
        if score>0:
            ranked.append((-score,p.id,p))
    ranked.sort()
    selected=[]
    def packed(items):
        return "\n\n".join(p.heading+"\n"+p.text for p in items)
    for _,_,p in ranked:
        if len(selected)>=max_items: break
        candidate=sorted(selected+[p],key=lambda x:x.start)
        rendered=packed(candidate)
        if len(rendered.encode("utf-8"))<=24576 and count_tokens(rendered)<=token_budget:
            selected=candidate
    return tuple(selected)
