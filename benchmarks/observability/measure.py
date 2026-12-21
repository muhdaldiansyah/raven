"""Synthetic warm turns using the normal V3 foreground harness. Results stay local."""
import json
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import time

from benchmarks.task_recovery_v3 import live

CASES = [
    "chat\ten\tAnswer only OK.\tOK",
    "chat\tid\tBalas hanya kata hijau.\thijau",
    "chat\ten\tReturn only the last word of 'red blue green'.\tgreen",
    "math\ten\tCompute 42 + 18. Integer only.\t60",
    "chat\ten\tName the capital of France. One word.\tParis",
    "file\ten\tRead note.txt and return only its code.\tKITE",
]


def run(manager, arm, dest):
    monitor = None
    if arm != "baseline":
        from raven import telemetry
        if arm != "off":
            telemetry.start("trace" if arm == "trace" else "metadata")
            cmd = [sys.executable, str(Path(__file__).resolve().parents[2]/"run.py"), "monitor", "--session", telemetry.current.session]
            with (dest/f"{arm}.log").open("x") as log:
                monitor = subprocess.Popen(cmd + {"verbose": ["--verbose"], "trace": ["--trace"],
                                                  "record": ["--record"]}.get(arm, []),
                                           stdout=log, stderr=subprocess.STDOUT)
            for _ in range(100):
                if telemetry.current.connected:
                    break
                time.sleep(.03)
            assert telemetry.current.connected
    rows = []
    start = time.process_time()
    for i, case in enumerate(CASES * 5, 1):
        with tempfile.TemporaryDirectory() as tmp:
            rows.append(live.measure(manager, Path(tmp), "history", i+100, case))
    cpu = time.process_time()-start
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if monitor:
        time.sleep(.15)
        print(arm, telemetry.current.session, telemetry.current.drops, telemetry.current.high,
              subprocess.getoutput(f"ps -o rss=,time= -p {monitor.pid}"), flush=True)
        telemetry.stop()
        monitor.wait(5)
    with (dest/f"{arm}.json").open("x") as f:
        json.dump(dict(cpu=cpu, rss=rss, runtime=str(manager.identity), rows=rows), f)


if __name__ == "__main__":
    with live.managed_models(session=live.ConversationSession(), max_tokens=live.LIMIT) as manager:
        manager.confirm_idle()
        with tempfile.TemporaryDirectory() as tmp:
            live.measure(manager, Path(tmp), "history", 0, CASES[0])
        for mode in sys.argv[2:]:
            run(manager, mode, Path(sys.argv[1]))
