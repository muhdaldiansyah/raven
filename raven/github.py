"""Bounded GitHub.com operations through the authenticated GitHub CLI."""

from collections.abc import Callable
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
_PR_LIMIT = 20
_BYTES = 131_072
_ERR_BYTES = 16_384
_SECONDS = 10
_CONFIRM_SECONDS = 60
_MIN_MUTATION_SECONDS = 4
_LIST_FIELDS = "name,owner,visibility,url"
_VIEW_FIELDS = "id,name,owner,visibility,description,defaultBranchRef,updatedAt,url"
_REPO = "id name owner { login } visibility description defaultBranchRef { name } updatedAt url"
_COUNT = ("query($owner: String!) { repositoryOwner(login: $owner) { login "
          "repositories(first: 1, ownerAffiliations: OWNER) { totalCount } } }")
_PRS = (f"query($owner: String!, $name: String!) {{ repository(owner: $owner, name: $name, followRenames: false) "
        f"{{ name owner {{ login }} pullRequests(first: {_PR_LIMIT}, states: OPEN) {{ nodes {{ number title isDraft "
        f"author {{ login }} reviewDecision url }} pageInfo {{ hasNextPage }} }} }} }}")
_VIEWER = "query { viewer { id login } }"
_CREATE = ("mutation($owner: ID!, $name: String!) { createRepository(input: {ownerId: $owner, name: $name, "
           f"visibility: PRIVATE}}) {{ repository {{ {_REPO} }} }} }}")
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
    "unsupported_visibility": "No GitHub operation ran. Raven can only propose private repositories.",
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


def _pull(data: dict, repository: str) -> dict:
    number, url, draft = data["number"], data["url"], data["isDraft"]
    if (type(number) is not int or number < 1 or type(draft) is not bool or not isinstance(url, str)
            or url.lower() != f"https://{_HOST}/{repository}/pull/{number}".lower()):
        raise ValueError
    review, author = data["reviewDecision"], data["author"]
    if review not in (None, "APPROVED", "CHANGES_REQUESTED", "REVIEW_REQUIRED"):
        raise ValueError
    return {"number": number, "title": text(data["title"], "Pull request title", 4_096),
            "draft": draft, "author": None if author is None else text(author["login"], "Author", 128),
            "review": review, "url": url}


def _tool(name: str, description: str, *keys: str, **properties: dict) -> dict:
    arguments = {key: {"type": "string"} for key in keys} | properties
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": arguments, "required": list(arguments), "additionalProperties": False}}}


@dataclass(frozen=True)
class GitHub:
    owner: str | None = None
    repository: str | None = None
    create_owner: str | None = None
    confirm: Callable[[str, str, Callable[[], float]], bool] | None = field(default=None, repr=False)
    executable: str = field(init=False, repr=False)

    def __post_init__(self):
        if self.owner is not None:
            _owner(self.owner)
        if self.repository is not None:
            _reference(self.repository)
        if self.create_owner is not None:
            _owner(self.create_owner)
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
            tools.extend((_tool("github_repo", f"Read metadata for {self.repository} on GitHub.com.", "repository"),
                          _tool("github_open_prs", f"List open pull requests in {self.repository}.", "repository")))
        if self.create_owner is not None and self.confirm is not None:
            tools.append(_tool("github_create_private", f"Propose a new repository under {self.create_owner}. "
                               "Visibility must be private. The terminal must confirm it.", "owner", "name", "visibility"))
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
        for login in (self.owner, self.create_owner):
            if login is not None and any(ch in login for ch in "-_."):
                cleaned = re.sub(rf"(?<![A-Za-z0-9_.-]){re.escape(login)}(?![A-Za-z0-9_.-])", " ", cleaned, flags=re.I)
        return cleaned

    def _out_of_scope_target(self, cleaned: str, *, call_name: str | None = None) -> bool:
        granted_owners = {item.lower() for item in (self.owner, self.create_owner) if item is not None}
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
            if (self.create_owner is not None and owner.lower() == self.create_owner.lower()
                    and (call_name == "github_create_private" or _CREATE_REPO_INTENT.search(cleaned))):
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
        if _PUBLIC_CREATE.search(masked):
            reason = "unsupported_visibility"
        elif _UNSUPPORTED_MUTATION.search(masked) or _UNSUPPORTED_READ.search(masked):
            reason = "unsupported_operation"
        elif self._out_of_scope_target(cleaned):
            reason = "out_of_scope"
        elif ((_CREATE_REPO_INTENT.search(masked) and self.create_owner is None)
              or (_PR_INTENT.search(masked) and self.repository is None)
              or (_INVENTORY_INTENT.search(masked) and self.owner is None)):
            reason = "out_of_scope"
        else:
            reason = "no_supported_operation"
        return reason, _REFUSAL_DETAILS[reason]

    def guard(self, prompt: str, call) -> tuple[str, str] | None:
        """Veto unsupported or out-of-scope proposed tool calls before dispatch. Never mutates arguments."""
        cleaned = self._strip_context(prompt)
        masked = self._mask_granted(cleaned)
        if _PUBLIC_CREATE.search(masked):
            return "unsupported_visibility", _REFUSAL_DETAILS["unsupported_visibility"]
        if _UNSUPPORTED_MUTATION.search(masked) or _UNSUPPORTED_READ.search(masked):
            return "unsupported_operation", _REFUSAL_DETAILS["unsupported_operation"]
        if self._out_of_scope_target(cleaned, call_name=call.name):
            return "out_of_scope", _REFUSAL_DETAILS["out_of_scope"]
        if _CREATE_REPO_INTENT.search(masked) and call.name != "github_create_private":
            reason = "out_of_scope" if self.create_owner is None else "unsupported_operation"
            return reason, _REFUSAL_DETAILS[reason]
        if _PR_INTENT.search(masked) and call.name == "github_list_repos":
            reason = "out_of_scope" if self.repository is None else "unsupported_operation"
            return reason, _REFUSAL_DETAILS[reason]
        if _INVENTORY_INTENT.search(masked) and call.name != "github_list_repos":
            reason = "out_of_scope" if self.owner is None else "unsupported_operation"
            return reason, _REFUSAL_DETAILS[reason]
        return None

    def _native(self, args: list[str], begin, check, *, time_share: float = 1):
        seconds = min(_SECONDS, check() * time_share)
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

    def _query(self, query: str, begin, check, *, time_share: float = 1, **variables) -> dict:
        command = [self.executable, "api", "graphql", "--hostname", _HOST, "--include", "-f", f"query={query}"]
        for name, value in variables.items():
            command.extend(("-f", f"{name}={value}"))
        seconds = min(_SECONDS, check() * time_share)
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

    def _create(self, args, begin, check, events, attempts_left, *,
                confirm_gate=None, refresh_budget=None, max_seconds=None) -> dict:
        args = fields(args, {"owner", "name", "visibility"})
        owner, name = _owner(args["owner"]), _name(args["name"])
        if (owner.lower() != self.create_owner.lower()
                or not isinstance(args["visibility"], str) or args["visibility"].lower() != "private"):
            raise RavenError("denied", "The creation grant covers only private repositories under its exact owner")
        if attempts_left < 4:
            raise RavenError("budget", "Repository creation needs enough GitHub calls for preflight and verification")
        required = min(_MIN_MUTATION_SECONDS, 2 * _SECONDS)
        if max_seconds is not None and max_seconds < required:
            raise RavenError("budget", "Repository creation needs enough time budget for mutation and verification")
        viewer = self._query(_VIEWER, begin, check).get("viewer")
        try:
            login, owner_id = _owner(viewer["login"]), text(viewer["id"], "GitHub personal account ID", 160)
        except (KeyError, TypeError, RavenError) as error:
            raise RavenError("protocol", "GitHub did not identify the active personal account") from error
        if login.lower() != owner.lower():
            raise RavenError("denied", "Repository creation owner must be the active GitHub CLI personal account")
        try:
            self._view(login, name, begin, check)
        except RavenError as error:
            if error.code != "not_found":
                raise
        else:
            raise RavenError("conflict", "The requested GitHub repository already exists")
        approved = (confirm_gate(_CONFIRM_SECONDS, lambda wait: self.confirm(login, name, wait))
                    if confirm_gate is not None else self.confirm(login, name, check))
        if approved is not True:
            raise RavenError("denied", "Repository creation was declined")
        execution_budget = refresh_budget(2 * _SECONDS) if refresh_budget is not None else check()
        if execution_budget < required:
            raise RavenError("budget", "Remaining time budget is too short to safely execute and verify repository creation")

        target = f"{login}/{name}"
        event = {"tool": "github_create_private", "target": target, "status": "attempted", "confirmation": "approved",
                 "command_completed": False}

        def record_attempt():
            begin()
            events.append(event)

        created = None
        try:
            data = self._query(_CREATE, record_attempt, check, time_share=0.5, owner=owner_id, name=name)
            event["command_completed"] = True
            created = _repository(data["createRepository"]["repository"], login, name)
        except (KeyError, TypeError, ValueError, RavenError, KeyboardInterrupt):
            if not events or events[-1] is not event:
                raise

        observed = None
        try:
            observed = self._view(login, name, begin, check)
            event["observation"] = "present"
        except RavenError as error:
            event["observation"] = "absent" if error.code == "not_found" else "unavailable"
        except KeyboardInterrupt:
            event["observation"] = "unavailable"
        if (created is not None and observed is not None and created["id"] == observed["id"]
                and created["repository"] == observed["repository"] == target
                and created["visibility"] == observed["visibility"] == "private"):
            event.update(status="verified", url=observed["url"])
            return observed | {"created": True}
        event["status"] = "uncertain"
        raise RavenError("uncertain", f"Creation of {target} could not be verified. "
                         f"GitHub reconciliation: {event['observation']}.")

    def dispatch(self, call, *, begin, check, events: list, attempts_left: int = 8,
                 confirm_gate=None, refresh_budget=None, max_seconds: float | None = None) -> dict:
        args = decode(call.arguments)
        if call.name not in {tool["function"]["name"] for tool in self.tools()}:
            raise RavenError("denied", "GitHub operation is outside the session grants")
        if call.name == "github_create_private":
            return self._create(args, begin, check, events, attempts_left,
                                confirm_gate=confirm_gate, refresh_budget=refresh_budget, max_seconds=max_seconds)
        if call.name == "github_list_repos":
            args = fields(args, {"owner"}, {"view"})
            value = owner = _owner(args["owner"])
            if owner.lower() != self.owner.lower():
                raise RavenError("denied", "GitHub inventory owner is outside the session grant")
            view = args.get("view", "list")
            if view not in ("list", "count"):
                raise invalid("GitHub inventory view must be list or count")
            raw = (self._native(["repo", "list", owner, "--limit", str(_LIST_LIMIT + 1),
                                 "--json", _LIST_FIELDS], begin, check)
                   if view == "list" else self._query(_COUNT, begin, check, owner=owner))
        else:
            value = fields(args, {"repository"})["repository"]
            if isinstance(value, str) and "/" not in value:
                _, granted_name = _reference(self.repository)
                if _name(value).lower() != granted_name.lower():
                    raise RavenError("denied", "GitHub repository is outside the session grant")
                value = self.repository
            owner, name = _reference(value)
            if value.lower() != self.repository.lower():
                raise RavenError("denied", "GitHub repository is outside the session grant")
            if call.name == "github_repo":
                evidence = self._view(owner, name, begin, check)
                events.append({"tool": call.name, "status": "verified", "target": value})
                return evidence
            raw = self._query(_PRS, begin, check, owner=owner, name=name)
        try:
            if call.name == "github_list_repos" and view == "list":
                if not isinstance(raw, list) or len(raw) > _LIST_LIMIT + 1:
                    raise ValueError
                repos = [_repository(node, owner, full=False) for node in raw]
                more = len(repos) > _LIST_LIMIT
                repos = repos[:_LIST_LIMIT]
                evidence = {"owner": owner, "total_count": None if more else len(repos),
                            "repositories": repos, "more": more}
            elif call.name == "github_list_repos":
                result = raw["repositoryOwner"]
                total = result["repositories"]["totalCount"]
                if _owner(result["login"]).lower() != owner.lower() or type(total) is not int or total < 0:
                    raise ValueError
                evidence = {"owner": owner, "total_count": total}
            else:
                result = raw["repository"]
                actual = f"{_owner(result['owner']['login'])}/{_name(result['name'])}"
                if actual.lower() != value.lower():
                    raise ValueError
                pulls = result["pullRequests"]
                nodes, more = pulls["nodes"], pulls["pageInfo"]["hasNextPage"]
                if not isinstance(nodes, list) or len(nodes) > _PR_LIMIT or type(more) is not bool:
                    raise ValueError
                evidence = {"repository": actual, "pull_requests": [_pull(node, actual) for node in nodes], "more": more}
        except (KeyError, TypeError, ValueError, RavenError) as error:
            raise RavenError("protocol", "GitHub returned invalid or out-of-scope metadata") from error
        events.append({"tool": call.name, "status": "verified", "target": value})
        return evidence


def render(evidence: dict) -> str:
    if evidence.get("created"):
        return f"Created private GitHub repository {evidence['repository']}\n{evidence['url']}"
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
    if "pull_requests" in evidence:
        result = [f"Open pull requests in {evidence['repository']}"]
        for pull in evidence["pull_requests"]:
            draft = "draft" if pull["draft"] else "ready"
            review = pull["review"] or "review unavailable"
            author = encode(pull["author"]) if pull["author"] is not None else "author unavailable"
            result.append(f"- #{pull['number']} {encode(pull['title'])} ({draft}, {review}, {author}) {pull['url']}")
        if len(result) == 1:
            result.append("No open pull requests.")
        if evidence["more"]:
            result.append(f"Partial result. GitHub has more pull requests beyond the {_PR_LIMIT}-item limit.")
        return "\n".join(result)
    branch, updated, description = ("unavailable" if evidence[key] is None else encode(evidence[key])
                                    for key in ("branch", "updated", "description"))
    return (f"{evidence['repository']} ({evidence['visibility']})\n{evidence['url']}\n"
            f"Default branch: {branch}\nUpdated: {updated}\nDescription: {description}")
