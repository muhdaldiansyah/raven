"""One terminal entry point for chat and explicit JSON requests."""

import argparse
from contextlib import contextmanager, nullcontext, suppress
import json
import os
from pathlib import Path
import re
from select import select
import signal
import sys
from termios import TCIFLUSH, tcflush
from time import monotonic
from unicodedata import category

from .contracts import RavenError, calculate, decode, fields, invalid, select_record
from .files import Artifact, Scope
from .github import GitHub, render as render_github
from .launcher import managed
from .model import LocalModel
from .runtime import Limits, outcome, recall, run
from .state import Journal

_INPUT_BYTES = 65_536
_HISTORY_BYTES = 12_000
_HISTORY_TURNS = 8
_CHAT_TOKENS = 2048
_CHAT_SECONDS = 180
_CONFIRM_BYTES = 32
_CONFIRM_DRAIN = 4_096
_FENCE = re.compile(r" {0,3}(`{3,})([^`]*)")
_BLOCK_START = re.compile(r" {0,3}(?:`{1,2}|#{1,6} *|[-+*] *)?")
_HEADING = re.compile(r" {0,3}#{1,6} +(?=\S)")
_BULLET = re.compile(r"( {0,3})[-+*] +(?=\S)")
_SPAN_START = re.compile(r"(?<![`\\])`(?!`)|(?<![\w*\\])\*(?:\*(?![\s*])|$)")
_SPAN = re.compile(r"`(?P<code>[^`]{1,128})`(?!`)|\*\*(?P<bold>[^*]{1,128})(?<!\s)\*\*(?!\*)")
_MARKUP_CHARS = 132  # The longest inline span, including its delimiters.


@contextmanager
def _connect(args, *, defer_discovery: bool = False):
    if args.endpoint is not None:
        model = LocalModel(args.endpoint, args.model, discover_on_use=defer_discovery)
        if not defer_discovery:
            model.verify()
        yield model, model.model, None
    else:
        with managed(args.engine, args.gguf, args.server) as session:
            yield session


def _scope(value) -> Scope:
    value = fields(value, {"root"}, {"read", "write"})
    paths = value.get("read", [])
    if not isinstance(paths, list):
        raise invalid("Read grants must be a list of explicit paths")
    write = Artifact(**fields(value["write"], {"path", "exact"})) if "write" in value else None
    return Scope(value["root"], tuple(paths), write)


def _ask(request, args) -> dict:
    request = fields(request, {"op", "prompt"}, {"schema", "record_ids", "exact", "files", "session", "limits"})
    options = {key: request[key] for key in ("schema", "record_ids", "exact") if key in request}
    if any(value is None for value in options.values()):
        raise invalid("Supply a concrete response contract")
    if "files" in request:
        options["scope"] = _scope(request["files"])
    if "limits" in request:
        options["limits"] = Limits(**fields(request["limits"], set(), set(Limits.__dataclass_fields__)))
    session = fields(request["session"], {"directory", "request_id"}) if "session" in request else None
    if session is not None and "files" in request:
        raise RavenError("unsupported", "Checkpointed requests are tool-free")
    if session is not None and args.endpoint is None:
        raise invalid("Checkpointed requests need an explicit endpoint and stable model ID")
    journal_context = Journal(session["directory"]) if session else nullcontext()
    with _connect(args, defer_discovery=session is not None) as (model, _, _), journal_context as journal:
        return run(model, request["prompt"], cache=args.cache, journal=journal,
                   request_id=session["request_id"] if session else None, **options)


def execute(request, args) -> dict:
    if not isinstance(request, dict):
        raise invalid("Expected a JSON request object")
    op = request.get("op")
    if op == "ask":
        return _ask(request, args)
    if op == "calculate":
        fields(request, {"op", "plan"})
        return outcome("verified", calculate(request["plan"]), checks=("caller_bound_operands",))
    if op == "select":
        fields(request, {"op", "records", "sources", "ordering"})
        record = select_record(request["records"], request["sources"], request["ordering"])
        return outcome("verified", record, checks=("caller_source_policy",))
    if op == "correct":
        fields(request, {"op", "directory", "key", "value", "previous"})
        with Journal(request["directory"]) as journal:
            record = journal.correct(request["key"], request["value"], request["previous"])
        return outcome("verified", record, checks=("fact_revision",))
    if op == "recall":
        fields(request, {"op", "directory", "request_id", "keys"})
        with Journal(request["directory"]) as journal:
            return recall(journal, request["request_id"], request["keys"])
    if op == "ack":
        fields(request, {"op", "directory", "request_id", "delivery"})
        with Journal(request["directory"]) as journal:
            journal.ack(request["request_id"], request["delivery"])
        return outcome("verified", True, checks=("delivery_acknowledgement",))
    raise invalid("Unknown op. Use ask, calculate, select, correct, recall or ack.")


def _input(filename: str):
    try:
        if filename == "-":
            raw = sys.stdin.buffer.read(_INPUT_BYTES + 1)
        else:
            with Path(filename).open("rb") as stream:
                raw = stream.read(_INPUT_BYTES + 1)
    except OSError as error:
        raise RavenError("io", "The specified request could not be read") from error
    if len(raw) > _INPUT_BYTES:
        raise invalid("The JSON request exceeds 65,536 bytes")
    return decode(raw)


def _terminal(value: str) -> str:
    return "".join(char if char == "\n" or not category(char).startswith("C")
                   else f"\\u{{{ord(char):x}}}" for char in value)


def _styled(text: str, code: str) -> str:
    return f"\x1b[{code}m{text}\x1b[0m" if text else ""


class _TerminalMarkdown:
    """Render a small Markdown subset with bounded lookahead and append-only output."""

    def __init__(self):
        self.pending = ""
        self.previous = ""
        self.line_start = True
        self.fence = 0
        self.style = ""

    def _inline(self, line: str, complete: bool) -> str:
        # The preceding source character keeps delimiter checks stable across chunks.
        line = self.previous + line
        at = len(self.previous)
        parts = []
        while marker := _SPAN_START.search(line, at):
            start = marker.start()
            parts.append(line[at:start])
            span = _SPAN.match(line, start)
            if span and (complete or span.end() < len(line)):
                parts.append(_styled(span["code"], "36") if span["code"] else _styled(span["bold"], "1"))
                at = span.end()
            elif not complete and len(line) - start <= _MARKUP_CHARS:
                self.pending = line[start:]
                self.previous = line[start - 1:start] if start else ""
                return "".join(parts)
            else:
                parts.append(line[start])
                at = start + 1
        self.previous = line[-1:]
        return "".join(parts) + line[at:]

    def _line(self, part: str, complete: bool) -> str:
        line, self.pending = self.pending + part, ""
        prefix = ""
        if self.line_start:
            fence = _FENCE.fullmatch(line) if len(line) <= _MARKUP_CHARS else None
            if fence and (not self.fence or (len(fence[1]) >= self.fence and not fence[2].strip())):
                if complete:
                    self.fence = 0 if self.fence else len(fence[1])
                    return ""
                self.pending = line
                return ""
            if not complete and len(line) <= _MARKUP_CHARS and _BLOCK_START.fullmatch(line):
                self.pending = line
                return ""
            self.style = "36" if self.fence else ""
            if not self.fence:
                if (heading := _HEADING.match(line)) and heading.end() <= _MARKUP_CHARS:
                    self.style, line = "1", line[heading.end():]
                elif (bullet := _BULLET.match(line)) and bullet.end() <= _MARKUP_CHARS:
                    prefix, line = bullet[1] + "• ", line[bullet.end():]
            self.line_start = False

        rendered = prefix + (_styled(line, self.style) if self.style else self._inline(line, complete))
        if complete:
            self.line_start, self.previous = True, ""
            return rendered + "\n"
        return rendered

    def feed(self, text: str, *, finish: bool = False) -> str:
        *lines, tail = text.split("\n")
        rendered = [self._line(line, True) for line in lines]
        if tail or self.pending:
            rendered.append(self._line(tail, finish))
        return "".join(rendered)


def _present(result: dict, *, as_json: bool = False) -> int:
    success = result["status"] in ("answered", "structured", "verified", "duplicate")
    if as_json:
        print(json.dumps(result, ensure_ascii=True, allow_nan=False, separators=(",", ":"), sort_keys=True))
    elif success:
        sys.stdout.write(_terminal(result["output"]))
        if not result["output"].endswith("\n"):
            sys.stdout.write("\n")
    else:
        if result["status"] == "truncated" and isinstance(result.get("output"), str):
            sys.stdout.write(_terminal(result["output"]))
            if not result["output"].endswith("\n"):
                sys.stdout.write("\n")
        print(_terminal(f"{result['status']} - {result.get('detail', 'request failed')}"), file=sys.stderr)
    return 0 if success else 130 if result["status"] == "cancelled" else 1


def _recent(turns: tuple[tuple[str, str], ...], prompt: str = "") -> tuple[tuple[str, str], ...]:
    turns = turns[-_HISTORY_TURNS:]
    size = len(prompt.encode("utf-8", errors="surrogatepass"))
    for index in range(len(turns) - 1, -1, -1):
        size += sum(len(message.encode("utf-8")) for message in turns[index])
        if size > _HISTORY_BYTES:
            return turns[index + 1:]
    return turns


def _respond(model: LocalModel, prompt: str, session: tuple[str, str | None], *,
             conversation: tuple[tuple[str, str], ...] = (), interactive: bool = False,
             github: GitHub | None = None, chat_tokens: int = _CHAT_TOKENS) -> tuple[dict, int]:
    terminal = sys.stdout.isatty()
    styled = terminal and os.getenv("TERM") != "dumb" and "NO_COLOR" not in os.environ
    markdown = _TerminalMarkdown() if styled else None
    streamed = False
    last = ""

    def emit(text: str) -> None:
        nonlocal last
        if text:
            if not last and interactive:
                print()
            last = text[-1]
            print(text, end="", flush=True)

    def show(fragment: str) -> None:
        nonlocal streamed
        streamed = True
        clean = _terminal(fragment)
        emit(markdown.feed(clean) if markdown else clean)

    started = monotonic()
    limits = (Limits(requests=1, output_tokens=chat_tokens, response_tokens=chat_tokens, seconds=_CHAT_SECONDS)
              if github is None else Limits())
    result = run(model, prompt, limits=limits, conversation=conversation,
                 on_text=show if terminal and github is None else None, chat=session, github=github)
    elapsed = monotonic() - started
    answered = result["status"] == "answered"
    truncated = result["status"] == "truncated" and isinstance(result.get("output"), str)
    verified = github is not None and result["status"] == "verified"
    if verified:
        emit(_terminal(render_github(result["output"])))
    if (answered or truncated) and terminal and not streamed:
        show(result["output"])
    if markdown and streamed:
        emit(markdown.feed("", finish=True))
    if last and last != "\n":
        print(flush=True)
    if truncated and terminal:
        print(_terminal(f"[Truncated response] {result.get('detail', 'output limit reached')}"),
              file=sys.stderr, flush=True)
    elif streamed and last and not answered:
        print("[Incomplete response]", file=sys.stderr, flush=True)
    if (streamed and answered) or verified:
        status = 0
    elif truncated and terminal:
        status = 1
    else:
        status = _present(result)
    if (answered or truncated or verified) and (terminal or interactive):
        usage = result["usage"]
        summary = [f"{elapsed:.2f}s"]
        if (speed := result.get("decode_tps")) is not None:
            summary.append(f"{speed:.1f} tok/s")
        summary.extend((f"{usage['input_tokens']} in", f"{usage['charged_output_tokens']} out"))
        if usage["cached_tokens"]:
            summary.append(f"{usage['cached_tokens']} cached")
        if verified:
            calls = usage["tool_attempts"]
            summary.append(f"{calls} GitHub call" + ("s" if calls != 1 else ""))
        footer = " · ".join(summary)
        print("\n" + (_styled(footer, "2") if styled else footer) + "\n")
    return result, status


def _interactive(model: LocalModel, label: str, provider: str | None, github: GitHub | None = None,
                 *, chat_tokens: int = _CHAT_TOKENS) -> int:
    terminal = sys.stdin.isatty() and sys.stdout.isatty()
    # macOS editline can block shutdown while input() is waiting at a terminal.
    if terminal and sys.platform != "darwin":
        with suppress(ImportError):
            import readline  # Enable line editing and in-process input history.
    print(f"Raven\n{_terminal(label)} · {provider or 'External loopback'}\n\nType /help for commands.\n")
    active = github
    if active is not None:
        print("GitHub mode. Use /chat for ordinary conversation.\n")
    turns = ()
    while True:
        try:
            prompt = input("❯ " if terminal else "Raven> ")
        except EOFError:
            return 0
        command = prompt.strip().casefold()
        if command in ("/quit", "/exit"):
            return 0
        if command == "/help":
            print("/reset clears this conversation. /quit or /exit closes Raven.\n"
                  "Ctrl-C cancels a response or exits at the prompt.\n")
            if github is not None:
                print("/chat switches to conversation. /github enables the granted GitHub tools.")
                print("GitHub CLI is available. Raven checks authentication when a GitHub tool runs.")
                for tool in github.tools():
                    print(tool["function"]["description"])
                print()
            continue
        if github is not None and command in ("/chat", "/github"):
            active = github if command == "/github" else None
            print("GitHub mode.\n" if active is not None else "Chat mode.\n")
            continue
        if command == "/reset":
            turns = ()
            print("Conversation cleared.\n")
            continue
        if not command:
            continue
        recent = _recent(turns, prompt)
        result, _ = _respond(model, prompt, (label, provider), conversation=recent, interactive=True,
                             github=active, chat_tokens=chat_tokens)
        if result["status"] == "answered":
            turns = _recent((*recent, (prompt, result["output"])))


def _terminate(signum, _frame):
    raise SystemExit(128 + signum)


def _confirm_github(owner: str, name: str, check) -> bool:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    check()
    fd = sys.stdin.fileno()
    tcflush(fd, TCIFLUSH)
    print(f"\nCreate GitHub repository\nHost: github.com\nOwner: {owner}\nName: {name}\nVisibility: private\n"
          "Proceed? [y/N] ", end="", flush=True)
    line = bytearray()
    too_long = False
    drained = 0
    try:
        while True:
            if not select([fd], [], [], check())[0]:
                tcflush(fd, TCIFLUSH)
                raise RavenError("timeout", "GitHub confirmation timed out")
            chunk = os.read(fd, 1)
            if not chunk:
                return False
            if chunk == b"\n":
                break
            drained += 1
            if len(line) < _CONFIRM_BYTES:
                line.extend(chunk)
            else:
                too_long = True
            if drained >= _CONFIRM_DRAIN:
                tcflush(fd, TCIFLUSH)
                return False
    except OSError:
        return False
    if too_long:
        return False
    try:
        return line.decode("ascii").strip().lower() in ("y", "yes")
    except UnicodeDecodeError:
        return False


def main(argv=None, *, default_engine: str | None = None) -> int:
    parser = argparse.ArgumentParser(prog="raven", description="A lightweight local AI agent")
    parser.add_argument("prompt", nargs="?", help="send one prompt or omit it for interactive chat")
    parser.add_argument("--request", metavar="FILE", help="explicit JSON request, or - for stdin")
    parser.add_argument("--engine", choices=("kapitsa", "llama"), help="choose a managed runtime")
    parser.add_argument("--gguf", type=Path, metavar="PATH", help="choose a GGUF model for llama.cpp")
    parser.add_argument("--server", type=Path, metavar="PATH", help="choose a llama-server executable")
    parser.add_argument("--endpoint", metavar="URL", help="use an external loopback chat completion endpoint")
    parser.add_argument("--model", metavar="NAME", help="active model ID at the external endpoint")
    parser.add_argument("--cache", action="store_true", help="request prefix reuse for eligible JSON requests")
    parser.add_argument("--max-tokens", type=int, metavar="N",
                        help="maximum output tokens for ordinary chat (1-4096, default 2048)")
    parser.add_argument("--github-owner", metavar="OWNER", help="grant repository inventory for one GitHub.com owner")
    parser.add_argument("--github-repo", metavar="OWNER/REPO", help="grant GitHub.com metadata and open PR reads")
    parser.add_argument("--github-create", metavar="OWNER", help="enable confirmed private repos for your GitHub.com account")
    args = parser.parse_args(argv)
    if args.prompt is not None and args.request is not None:
        parser.error("choose a prompt or --request")
    if (args.endpoint is None) != (args.model is None):
        parser.error("--endpoint and --model must be used together")
    if args.endpoint is not None and any(value is not None for value in (args.engine, args.gguf, args.server)):
        parser.error("--endpoint selects an external server and cannot be combined with managed runtime options")
    if args.engine == "kapitsa" and (args.gguf is not None or args.server is not None):
        parser.error("--gguf and --server select llama.cpp")
    if args.max_tokens is not None:
        if args.request is not None:
            parser.error("--max-tokens applies to ordinary chat; set limits in the JSON request")
        if not 1 <= args.max_tokens <= 4096:
            parser.error("--max-tokens must be between 1 and 4096")
    grants = (args.github_owner, args.github_repo, args.github_create)
    if args.request is not None and any(value is not None for value in grants):
        parser.error("GitHub grants apply to natural-language turns")
    if args.github_create is not None and (args.prompt is not None or not (sys.stdin.isatty() and sys.stdout.isatty())):
        parser.error("--github-create requires an interactive terminal")
    args.engine = args.engine or default_engine
    chat_tokens = _CHAT_TOKENS if args.max_tokens is None else args.max_tokens

    handlers = {sig: signal.signal(sig, _terminate) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        if args.request is not None:
            result = execute(_input(args.request), args)
        else:
            github = GitHub(*grants, confirm=_confirm_github) if any(value is not None for value in grants) else None
            with _connect(args) as (model, label, provider):
                if args.prompt is None:
                    return _interactive(model, label, provider, github, chat_tokens=chat_tokens)
                return _respond(model, args.prompt, (label, provider), github=github, chat_tokens=chat_tokens)[1]
    except RavenError as error:
        result = outcome(error.code, detail=str(error))
    except OSError as error:
        result = outcome("io", detail=str(error))
    except KeyboardInterrupt:
        result = outcome("cancelled", detail="Execution was interrupted")
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
    return _present(result, as_json=args.request is not None)


if __name__ == "__main__":
    raise SystemExit(main())
