"""Plain terminal chat and noninteractive single-prompt output."""
from collections.abc import Callable
import re
import subprocess
import sys
import time

from raven.chat.session import CONTEXT_SIZE, ConversationSession
from raven.chat.turn import stream_chat, _DEFAULT_MAX_TOKENS
from raven.engine.control import _confirm_idle
from raven.errors import RavenError
from raven.models.manager import ModelManager
from raven.models import performance
from raven.models.acquisition import acquire_recommendation
from raven.models.registry import ModelSettings, _REASONING_MODES, list_models
from raven.text import _sanitize
from raven.tools.evidence import _format_sources
from .render import _format_footer
from .catalog import (CATEGORIES, RECOMMENDATIONS, browse, local_choices, candidate_label, unavailable,
                      incomplete, EMPTY)


def _run_turn(port: int, alias: str, child: subprocess.Popen, prompt: str, *,
              interactive: bool = False, max_tokens: int = _DEFAULT_MAX_TOKENS,
              tools_enabled: bool = True, session: ConversationSession | None = None,
              settings: ModelSettings | None = None, turn_seconds: float | None = None,
              cache_prompt: bool = False, tool_guidance: str = "",
              confirm_idle: Callable[[], None] | None = None,
              runtime=None, request_fields: dict | None = None) -> int:
    context = session.begin() if session is not None else None
    terminal = sys.stdout.isatty()
    streamed, last, showed_search = False, "", False

    def show_search(info: str) -> None:
        nonlocal showed_search
        clean = _sanitize(info)
        if not clean:
            return
        if not showed_search and interactive:
            print()
        showed_search = True
        print(clean, flush=True)
        if not info.endswith("..."):
            print(flush=True)

    def show(fragment: str) -> None:
        nonlocal streamed, last
        clean = _sanitize(fragment)
        if not clean:
            return
        if not streamed and interactive and not showed_search:
            print()
        streamed, last = True, clean[-1]
        print(clean, end="", flush=True)

    started = time.monotonic()
    try:
        reply = stream_chat(
            port, alias, prompt,
            max_tokens=max_tokens,
            on_text=show if terminal else None,
            on_search_info=show_search if terminal else None,
            child_poll=child.poll,
            tools_enabled=tools_enabled, context=context, cache_prompt=cache_prompt, tool_guidance=tool_guidance,
            runtime=runtime, request_fields=request_fields,
            **({"timeout_seconds": turn_seconds} if turn_seconds else {}),
        )
    except (KeyboardInterrupt, RavenError) as exc:
        if session is not None and context is not None:
            session.discard(context)
        if last and last != "\n":
            print(flush=True)
        if streamed:
            print("[Incomplete response]", file=sys.stderr, flush=True)
        if isinstance(exc, KeyboardInterrupt):
            print("Cancelled.", file=sys.stderr, flush=True)
            if interactive:
                (confirm_idle or (lambda: _confirm_idle(port, child)))()
            return 130
        print(_sanitize(f"Error: {exc}"), file=sys.stderr, flush=True)
        if interactive and "timed out" in str(exc):
            (confirm_idle or (lambda: _confirm_idle(port, child)))()
        return 1

    if session is not None and context is not None:
        session.commit(context, prompt, reply.history_text, finish=reply.finish,
                       evidence=reply.evidence, usage=reply.context_usage)
    if interactive and settings is not None:
        performance.record(settings, reply, runtime=runtime.id if runtime is not None else None)
    elapsed = time.monotonic() - started
    sources_block = _format_sources(reply.sources)
    if terminal:
        if last and last != "\n":
            print(flush=True)
        if sources_block:
            print(f"\n{_sanitize(sources_block)}", flush=True)
    else:
        output = _sanitize(reply.text)
        if sources_block:
            output = output.rstrip("\n") + "\n\n" + _sanitize(sources_block)
        sys.stdout.write(output if output.endswith("\n") else output + "\n")
        sys.stdout.flush()

    for note in reply.notes:
        print(note, file=sys.stderr, flush=True)
    status = 0
    if reply.finish == "length":
        print("[Truncated response] Output token limit reached.", file=sys.stderr, flush=True)
        status = 1
    if terminal or interactive:
        print(f"\n{_format_footer(elapsed, reply)}\n")
    return status


def _plain_interactive(port: int, alias: str, child: subprocess.Popen, label: str, *,
                 max_tokens: int = _DEFAULT_MAX_TOKENS, manager: ModelManager | None = None) -> int:
    session = ConversationSession()
    if manager is not None and manager.capabilities.context:
        session.context_size = manager.capabilities.context
    print(
        f"Raven ({_sanitize(label)})\n"
        f"Local inference via {manager.adapter.name if manager is not None else 'llama.cpp'}; web search sends only search queries externally.\n"
        "Type /help for commands.\n"
    )
    while True:
        try:
            prompt = input("> ")
        except EOFError:
            return 0
        command = prompt.strip().casefold()
        if command in ("/quit", "/exit"):
            return 0
        if command == "/help":
            print("/model selects a local model and reasoning mode. /runtime selects its inference runtime. /reset starts a new conversation. "
                  "/status shows context. /quit or /exit closes Raven.\nCtrl-C cancels a response or exits at the prompt.\n")
            continue
        if command == "/reset":
            session.reset()
            if manager is not None:
                manager.warm()
            print("Conversation reset.")
            continue
        if command == "/status":
            print(session.status())
            if manager is not None:
                print(performance.summary(manager.settings, runtime=manager.adapter.id))
            continue
        if command == "/runtime" and manager is not None:
            try:
                from raven.engine.host import detect
                from raven.models import runtime_policy
                from raven.models.registry import display_name
                options = runtime_policy.options(manager.settings.model, manager.settings.reasoning)
                print(_sanitize(f"{detect().summary()}\nModel: {display_name(manager.settings.model)}"))
                for i, o in enumerate(options, 1):
                    tags = (["Recommended"] if o.recommended else []) + \
                        (["Active"] if o.runtime is manager.adapter else [o.state])
                    note = f" ({o.reason})" if o.reason else ""
                    print(_sanitize(f"{i}. {o.runtime.name} {o.runtime.version}  {' · '.join(tags)}{note}"))
                choice = input("Select number (empty cancels): ").strip()
                if not re.fullmatch(r"[0-9]", choice) or not 1 <= int(choice) <= len(options):
                    continue
                option = options[int(choice) - 1]
                if option.selectable and option.need.download_bytes:
                    print(f"Download {option.need.download_bytes / 1e9:.2f} GB (pinned, SHA-256 verified).")
                    if input("Download and activate? Type yes: ").strip().lower() != "yes":
                        continue
                ok, message = manager.activate_runtime(option.runtime.id, progress=print)
                print(_sanitize(message))
                if manager.runtime is None:
                    return 1
                port, alias, child, label = manager.runtime
                session.last_usage = None
                session.context_size = manager.capabilities.context or CONTEXT_SIZE
            except (EOFError, KeyboardInterrupt):
                return 0
            continue
        if command in ("/model", "/models") and manager is not None:
            try:
                for i, category in enumerate(CATEGORIES, 1):
                    print(f'{i}. {category}')
                category = input('Select category (empty cancels): ').strip()
                if category not in tuple(str(i) for i in range(1, len(CATEGORIES) + 1)):
                    continue
                category = CATEGORIES[int(category)-1]
                if category in RECOMMENDATIONS:
                    browser = browse(category)
                    if not browser.rows:
                        print(EMPTY)
                        continue
                    print('Cached estimates; runtime verification required.')
                    shown = browser.visible
                    for i, rec in enumerate(shown, 1):
                        print(f"{i}. {_sanitize(candidate_label(rec))}")
                    if browser.has_more and input('Show more? [y/N]: ').strip().lower() == 'y':
                        shown = browser.rows
                        for i, rec in enumerate(shown[3:], 4):
                            print(f"{i}. {_sanitize(candidate_label(rec))}")
                    choice = input("Select number (empty cancels): ").strip()
                    if not re.fullmatch(r"[0-9]{1,2}", choice) or not 1 <= int(choice) <= len(shown):
                        continue
                    rec = shown[int(choice)-1]
                    row = rec.candidate
                    print(_sanitize(f'Source: huggingface.co/{row["artifact_repo_id"]}/{row["artifact_filename"]}'))
                    print(f'Expected size: {row["file_size_bytes"]:,} bytes')
                    if input("Download, verify and activate? Type yes: ").strip().lower() != "yes":
                        continue
                    try:
                        path = acquire_recommendation(rec, confirmed=True, progress=print)
                        ok, message = manager.switch(ModelSettings(path.name, "off"))
                        print(_sanitize(message))
                    except KeyboardInterrupt:
                        print("Model acquisition cancelled.")
                    except (OSError, ValueError, RuntimeError) as error:
                        print(_sanitize(str(error)))
                    if manager.runtime is None:
                        return 1
                    port, alias, child, label = manager.runtime
                    session.last_usage = None
                    session.context_size = manager.capabilities.context or CONTEXT_SIZE
                    continue
                choices = local_choices(category)
                if not choices:
                    print(_sanitize(unavailable(category)))
                    continue
                if category == "Custom":
                    for item in incomplete():
                        print(_sanitize(f"Not loadable, incomplete: {item}"))
                for i, model in enumerate(choices, 1):
                    print(f"{i}. {_sanitize(model.name)}" + (" (current)" if model.name == manager.settings.model else ""))
                choice = input("Select number (empty cancels): ").strip()
                if not re.fullmatch(r"[0-9]{1,6}", choice) or not 1 <= int(choice) <= len(choices):
                    continue
                mode = input("Reasoning [off/auto/on, empty = current]: ").strip().lower() or manager.settings.reasoning
                if mode not in _REASONING_MODES:
                    print("Invalid reasoning mode.")
                    continue
                ok, message = manager.switch(ModelSettings(choices[int(choice)-1].name, mode))
                print(_sanitize(message))
                port, alias, child, label = manager.runtime
                session.last_usage = None
                session.context_size = manager.capabilities.context or CONTEXT_SIZE
            except (EOFError, KeyboardInterrupt):
                return 0
            continue
        if not command:
            continue
        _run_turn(port, alias, child, prompt, interactive=True, max_tokens=max_tokens,
                  tools_enabled=manager is None or manager.capabilities.tools is not False, session=session,
                  settings=manager.settings if manager is not None else None,
                  turn_seconds=manager.profile.turn_seconds if manager is not None else None,
                  cache_prompt=manager is not None and manager.profile.prompt_reuse,
                  tool_guidance=manager.profile.tool_guidance if manager is not None else "",
                  confirm_idle=manager.confirm_idle if manager is not None else None,
                  runtime=manager.adapter if manager is not None else None,
                  request_fields=manager.request_fields if manager is not None else None)
        if child.poll() is not None:
            return 1
