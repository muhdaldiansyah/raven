"""Raven CLI entry point and managed application lifecycle."""
import argparse
import signal
import sys

from raven.chat.turn import _DEFAULT_MAX_TOKENS, _MAX_TOKENS_LIMIT
from raven.engine.llama import LLAMA
from raven.models.registry import _load_model_settings
from raven.models import runtime_policy
from raven.engine.server import managed_server
from raven.errors import RavenError
from raven.models.manager import managed_models
from raven.text import _sanitize
from raven.tui.dependencies import _interactive_terminal, _load_tui
from raven.tui.plain import _run_turn, _plain_interactive
from raven.tui.app import _tui


def _terminate(signum, _frame):
    raise SystemExit(128 + signum)


def _offer_fast(error: BaseException) -> bool:
    """Ask before starting the Fast model after the selected model failed to start."""
    print(_sanitize(f"The selected model could not start: {error}"), file=sys.stderr)
    try:
        answer = input("Start the Fast model (Qwen3.5-4B) for this session instead? [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 12):
        print("Error: Raven requires Python 3.12 or later.", file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(prog="run.py", description="Minimal local terminal AI chat")
    parser.add_argument("prompt", nargs="?", help="send one prompt or omit it for interactive chat")
    parser.add_argument(
        "--max-tokens", type=int, default=_DEFAULT_MAX_TOKENS, metavar="N",
        help=f"maximum output tokens (1-{_MAX_TOKENS_LIMIT}, default {_DEFAULT_MAX_TOKENS})",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.max_tokens <= _MAX_TOKENS_LIMIT:
        parser.error(f"--max-tokens must be between 1 and {_MAX_TOKENS_LIMIT}")

    signals = [sig for name in ("SIGTERM", "SIGHUP") if (sig := getattr(signal, name, None)) is not None]
    handlers = {sig: signal.signal(sig, _terminate) for sig in signals}
    try:
        use_tui = args.prompt is None and _interactive_terminal()
        if use_tui:
            _load_tui()
        if args.prompt is None:
            interface = _tui if use_tui else _plain_interactive
            offer = _offer_fast if sys.stdin.isatty() else None
            with managed_models(spinner=use_tui, offer_fast=offer) as manager:
                if manager.notice:
                    print(_sanitize(manager.notice), file=sys.stderr)
                return interface(*manager.runtime, max_tokens=args.max_tokens, manager=manager)
        settings = _load_model_settings()
        runtime, note = (runtime_policy.select(settings.model, settings.reasoning)
                         if settings is not None else (LLAMA, ""))
        if note:
            print(_sanitize(note), file=sys.stderr)
        with managed_server(spinner=use_tui, runtime=runtime) as (port, alias, child, label):
            caps = runtime.capabilities(port)
            limit = min(args.max_tokens, (caps.context or args.max_tokens * 2) // 2)
            profile = runtime.profile(settings)
            return _run_turn(port, alias, child, args.prompt, max_tokens=limit,
                             tools_enabled=caps.tools is not False,
                             turn_seconds=profile.turn_seconds, cache_prompt=profile.prompt_reuse,
                             tool_guidance=profile.tool_guidance, runtime=runtime,
                             request_fields=runtime.request_fields(settings.reasoning if settings else "off"))
    except (RavenError, OSError) as error:
        print(_sanitize(f"Error: {error}"), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
