"""Turn-local intent and presentation. This module never grants access or invokes tools."""

import json
import re
from dataclasses import dataclass

from . import execution
from .read_validation import _direct_text

_READ = frozenset(["read_file", "list_files", "search_files"])
_DATA = _READ | {"query_csv", "calculate"}
_EDIT = _DATA | {"write_file", "edit_file"}
_RUN = _EDIT | {"run_command"}
_PATH = re.compile(r"(?<!\w)(?:[\w./-]+\.[a-z][\w-]{0,10}|(?:[.~]?/)[\w./-]+)\b")
_CODE = re.compile(r"\b(?:python (?:source|code)|kode python|source code|code only|kode saja|def \w+\()")
_JSON = re.compile(
    r"\b(?:json (?:example|object|call|only|saja)|(?:example|contoh|return|output|show|only) (?:a |one )?json)\b"
)
_INFORMATION = re.compile(
    r"^(?:please |tolong )?(?:explain how|what does|how (?:do|can|would)|jelaskan cara|bagaimana cara|apa fungsi)\b"
)
_NO_CHANGE = re.compile(
    r"\b(?:do not|don't|never|without|jangan|tanpa) (?:modify|write|edit|change|delete|run|execute|mengubah|ubah|menulis|hapus|jalankan|eksekusi)\b"
)


@dataclass(frozen=True)
class Route:
    reason: str
    names: frozenset | None = frozenset()  # None keeps the full workspace fallback.
    output: str = ""
    note: str = ""

    def tools(self, agent):
        if not agent or self.names == frozenset():
            return None
        return agent.prompt_for(self.names)


def representation(agent, words):
    # Only registered names and parameter keys enter this trusted instruction.
    fields = []
    if agent:
        for schema in agent.registry.schemas():
            fn = schema["function"]
            if fn["name"] in words:
                params = fn["parameters"]
                keys = [k for k in params["properties"] if k in params["required"] or k in words]
                if not all(k in words for k in keys):
                    fields.append(fn["name"] + "(" + ", ".join(keys) + ")")
    # Avoid changing the cached prefix when the user already gave a signature.
    note = ""
    if fields:
        note = (
            "\nReturn a single JSON object with keys name and arguments. No Markdown. Use exactly these argument names: "
            + "; ".join(fields)
        )
    return Route("representation", output="json", note=note)


_RUN_WORDS = frozenset(
    [
        "execute",
        "run",
        "run_command",
        "rerun",
        "install",
        "jalankan",
        "eksekusi",
        "pasang",
        "terminal",
        "shell",
    ]
)
_CHANGE = frozenset(
    [
        "write_file",
        "edit_file",
        "set",
        "atur",
        "save",
        "simpan",
        "edit",
        "overwrite",
        "replace",
        "ganti",
        "buatkan",
        "create",
        "ubah",
        "write",
        "buat",
        "copy",
        "salin",
        "tulis",
    ]
)
_NUMERIC = frozenset(
    ["calculator", "calculate", "kalkulator", "hitung", "compute", "arithmetic", "cost", "price", "harga"]
)
_REFERENCE = frozenset(
    ["itu", "tadi", "previous", "result", "hasil", "persen", "percent", "that", "those", "earlier"]
)


def select(prompt, agent, context=None):
    text = _direct_text(prompt)[0].lower().strip()
    words = set(re.findall(r"\w+", text))
    path = bool(_PATH.search(text))
    explicit = set(re.findall(r"\b\w+\b", _PATH.sub(" ", text)))
    file_task = path or bool(
        words & {"file", "files", "berkas", "folder", "directory", "workspace", "repo"}
    )
    if (
        _INFORMATION.search(text)
        or re.match(
            r"^(?:explain|describe|jelaskan|apa itu|what is) .*(?:_file|run_command|query_csv)\b", text
        )
        or (
            explicit & {"example", "contoh", "sample"}
            and not (path and explicit & {"create", "simpan", "save", "buat"} and "json" not in words)
        )
    ):
        return representation(agent, words) if "json" in words else Route("example")
    if (
        "json" in explicit
        and _JSON.search(text)
        and not re.search(r"\b(?:save|simpan|write|tulis) (?:the |this )?json (?:to|into|ke)\b", text)
    ):
        return representation(agent, words)
    source_request = _CODE.search(text) and not re.search(
        r"\b(?:file|berkas|write_file|edit_file|\w+\.py)\b", text
    )
    if source_request and not re.search(
        r"\b(?:run|execute|jalankan|eksekusi) (?:it|the|this|kode|program|script)\b", text
    ):
        return Route("source", output="code")
    if not agent:
        return Route("no_agent")
    ledger = agent.ledger
    if execution.RECALL.fullmatch(text) and (ledger.latest() or ledger.missing_command()):
        return Route("receipt", _READ)
    data_task = bool(
        words
        & (
            _NUMERIC
            | {
                "csv",
                "query_csv",
                "total",
                "sum",
                "average",
                "jumlah",
                "rata",
                "percent",
                "persen",
                "difference",
                "selisih",
            }
        )
    )
    reading = _DATA if data_task else _READ
    if _NO_CHANGE.search(text) or re.search(
        r"\b(?:read[- ]only|analysis only|hanya analisis|without modifying|tanpa mengubah)\b", text
    ):
        return Route("analysis", reading if file_task else frozenset())
    if execution.FOLLOW.match(text) or execution.REPEAT.fullmatch(text):
        return Route("continuation", _RUN)
    if re.match(r"^(?:analy[sz]e|review|analisis|tinjau)\b", text) and not words & {
        "fix",
        "edit",
        "run",
        "perbaiki",
        "jalankan",
    }:
        return Route("analysis", reading if file_task else frozenset())
    if explicit & {"debug", "fix", "repair", "perbaiki", "debugging", "refactor", "investigate"}:
        return Route("investigation", _RUN)
    if explicit & _RUN_WORDS:
        if explicit & _CHANGE:
            return Route("execution", _RUN)
        return Route("execution", _READ | {"run_command"})
    if explicit & {"delete", "delete_file", "hapus", "remove"} and file_task:
        return Route(
            "deletion", (_EDIT if words & {"create", "write", "buat", "tulis"} else _READ) | {"delete_file"}
        )
    if explicit & _CHANGE and (
        file_task or ledger.artifact() or words & {"write_file", "edit_file", "program", "script", "skrip"}
    ):
        return Route("mutation", reading | {"edit_file", "write_file"})
    if (
        file_task
        or words & {"read_file", "search_files", "list_files", "query_csv", "csv", "total"}
        or re.match(r"^(?:please |tolong )?(?:read|open|inspect|baca|buka)\b", text)
    ):
        return Route("inspection", reading)
    if agent.results and words & _REFERENCE:
        return Route("earlier_results", _DATA)
    if (words & _NUMERIC or re.search(r"\bE\d+\b", prompt)) and (re.search(r"\d", text) or agent.results):
        return Route("calculation", frozenset({"calculate"}))
    if (
        context
        and context.turns
        and (ledger.position() or agent.results)
        and words & {"again", "continue", "lanjut", "lagi", "same", "itu", "previous", "sebelumnya"}
    ):
        return Route("prior_task", None)
    if not agent.registry.confirm_reads and not (
        text.endswith("?") or words & {"reply", "answer", "jawab", "translate", "terjemahkan"}
    ):
        return Route("workspace", None)
    return Route("conversation")


def present(text, output):
    """Peel only one complete presentation wrapper. Never repair or execute a proposal."""
    block = re.fullmatch(r"```(\w*)[ \t]*\n(.*?)\n```", text.strip(), re.IGNORECASE | re.DOTALL)
    if not block or "```" in block[2]:
        return text
    if output == "json" and block[1].lower() in ("", "json"):
        try:
            json.loads(block[2])
        except (ValueError, RecursionError):
            return text
        return block[2]
    if output == "code" and block[1].lower() in ("", "py", "python"):
        return block[2]
    return text
