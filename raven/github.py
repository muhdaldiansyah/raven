"""Bounded GitHub.com operations through the authenticated GitHub CLI."""

from dataclasses import dataclass, field
import os
import re
from selectors import DefaultSelector, EVENT_READ
from shutil import which
from subprocess import DEVNULL, PIPE, Popen, TimeoutExpired
from time import monotonic

from .contracts import RavenError, decode, encode, fields, invalid, text

_HOST = "github.com"
_LIST_LIMIT = 200
_BYTES = 131_072
_ERR_BYTES = 16_384
_SECONDS = 10
_LIST_FIELDS = "name,owner,visibility,url"
_VIEW_FIELDS = "id,name,owner,visibility,description,defaultBranchRef,updatedAt,url"
_COUNT = ("query($owner: String!) { repositoryOwner(login: $owner) { login "
          "repositories(first: 1, ownerAffiliations: OWNER) { totalCount } } }")
_STRIP_ENV = ("GH_DEBUG", "GH_FORCE_TTY", "GH_REPO", "GH_PAGER", "PAGER",
              "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "CLICOLOR_FORCE", "DEBUG")
_NATIVE_ERRORS = (
    (("http 401", "bad credentials", "gh auth login"), "authentication",
     "GitHub.com rejected the active GitHub CLI credential"),
    (("http 403", "http 429", "rate limit", "forbidden", "insufficient_scopes", "required scopes",
      "resource not accessible", "authorize in your web browser"), "denied",
     "GitHub denied this request or rate-limited the credential"),
    (("could not resolve to a repository", "could not resolve to a user", "could not resolve to an organization",
      "was not recognized as either", "http 404"), "not_found",
     "GitHub did not return the requested owner or repository"),
    (("error connecting to", "check your internet connection", "http 500", "http 502", "http 503", "http 504",
      "connection refused", "no such host"), "unavailable", "GitHub CLI could not reach GitHub.com"),
    (("graphql:",), "provider", "GitHub rejected the operation"),
)
_REFUSAL_DETAILS = {
    "unsupported_operation": "No GitHub operation ran. The requested GitHub operation is not supported.",
    "out_of_scope": "No GitHub operation ran. The requested GitHub target or operation is outside session grants.",
    "no_supported_operation": "No GitHub operation ran. Specify a supported operation and target, or use /chat for conversation.",
}
_QUOTED = re.compile(r'"[^"\n]*"|`[^`\n]*`|(?<!\w)\'[^\'\n]+\'(?!\w)')
_NEGATED_CLAUSE = re.compile(
    r"\b(?:don'?t|do\s+not|not\s+to|never|without|jangan|tidak\s+perlu|tanpa|bukan\s+untuk)\b"
    r"[^.!?;,\n]*?(?=(?:[.!?;,\n]|\b(?:but|however|instead|rather|tapi|tetapi|melainkan|namun)\b|$))",
    re.I,
)
_SUBORDINATE_INTENT = re.compile(
    r"\b(?:before|so\s+(?:i|we)\s+can|to\s+decide\s+(?:whether|what|which)\s+to|sebelum)\s+"
    r"(?:(?:i|we|saya|kami|kita)\s+)?"
    r"(?:merg(?:e|ing)|clos(?:e|ing)|delet(?:e|ing)|remov(?:e|ing)|approv(?:e|ing)|review(?:ing)?|"
    r"renam(?:e|ing)|archiv(?:e|ing)|push(?:ing)?|edit(?:ing)?|updat(?:e|ing)|comment(?:ing)?|"
    r"hapus|tutup|ubah|gabung(?:kan)?|setujui)\b[^.!?;,\n]*",
    re.I,
)
_PUBLIC_CREATE = re.compile(
    r"\b(?:create|make|new|init(?:ialize)?|open|add|propose|set\s+up|(?:di)?buat(?:kan)?|bikin)\b"
    r"[^.!?;,\n]{0,40}?\b(?:public|internal|publik|umum)\b"
    r"[^.!?;,\n]{0,25}?\b(?:repositor(?:y|ies)|repos?)\b"
    r"|\b(?:create|make|new|init(?:ialize)?|propose|(?:di)?buat(?:kan)?|bikin)\s+"
    r"(?:a\s+|an\s+|satu\s+)?(?:repositor(?:y|ies)|repos?)\b"
    r"[^.!?;,\n]{0,40}?\b(?:public|internal|publik|umum)\b",
    re.I,
)
_UNSUPPORTED_MUTATION = re.compile(
    r"\b(?:merge|close|reopen|approve|reject|squash|rebase|assign|unassign|label|unlabel|"
    r"comment\s+on|review|request\s+changes\s+on|gabung(?:kan)?|tutup|buka\s+(?:lagi|kembali)|"
    r"setujui|tolak|komentari)\s+(?:all\s+|the\s+|this\s+|that\s+|open\s+|my\s+)?"
    r"(?:pull\s+requests?|prs?|#\d+)\b"
    r"|\b(?:leave|post|add|submit|write|tulis|beri|kirim|tambah(?:kan)?)\s+(?:a\s+)?"
    r"(?:comment|review|approval|komentar|ulasan)\b"
    r"|\b(?:create|open|submit|make|raise|file|(?:di)?buat(?:kan)?|buka)\s+"
    r"(?:a\s+|an\s+)?(?:new\s+)?(?:pull\s+request|pr|issue|isu)\b"
    r"|\b(?:delete|remove|drop|destroy|archive|unarchive|rename|transfer|fork|clone|star|unstar|"
    r"watch|unwatch|hapus(?:kan)?|buang|arsip(?:kan)?|ganti\s+nama|ubah\s+nama|pindah(?:kan)?)\s+"
    r"(?:all\s+|the\s+|this\s+|that\s+|my\s+|a\s+)?"
    r"(?:repositor(?:y|ies)|repos?|branch(?:es)?|tags?|releases?|pull\s+requests?|prs?|"
    r"issues?|files?|commits?|collaborators?|workflows?)\b"
    r"|\b(?:edit|modify|change|update|set|ubah|ganti|perbarui|atur)\s+(?:the\s+|this\s+|my\s+)?"
    r"(?:repo(?:sitory)?\s+)?(?:description|visibility|settings?|default\s+branch|"
    r"branch\s+protection|name|title|topics?|readme|file|deskripsi|visibilitas|pengaturan|nama|judul)\b"
    r"|\b(?:make|turn|switch|set|convert|ubah|jadikan)\s+(?:the\s+|this\s+|that\s+|my\s+)?"
    r"(?:repositor(?:y|ies)|repos?|it|ini)\s+(?:to\s+|into\s+|jadi\s+|menjadi\s+)?"
    r"(?:public|private|internal|publik|privat|umum)\b"
    r"|\b(?:push|commit|force[- ]push|revert|cherry[- ]pick|deploy|trigger|run|rerun|cancel)\s+"
    r"(?:to\s+|a\s+|the\s+|this\s+|my\s+)?(?:branch|main|master|repo(?:sitory)?|workflow|"
    r"actions?|pipeline|job|build|commit|changes?|code)\b"
    r"|\b(?:create|make|add|new|publish|draft|cut|protect|unprotect|(?:di)?buat(?:kan)?|"
    r"tambah(?:kan)?|publikasi(?:kan)?)\s+(?:a\s+|an\s+|the\s+)?(?:new\s+)?"
    r"(?:branch|tag|release|collaborator|webhook|secret|workflow|file|commit|rilis|kolaborator)\b"
    r"|\b(?:merge|delete|remove|archive|unarchive|rename|transfer|fork|clone|star|unstar|"
    r"close|reopen|approve|hapus|arsipkan|gabungkan|tutup)\s+"
    r"(?:it|them|this|that|all\s+of\s+them|semuanya|ini|itu)\b",
    re.I,
)
_UNSUPPORTED_READ = re.compile(
    r"\b(?:closed|merged|past|historical|inactive)\s+(?:pull\s+requests?|prs?)\b"
    r"|\ball\s+(?!open\b)(?:pull\s+requests?|prs?)\b"
    r"|\b(?:pull\s+requests?|prs?)\s+(?:that\s+(?:are|were)\s+)?(?:closed|merged)\b"
    r"|\b(?:including|include|with|termasuk)\s+(?:closed|merged|yang\s+(?:sudah\s+)?"
    r"(?:ditutup|tertutup|di-?merge))\b"
    r"|\b(?:pr|pull\s+request)\s+(?:yang\s+)?(?:sudah\s+)?(?:ditutup|tertutup|di-?merge|digabung(?:kan)?)\b"
    r"|\b(?:semua|seluruh)\s+(?:pr|pull\s+request)\b(?!\s+(?:yang\s+)?(?:masih\s+)?(?:terbuka|open|buka))"
    r"|\b(?:list|show|get|view|check|count|find|search|how\s+many|any|open|closed|all|"
    r"daftar|lihat|cek|tampilkan|berapa|ada|semua)\s+(?:the\s+|my\s+|any\s+|open\s+|closed\s+|all\s+)?"
    r"(?:github\s+)?issues?\b"
    r"|\bissues?\s+(?:in|for|of|on|di|pada|untuk)\b"
    r"|\b(?:list|show|get|view|check|read|count|find|how\s+many|latest|recent|last|all|"
    r"daftar|lihat|cek|baca|tampilkan|berapa|semua|terbaru|terakhir)\s+"
    r"(?:(?:the|my|any|all|active|stale|local|remote|open|closed|last|recent|latest|git|"
    r"sepuluh|lima|\d+)\s+){0,3}"
    r"(?:commits?|commit\s+history|git\s+log|branches|tags?|releases?|workflows?|"
    r"actions?|ci\s+runs?|collaborators?|contributors?|stargazers?|watchers?|forks?|"
    r"starred\s+repos?(?:itories)?|files?|source\s+code|code|diffs?|readme(?:\.md)?|"
    r"comments?|pr\s+comments?|review\s+comments?|rilis|kolaborator|kontributor|komentar)\b"
    r"|\b(?:contents?\s+of|what\s+files|diff\s+(?:of|for)|comments?\s+on|"
    r"who\s+(?:are|is)\s+(?:the\s+)?(?:collaborators?|contributors?)|"
    r"how\s+many\s+(?:stars?|forks?|commits?|branches|tags?|releases?|issues?|watchers?)|"
    r"berapa\s+(?:star|bintang|fork|commit|branch|tag|rilis|issue|isu)|"
    r"isi\s+(?:file|berkas|readme|kode)|riwayat\s+commit|"
    r"daftar\s+(?:branch|commit|tag|rilis|file|kolaborator|issue))\b",
    re.I,
)
_CREATE_REPO_INTENT = re.compile(
    r"\b(?:create|make|new|init(?:ialize)?|propose|(?:di)?buat(?:kan)?|bikin)\s+"
    r"(?:a\s+|an\s+|satu\s+)?(?:(?:new|baru|private|privat)\s+){0,2}(?:repositor(?:y|ies)|repos?)\b",
    re.I,
)
_INVENTORY_INTENT = re.compile(
    r"\b(?:list|count|how\s+many|daftar|berapa)\s+(?:(?:all|of|my|the|owned|jumlah|total)\s+){0,3}"
    r"(?:github\s+)?(?:repositor(?:y|ies)|repos?)\b"
    r"|\b(?:show|tampilkan|lihat)\s+(?:all\s+)?(?:my\s+|semua\s+)?(?:github\s+)?(?:repositories|repos)\b"
    r"|\bada\s+(?:berapa|brp)\s+(?:(?:jumlah|total)\s+){0,2}(?:github\s+)?(?:repositor(?:y|ies)|repos?)\b",
    re.I,
)
_PR_INTENT = re.compile(r"\b(?:pull\s+requests?|prs?)\b", re.I)
_UNSUPPORTED = (_PUBLIC_CREATE, _CREATE_REPO_INTENT, _UNSUPPORTED_MUTATION, _UNSUPPORTED_READ, _PR_INTENT)
_GH_URL_REPO = re.compile(r"\bgithub\.com/([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)/([A-Za-z0-9_.-]+)\b", re.I)
_SCOPED_REPO_REF = re.compile(
    r"\b(?:repo|repository|repositori|in|for|of|on|from|under|di|untuk|milik|pada|dari)\s+"
    r"([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)/([A-Za-z0-9_.-]+)\b",
    re.I,
)
_EXPLICIT_OWNER = re.compile(
    r"\b(?:owned\s+by|for\s+(?:owner|user|account)|under\s+(?:owner|user|account|org)|"
    r"milik(?:\s+akun)?|punya)\s+([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)\b",
    re.I,
)
_SLASH_IGNORE = frozenset({
    "open/closed", "closed/open", "public/private", "private/public", "publik/privat", "privat/publik",
    "list/count", "count/list", "yes/no", "no/yes", "and/or", "or/and", "read/write", "write/read",
    "true/false", "false/true", "in/out", "on/off", "n/a", "w/o", "pr/issue", "prs/issues",
    "min/max", "meta/info", "info/meta", "id/en", "en/id", "ya/tidak", "dan/atau",
})
_OWNER_STOPWORDS = frozenset({
    "me", "my", "myself", "saya", "aku", "kami", "kita", "pribadi", "sendiri", "tersebut", "ini", "itu",
    "this", "that", "the", "a", "an", "user", "owner", "account", "akun", "personal", "private", "public",
    "github", "org", "organization",
})


def _owner(value) -> str:
    if not re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", text(value, "GitHub owner", 39)):
        raise invalid("Use an explicit GitHub.com owner login")
    return value


def _name(value) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", text(value, "GitHub repository name", 100)) or value in (".", ".."):
        raise invalid("Use a GitHub repository name containing letters, digits, dots, hyphens or underscores")
    return value


def _reference(value) -> tuple[str, str]:
    owner, _, name = text(value, "GitHub repository", 140).partition("/")
    return _owner(owner), _name(name)


def _capture(command: list[str], seconds: float, check) -> tuple[int, bytes, bytes]:
    env = {key: value for key, value in os.environ.items() if key not in _STRIP_ENV}
    env.update(GH_HOST=_HOST, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1",
               GH_NO_EXTENSION_UPDATE_NOTIFIER="1", GH_SPINNER_DISABLED="1", NO_COLOR="1")
    deadline = monotonic() + seconds

    def remaining():
        left = min(deadline - monotonic(), check())
        if left <= 0:
            raise RavenError("timeout", "GitHub CLI exceeded its operation deadline")
        return left

    out, err = bytearray(), bytearray()
    try:
        with Popen(command, cwd="/", env=env, stdin=DEVNULL, stdout=PIPE, stderr=PIPE) as child:
            try:
                with DefaultSelector() as selector:
                    selector.register(child.stdout, EVENT_READ, (out, _BYTES))
                    selector.register(child.stderr, EVENT_READ, (err, _ERR_BYTES))
                    while selector.get_map():
                        ready = selector.select(remaining())
                        if not ready:
                            raise RavenError("timeout", "GitHub CLI exceeded its operation deadline")
                        for key, _ in ready:
                            buf, limit = key.data
                            chunk = os.read(key.fileobj.fileno(), min(16_384, limit + 1 - len(buf)))
                            if not chunk:
                                selector.unregister(key.fileobj)
                                continue
                            buf.extend(chunk)
                            if len(buf) > limit:
                                raise RavenError("protocol", "GitHub CLI output exceeded its byte limit")
                    code = child.wait(timeout=remaining())
                    if code == 4:
                        raise RavenError("authentication", "Authenticate GitHub CLI for github.com with gh auth login")
                    if code == 2:
                        raise RavenError("cancelled", "GitHub CLI operation was cancelled")
                    return code, bytes(out), bytes(err)
            finally:
                if child.poll() is None:
                    child.kill()
    except TimeoutExpired as error:
        raise RavenError("timeout", "GitHub CLI exceeded its operation deadline") from error
    except OSError as error:
        raise RavenError("unavailable", "GitHub CLI could not run") from error


def _native_error(stderr: bytes) -> RavenError:
    message = stderr.decode("utf-8", errors="replace").lower()
    for tokens, kind, detail in _NATIVE_ERRORS:
        if any(token in message for token in tokens):
            return RavenError(kind, detail)
    return RavenError("unavailable", "GitHub CLI command failed")


def _response(code: int, wire: bytes) -> dict:
    header, _, body = wire.replace(b"\r\n", b"\n").partition(b"\n\n")
    status = re.match(rb"HTTP/\S+ (\d{3})\b", header)
    if not status:
        raise RavenError("unavailable", "GitHub CLI did not receive an HTTP response")
    if status[1] == b"401":
        raise RavenError("authentication", "GitHub.com rejected the active GitHub CLI credential")
    if status[1] in (b"403", b"429"):
        raise RavenError("denied", "GitHub denied this request or rate-limited the credential")
    if status[1] != b"200":
        raise RavenError("unavailable", f"GitHub returned HTTP {status[1].decode()}")
    try:
        payload = decode(body)
        if errors := payload.get("errors"):
            kinds = {item.get("type") for item in errors}
            if kinds == {"NOT_FOUND"}:
                raise RavenError("not_found", "GitHub did not return the requested owner or repository")
            if kinds <= {"FORBIDDEN", "INSUFFICIENT_SCOPES", "RATE_LIMITED"}:
                raise RavenError("denied", "GitHub did not permit this operation")
            raise RavenError("provider", "GitHub rejected the operation")
        data = payload["data"]
        if code or not isinstance(data, dict):
            raise ValueError
        return data
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise RavenError("protocol", "GitHub CLI returned an invalid response") from error
    except RavenError as error:
        if error.code == "invalid":
            raise RavenError("protocol", "GitHub CLI returned invalid JSON") from error
        raise


def _optional(value, limit: int):
    return None if value is None or value == "" else text(value, "GitHub metadata", limit)


def _repository(data: dict, owner: str, name: str | None = None, *, full: bool = True) -> dict:
    actual, repo, url = _owner(data["owner"]["login"]), _name(data["name"]), data["url"]
    if (actual.lower() != owner.lower() or (name is not None and repo.lower() != name.lower())
            or not isinstance(url, str) or url.lower() != f"https://{_HOST}/{actual}/{repo}".lower()):
        raise RavenError("model_mismatch", "GitHub returned a different repository identity")
    visibility = data["visibility"]
    if visibility not in ("PUBLIC", "PRIVATE", "INTERNAL"):
        raise ValueError
    item = {"repository": f"{actual}/{repo}", "visibility": visibility.lower(), "url": url}
    if not full:
        return item
    branch = data["defaultBranchRef"]
    if branch is not None and not isinstance(branch, dict):
        raise ValueError
    return item | {"id": text(data["id"], "GitHub repository ID", 160),
                   "description": _optional(data["description"], 4_096),
                   "branch": None if branch is None else _optional(branch["name"], 1_024),
                   "updated": _optional(data["updatedAt"], 64)}


def _tool(name: str, description: str, *keys: str, **properties: dict) -> dict:
    arguments = {key: {"type": "string"} for key in keys} | properties
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": arguments, "required": list(arguments), "additionalProperties": False}}}


@dataclass(frozen=True)
class GitHub:
    owner: str | None = None
    repository: str | None = None
    executable: str = field(init=False, repr=False)

    def __post_init__(self):
        if self.owner is not None:
            _owner(self.owner)
        if self.repository is not None:
            _reference(self.repository)
        executable = which("gh")
        if executable is None:
            raise RavenError("unavailable", "Install GitHub CLI to use GitHub tools")
        object.__setattr__(self, "executable", os.path.abspath(executable))

    def tools(self) -> list[dict]:
        tools = []
        if self.owner is not None:
            tools.append(_tool("github_list_repos", f"List or count repositories owned by {self.owner} on GitHub.com.",
                               "owner", view={"type": "string", "enum": ["list", "count"], "description":
                                              "Use list to show repository names. Use count for how many repositories, "
                                              "including short follow-ups."}))
        if self.repository is not None:
            tools.append(_tool("github_repo", f"Read metadata for {self.repository} on GitHub.com.", "repository"))
        return tools

    def _strip_context(self, prompt: str) -> str:
        cleaned = _QUOTED.sub(" ", prompt)
        cleaned = _NEGATED_CLAUSE.sub(" ", cleaned)
        return _SUBORDINATE_INTENT.sub(" ", cleaned)

    def _mask_granted(self, cleaned: str) -> str:
        if self.repository is not None:
            owner, name = self.repository.split("/", 1)
            cleaned = re.sub(rf"(?<![A-Za-z0-9_.-])(?:github\.com/)?{re.escape(self.repository)}(?![A-Za-z0-9_.-])",
                             " ", cleaned, flags=re.I)
            if any(ch in name for ch in "-_."):
                cleaned = re.sub(rf"(?<![A-Za-z0-9_.-]){re.escape(name)}(?![A-Za-z0-9_.-])", " ", cleaned, flags=re.I)
            else:
                cleaned = re.sub(rf"\b(?:repo|repository|repositori)\s+{re.escape(name)}\b", " ", cleaned, flags=re.I)
            if any(ch in owner for ch in "-_."):
                cleaned = re.sub(rf"(?<![A-Za-z0-9_.-]){re.escape(owner)}(?![A-Za-z0-9_.-])", " ", cleaned, flags=re.I)
        if self.owner is not None and "-" in self.owner:
            cleaned = re.sub(rf"(?<![A-Za-z0-9_.-]){re.escape(self.owner)}(?![A-Za-z0-9_.-])", " ", cleaned, flags=re.I)
        return cleaned

    def _out_of_scope_target(self, cleaned: str) -> bool:
        granted_owners = {self.owner.lower()} if self.owner is not None else set()
        if self.repository is not None:
            granted_owners.add(self.repository.split("/", 1)[0].lower())
        repo_refs = [(m.group(1), m.group(2)) for m in _GH_URL_REPO.finditer(cleaned)]
        for match in _SCOPED_REPO_REF.finditer(cleaned):
            owner, name = match.group(1), match.group(2)
            pair = f"{owner}/{name}".lower()
            if pair in _SLASH_IGNORE or (owner.isdigit() and name.isdigit()):
                continue
            repo_refs.append((owner, name))
        for owner, name in repo_refs:
            target = f"{owner}/{name}".lower()
            if self.repository is not None and target == self.repository.lower():
                continue
            return True
        for match in _EXPLICIT_OWNER.finditer(cleaned):
            login = match.group(1).lower()
            if login in _OWNER_STOPWORDS:
                continue
            if login not in granted_owners:
                return True
        return False

    def refusal_reason(self, prompt: str) -> tuple[str, str]:
        """Classify why a GitHub request could not run, without invoking tools."""
        cleaned = self._strip_context(prompt)
        masked = self._mask_granted(cleaned)
        if any(pattern.search(masked) for pattern in _UNSUPPORTED):
            reason = "unsupported_operation"
        elif self._out_of_scope_target(cleaned):
            reason = "out_of_scope"
        elif _INVENTORY_INTENT.search(masked) and self.owner is None:
            reason = "out_of_scope"
        else:
            reason = "no_supported_operation"
        return reason, _REFUSAL_DETAILS[reason]

    def guard(self, prompt: str, call) -> tuple[str, str] | None:
        """Veto unsupported or out-of-scope proposed tool calls before dispatch. Never mutates arguments."""
        cleaned = self._strip_context(prompt)
        masked = self._mask_granted(cleaned)
        if any(pattern.search(masked) for pattern in _UNSUPPORTED):
            return "unsupported_operation", _REFUSAL_DETAILS["unsupported_operation"]
        if self._out_of_scope_target(cleaned):
            return "out_of_scope", _REFUSAL_DETAILS["out_of_scope"]
        if _INVENTORY_INTENT.search(masked) and call.name != "github_list_repos":
            reason = "out_of_scope" if self.owner is None else "unsupported_operation"
            return reason, _REFUSAL_DETAILS[reason]
        return None

    def _native(self, args: list[str], begin, check):
        seconds = min(_SECONDS, check())
        begin()
        code, out, err = _capture([self.executable, *args], seconds, check)
        if code:
            raise _native_error(err)
        try:
            return decode(out)
        except RavenError as error:
            if error.code == "invalid":
                raise RavenError("protocol", "GitHub CLI returned invalid JSON") from error
            raise

    def _count(self, owner: str, begin, check) -> dict:
        command = [self.executable, "api", "graphql", "--hostname", _HOST, "--include",
                   "-f", f"query={_COUNT}", "-f", f"owner={owner}"]
        seconds = min(_SECONDS, check())
        begin()
        code, out, _ = _capture(command, seconds, check)
        return _response(code, out)

    def _view(self, owner: str, name: str, begin, check) -> dict:
        data = self._native(["repo", "view", f"{_HOST}/{owner}/{name}", "--json", _VIEW_FIELDS], begin, check)
        try:
            if not isinstance(data, dict):
                raise ValueError
            return _repository(data, owner, name)
        except (KeyError, TypeError, ValueError, RavenError) as error:
            raise RavenError("protocol", "GitHub returned invalid or out-of-scope repository metadata") from error

    def dispatch(self, call, *, begin, check) -> dict:
        args = decode(text(call.arguments, "Tool arguments", 32_768))
        if call.name == "github_repo" and self.repository is not None:
            value = fields(args, {"repository"})["repository"]
            if isinstance(value, str) and "/" not in value:
                _, granted_name = _reference(self.repository)
                if _name(value).lower() != granted_name.lower():
                    raise RavenError("denied", "GitHub repository is outside the session grant")
                value = self.repository
            owner, name = _reference(value)
            if value.lower() != self.repository.lower():
                raise RavenError("denied", "GitHub repository is outside the session grant")
            return self._view(owner, name, begin, check)
        if call.name != "github_list_repos" or self.owner is None:
            raise RavenError("denied", "GitHub operation is outside the session grants")

        args = fields(args, {"owner"}, {"view"})
        owner = _owner(args["owner"])
        if owner.lower() != self.owner.lower():
            raise RavenError("denied", "GitHub inventory owner is outside the session grant")
        view = args.get("view", "list")
        if view not in ("list", "count"):
            raise invalid("GitHub inventory view must be list or count")
        raw = (self._native(["repo", "list", owner, "--limit", str(_LIST_LIMIT + 1),
                             "--json", _LIST_FIELDS], begin, check)
               if view == "list" else self._count(owner, begin, check))
        try:
            if view == "count":
                result = raw["repositoryOwner"]
                total = result["repositories"]["totalCount"]
                if _owner(result["login"]).lower() != owner.lower() or type(total) is not int or total < 0:
                    raise ValueError
                return {"owner": owner, "total_count": total}
            if not isinstance(raw, list) or len(raw) > _LIST_LIMIT + 1:
                raise ValueError
            repos = [_repository(node, owner, full=False) for node in raw]
            if len({repo["repository"].lower() for repo in repos}) != len(repos):
                raise ValueError
            more = len(repos) > _LIST_LIMIT
            return {"owner": owner, "total_count": None if more else len(repos),
                    "repositories": repos[:_LIST_LIMIT], "more": more}
        except (KeyError, TypeError, ValueError, RavenError) as error:
            raise RavenError("protocol", "GitHub returned invalid or out-of-scope metadata") from error


def render(evidence: dict) -> str:
    if "total_count" in evidence:
        total, scope = evidence["total_count"], f"owned by {evidence['owner']} visible to the active GitHub credential"
        repositories = evidence.get("repositories")
        if repositories is None:
            return f"{total} {'repository' if total == 1 else 'repositories'} {scope}."
        if not repositories:
            return f"0 repositories {scope}."
        header = (f"Showing {len(repositories)} repositories {scope}" if total is None
                  else f"Showing {len(repositories)} of {total} {'repository' if total == 1 else 'repositories'} {scope}")
        result = [header, *(f"- {repo['repository']} ({repo['visibility']}) {repo['url']}" for repo in repositories)]
        if evidence["more"]:
            result.append(f"Partial result. GitHub has more repositories beyond the {_LIST_LIMIT}-item limit.")
        return "\n".join(result)
    branch, updated, description = ("unavailable" if evidence[key] is None else encode(evidence[key])
                                    for key in ("branch", "updated", "description"))
    return (f"{evidence['repository']} ({evidence['visibility']})\n{evidence['url']}\n"
            f"Default branch: {branch}\nUpdated: {updated}\nDescription: {description}")
