"""Full-duplex voice: the microphone stays open while Raven speaks, so a person can talk over it (barge-in).

Runs by path in the voice environment like worker.py, and speaks the same protocol with one addition. When
somebody starts to talk, playback pauses at once and stays paused until Raven has read the words and answers
with "release". An echo canceller removes Raven's own voice from the microphone. Audio stays in memory.
"""
from collections import deque
from math import gcd
import os
from pathlib import Path
import queue
import sys
import threading

sys.path.append(str(Path(__file__).parent))  # started with -I, which leaves out this folder
import worker as base  # noqa: E402

RATES = (48000, 32000, 16000)  # the canceller works on whole 10 ms blocks of these
ECHO_BLOCKS = 30  # the room keeps ringing for a moment after the last sound
TRAINING_BLOCKS = 200  # the canceller needs about two seconds of sound to learn the room, once per session
SILENT_MICROPHONE_BLOCKS = 500
LONGEST_SPEECH_PAUSE = 10 * base.RATE // base.FRAME  # a television must not keep Raven quiet for ever
LONGEST_PAUSE_BLOCKS = 2000  # nor a recognizer that hangs. Longer than an answer on hold waits
LONGEST_BACKLOG_BLOCKS, LONGEST_BACKLOG_UTTERANCES = 1000, 4
OVERLOADED = "This computer cannot keep up with two-way audio at the moment. Try /duplex again, or /listen."


class Detector:
    """Cut the cleaned microphone signal into utterances. Demand more evidence while Raven is audible.

    The canceller also swallows part of a person who talks at the same time, so the probability asked for then
    is low. In simulated rooms these values found more short words than higher ones, without a false start.
    """

    def __init__(self, probability):
        self.probability = probability
        self.before = deque(maxlen=8)
        self.captured = None  # frames of the utterance being spoken
        self.onset = self.quiet = 0

    def feed(self, frame, level, audible, trained=True):
        """Return a finished utterance, or None. An untrained canceller lets Raven's own voice through."""
        probability = self.probability(frame)
        if self.captured is not None:
            self.captured.append(frame)
            self.quiet = 0 if probability >= 0.35 else self.quiet + 1
            if self.quiet < base.SILENCE_FRAMES and len(self.captured) < base.MAX_FRAMES:
                return None
            utterance, self.captured = self.captured, None
            return utterance
        self.before.append(frame)
        heard = trained and probability >= 0.4 and level >= 0.004 if audible else probability >= 0.5
        self.onset = self.onset + 1 if heard else 0
        if self.onset >= (3 if audible else 2):
            self.captured = list(self.before)
            self.before.clear()
            self.onset = self.quiet = 0
        return None


class Line:
    """One stream for the microphone and the speaker, so the canceller sees exactly what was played."""

    def __init__(self):
        import numpy as np
        import pywebrtc_audio
        import sounddevice as sd
        self.np = np
        self.rate = next((rate for rate in RATES if self._supported(sd, rate)), None)
        if self.rate is None:
            raise RuntimeError("This microphone and speaker cannot run together. Try /listen or another device.")
        self.player = None
        self.number = self.forgotten = 0  # the latest utterance, and the latest that no longer counts
        self.forgets = 0  # so that Raven recognizes words sent before it asked to forget
        self.paused = False
        self.blocks = queue.SimpleQueue()
        self.stream = sd.Stream(samplerate=self.rate, blocksize=self.rate // 100, channels=1, dtype="float32",
                                latency="low", callback=self._callback)
        self.canceller = pywebrtc_audio.EchoCanceller(
            sample_rate=self.rate, num_channels=1, stream_delay_ms=round(sum(self.stream.latency) * 1000))

    @staticmethod
    def _supported(sd, rate) -> bool:
        try:
            sd.check_input_settings(channels=1, dtype="float32", samplerate=rate)
            sd.check_output_settings(channels=1, dtype="float32", samplerate=rate)
        except sd.PortAudioError:
            return False
        return True

    def _callback(self, heard, out, _frames, _info, _status):
        player = self.player
        if player is None or self.paused:
            out[:] = 0
        else:
            player.fill(out[:, 0])
        self.blocks.put((heard[:, 0].copy(), out[:, 0].copy()))

    def release(self, number):
        """Raven has dealt with this utterance. A newer one keeps the pause."""
        if number == self.number:
            self.paused = False

    def forget(self):
        """The person typed instead. Drop what is being said or transcribed."""
        self.forgotten = self.number
        self.forgets += 1
        self.paused = False

    def utterances(self, probability):
        """Yield (number, frames) for everything people say, until the process ends."""
        from scipy.signal import firwin, lfilter
        np, step = self.np, self.rate // base.RATE
        taps = firwin(49, 7200, fs=self.rate) if step > 1 else np.ones(1)
        state = np.zeros(len(taps) - 1)
        detector, waiting = Detector(probability), np.zeros(0, dtype=np.float32)
        since_sound, sounds, blocks, paused_since, signal = ECHO_BLOCKS, 0, 0, 0, False
        while True:
            try:
                near, far = self.blocks.get(timeout=2)
            except queue.Empty:
                raise RuntimeError("The audio device stopped. Use /duplex to start it again.") from None
            if self.blocks.qsize() > LONGEST_BACKLOG_BLOCKS:
                raise RuntimeError(OVERLOADED)
            blocks, signal = blocks + 1, signal or bool(near.any())
            if not signal and blocks >= SILENT_MICROPHONE_BLOCKS:
                raise RuntimeError(base.MUTED)
            if self.paused and blocks - paused_since > LONGEST_PAUSE_BLOCKS:
                self.paused = False
            since_sound = 0 if far.any() else since_sound + 1
            sounds += since_sound == 0
            clean = np.asarray(self.canceller.process(near, far), dtype=np.float32).reshape(-1)
            clean, state = lfilter(taps, 1, clean, zi=state)
            waiting = np.concatenate((waiting, clean[::step].astype(np.float32)))
            while len(waiting) >= base.FRAME:
                frame, waiting = waiting[:base.FRAME], waiting[base.FRAME:]
                speaking = detector.captured is not None
                level = float(np.sqrt(np.mean(frame * frame)))
                utterance = detector.feed(frame, level, since_sound < ECHO_BLOCKS, sounds >= TRAINING_BLOCKS)
                if detector.captured is not None and not speaking:
                    self.number += 1
                    self.paused, paused_since = True, blocks
                elif utterance:
                    yield self.number, utterance
                elif speaking and len(detector.captured) == LONGEST_SPEECH_PAUSE:
                    self.paused = False


class LinePlayer(base.Ring):
    """One reply on the shared stream. It waits while the line is paused."""

    def __init__(self, line, voice_rate, cancelled):
        super().__init__(line.rate, "float32", cancelled)
        self.line = line
        self.up, self.down = line.rate // gcd(line.rate, voice_rate), voice_rate // gcd(line.rate, voice_rate)

    def start(self):
        self.line.player = self

    def push(self, pcm):
        from scipy.signal import resample_poly
        samples = self.np.frombuffer(pcm, dtype=self.np.int16).astype(self.np.float32) / 32768
        self.add(resample_poly(samples, self.up, self.down))

    def close(self, abort=False):
        if self.line.player is self:
            self.line.player = None


def converse(worker) -> None:
    """Listen, speak and transcribe at the same time. The model that transcribes stays on the main thread."""
    sys.setswitchinterval(0.001)  # the audio callback must not wait for another thread's turn
    models, line, heard = worker.models, Line(), queue.SimpleQueue()
    worker.line = line
    worker.new_player = lambda rate, cancelled: LinePlayer(line, rate, cancelled)

    def speak():
        while True:
            worker.handle(*worker.jobs.get())

    def listen():
        for utterance in line.utterances(models.vad.probability):
            if heard.qsize() >= LONGEST_BACKLOG_UTTERANCES:
                raise RuntimeError(OVERLOADED)
            heard.put(utterance)

    def guard(task):
        try:
            task()
        except Exception as error:  # end everything now, even if the transcription hangs
            worker.emit("failed", 0, str(error) or type(error).__name__)
            os._exit(1)

    for task in (speak, listen):
        threading.Thread(target=guard, args=(task,), daemon=True).start()
    line.stream.start()
    worker.emit("ready", 0, "")
    while True:
        number, frames = heard.get()
        try:
            text = models.transcribe(models.np.concatenate(frames))
        except base.Unusable:
            text = ""
        if number > line.forgotten:
            worker.emit("spoken", number, {"text": text, "forgets": line.forgets,
                                           "seconds": round(len(frames) * base.FRAME / base.RATE, 2)})


if __name__ == "__main__":
    sys.exit(base.serve(converse))
