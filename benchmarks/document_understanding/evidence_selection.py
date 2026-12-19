"""Deterministic text-only PDF evidence selection for the development benchmark."""
from collections import Counter
from dataclasses import dataclass
import re
import unicodedata

_STOP = frozenset("""
the and are have has with will what why where which how give for can must may does from whether into
this that under was had used than its who and not only using between their before any document page
pages physical should
""".split())
_MODAL = re.compile(r"\b(?:MUST|NOT|SHOULD|SHALL|REQUIRED|MAY|RECOMMENDED|OPTIONAL)\b")
_SYMBOL = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
_DEFINITION = re.compile(r"^\s*([A-Z][A-Z0-9_]+)\s*\(0[xX][0-9a-fA-F]+\)\s*:", re.M)


def _terms(text):
    # Prefixes group related long word forms during scoring only.
    words = re.findall(r"[^\W_]{3,}", unicodedata.normalize("NFKC", text).casefold())
    return [word[:7] if word.isalpha() else word for word in words if word not in _STOP]


@dataclass(frozen=True)
class Match:
    page: int
    score: int
    passage: str


def _rank(pages, question):
    terms = _terms(question)
    wanted = set(terms)
    phrases = set(zip(terms, terms[1:]))
    capitals = {w for w in re.findall(r"\b[A-Z][a-zA-Z0-9_-]{2,}\b", question)
                if any(c.isupper() for c in w[1:])}
    # A repeated document title is a poor discriminator.
    capitals = {word for word in capitals
                if word not in pages[0][:250] and 2 * sum(word in page for page in pages) < len(pages)}
    ranked = []
    for number, page in enumerate(pages, 1):
        lines = page.splitlines()
        best = Match(number, 0, "")
        for i in range(len(lines)):
            passage = " ".join(lines[i:i + 4])
            tokens = _terms(passage)
            compounds = {word.replace("-", "").casefold()[:7]
                         for word in re.findall(r"\b[a-zA-Z]+-[a-zA-Z]+\b", passage)}
            hits = wanted.intersection(set(tokens) | compounds)
            pairs = phrases.intersection(zip(tokens, tokens[1:]))
            exact = capitals.intersection(re.findall(r"\b[A-Z][a-zA-Z0-9_-]+\b", passage))
            linked = {part for symbol in _SYMBOL.findall(passage) for part in symbol.split("_")}
            score = len(hits) + 2 * len(pairs) + 3 * len(exact) + len(exact & linked)
            if score > best.score:
                best = Match(number, score, passage)
        ranked.append(best)
    return sorted(ranked, key=lambda hit: -hit.score)


def _references(pages, question, original):
    hits = []
    aliases = {"bagian": "section", "gambar": "figure", "tabel": "table"}
    number = r"\d+(?:\.\d+)*"
    label = rf"\b(figures?|tables?|sections?|bagian|gambar|tabel)\s+({number}(?:\s+(?:and|dan)\s+{number})*)"
    for word, sequence in re.findall(label, question.casefold()):
        kind = aliases.get(word, word.rstrip("s"))
        prefix = "" if kind == "section" else kind + r"\s+"
        for value in re.findall(number, sequence):
            pattern = re.compile(r"^\s*" + prefix + re.escape(value) + r"\.?(?:\s|:)", re.I | re.M)
            candidates = [n for n, p in enumerate(pages, 1) if pattern.search(p)]
            if candidates:
                def priority(n):
                    contents = re.search(r"\b(?:table of contents|daftar isi)\b", pages[n - 1][:250], re.I)
                    return bool(contents), n not in original
                hits.append(min(candidates, key=priority))
    return hits


def _continued(pages, question, shortlist):
    """Link adjacent pages only when the table title is repeated with a continuation marker."""
    terms = set(_terms(question))
    candidates = []
    for n in shortlist:
        if n >= len(pages):
            continue
        titles = {s.strip().casefold() for s in pages[n - 1].splitlines()[:12]}
        for line in pages[n].splitlines()[:12]:
            match = re.fullmatch(r"(.+?)\s+\((?:continued|lanjutan)\)", line.strip().casefold())
            if match and match[1] in titles:
                if n + 1 in shortlist:
                    # Preserve a complete pair over a competing partial table.
                    return []
                overlap = terms.intersection(_terms(match[1]))
                if overlap:
                    candidates.append((len(overlap), n))
    if not candidates:
        return []
    _, page = max(candidates, key=lambda pair: pair[0])
    return [page, page + 1]


def choose(pages, question, original, limit):
    """Return physical pages and an audit trail. No filenames, answer keys or page hints."""
    if not pages or limit < 1:
        raise ValueError("The evidence window must contain at least one page")
    ranked = _rank(pages, question)
    top = ranked[0]
    refs = _references(pages, question, original)
    if refs:
        # Lookup all named sections before taking possible continuation pages.
        selected = refs + [n + 1 for n in refs if n < len(pages)] + original
        reason = "numbered reference"
    elif re.search(r"\b(?:hexadecimal|hex|code|kode|heksadesimal)\b", question, re.I) and _SYMBOL.search(top.passage):
        # Join a symbol found in the best matching passage to its typed definition.
        symbols = set(_SYMBOL.findall(top.passage))
        definitions = [n for n, page in enumerate(pages, 1) if symbols.intersection(_DEFINITION.findall(page))]
        selected = [top.page, *(definitions or original)]
        reason = "symbol definition" if definitions else "symbol unresolved"
    elif len(ranked) == 1 or (top.score >= 5 and 2 * top.score >= 3 * ranked[1].score):
        selected = [top.page]
        reason = "concentrated passage"
    else:
        # For ties and close scores, retain the page-level signals as a tiebreaker.
        selected = [m.page for m in sorted(ranked, key=lambda m: -(m.score + (m.page in original)))
                    if m.score >= 0.75 * top.score] + original
        reason = "multiple passages"
        pair = _continued(pages, question, list(dict.fromkeys(selected))[:limit])
        if pair:
            selected = [selected[0], *pair, *selected]
            reason = "continued table"
    return sorted(list(dict.fromkeys(selected))[:limit]), reason


def detached(text):
    return any(_MODAL.search(line) and not _MODAL.sub("", line).strip() for line in text.splitlines())


def layout_agrees(plain, alternative):
    """A necessary consistency check, not proof of correct order."""
    return (not detached(alternative)
            and Counter(_MODAL.findall(plain)) == Counter(_MODAL.findall(alternative))
            and Counter(_SYMBOL.findall(plain)) == Counter(_SYMBOL.findall(alternative)))
