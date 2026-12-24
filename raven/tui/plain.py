"""Plain terminal chat and noninteractive single-prompt output."""
from collections.abc import Callable
import re
import select
import os
import shutil
import subprocess
import sys
import time

from raven.agent import (
    ActionClass, AgentEvent, AgentSession, AuthorizationDecision, AuthorizationRequest,
)
from raven.glyphs import _select_glyphs
from raven.peers.console import Peers, HELP as PEER_HELP
from raven.owner.console import COMMANDS, PERSONAL
from raven.chat.session import ArchiveCapacityError, ConversationSession
from raven.chat.context_projection import context_failure_outcome
from raven.chat import DEFAULT_MAX_TOKENS
from .foreground import STANDING_READS, Foreground, InteractiveSession
from .commands import WEB_USAGE
from .selector import RuntimePicker
from raven.engine.control import _confirm_idle
from raven.engine import kapitsa, speculative
from raven.errors import RavenError, StreamCleanupError
from raven.models.manager import ModelManager
from raven.models import performance
from raven.models.registry import default_reasoning, ModelSettings, RUNTIMES
from raven.text import _sanitize
from raven.voice.speech import Unusable
from .layout import _tui_style_dict
from .render import _format_footer, _format_operation, _format_verdict
from .catalog import CATEGORIES, local_choices, unavailable, incomplete


def _plain_authorize(req: AuthorizationRequest) -> AuthorizationDecision:
    if not sys.stdin.isatty():
        return AuthorizationDecision(False, "Non-interactive stdin cannot confirm authorization.")
    tag = "DESTRUCTIVE APPROVAL" if req.action_class == ActionClass.DESTRUCTIVE else "APPROVAL"
    print(f"\n[{tag}] {_sanitize(req.summary)}", file=sys.stderr, flush=True)
    if req.preview:
        for line in req.preview.splitlines()[:8]:
            print(f"  {_sanitize(line)}", file=sys.stderr, flush=True)
    try:
        answer = input("Allow this action? [y/N]: ").strip().lower()
    except EOFError:
        return AuthorizationDecision(False, "Authorization input closed.")
    if answer in ("y", "yes"):
        return AuthorizationDecision(True)
    return AuthorizationDecision(False, "Denied by user.")


_SGR = {"bold": "1", "italic": "3", "underline": "4", "ansired": "31", "ansigreen": "32",
        "ansiyellow": "33", "ansiblue": "34", "ansimagenta": "35", "ansicyan": "36", "ansibrightblack": "90"}


def _styled(fragments, stream) -> str:
    """Render TUI fragments with the same palette, in color only on a capable terminal."""
    color = (stream.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"
             and os.name != "nt")
    palette = _tui_style_dict(not color)
    out = []
    for style, text in fragments:
        codes = [_SGR[word] for name in style.split() if name.startswith("class:")
                 for word in palette.get(name[6:], "").split() if word in _SGR]
        out.append(f"\x1b[{';'.join(codes)}m{text}\x1b[0m" if codes else text)
    return "".join(out)


def _show(fragments, stream) -> None:
    stream.write(_styled(fragments, stream))
    stream.flush()


def _width() -> int:
    return shutil.get_terminal_size((80, 24)).columns


def _plain_event(event: AgentEvent) -> None:
    if event.state:
        _show(_format_operation(event, _width(), _select_glyphs()), sys.stderr)


def _run_turn(port: int, alias: str, child: subprocess.Popen, prompt: str, *,
              interactive: bool = False, max_tokens: int = DEFAULT_MAX_TOKENS,
              session: ConversationSession | None = None,
              settings: ModelSettings | None = None, turn_seconds: float | None = None,
              cache_prompt: bool = False,
              confirm_idle: Callable[[], None] | None = None,
              manager: ModelManager | None = None,
              context_size: int | None = None,
              agent: AgentSession | None = None, owner=None, submitted: float | None = None,
              online: bool = False, on_visible: Callable[[str], None] | None = None) -> int:
    terminal = sys.stdout.isatty()
    streamed, last = False, ""
    started = time.monotonic() if submitted is None else submitted
    first_visible = None

    glyphs = _select_glyphs()

    def show(fragment: str) -> None:
        nonlocal streamed, last, first_visible
        clean = _sanitize(fragment)
        if not clean:
            return
        if not streamed and interactive:
            prefix = f"Raven {glyphs.message_sep} " if online else f"{glyphs.assistant} "
            print(prefix, end="", flush=True)
        streamed, last = True, clean[-1]
        print(clean, end="", flush=True)
        if first_visible is None and clean.strip():
            first_visible = time.monotonic()
        if on_visible:
            on_visible(clean)

    def notice(message):
        print(_sanitize(message), file=sys.stderr, flush=True)

    try:
        turn = Foreground(manager, session, agent, prompt, max_tokens, cache_prompt, owner=owner)
    except StreamCleanupError:
        raise
    except RavenError as exc:
        notice(str(exc))
        return 1
    try:
        reply = turn.generate(
            port, alias, child, on_text=show if terminal else None,
            on_event=_plain_event, on_authorize=_plain_authorize, on_notice=notice,
            on_status=lambda value: notice(value) if value == "Compacting context..." else None,
            timeout=turn_seconds, context_size=context_size,
        )
    except BaseException as exc:
        if isinstance(exc, KeyboardInterrupt):
            turn.cancel()
        turn.finish(outcome=context_failure_outcome(exc), fatal=isinstance(exc, StreamCleanupError))
        if last and last != "\n":
            print(flush=True)
        if streamed:
            notice("[Incomplete response]")
        actions = turn.completed_actions()
        if actions:
            notice("[Completed actions before interruption]: " + ", ".join(actions))
        if isinstance(exc, StreamCleanupError) or not isinstance(exc, (RavenError, KeyboardInterrupt)):
            raise
        cancelled = isinstance(exc, KeyboardInterrupt)
        notice("Cancelled." if cancelled else f"Error: {exc}")
        if interactive and manager is None and (cancelled or "timed out" in str(exc)):
            (confirm_idle or (lambda: _confirm_idle(port, child)))()
        return 130 if cancelled else 1

    try:
        turn.finish(reply)
        if turn.storage_notice:
            notice(turn.storage_notice)
    except ArchiveCapacityError as exc:
        if last and last != "\n":
            print(flush=True)
        notice(str(exc))
        return 1
    if interactive and settings is not None:
        performance.record(settings, reply)
    if terminal:
        if last and last != "\n":
            print(flush=True)
        if reply.verification_status:
            print()
            _show(_format_verdict(reply.verification_status, reply.check_outcome, _width(), glyphs), sys.stdout)
    else:
        output = _sanitize(reply.text + (f"\n\n{reply.verification_status}" if reply.verification_status else ""))
        sys.stdout.write(output if output.endswith("\n") else output + "\n")
        sys.stdout.flush()
    elapsed = time.monotonic() - started

    # A one-shot invocation exposes its execution verdict to the calling shell.
    status = int(not interactive and reply.check_outcome in ("incomplete", "unverified"))
    if reply.finish == "length":
        print("[Truncated response] Output token limit reached.", file=sys.stderr, flush=True)
        status = 1
    if terminal or interactive:
        ttft = first_visible - started if first_visible is not None else None
        print(f"\n{_format_footer(elapsed, reply, ttft=ttft)}\n")
    return status


def _plain_interactive(port: int, alias: str, child: subprocess.Popen, label: str, *,
                 max_tokens: int = DEFAULT_MAX_TOKENS, manager: ModelManager | None = None,
                 agent: AgentSession | None = None) -> int:
    chat = InteractiveSession(manager, agent, max_tokens)
    glyphs = _select_glyphs()

    def notify(message):
        print("\n" + _sanitize(message), flush=True)

    def on_event(event):
        kind = event[0]
        if kind == "message":
            _, _key, name, text, _rowid = event
            print(f"\n{_sanitize(name)} {glyphs.message_sep} {_sanitize(text)}", flush=True)
        elif kind == "ai_answered":
            _, _key, name, sender_kind, reply_text = event
            who = f"{name}'s Raven (AI)" if sender_kind == "raven" else name
            print(f"\nYour Raven (AI) {glyphs.message_sep} {_sanitize(reply_text)}  (to {_sanitize(who)})", flush=True)
        elif kind == "system":
            print("\n" + _sanitize(event[2]), flush=True)

    peers = Peers(manager, notify, progress=lambda message: print(_sanitize(message), flush=True), on_event=on_event)
    try:
        return _plain_loop(chat, peers, port, alias, child, label, glyphs=glyphs)
    finally:
        peers.close()
        peers.close_voice()


def _listen(peers) -> str | None:
    """The next utterance, or None. It is sent as a message and never handled as a command."""
    shown = None

    def status(value):
        nonlocal shown
        if value != shown:
            print(f"{value} (Ctrl-C stops)", flush=True)
        shown = value

    try:
        text = peers.voice.converse(on_status=status, on_problem=lambda message: print(_sanitize(message), flush=True))
        print(f"You: {_sanitize(text)}")
        return text
    except KeyboardInterrupt:
        print("\n" + _sanitize(peers.voice_problem() or "Listening stopped. Press Enter to speak."))
    except (RuntimeError, OSError, Unusable) as error:
        print(_sanitize(peers.voice_problem() or str(error)))
    return None


def _plain_loop(chat, peers, port, alias, child, label, *, glyphs=None):
    glyphs = glyphs or _select_glyphs()
    agent, manager = chat.agent, chat.manager
    session = chat.history
    ws_line = f"{_sanitize(agent.scope)}\n{STANDING_READS}\n" if agent and not agent.registry.confirm_reads else ""
    print(f"Raven ({_sanitize(label)})\n{ws_line}", end="", flush=True)
    if manager is not None and port is None and manager.begin_startup():
        print("Preparing local AI in the background. Use /status for progress.", flush=True)
    print("Type /help for commands.\n", flush=True)
    listening = False
    while True:
        if peers.network:
            target = peers.talking[1] if peers.talking else "Raven"
            prompt_label = f"To {_sanitize(target)} {glyphs.prompt} "
        else:
            prompt_label = f"{glyphs.prompt} "
        if listening:  # /listen: the reply was spoken, or the command was just entered
            prompt, listening = "", False
        else:
            try:
                delay, message = chat.owner.timer(fire=True)
                if message:
                    print(_sanitize(message))
                if delay is not None and os.name == "posix" and sys.stdin.isatty():
                    print(prompt_label, end="", flush=True)
                    while not select.select([sys.stdin], [], [], min(delay, 3600))[0]:
                        delay, message = chat.owner.timer(fire=True)
                        if message:
                            print("\n" + _sanitize(message) + "\n" + prompt_label, end="", flush=True)
                        if delay is None:
                            break
                    prompt = input()
                else:
                    prompt = input(prompt_label)
                if peers.voice:
                    peers.voice.looping = False  # any typed input ends /listen
            except EOFError:
                return 0
            except KeyboardInterrupt:
                if peers.voice and peers.voice.hush():
                    print()
                    continue
                if not peers.dialog:
                    raise
                peers.dismiss()
                print("Cancelled.")
                continue
        submitted = time.monotonic()
        stripped = prompt.strip()
        command = stripped.casefold()
        head = command.partition(" ")[0]
        if command in ("/quit", "/exit"):
            return 0
        if command not in ("/accept", "confirm draft"):
            chat.owner.draft = None
        if command.split()[:1] == ["/debug"]:
            from raven import telemetry
            print(telemetry.command(prompt), flush=True)
            continue
        if peers.handles(prompt):
            if peers.talking and peers.dialog is None and stripped and not stripped.startswith("/"):
                print(f"You {glyphs.message_sep} {_sanitize(stripped)}", flush=True)
            before = peers.voice is not None and peers.voice.looping
            print(_sanitize(peers.handle(prompt)), flush=True)
            listening = peers.voice is not None and peers.voice.looping and not before
            chat.set_spoken(peers.voice is not None)
            if manager and manager.runtime:
                port, alias, child, label = manager.runtime
            continue
        if command in ("/chat", "/help"):
            peers.dismiss()
        if command == "/chat":
            peers.talking = None
        if peers.talking is not None and head not in ("/help", "/status", "/model", "/models", "/runtime", "/chat"):
            if head in ("/reset", "/workspace", "/web") or head in COMMANDS:
                print("Use /leave to return to personal Raven before personal commands.")
                continue
        if command == "/web":
            print(WEB_USAGE)
            continue
        if command == "/help":
            print("/model selects a local model, runtime and mode. /runtime switches Qwen3.5-4B between Kapitsa and llama.cpp. Ask directly about calculations or files. "
                  "/workspace DIR grants standing reads. /workspace off revokes them. "
                  "/reset starts a new conversation. /status shows context and active tools. "
                  "/voice lets you speak and hear replies on Apple Silicon, /listen keeps listening after each reply. /quit or /exit closes Raven.\n"
                  "Ctrl-C cancels a response or exits at the prompt.")
            print("Type ‘open my memory’ to draft personal requests with ‘Raven, ’. See /memory for controls.")
            print(WEB_USAGE)
            print("\nPeer networking (experimental, off until /online):")
            print(PEER_HELP)
            print("Switch recipients: /online to pick a friend, /leave to return to Raven (Up/Down in full TUI).\n")
            continue
        if (command.partition(" ")[0] in COMMANDS or command in PERSONAL) and not (
                sys.stdin.isatty() and sys.stdout.isatty()):
            print("Owner controls require an interactive terminal.")
            continue
        feedback = chat.owner.command(prompt, chat.agent, chat.history)
        if feedback is None:
            feedback = chat.workspace_command(prompt)
        if feedback is not None:
            print(_sanitize(feedback))
            continue
        if command == "/reset":
            chat.reset()
            print("Conversation reset.")
            continue
        if command == "/status":
            print(session.status())
            print(_sanitize(chat.owner.status()))
            print(_sanitize(chat.tools_status()))
            if manager is not None:
                startup = manager.startup_status()
                if manager.starting or manager.runtime is None:
                    print(_sanitize(startup or manager.idle_label))
                else:
                    for key, value in manager.status_lines():
                        print(_sanitize(f"{key:<11} {value}"))
                    print(f"Output      {min(chat.max_tokens, session.context_size // 2)} tokens per step")
                    if startup:
                        print(_sanitize(startup))
                    if state := manager.speculative_status():
                        print(_sanitize("Speculative: " + state))
                    print(performance.summary(manager.running_settings))
            continue
        if head == "/runtime" or (command in ("/model", "/models") and manager is not None):
            try:
                if head == "/runtime":
                    try:
                        picker = RuntimePicker(manager)
                        value = command.partition(" ")[2].strip() or input(
                            f"Runtime [{'/'.join(picker.choices)}, current {picker.active.runtime}, empty cancels]: "
                        ).strip().casefold()
                        if not value:
                            continue
                        settings = picker.settings(value)
                    except RavenError as error:
                        print(_sanitize(str(error)))
                        continue
                    _apply_selection(manager, peers, settings)
                else:
                    _select_model(manager, peers)
                if manager.runtime:
                    port, alias, child, label = manager.runtime
                if problem := peers.voice_problem():
                    print(_sanitize(problem))
            except (EOFError, KeyboardInterrupt):
                return 0
            continue
        if not command:
            if not peers.voice or peers.talking is not None:
                continue
            prompt = _listen(peers)
            if prompt is None:
                continue
            submitted = time.monotonic()
        if peers.talking is not None:
            print("Unknown command. Use /help for commands.")
            continue
        if problem := peers.inference_problem():
            print(_sanitize(problem))
            continue
        if manager:
            if manager.starting or manager.runtime is None:
                try:
                    print(manager.startup_phase or "Loading model…", flush=True)
                    manager.ensure_local()
                    if manager.notice:
                        print(_sanitize(manager.notice))
                except (RuntimeError, OSError, KeyboardInterrupt) as error:
                    print(_sanitize(f"{str(error) or 'Cancelled.'} Use /model for setup or another model."))
                    continue
            port, alias, child, label = manager.runtime
        commit_before = session.state.commit_id
        voice = peers.voice
        chat.set_spoken(voice is not None)
        if voice:
            voice.begin()
        try:
            status = _run_turn(port, alias, child, prompt, interactive=True, max_tokens=chat.max_tokens,
                               session=session,
                               settings=manager.running_settings if manager is not None else None,
                               turn_seconds=manager.profile.turn_seconds if manager is not None else None,
                               cache_prompt=manager is not None and manager.profile.prompt_reuse,
                               confirm_idle=manager.confirm_idle if manager is not None else None,
                               manager=manager,
                               agent=chat.agent, owner=chat.owner, submitted=submitted,
                               online=bool(peers.network), on_visible=voice.feed if voice else None)
            if voice:
                if status:
                    voice.hush()
                    voice.looping = False
                else:
                    voice.end()
                listening = voice.looping
                if problem := peers.voice_problem():
                    print(_sanitize(problem))
            if child.poll() is not None:
                return 1
            if manager is not None and session.state.commit_id != commit_before:
                chat.prepare() if voice else chat.after_commit()
        except KeyboardInterrupt:
            if not voice:
                raise
            # The answer is complete and being read aloud. Ctrl-C stops the voice, not Raven.
            listening = voice.looping = False
            voice.hush()
            print("\nVoice stopped. Press Enter to speak.")
            chat.after_commit()  # raises if the interrupted turn still owns the model


def _select_model(manager: ModelManager, peers: Peers) -> None:
    for i, category in enumerate(CATEGORIES, 1):
        print(f'{i}. {category}')
    category = input('Select category (empty cancels): ').strip()
    if category not in tuple(str(i) for i in range(1, len(CATEGORIES) + 1)):
        return
    category = CATEGORIES[int(category)-1]
    choices = local_choices(category)
    if not choices:
        print(_sanitize(unavailable(category)))
        return
    if category == "Installed":
        for item in incomplete():
            print(_sanitize(f"Not loadable, incomplete: {item}"))
    for i, model in enumerate(choices, 1):
        print(f"{i}. {_sanitize(model.name)}" + (" (current)" if manager.settings and model.name == manager.settings.model else ""))
    choice = input("Select number (empty cancels): ").strip()
    if not re.fullmatch(r"[0-9]{1,6}", choice) or not 1 <= int(choice) <= len(choices):
        return
    name = choices[int(choice)-1].name
    active = manager.settings if manager.settings and name == manager.settings.model else None
    engine = "auto"
    if kapitsa.offered(name):
        current = active.runtime if active else "auto"
        engine = input(f"Runtime [{'/'.join(RUNTIMES)}, empty = {current}]: ").strip().lower() or current
        if engine not in RUNTIMES:
            print("Invalid runtime.")
            return
    modes = speculative.modes(name, engine, manager.capabilities.reasoning if active else None)
    names = {speculative.MODES[m][0].lower(): m for m in modes}
    for label, m in names.items():
        print(f"  {label:<10} {speculative.MODES[m][1]}")
    current = speculative.choice_of(active) if active else default_reasoning(name)
    current = speculative.MODES[current if current in modes else "off"][0].lower()
    mode = input(f"Mode [{'/'.join(names)}, empty = {current}]: ").strip().lower() or current
    if mode not in names:
        print("Invalid mode.")
        return
    settings = speculative.settings_for(name, names[mode], engine)
    _apply_selection(manager, peers, settings)


def _apply_selection(manager, peers, settings):
    peers.prepare_voice_for_switch(settings)
    ok, message = manager.switch(settings)
    print(_sanitize(message))
