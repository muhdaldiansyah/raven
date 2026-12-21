"""Opt-in voice terminal. The explicitly selected local adapter owns audio only."""
import argparse
import importlib
import os
from pathlib import Path
import sys

from raven.chat import MAX_OUTPUT
from raven.text import _sanitize


def _approve(text: str) -> bool:
    print("Heard:", _sanitize(text))
    return input("Send to local chat and speak the answer aloud, possibly including "
                 "conversation details? [y/N] ").strip().casefold() in {"y", "yes"}


def _load(root: Path):
    # VoiceLab uses flat imports, including in spawned audio workers.
    names = ("main", "audio", "asr", "controller", "duplex", "llm", "policy", "tts")
    for name in names:
        path = root / (name + ".py")
        if not path.is_file():
            raise ValueError(f"Missing adapter file {path}")
        if name in sys.modules:
            raise RuntimeError(f"Module {name} is already loaded. Start a fresh voice session.")
    sys.path.insert(0, str(root))
    try:
        adapter = importlib.import_module("main")
        if not hasattr(adapter, "PushToTalk"):
            raise ValueError("Update VoiceLab to a revision with PushToTalk.")
        return adapter
    except BaseException:
        sys.path.remove(str(root))
        raise


def _loop(owner, adapter, assets: dict[str, str]) -> int:
    from llm import TurnRejected
    with adapter.PushToTalk(owner, assets) as voice:
        print("Enter to record once, type a message for a spoken reply, /reset or /quit.")
        while True:
            try:
                line = input("Voice > ").strip()
            except EOFError:
                return 0
            if line in ("/quit", "/exit"):
                return 0
            if line == "/reset":
                owner.reset()
                print("Conversation cleared.")
                continue
            if line.startswith("/"):
                print("Available commands: /reset, /quit")
                continue
            try:
                if line:
                    voice.turn += 1
                    outcome = adapter.run_turn(voice.chat, voice.voice, voice.turn, line,
                                               owner.max_tokens)["outcome"]
                else:
                    outcome = voice.listen_once(_approve)
            except TurnRejected as exc:
                print(_sanitize(str(exc)))
                continue
            if outcome != "completed":
                print("Voice turn:", outcome)
            if not voice.voice.active:
                return 1


def launch(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="run.py voice", description="Local push-to-talk (experimental)")
    parser.add_argument("--voicelab", default=os.environ.get("RAVEN_VOICELAB"),
                        help="trusted VoiceLab source directory (executes local Python code)")
    parser.add_argument("--assets", type=Path, help="audio model directory (default: VoiceLab/models)")
    parser.add_argument("--max-tokens", type=int, default=1024)
    args = parser.parse_args(argv)
    if not args.voicelab:
        parser.error("set --voicelab PATH or RAVEN_VOICELAB to a trusted checkout")
    if not 1 <= args.max_tokens <= MAX_OUTPUT:
        parser.error(f"--max-tokens must be between 1 and {MAX_OUTPUT}")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("voice review requires an interactive terminal")
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        parser.error("the current MLX speech recognizer requires Apple Silicon")
    root = Path(args.voicelab).expanduser().resolve()
    folder = (args.assets or root / "models").expanduser().resolve()
    assets = {"vad": str(folder / "silero_vad.onnx"),
              "asr": str(folder / "Qwen3-ASR-1.7B-8bit"),
              "tts": str(folder / "id_ID-news_tts-medium.onnx")}
    from raven.chat.session import ConversationSession
    from raven.models.manager import managed_models
    from raven.tui.foreground import InteractiveSession
    try:
        for path in (*assets.values(), assets["tts"] + ".json", assets["asr"] + "/config.json"):
            if not Path(path).exists():
                raise ValueError(f"Missing local voice asset: {path}")
        adapter = _load(root)
        try:
            with managed_models(session=ConversationSession(), max_tokens=args.max_tokens) as manager:
                print("Local model:", _sanitize(manager.settings.model))
                return _loop(InteractiveSession(manager, None, args.max_tokens), adapter, assets)
        finally:
            sys.path.remove(str(root))
    except (KeyboardInterrupt, EOFError):
        return 130
    except (ImportError, RuntimeError, OSError, ValueError) as exc:
        print(_sanitize(f"Voice unavailable: {exc}"), file=sys.stderr)
        return 1
