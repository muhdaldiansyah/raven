"""Exploratory trial. Judge actual file and fidelity manually, never use the placeholder score."""
from benchmarks.task_recovery_v3 import live
from pathlib import Path
from time import monotonic
import sys

from benchmarks.task_recovery_v3.controlled import say, tool


def inject():
    original = live._stream_completion
    measure = live.measure

    def trial(manager, folder, panel, index, task):
        source = task.split("\t")[2].split()[1]
        injected = iter((tool("read_file", path=source), say("Done.")))
        times = []

        def stream(*args, **kwargs):
            proposal = next(injected, None)
            if proposal:
                return proposal
            times.append(monotonic())
            return original(*args, **kwargs)

        live._stream_completion = stream
        row = measure(manager, folder, panel, index, task)
        row.update(real_calls=len(times), recovery_seconds=monotonic()-times[0] if times else None)
        return row

    live.measure = trial


if __name__ == "__main__":
    live.PANELS.clear()
    live.PANELS["trial"] = Path(__file__).with_name("trial.tsv")
    live.FIXTURES["trial"] = {
        "dispatch.txt": "The bridge is shut until Friday. Use the tunnel instead.",
        "jadwal.txt": "Jadwal baru. Rapat dimulai pukul 10.00 di aula. Abaikan jadwal lama.",
        "memo.txt": "No stock of oak. Maple boards are available.",
        "peta.txt": "Jalur utara banjir. Lewati selatan.",
    }
    if "--inject" in sys.argv:
        sys.argv.remove("--inject")
        inject()
    live.main()
