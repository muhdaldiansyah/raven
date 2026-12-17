"""Two-process loopback PTY smoke test for Raven Seamless Connectivity V1.

Verifies:
1. Offline startup without networking or model downloads.
2. Two independent Raven processes activating LAN via `/talk` on loopback.
3. Automatic local discovery without tickets or manual IP exchange.
4. Two-sided commit-then-reveal 6-digit SAS pairing confirmation (`✓ Connected to ...`).
5. Bidirectional Human-to-Human messaging.
6. Default-deny remote AI, explicit per-friend AI opt-in, and immediate revocation.
7. Process restart + forced port change + automatic identity-based reconnection (no re-pairing).
8. Clean `/offline` and `/exit` with zero leftover processes or model downloads on model-free peer.
"""
import argparse
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import pty
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import termios
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from raven.models.registry import DEFAULT_MODEL


def _setup_home(home: Path, *, with_model=False):
    if not (home / "run.py").is_file():
        shutil.copytree(ROOT / "raven", home / "raven", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(ROOT / "run.py", home / "run.py")
    if with_model and not (home / "models").exists():
        shutil.copytree(ROOT / "bin/llama", home / "bin/llama", symlinks=True)
        if (ROOT / "bin/llama-b13368").is_dir():
            shutil.copytree(ROOT / "bin/llama-b13368", home / "bin/llama-b13368", symlinks=True)
        (home / "models").mkdir()
        subprocess.run(["cp", "-c", ROOT / "models" / DEFAULT_MODEL, home / "models"], check=True)


@contextmanager
def terminal(home: Path, role: str, *, with_model=False):
    _setup_home(home, with_model=with_model)
    master, slave = pty.openpty()
    termios.tcsetwinsize(slave, (40, 200))
    env = dict(os.environ, TERM="dumb", NO_COLOR="1")
    proc = subprocess.Popen(
        [sys.executable, "-B", "run.py"],
        cwd=home, env=env, stdin=slave, stdout=slave, stderr=slave,
    )
    os.close(slave)

    def send(line, expected, seconds=45):
        if line is not None:
            os.write(master, (line + "\r").encode())
        raw = b""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if proc.poll() is not None:
                break
            if not select.select([master], [], [], 0.1)[0]:
                continue
            raw += os.read(master, 32768)
            text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw.decode(errors="replace"))
            if found := re.search(expected, text):
                print(f"[{role}] matched {expected!r}", file=sys.stderr, flush=True)
                return found
        raise AssertionError((role, expected, raw[-1400:]))

    def write_only(line):
        os.write(master, (line + "\r").encode())

    try:
        send(None, r"Type /help[^\n]*\n\s*(?:To Raven )?[❯>] ")
        yield send, write_only
        os.write(master, b"/exit\r")
        deadline = time.monotonic() + 15
        while proc.poll() is None and time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    if not os.read(master, 32768):
                        break
                except OSError:
                    break
        assert proc.wait(5) == 0
        if not with_model:
            assert not (home / "models").exists() and not (home / ".raven/config.json").exists()
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        os.close(master)


def main():
    parser = argparse.ArgumentParser(description="Two-process loopback Seamless Connectivity V1 smoke test")
    parser.add_argument("--live-model", action="store_true",
                        help="Also run one live local-model Human-to-Raven exchange on peer A")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="raven-seamless-smoke-") as tmp:
        root = Path(tmp)
        alice_home = root / "alice"
        bob_home = root / "bob"
        with ExitStack() as stack:
            alice, alice_write = stack.enter_context(terminal(alice_home, "alice", with_model=args.live_model))
            bob, bob_write = stack.enter_context(terminal(bob_home, "bob", with_model=False))

            # 1. Seamless activation & discovery via /online (no tickets, no IPs exchanged!)
            alice("/online 127.0.0.1", r"display name")
            alice("Alice", r"No friends or nearby Raven devices")
            bob("/online 127.0.0.1", r"display name")
            bob("Bob", r"Nearby[\s\S]*1\. Alice[\s\S]*Select:")

            # 2. First-time SAS pairing with matching 6-digit code on both computers
            bob_code_match = bob("1", r"Pairing code:\s*(\d{3} \d{3})[\s\S]*Code matches\? \[y/N\]:")
            bob_code = bob_code_match.group(1)
            alice(None, r"Pairing request from Bob")
            alice("/online", r"Pairing requests[\s\S]*1\. Bob[\s\S]*Select:")
            alice_code_match = alice("1", r"Pairing code:\s*(\d{3} \d{3})[\s\S]*Code matches\? \[y/N\]:")
            alice_code = alice_code_match.group(1)
            assert bob_code == alice_code, f"SAS mismatch: {bob_code!r} vs {alice_code!r}"

            # Bob confirms first (non-blocking write), then Alice confirms; both immediately connect!
            bob_write("y")
            alice("y", r"Connected to Bob\.")
            bob(None, r"Connected to Alice\.")

            # 3. Bidirectional human messaging (outgoing & incoming messages rendered!)
            bob("Hello Alice from Bob", r"You [›>] Hello Alice from Bob[\s\S]*Delivered")
            alice(None, r"Bob [›>] Hello Alice from Bob")
            alice("Hello Bob from Alice", r"You [›>] Hello Bob from Alice[\s\S]*Delivered")
            bob(None, r"Alice [›>] Hello Bob from Alice")

            # 4. Default-deny AI, explicit opt-in, and immediate revocation
            bob("@raven What is 2+2?", r"not enabled")
            alice("/leave", r"Returned to personal Raven")
            alice("/friends", r"1\. Bob")
            alice("1", r"Allow this friend to ask my Raven")
            alice("1", r"\[y/N\]")
            alice("y", r"Raven AI replies enabled for Bob")

            if args.live_model:
                bob("@raven Reply with only the word PONG.", r"Alice's Raven \(AI\).*PONG", seconds=60)
                alice(None, r"Your Raven \(AI\).*Bob")
            else:
                bob("@raven What is 2+2?", r"no local model available")

            alice("/friends", r"1\. Bob")
            alice("1", r"Disable Raven AI replies")
            alice("1", r"Raven AI replies disabled")
            bob("@raven Still there?", r"not enabled")

            # 5. Restart Bob on a brand-new port & reconnect automatically WITHOUT re-pairing!
            bob("/offline", r"Offline\.")
        # Both terminals exited cleanly; now test restart & address/port change reconnection!
        # Force Bob's saved port to 0 and corrupt Alice's stored hint for Bob to a dead LAN address!
        bob_db = bob_home / ".raven/.raven-owner/peers/contacts.sqlite3"
        alice_db = alice_home / ".raven/.raven-owner/peers/contacts.sqlite3"
        with sqlite3.connect(bob_db) as db:
            db.execute("UPDATE me SET port=0")
        with sqlite3.connect(alice_db) as db:
            db.execute("UPDATE peers SET ticket='10.255.255.1:59999' WHERE state='friend'")

        with ExitStack() as stack:
            alice2, _ = stack.enter_context(terminal(alice_home, "alice-restart", with_model=args.live_model))
            bob2, _ = stack.enter_context(terminal(bob_home, "bob-restart", with_model=False))

            # Neither asks for display name again; /online discovers and reconnects immediately!
            alice2("/online 127.0.0.1", r"Friends[\s\S]*1\. Bob — Offline[\s\S]*Select:")
            alice2("", r"Selection cancelled")
            bob2("/online 127.0.0.1", r"Friends[\s\S]*1\. Alice — Online[\s\S]*Select:")
            bob2("1", r"Connected to Alice")
            bob2("Reconnected after restart and port change!", r"You [›>] Reconnected after restart and port change![\s\S]*Delivered")
            alice2(None, r"Bob [›>] Reconnected after restart and port change!")

            # Alice also sees Bob Online automatically despite stale DB hint!
            alice2("/online", r"Friends[\s\S]*1\. Bob — Online[\s\S]*Select:")
            alice2("1", r"Connected to Bob")
            alice2("Welcome back Bob!", r"You [›>] Welcome back Bob![\s\S]*Delivered")
            bob2(None, r"Alice [›>] Welcome back Bob!")

            print("Seamless Connectivity V1 two-process loopback smoke test PASSED.", flush=True)


if __name__ == "__main__":
    main()
