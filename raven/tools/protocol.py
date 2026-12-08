"""Native web tool schema, privacy checks and strict call validation."""
import json
import re
from unicodedata import category

from raven.errors import RavenError
from raven.engine.stream import ToolCall
from .config import _SEARCH_MAX_QUERY_CHARS


_WEB_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": (
            "Search the public web for current information, recent events, software documentation, "
            "external references, or facts that cannot be answered reliably without external evidence. "
            "Do not use for tasks that require no external information. "
            "Never include private or sensitive information in the query."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "A concise search-engine query containing relevant keywords, entities, "
                        "and dates when needed."
                    ),
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": required, "additionalProperties": False}}}


_FIND_QUERY = {"type": "string", "description": "Words to locate in the page; omit for its beginning."}
_WEB_FETCH_TOOL = _tool(
    "web_fetch",
    "Read a public web page: a search result by its numeric id, or a URL the user wrote. "
    "Use it when search snippets are insufficient or the user asks about a specific page.",
    {"target": {"type": "string", "description": 'A result id such as "2", or a URL from the user message.'},
     "query": _FIND_QUERY},
    ["target"],
)
_WEB_FIND_TOOL = _tool(
    "web_find",
    "Find other passages in a page already read with web_fetch in this turn. No network access.",
    {"source_id": {"type": "string", "description": "The numeric id of a page already read."},
     "query": {"type": "string", "description": "Words to locate in the page."}},
    ["source_id", "query"],
)
_WEB_ARGUMENTS = {"web_search": ({"query"}, {"query"}),
                  "web_fetch": ({"target"}, {"target", "query"}),
                  "web_find": ({"source_id", "query"}, {"source_id", "query"})}
_WEB_ARGUMENT_CHARS = 2048

_PRIVACY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("api_key", re.compile(r"\b(?:sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{20,}|(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[baprs]-[0-9A-Za-z-]{10,}|hf_[A-Za-z0-9]{20,})\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{20,}=*")),
    ("connection_string", re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqp|amqps|mssql|sqlserver|sftp|ftp|https?)://[^/\s:@]+:[^/\s@]+@[^\s]+")),
    ("kv_connection_string", re.compile(r"(?i)(?:password|pwd)\s*=\s*[^;\s]{4,}[^\n]*(?:server|host|data\s+source|uid|user\s+id)\s*=|(?:server|host|data\s+source|uid|user\s+id)\s*=[^\n]*(?:password|pwd)\s*=\s*[^;\s]{4,}")),
    ("inline_credential", re.compile(r"(?i)\b(?:password|passwd|pwd|passphrase|api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|private[_-]?key)\s*(?:=|:|\bis\b)\s*['\"]?[^\s'\"]{6,}['\"]?")),
    ("sensitive_path", re.compile(r"(?i)(?:^|\s)(?:~|/Users/|/home/|C:\\Users\\|/etc/)[^\s]*(?:\.ssh|id_rsa|id_ed25519|\.env\b|\.aws/credentials|shadow\b|passwd\b)")),
    ("confidential", re.compile(r"(?i)\b(?:confidential|top\s+secret|strictly\s+private|internal\s+only|do\s+not\s+share)\b|\b\d{3}-\d{2}-\d{4}\b")),
)


def _privacy_block_reason(query: str) -> str | None:
    for label, pattern in _PRIVACY_PATTERNS:
        if pattern.search(query):
            return label
    return None


def _strict_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj: dict[str, object] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON key: {key}")
        obj[key] = value
    return obj


def _reject_json_constant(token: str) -> object:
    raise ValueError(f"Invalid JSON constant: {token}")


def _parse_strict_json_object(raw: str) -> dict[str, object]:
    if not isinstance(raw, str) or "\0" in raw:
        raise ValueError("Tool arguments must be UTF-8 JSON text")
    parsed = json.loads(raw, object_pairs_hook=_strict_json_object, parse_constant=_reject_json_constant)
    if not isinstance(parsed, dict):
        raise ValueError("Tool arguments must decode to a JSON object")
    return parsed


def _validate_web_call(tool_calls: tuple[ToolCall, ...],
                       allowed: frozenset[str]) -> tuple[ToolCall, dict[str, str] | None]:
    """Strictly validate one native call. None arguments mean empty or oversized values."""
    if len(tool_calls) != 1:
        raise RavenError("Unsupported multiple or empty tool calls from model server")
    tc = tool_calls[0]
    if tc.name not in allowed:
        raise RavenError(f"Unsupported tool call requested: {tc.name or 'unknown'}")
    if (not isinstance(tc.id, str) or not 1 <= len(tc.id) <= 128
            or any(category(ch).startswith("C") or ch.isspace() for ch in tc.id)):
        raise RavenError("Invalid tool-call ID from model server")
    try:
        args = _parse_strict_json_object(tc.arguments)
    except ValueError as error:
        raise RavenError(f"Malformed tool-call arguments: {error}") from error
    required, permitted = _WEB_ARGUMENTS[tc.name]
    if not required <= set(args) <= permitted:
        raise RavenError(f"Tool-call arguments did not match {tc.name} schema")
    clean: dict[str, str] = {}
    for key, raw in args.items():
        if type(raw) is not str or "\0" in raw:
            raise RavenError(f"Tool-call {key} argument must be a valid string")
        value = " ".join("".join(" " if category(ch).startswith("C") else ch for ch in raw).split())
        limit = _SEARCH_MAX_QUERY_CHARS if key == "query" else _WEB_ARGUMENT_CHARS
        if key in required and not value or len(value) > limit:
            return tc, None
        if value:
            clean[key] = value
    return tc, clean


def _validate_tool_call(tool_calls: tuple[ToolCall, ...]) -> tuple[ToolCall, str | None]:
    tc, args = _validate_web_call(tool_calls, frozenset({"web_search"}))
    return tc, None if args is None else args["query"]
