"""Slash commands and platform clipboard integration."""
import os
import shutil
import subprocess
import sys

from raven.peers.console import COMMANDS as PEER_COMMANDS


_SLASH_COMMANDS: tuple[tuple[str, str], ...] = (
    ("/help", "Show commands and keyboard shortcuts"),
    ("/clear", "Clear screen (keep conversation)"),
    ("/reset", "Start a new conversation"),
    ("/copy", "Copy the last response to clipboard"),
    ("/memory", "Type ‘open my memory’ then ‘Raven, ’ for personal requests"),
    ("/plan", "Draft a checklist from a short goal"),
    ("/tasks", "Plan tasks and set initiative after /memory on"),
    ("/model", "Select local model, runtime and mode"),
    ("/runtime", "Switch Qwen3.5-4B between Kapitsa and llama.cpp"),
    ("/status", "Show active model, limits, and session stats"),
    ("/debug", "Local Tarsier monitor: on, off, status, trace on/off, neural on/off"),
    ("/workspace", "Grant standing reads: /workspace DIR, or revoke: /workspace off"),
    ("/web", "Public lookup or /web auto for up to three searches"),
    ("/voice", "Speak and hear replies, on or off (Apple Silicon)"),
    ("/listen", "Keep talking: Raven answers aloud, then listens again"),
    ("/duplex", "Talk at any time, also over Raven's answer (barge-in)"),
    ("/recipe", "Rerun a verified answer: /recipe save NAME, /recipe NAME VALUES"),
    *PEER_COMMANDS,
    ("/exit", "Close Raven"),
)

WEB_USAGE = ("Use /web auto QUESTION for up to three searches with one approval, /web QUESTION for one search, /web pypi:PACKAGE or "
             "/web github:OWNER/REPO for a release. Results stay out of chat history.")


def _matching_slash_commands(text: str) -> list[tuple[str, str]]:
    if not text.startswith("/") or "\n" in text or " " in text:
        return []
    needle = text.casefold()
    return [(cmd, desc) for cmd, desc in _SLASH_COMMANDS if cmd.startswith(needle)]


def _copy_to_clipboard(text: str) -> tuple[bool, str]:
    if not text:
        return False, "No response to copy yet."
    candidates: list[list[str]] = []
    if sys.platform == "darwin":
        candidates.append(["pbcopy"])
    elif os.name == "nt":
        candidates.append(["clip"])
    else:
        candidates.extend([
            ["wl-copy"],
            ["xclip", "-selection", "clipboard"],
            ["xsel", "--clipboard", "--input"],
        ])
    for cmd in candidates:
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        try:
            subprocess.run(
                [exe, *cmd[1:]],
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=2.0,
            )
            return True, f"Copied last response ({len(text)} chars) to clipboard."
        except (OSError, subprocess.SubprocessError):
            continue
    return False, "Clipboard copy unavailable on this system."
