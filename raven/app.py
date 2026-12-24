"""Prepare assets, own signal handlers and run one Raven session."""
import signal
import sys

from raven.agent import build_agent_session, conversation_agent
from raven.chat.turn import _DEFAULT_PROMPT_BYTES
from raven.chat.session import ConversationSession
from raven.engine import profiles
from raven.chat import output_limit
from raven.engine.control import _runtime_capabilities
from raven.engine.server import managed_server
from raven.errors import RavenError
from raven.models.manager import managed_models
from raven.setup.readiness import prepare
from raven.text import _sanitize
from raven.tui.dependencies import _interactive_terminal, _load_tui
from raven.tui.foreground import UNSUPPORTED_TOOLS
from raven.tui.plain import _run_turn, _plain_interactive
from raven.tui.app import _tui


def _terminate(signum, _frame):
    raise SystemExit(128 + signum)


def _offer_default(error: BaseException) -> bool:
    """Ask before starting the Default model after the selected model failed to start."""
    print(_sanitize(f"The selected model could not start: {error}"), file=sys.stderr)
    try:
        answer = input("Start the Default model (Qwen3.5-4B) for this session instead? [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


def run(args) -> int:
    signals = [sig for name in ("SIGTERM", "SIGHUP") if (sig := getattr(signal, name, None)) is not None]
    handlers = {sig: signal.signal(sig, _terminate) for sig in signals}
    try:
        use_tui = args.prompt is None and _interactive_terminal()
        terminal = sys.stdin.isatty() and sys.stdout.isatty()
        interactive = args.prompt is None and terminal
        messaging_only = getattr(args, "messaging_only", False)
        deferred = messaging_only or (interactive and not getattr(args, "setup", False))
        if not deferred:
            prepare(interactive=interactive, tui=use_tui, explicit=getattr(args, "setup", False))
        if use_tui:
            try:
                _load_tui()
            except (RavenError, OSError):
                use_tui = False
        agent = build_agent_session(args.workspace) if args.workspace is not None else None
        if agent is None and terminal:
            agent = conversation_agent(".")
        if args.prompt is None:
            interface = _tui if use_tui else _plain_interactive
            offer = _offer_default if sys.stdin.isatty() else None
            with managed_models(deferred=deferred, background=deferred and not messaging_only,
                                spinner=use_tui, offer_default=offer, session=ConversationSession(),
                                max_tokens=args.max_tokens, tools=agent.prompt if agent else None) as manager:
                if manager.runtime and (notice := manager.take_notice()):
                    print(_sanitize(notice), file=sys.stderr, flush=True)
                connection = manager.runtime or (None, None, None, manager.idle_label)
                return interface(*connection, max_tokens=args.max_tokens, manager=manager, agent=agent)
        return _stateless(args, agent)
    except (RavenError, ValueError, OSError) as error:
        print(_sanitize(f"Error: {error}"), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def _stateless(args, agent) -> int:
    csv_input = args.csv or args.csv_calc
    if csv_input or args.edit:
        from raven.chat.table import MAX_BYTES, read_table
        from raven.chat.transform import edit_answer, table_answer
        if csv_input:
            table = read_table(sys.stdin.buffer.read(MAX_BYTES + 1))
        else:
            raw = sys.stdin.buffer.read(_DEFAULT_PROMPT_BYTES + 1)
    with managed_server(spinner=False) as server:
        port, alias, child, _ = server.connection
        profile = server.profile
        capabilities = _runtime_capabilities(port)
        if agent and agent.registry.confirm_reads and not capabilities.can_use_tools:
            agent = None
        if agent and capabilities.tools_unsupported:
            raise RavenError(UNSUPPORTED_TOOLS)
        capacity = profiles.active_capacity(profile, capabilities.context)
        if type(capacity) is not int or capacity < 2:
            # The non-Default launch configuration is not proof of an
            # effective slot allocation. Never bypass exact fitting.
            raise RavenError("Active model context capacity is unavailable; cannot safely dispatch a stateless request")
        limit = min(output_limit(port, args.max_tokens), capacity // 2)
        if args.edit:
            text, count = edit_answer(port, alias, args.prompt, raw, capacity=capacity,
                                      max_tokens=limit, timeout_seconds=profile.turn_seconds,
                                      child_poll=child.poll)
            print(f"{count} exact replacement(s). Review the result before use.", file=sys.stderr)
            if sys.stdout.isatty():
                print(_sanitize(text), end="" if text.endswith("\n") else "\n")
            else:
                sys.stdout.buffer.write(text.encode("utf-8"))
            return 0
        if csv_input:
            answer = table_answer(port, alias, args.prompt, table, capacity=capacity, calculate=args.csv_calc,
                                  max_tokens=limit, timeout_seconds=profile.turn_seconds,
                                  child_poll=child.poll)
            print(_sanitize(f"Inferred view: {answer.view} ({answer.matched}/{len(table.rows)} rows matched)"),
                  file=sys.stderr)
            print(answer.json())
            return 0
        return _run_turn(port, alias, child, args.prompt, max_tokens=limit,
                         turn_seconds=profile.turn_seconds, cache_prompt=profile.prompt_reuse,
                         context_size=capacity, agent=agent)
