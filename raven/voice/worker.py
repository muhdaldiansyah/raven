"""Microphone, speech recognition and speech output in one disposable process.

Raven runs this file by path with the interpreter in .raven/voice-env, so it imports nothing from Raven.
Requests arrive on stdin and events leave on stdout, one JSON list per line. The process holds no
conversation and never sees the chat model. It exits as soon as stdin closes, however Raven ended.
"""
from collections import deque
import json
import math
import os
from pathlib import Path
import queue
import sys
import threading
import time

RATE = 16000
FRAME = 512
# In a synthetic speech sweep, 300 ms and below cut utterances at natural pauses.
SILENCE_FRAMES = math.ceil(0.4 * RATE / FRAME)
WAIT_FRAMES = math.ceil(10 * RATE / FRAME)
MAX_FRAMES = math.ceil(30 * RATE / FRAME)
TAIL_SECONDS = 0.2  # let the room go quiet before /listen opens the microphone again
MUTED = ("The microphone is muted or not allowed. Check System Settings > Privacy & Security > Microphone "
         "for your terminal app, then restart it.")
MAX_TOKENS = 448  # 30 s of speech stays well inside this


class Cancelled(Exception):
    pass


class Unusable(Exception):
    """This recording cannot become a message. The worker stays available."""


class Quiet(Unusable):
    """Nobody spoke. /listen keeps waiting without a word."""


class Silero:
    """Voice activity probability per frame, on the CPU."""

    def __init__(self, path):
        import numpy as np
        import onnxruntime as ort
        self.np = np
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self):
        self.state = self.np.zeros((2, 1, 128), dtype=self.np.float32)
        self.context = self.np.zeros((1, 64), dtype=self.np.float32)

    def probability(self, frame):
        x = self.np.concatenate((self.context, frame.reshape(1, FRAME)), axis=1)
        probability, self.state = self.session.run(None, {
            "input": x, "state": self.state, "sr": self.np.array(RATE, dtype=self.np.int64)})
        self.context = x[:, -64:].copy()
        return float(probability.item())


def endpoint(frames, vad) -> list:
    """The frames of the first utterance, with a short lead-in, once it is followed by silence."""
    vad.reset()
    before, captured = deque(maxlen=8), []
    onset = quiet = 0
    for index, frame in enumerate(frames):
        if index >= MAX_FRAMES:
            raise Unusable("The recording reached 30 seconds. Try a shorter message.")
        probability = vad.probability(frame)
        if captured:
            captured.append(frame)
            quiet = 0 if probability >= 0.35 else quiet + 1
            if quiet >= SILENCE_FRAMES:
                return captured
            continue
        before.append(frame)
        onset = onset + 1 if probability >= 0.5 else 0
        if onset >= 2:
            captured.extend(before)
        elif index >= WAIT_FRAMES:
            break
    raise Quiet("No speech was heard.")


class Microphone:
    def __enter__(self):
        import sounddevice as sd
        self.blocks = queue.Queue()
        self.overflow = self.signal = False
        self.stream = sd.InputStream(samplerate=RATE, blocksize=FRAME, channels=1, dtype="float32",
                                     latency="low", callback=self._callback)
        try:
            self.stream.start()
        except BaseException:
            self.stream.close()
            raise
        return self

    def _callback(self, data, _frames, _info, status):
        self.overflow |= bool(status.input_overflow)
        self.blocks.put(data[:, 0].copy())

    def frames(self, cancelled):
        while not cancelled():
            try:
                block = self.blocks.get(timeout=0.05)
            except queue.Empty:
                continue
            if self.overflow:
                raise Unusable("The microphone dropped audio. Try again.")
            self.signal = self.signal or bool(block.any())
            yield block
        raise Cancelled

    def __exit__(self, *_exc):
        try:
            self.stream.abort()
        finally:
            self.stream.close()


class Ring:
    """Speech waiting to be played. A device callback only copies from it, so inference cannot make it stutter."""

    def __init__(self, rate, dtype, cancelled):
        import numpy as np
        self.np, self.cancelled = np, cancelled
        self.ring = np.zeros(rate * 30, dtype=dtype)
        self.read = self.written = 0

    def start(self):
        """Called once audio is ready to be heard."""

    def fill(self, out) -> int:
        n = 0 if self.cancelled() else min(len(out), self.written - self.read)
        i = self.read % len(self.ring)
        k = min(n, len(self.ring) - i)
        out[:k] = self.ring[i:i + k]
        out[k:n] = self.ring[:n - k]
        out[n:] = 0
        self.read += n
        return n

    def add(self, data):
        while len(data):
            if self.cancelled():
                raise Cancelled
            n = min(len(data), len(self.ring) - (self.written - self.read))
            if not n:
                self.start()
                time.sleep(0.01)
                continue
            i = self.written % len(self.ring)
            k = min(n, len(self.ring) - i)
            self.ring[i:i + k] = data[:k]
            self.ring[:n - k] = data[k:n]
            self.written += n
            data = data[n:]
        self.start()

    def drain(self):
        while self.read < self.written:
            if self.cancelled():
                raise Cancelled
            time.sleep(0.01)


class Player(Ring):
    """Playback on its own output stream, for turn-taking."""

    def __init__(self, rate, cancelled):
        import sounddevice as sd
        super().__init__(rate, "int16", cancelled)
        self.started = False
        self.stream = sd.OutputStream(samplerate=rate, channels=1, dtype="int16", latency="low",
                                      callback=lambda out, _frames, _info, _status: self.fill(out[:, 0]))

    def start(self):
        if not self.started:
            self.stream.start()
            self.started = True

    def push(self, pcm):
        self.add(self.np.frombuffer(pcm, dtype=self.np.int16))

    def close(self, abort=False):
        try:
            if self.started:
                (self.stream.abort if abort else self.stream.stop)()  # stop() plays what the device holds
        finally:
            self.stream.close()


class Models:
    def __init__(self, folder):
        import numpy as np
        from mlx_audio.stt import load
        from piper import PiperVoice
        self.np = np
        self.vad = Silero(folder / "silero_vad.onnx")
        self.asr = load(str(folder / "Qwen3-ASR-1.7B-8bit"))
        self.tts = PiperVoice.load(str(folder / "id_ID-news_tts-medium.onnx"), use_cuda=False)
        self.rate = self.tts.config.sample_rate
        # First calls compile. Do it before the first turn.
        self.asr.generate(np.zeros(RATE // 2, dtype=np.float32), max_tokens=MAX_TOKENS)
        list(self.synthesize("Halo."))

    def hear(self, cancelled) -> str:
        with Microphone() as microphone:
            try:
                frames = endpoint(microphone.frames(cancelled), self.vad)
            except Unusable:
                if not microphone.signal:  # macOS delivers zeros when the terminal has no permission
                    raise RuntimeError(MUTED) from None
                raise
        return self.transcribe(self.np.concatenate(frames))

    def transcribe(self, samples) -> str:
        result = self.asr.generate(samples, max_tokens=MAX_TOKENS)
        if (result.generation_tokens or 0) >= MAX_TOKENS:
            raise Unusable("The transcript was cut off. Try a shorter message.")
        if not result.text.strip():
            raise Quiet("No words were recognized.")
        return result.text.strip()

    def synthesize(self, text):
        for chunk in self.tts.synthesize(text):
            yield chunk.audio_int16_bytes


class Worker:
    """One request at a time, in order. A stop takes effect at once and is confirmed in order."""

    def __init__(self, models, emit, player=Player):
        self.models, self.emit, self.new_player = models, emit, player
        self.jobs = queue.Queue()
        self.stopped = 0  # every turn up to this one is cancelled
        self.player = None
        self.line = None  # the open microphone, in duplex.py only

    def receive(self, lines):
        for line in lines:
            kind, turn, text = json.loads(line)
            if kind == "release":
                self.line.release(turn)
                continue
            if kind == "forget":
                self.line.forget()
                continue
            if kind == "stop":
                self.stopped = max(self.stopped, turn)
            self.jobs.put((kind, turn, text))

    def close_player(self, abort=False):
        player, self.player = self.player, None
        if player:
            player.close(abort)

    def handle(self, kind, turn, text):
        if kind == "stop":
            self.close_player(abort=True)
            self.emit("stopped", turn, "")
            return
        cancelled = lambda: self.stopped >= turn  # noqa: E731
        if cancelled():
            return
        try:
            if kind == "listen":
                heard = self.models.hear(cancelled)
                if not cancelled():
                    self.emit("heard", turn, heard)
            elif kind == "say":
                for pcm in self.models.synthesize(text):
                    if cancelled():
                        return
                    self.player = self.player or self.new_player(self.models.rate, cancelled)
                    self.player.push(pcm)
            elif kind == "finish":
                if self.player:
                    self.player.drain()
                self.close_player()
                time.sleep(TAIL_SECONDS)
                self.emit("played", turn, "")
        except Unusable as error:
            self.emit("quiet" if isinstance(error, Quiet) else "unusable", turn, str(error))
        except Cancelled:
            pass  # the stop request that caused it follows


def serve(run) -> int:
    """Load the models, then hand over to one way of conversing. It ends with this process."""
    # Libraries may print. Keep stdout for events only.
    events = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    writing = threading.Lock()

    def emit(kind, turn, value):
        with writing:
            events.write(json.dumps([kind, turn, value]) + "\n")
            events.flush()

    try:
        worker = Worker(None, emit)

        def receive():
            worker.receive(sys.stdin)
            os._exit(0)  # Raven is gone or done. The system releases the audio devices.

        threading.Thread(target=receive, daemon=True).start()  # before loading, which can take long
        worker.models = Models(Path(sys.argv[1]))
        run(worker)
    except Exception as error:
        emit("failed", 0, str(error) or type(error).__name__)
    return 1


def take_turns(worker) -> None:
    worker.emit("ready", 0, "")
    while True:
        worker.handle(*worker.jobs.get())


if __name__ == "__main__":
    sys.exit(serve(take_turns))
