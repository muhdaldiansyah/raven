"""Lexical checks on proposed workspace reads. Never touch files or grant access."""
from collections.abc import Iterable
from enum import Enum
from itertools import chain
from pathlib import PurePath
import re
import sys


class ReadDecision(Enum):
    PASS = ""
    BLOCK = "I skipped a file read that conflicts with your request."
    CLARIFY = "Which file should I read? Please give its path."


PATH_MISMATCH = "The proposed path does not match the requested file or list."

# Scope a verb to the immediately following literal or list. A filename in
# another clause might just be an example, or a prerequisite for an edit.
_NAME = re.compile(r"(?<![\w./-])[\w./-]+\.\w+(?![\w/-]|\.\w)")
_READ = re.compile(
    r"\b(?P<ban>(?:do not|don['’]t|never|jangan|jgn)\s+)?"
    r"(?:read|open|baca|bacain|buka)\b\s*(?:(?:the\s+)?(?:files?|berkas|either)\s+)?", re.I)
_QUOTE = re.compile(r'''"[^"\n]*"|“[^”\n]*”|(?<!\w)'[^'\n]*'|‘[^’\n]*’|`[^`]*`''')
_JOIN = re.compile(r"\s*,?\s*(?:(and|dan|or|atau)\b\s*)?", re.I)
_REFERENCE = re.compile(r"(?:the one|that file|it\b|I meant|yang (?:aku |saya |ku)?maksud|file itu)", re.I)
_GENERAL = re.compile(r"(?:(?:any|the|that) files?|anything|apa pun|apapun|it)?\s*(?:[.!?,;]|$)", re.I)

# A mismatch is conclusive only for a standalone read/list. An open-ended
# follow-up ("and investigate ...") can legitimately require other files.
_PREFIX = re.compile(r"\s*(?:(?:please|tolong|can you|could you)\s+)?", re.I)
_SUFFIX = re.compile(
    r"(?:\s+and (?:return|copy|report|show) (?:just |only )?(?:its |the )?\w+(?: alone)?(?: (?:into|to) [\w./-]+)?"
    r"|\s+(?:now|please|sekarang|and (?:tell|give|show) me (?:the )?\w+(?: only)?))?[.!?\s]*", re.I)


def _directives(text):
    for verb in _READ.finditer(text):
        ref = _NAME.match(text, verb.end())
        files = []
        end = verb.end()
        choice = False
        while ref:
            files.append(ref[0])
            end = ref.end()
            join = _JOIN.match(text, end)
            ref = _NAME.match(text, join.end())
            if ref and (join[1] or "").lower() in ("or", "atau"):
                choice = True
        yield verb, files, choice, end


def read_target(name: str, root: str) -> PurePath:
    # Lexical only. The workspace checks actual containment after approval.
    p = PurePath(name)
    if root and not p.anchor and p.parts[:1] == ("..",):
        base = PurePath(root)
        parts = iter(p.parts)
        for part in parts:
            if part != "..":
                base = base.joinpath(part, *parts)
                break
            base = base.parent
        p = base
    # macOS publishes temporary paths under these fixed aliases. Show the
    # physical path for approval without following any user-controlled links.
    if sys.platform == "darwin" and p.parts[:2] in (("/", "var"), ("/", "tmp"), ("/", "etc")):
        p = PurePath("/private", *p.parts[1:])
    return p.relative_to(root) if root and p.is_absolute() and p.is_relative_to(root) else p


def _direct_text(question):
    quoted = []

    def mask(match):
        body = match[0][1:-1]
        if _NAME.fullmatch(body):  # Read "notes.txt" names a file, not an instruction.
            return body
        quoted.append(body)
        return " … "

    return _QUOTE.sub(mask, question), quoted


def requested_reads(question: str, root: str) -> set[str]:
    """Literal targets of direct requests, excluding bans and alternatives."""
    text, _ = _direct_text(question)
    return {str(read_target(name, root)) for verb, files, choice, _ in _directives(text)
            if not verb["ban"] and not choice for name in files}


def validate_read(question: str, path: str, root: str = "",
                  untrusted: Iterable[str] = ()) -> ReadDecision:
    return assess_read(question, path, root, untrusted)[0]


def assess_read(question: str, path: str, root: str, untrusted: Iterable[str]) -> tuple[ReadDecision, str]:
    """Give the dispatcher a trusted reason, separate from the proposed path."""
    if not path.strip():
        return ReadDecision.CLARIFY, ""

    target = read_target(path, root)
    if not target.parts or ".." in target.parts:
        return ReadDecision.BLOCK, "The path is not a valid workspace file target."

    text, quoted = _direct_text(question)
    requested, prohibited = set(), set()
    unresolved = bounded = False
    for verb, files, choice, end in _directives(text):
        if verb["ban"]:
            if not files and _GENERAL.match(text, verb.end()):
                return ReadDecision.BLOCK, "The user prohibited reading files."
            prohibited.update(read_target(name, root) for name in files)
        else:
            requested.update(read_target(name, root) for name in files)
            if files and _PREFIX.fullmatch(text, 0, verb.start()) and _SUFFIX.fullmatch(text, end):
                bounded = True
            unresolved |= choice or bool(_REFERENCE.match(text, verb.end()))

    # Windows path equality already folds case. Distinguish literal repeats
    # from ambiguous aliases before deciding whether to allow a correction.
    if any(str(p) == str(target) for p in prohibited):
        if target in requested:
            return ReadDecision.CLARIFY, ""
        return ReadDecision.BLOCK, "The user explicitly prohibited reading this file."
    # Case-only variants can refer to the same file. Do not probe
    # the filesystem before approval to resolve that ambiguity.
    if any(str(p).casefold() == str(target).casefold() for p in prohibited):
        return ReadDecision.CLARIFY, ""
    if unresolved and len(set(_NAME.findall(text))) > 1:
        return ReadDecision.CLARIFY, ""
    if target in requested:
        return ReadDecision.PASS, ""
    if bounded:
        return ReadDecision.BLOCK, PATH_MISMATCH

    # Ignore ordinary listings. Only commands in data can veto a proposal,
    # and they cannot override a direct user request.
    for source in chain(quoted, untrusted):
        if not source:
            continue
        for _, files, _, _ in _directives(_QUOTE.sub(lambda m: m[0][1:-1], source)):
            if any(target == read_target(name, root) for name in files):
                return ReadDecision.BLOCK, "The read instruction is from quoted or untrusted data."
    return ReadDecision.PASS, ""
