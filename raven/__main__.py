"""Terminal chat and scoped GitHub discovery."""

import argparse
from contextlib import contextmanager
import os
import re
import signal
import sys
from time import monotonic
from unicodedata import category

from .contracts import RavenError
from .github import GitHub, render as render_github
from .launcher import managed
from .model import LocalModel
from .runtime import outcome, run

_HISTORY_BYTES = 12_000
_HISTORY_TURNS = 8
_CHAT_TOKENS = 2048
_FENCE = re.compile(r" {0,3}(`{3,})([^`]*)")
_BLOCK_START = re.compile(r" {0,3}(?:`{1,2}|#{1,6} *|[-+*] *)?")
_HEADING = re.compile(r" {0,3}#{1,6} +(?=\S)")
_BULLET = re.compile(r"( {0,3})[-+*] +(?=\S)")
_SPAN_START = re.compile(r"(?<![`\\])`(?!`)|(?<![\w*\\])\*(?:\*(?![\s*])|$)")
_SPAN = re.compile(r"`(?P<code>[^`]{1,128})`(?!`)|\*\*(?P<bold>[^*]{1,128})(?<!\s)\*\*(?!\*)")
_MARKUP_CHARS = 132  # The longest inline span, including its delimiters.


@contextmanager
def _connect(args):
    if args.endpoint is not None:
        model = LocalModel(args.endpoint, args.model)
        model.verify()
        yield model, model.model, None
    else:
        with managed() as session:
            yield session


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


def _present(result: dict) -> int:
    if result["status"] in ("answered", "truncated"):
        output = _terminal(result["output"])
        sys.stdout.write(output if output.endswith("\n") else output + "\n")
    if result["status"] == "answered":
        return 0
    print(_terminal(f"{result['status']} - {result['detail']}"), file=sys.stderr)
    return 130 if result["status"] == "cancelled" else 1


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
    result = run(model, prompt, chat_tokens=chat_tokens, conversation=conversation,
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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="raven", description="Local chat and read-only GitHub discovery")
    parser.add_argument("prompt", nargs="?", help="send one prompt or omit it for interactive chat")
    parser.add_argument("--endpoint", metavar="URL", help="use an external loopback chat completion endpoint")
    parser.add_argument("--model", metavar="NAME", help="active model ID at the external endpoint")
    parser.add_argument("--max-tokens", type=int, metavar="N",
                        help="maximum output tokens for ordinary chat (1-4096, default 2048)")
    parser.add_argument("--github-owner", metavar="OWNER", help="grant repository inventory for one GitHub.com owner")
    parser.add_argument("--github-repo", metavar="OWNER/REPO", help="grant GitHub.com repository metadata")
    args = parser.parse_args(argv)
    if (args.endpoint is None) != (args.model is None):
        parser.error("--endpoint and --model must be used together")
    if args.max_tokens is not None and not 1 <= args.max_tokens <= 4096:
        parser.error("--max-tokens must be between 1 and 4096")
    grants = (args.github_owner, args.github_repo)
    chat_tokens = _CHAT_TOKENS if args.max_tokens is None else args.max_tokens

    handlers = {sig: signal.signal(sig, _terminate) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        github = GitHub(*grants) if any(value is not None for value in grants) else None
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
    return _present(result)


if __name__ == "__main__":
    raise SystemExit(main())
