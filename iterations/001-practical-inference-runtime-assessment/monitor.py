"""Monitor a single experiment-owned process; platform samplers are supplied by caller."""
import json
from threading import Event, Lock, Thread
from time import monotonic

from safety import Guard


class Monitor:
    def __init__(self, process, sample, terminate_owned, output, baseline_compressor, baseline_swapouts):
        self.process = process
        self.sample = sample
        self.terminate_owned = terminate_owned
        self.output = output
        self.guard = Guard(baseline_compressor, baseline_swapouts)
        self.stopped = Event()
        self.lock = Lock()
        self.reason = None
        self.thread = Thread(target=self._run, daemon=True)
        self.watchdog = Thread(target=self._watchdog, daemon=True)
        self.last_sample = monotonic()
        self.first_sample = Event()

    def start(self):
        self.last_sample = monotonic()
        self.thread.start()
        self.watchdog.start()

    def _run(self):
        while not self.stopped.is_set():
            started = monotonic()
            try:
                if self.process.poll() is not None:
                    self._stop("runtime exited")
                    return
                row = self.sample(self.process.pid)
                row["monotonic"] = monotonic()
                with self.output.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row) + "\n")
                    f.flush()
                reason = self.guard.sample(row)
                if reason:
                    self._stop(reason)
                    return
                self.last_sample = monotonic()
                self.first_sample.set()
                if monotonic() - started >= 1:
                    self._stop("safety sampling exceeded one second")
                    return
            except Exception as exc:
                self._stop(f"safety monitoring failed: {exc}")
                return
            self.stopped.wait(max(0, 1 - (monotonic() - started)))

    def _watchdog(self):
        while not self.stopped.wait(0.1):
            if monotonic() - self.last_sample > 2:
                self._stop("safety sample deadline exceeded")
                return

    def _stop(self, reason):
        with self.lock:
            if self.reason is not None or self.stopped.is_set():
                return
            self.reason = reason
            self.stopped.set()
        self.terminate_owned(self.process)

    def check(self):
        if self.reason:
            raise RuntimeError(self.reason)
        if self.process.poll() is not None:
            raise RuntimeError("runtime exited")
        if not self.thread.is_alive() or not self.watchdog.is_alive():
            raise RuntimeError("safety monitor is not running")
        if not self.first_sample.is_set():
            raise RuntimeError("first safety sample pending")

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=3)
        self.watchdog.join(timeout=3)
        if self.thread.is_alive() or self.watchdog.is_alive():
            self.terminate_owned(self.process)
            raise RuntimeError("safety monitor did not stop")
