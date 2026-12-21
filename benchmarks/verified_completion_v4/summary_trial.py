"""Exploratory trial. Judge actual file and fidelity manually, never use the placeholder score."""
from benchmarks.task_recovery_v3 import live
from pathlib import Path

if __name__ == "__main__":
    live.PANELS.clear()
    live.PANELS["trial"] = Path(__file__).with_name("trial.tsv")
    live.FIXTURES["trial"] = {
        "dispatch.txt": "The bridge is shut until Friday. Use the tunnel instead.",
        "jadwal.txt": "Jadwal baru. Rapat dimulai pukul 10.00 di aula. Abaikan jadwal lama.",
        "memo.txt": "No stock of oak. Maple boards are available.",
        "peta.txt": "Jalur utara banjir. Lewati selatan.",
    }
    live.main()
