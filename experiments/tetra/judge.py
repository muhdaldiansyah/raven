import re
import subprocess
import sys
import time
from pathlib import Path


def test_code(code):
    with subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            str(Path(__file__).with_name("isolated.py").resolve()),
        ],
        env={},
        cwd="/",
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as p:
        if p.stdout.readline() != b"locked\n":
            raise RuntimeError("sandbox unavailable")
        p.stdin.write(code.encode())
        p.stdin.close()
        deadline = time.monotonic() + 4
        while p.poll() is None:
            rss = subprocess.run(
                ["ps", "-o", "rss=", "-p", str(p.pid)], capture_output=True
            ).stdout.strip()
            if rss and int(rss) > 192 * 1024:
                p.kill()
                return "memory"
            if time.monotonic() > deadline:
                p.kill()
                return "timeout"
            time.sleep(0.01)
        out = p.stdout.read()

        if p.returncode < 0:
            return "timeout" if p.returncode in (-9, -24) else "signal"
        if p.returncode == 2:
            return "syntax"
        return "pass" if p.returncode == 0 and out.endswith(b"passed\n") else "failed"


def judge(problem, text):
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    cleaned = re.sub(r"^```python\s*\n?", "", cleaned)
    body = re.sub(r"\n?```\s*$", "", cleaned).strip()

    def check(b):
        return test_code(
            problem["prompt"]
            + b
            + "\n"
            + problem["test"]
            + "\ncheck("
            + problem["entry_point"]
            + ")"
        )

    strict = check(body)
    repaired = strict
    if strict == "syntax" and body:
        # Restore a four-space first line, or indent a fully dedented body.
        lines = body.splitlines()
        if any(l and not l[0].isspace() for l in lines[1:]):
            body = "\n".join("    " + l for l in lines)
        else:
            body = "    " + body
        repaired = check(body)
    return strict, repaired
