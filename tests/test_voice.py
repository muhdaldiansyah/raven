"""Offline voice terminal: worker protocol, phrases, approval and setup, without audio packages."""
from concurrent.futures import Future
from contextlib import redirect_stdout
from functools import partial
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import Mock, patch

from raven.agent.loop import run_agent_turn
from raven.chat.session import ConversationSession, SPOKEN_STYLE
from raven.chat.turn import Reply, make_request
from raven.errors import RavenError
from raven.peers.console import Peers
from raven.tui import app, plain
from raven.tui.foreground import InteractiveSession
from raven.voice import setup, worker
from raven.voice.interrupt import interruption, nothing_said
from raven.voice.speech import Phrases, Quiet, Speech, Unusable

REAL_POPEN = subprocess.Popen

# Speaks the worker's protocol. Turn 1 is heard, turn 2 stays silent, turn 3 is a command, turn 4 crashes.
FAKE = '''
import json, sys, time
def emit(*event): print(json.dumps(event), flush=True)
emit("ready", 0, "")
for line in sys.stdin:
    kind, turn, text = json.loads(line)
    print(kind, turn, text, file=sys.stderr, flush=True)
    if kind == "listen" and turn == 1: emit("heard", turn, "Halo")
    if kind == "listen" and turn == 3: emit("heard", turn, "/web rahasia")
    if kind == "listen" and turn == 4: sys.exit("device lost")
    if kind == "finish": emit("played", turn, "")
    if kind == "stop":
        emit("unusable", turn, "raced with the stop")
        if turn == 2: time.sleep(0.3)  # the microphone takes a moment to close
        emit("stopped", turn, "")
'''


@unittest.skipUnless(os.name == "posix", "Voice is POSIX only")
class SpeechTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        script = folder / "worker.py"
        script.write_text(FAKE)
        self.speech = Speech(Path(sys.executable), folder, script)
        self.addCleanup(self.speech.close)
        self.speech.ready()

    def until(self, check):
        deadline = time.monotonic() + 5
        while not check() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(check())

    def test_listening_cancel_and_crash(self):
        self.assertEqual(self.speech.listen(), "Halo")
        cancel = threading.Event()
        cancel.set()
        started = time.monotonic()
        with self.assertRaises(KeyboardInterrupt):
            self.speech.listen(cancel)
        self.assertGreaterEqual(time.monotonic() - started, 0.3)  # returned only once the microphone was closed
        with self.assertRaisesRegex(Unusable, "Type commands"):  # speech never becomes a command
            self.speech.listen()
        with self.assertRaisesRegex(RavenError, "device lost"):
            self.speech.listen()
        self.speech.begin()
        self.speech.feed("The reply continues. ")  # a dead worker must not break it
        self.speech.end()
        self.assertIn("device lost", self.speech.problem)

    def test_a_microphone_that_does_not_close_ends_voice(self):
        self.speech.begin()  # turn 1, so that the next one stays silent
        sent, cancel = [], threading.Event()
        cancel.set()
        with patch("raven.voice.speech.STOP_SECONDS", 0.1), \
                patch.object(self.speech, "_send", side_effect=sent.append), self.assertRaises(KeyboardInterrupt):
            self.speech.listen(cancel)
        self.assertEqual(sent, ["listen", "stop"])
        self.assertIn("did not respond", self.speech.problem)

    def test_a_second_interrupt_before_the_microphone_closed_ends_voice(self):
        with patch.object(self.speech, "_wait", side_effect=[KeyboardInterrupt, KeyboardInterrupt]), \
                self.assertRaises(KeyboardInterrupt):
            self.speech.listen()
        self.assertIn("before the microphone closed", self.speech.problem)

    def test_an_interrupt_while_starting_still_stops_the_microphone(self):
        send, sent = self.speech._send, []

        def interrupted(kind, text=""):
            send(kind, text)
            sent.append(kind)
            if kind == "listen":
                raise KeyboardInterrupt

        with patch.object(self.speech, "_send", side_effect=interrupted), self.assertRaises(KeyboardInterrupt):
            self.speech.listen()
        self.assertEqual((sent, self.speech.problem), (["listen", "stop"], ""))

    def test_the_spoken_name_never_starts_a_personal_draft(self):
        for heard, sent in (("Raven, ingat rapat besok.", "ingat rapat besok."), ("raven , Raven,halo", "halo"),
                            ("Raven itu apa?", "Raven itu apa?")):
            with self.subTest(heard), patch.object(self.speech, "_wait", return_value=heard):
                self.assertEqual(self.speech.listen(), sent)
        for heard in ("Raven,", "Raven, /web rahasia"):
            with self.subTest(heard), patch.object(self.speech, "_wait", return_value=heard), \
                    self.assertRaises(Unusable):
                self.speech.listen()

    def test_listen_explains_failures_but_not_silence(self):
        self.speech.looping = True
        said = []
        with patch.object(self.speech, "listen", side_effect=[Quiet("No speech was heard."),
                                                              Unusable("The microphone dropped audio."), "Halo"]):
            self.assertEqual(self.speech.converse(on_problem=said.append), "Halo")
        self.assertEqual(said, ["The microphone dropped audio. Listening again."])

    def test_listen_waits_for_the_reply_and_through_silence(self):
        self.speech.looping = True
        self.speech.begin()
        self.speech.feed("Satu.")
        self.speech.end()
        opened = []

        def listen(_cancel):
            opened.append(self.speech.open)
            if len(opened) == 1:
                raise Quiet("No speech was heard.")
            return "Halo"

        with patch.object(self.speech, "listen", side_effect=listen):
            self.assertEqual(self.speech.converse(), "Halo")
            self.assertEqual(opened, [False, False])  # never while the reply still plays
            self.speech.begin()
            self.speech.feed("Dua. ")  # not finished: nothing confirms it as played
            stop = threading.Event()
            threading.Timer(0.1, stop.set).start()
            with self.assertRaises(KeyboardInterrupt):
                self.speech.converse(stop)
        self.assertFalse(self.speech.open or self.speech.looping)
        self.assertEqual(len(opened), 2)

    def test_replies_play_without_waiting_and_a_new_turn_silences_the_old_one(self):
        self.speech.begin()
        self.speech.feed("Satu. Du")
        self.speech.feed("a")
        self.assertTrue(self.speech.hush())
        self.assertFalse(self.speech.hush())
        self.speech.begin()
        self.speech.feed("Tiga. ")
        self.speech.begin()
        self.speech.feed("Empat")
        self.speech.end()
        self.until(lambda: "finish 3" in self.speech._tail())
        self.assertEqual(self.speech._tail().splitlines(),
                         ["say 1 Satu.", "stop 1 ", "say 2 Tiga.", "stop 2 ", "say 3 Empat", "finish 3"])
        time.sleep(0.05)
        self.assertFalse(self.speech.hush())  # played to the end

    def test_close_is_bounded_when_the_worker_is_gone_or_stuck(self):
        started = time.monotonic()
        with TemporaryDirectory() as folder:
            script = Path(folder) / "stuck.py"
            script.write_text("import time\ntime.sleep(60)\n")
            stuck = Speech(Path(sys.executable), Path(folder), script)
            for _ in range(2000):
                stuck.feed("a phrase that nobody reads. " * 5)
            self.assertIn("not responding", stuck.problem)
            stuck.close()
        self.assertIsNotNone(stuck.process.returncode)
        self.assertLess(time.monotonic() - started, 10)

    def test_duplex_speech_goes_to_the_terminal_and_release_names_it(self):
        heard = queue.Queue()
        with TemporaryDirectory() as folder:
            script = Path(folder) / "duplex.py"
            script.write_text(FAKE.replace('emit("ready", 0, "")', 'emit("ready", 0, ""); emit("spoken", 3, {"text": "Halo"})'))
            both = Speech(Path(sys.executable), Path(folder), script, on_speech=lambda *event: heard.put(event))
            both.ready()
            self.assertEqual(heard.get(timeout=5), (both, 3, {"text": "Halo"}))
            both.heard, both.held = 3, True
            both.begin()  # a new turn ends a hold
            both.typed()
            both.feed("Satu. ")
            self.assertTrue(both.speaking())
            self.assertFalse(both.held)
            deadline = time.monotonic() + 5
            while "say 1" not in both._tail() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(both._tail().splitlines(), ["release 3 ", "forget 1 ", "say 1 Satu."])
            both.process.kill()
            self.assertEqual(heard.get(timeout=5), (both, 0, None))  # the terminal hears about it at once
            both.speaking()
            self.assertTrue(both.problem)
            both.close()
            both.feed("Dua. ")  # the reply being generated goes on
            both.problem = ""
            both.feed("Tiga. ")

    def test_no_worker_is_left_when_starting_fails(self):
        children = []

        def start(*args, **options):
            children.append(REAL_POPEN(*args, **options))
            return children[0]

        with TemporaryDirectory() as folder, patch("raven.voice.speech.subprocess.Popen", side_effect=start), \
                patch.object(threading.Thread, "start", side_effect=RuntimeError("no threads")):
            with self.assertRaises(RuntimeError):
                Speech(Path(sys.executable), Path(folder), Path(folder) / "none.py")
        self.assertIsNotNone(children[0].returncode)
        children[0].stdin.close()
        children[0].stdout.close()

    def test_worker_is_outside_the_terminal_process_group(self):
        self.assertNotEqual(os.getpgid(self.speech.process.pid), os.getpgid(0))


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.events, self.players = [], []
        self.models = Mock(rate=22050)
        self.models.synthesize.side_effect = lambda text: [text.encode()]

        def player(rate, cancelled):
            self.players.append(Mock(cancelled=cancelled))
            return self.players[-1]

        self.worker = worker.Worker(self.models, lambda *event: self.events.append(event), player)

    def run_jobs(self, *jobs):
        self.worker.receive(json.dumps(job) for job in jobs)
        while not self.worker.jobs.empty():
            self.worker.handle(*self.worker.jobs.get())

    def test_one_player_speaks_a_whole_reply(self):
        self.run_jobs(("say", 1, "a"), ("say", 1, "b"), ("finish", 1, ""))
        self.assertEqual([c.args for c in self.players[0].push.call_args_list], [(b"a",), (b"b",)])
        self.players[0].drain.assert_called_once_with()
        self.players[0].close.assert_called_once_with(False)
        self.assertEqual(self.events, [("played", 1, "")])

    def test_stop_drops_queued_speech_and_keeps_the_next_turn(self):
        self.run_jobs(("say", 1, "a"))
        self.run_jobs(("say", 1, "late"), ("finish", 1, ""), ("stop", 1, ""), ("say", 2, "b"), ("finish", 2, ""))
        self.assertEqual(self.players[0].push.call_count, 1)
        self.players[0].close.assert_called_once_with(True)
        self.assertEqual(self.events, [("stopped", 1, ""), ("played", 2, "")])

    def test_unusable_recording_and_cancelled_transcript(self):
        self.models.hear.side_effect = worker.Unusable("The microphone dropped audio.")
        self.run_jobs(("listen", 1, ""))

        def stopped_while_transcribing(_cancelled):
            self.worker.receive([json.dumps(("stop", 2, ""))])
            return "too late"

        self.models.hear.side_effect = stopped_while_transcribing
        self.run_jobs(("listen", 2, ""))
        self.models.hear.side_effect = worker.Quiet("No speech was heard.")
        self.run_jobs(("listen", 3, ""))
        self.assertEqual(self.events, [("unusable", 1, "The microphone dropped audio."), ("stopped", 2, ""),
                                       ("quiet", 3, "No speech was heard.")])

    def test_a_muted_microphone_is_a_failure_not_silence(self):
        for level, expected in ((0, RuntimeError), (1, worker.Unusable)):
            microphone = worker.Microphone()
            block = Mock()
            block.any.return_value = bool(level)
            microphone.blocks, microphone.overflow, microphone.signal = Mock(), False, False
            microphone.blocks.get.return_value = block
            models = Mock(vad=Mock(probability=Mock(return_value=0.0)))
            with self.subTest(level), patch.object(worker, "Microphone") as opened, self.assertRaises(expected):
                opened.return_value.__enter__ = Mock(return_value=microphone)
                opened.return_value.__exit__ = Mock(return_value=False)
                worker.Models.hear(models, lambda: False)

    def test_endpoint(self):
        class Vad:
            def reset(self):
                pass

            def probability(self, frame):
                return frame

        quiet, loud = [0.0] * worker.SILENCE_FRAMES, [0.9] * 20
        speech = worker.endpoint(iter([0.0] * 30 + loud + quiet + loud), Vad())
        self.assertEqual(speech, [0.0] * 6 + loud + quiet)
        for frames in ([0.0] * 1000, [0.9, 0.0] * 500, [0.9] * 2000):
            with self.assertRaises(worker.Unusable):
                worker.endpoint(iter(frames), Vad())


class DuplexTests(unittest.TestCase):
    """The parts of duplex.py that need neither audio packages nor devices."""

    def setUp(self):
        self.enterContext(patch.object(sys, "path", sys.path.copy()))
        self.enterContext(patch.dict(sys.modules))
        from raven.voice import duplex
        self.duplex = duplex

    def feed(self, frames, audible, trained=True):
        detector = self.duplex.Detector(lambda frame: frame[0])
        done = [detector.feed(frame, frame[1], audible, trained) for frame in frames]
        return detector, [utterance for utterance in done if utterance]

    def test_more_evidence_is_needed_while_raven_is_audible(self):
        quiet, faint, clear = (0.0, 0.0), (0.9, 0.001), (0.9, 0.05)
        silence = [quiet] * worker.SILENCE_FRAMES
        for frames, audible, trained, found in (
                ([clear] * 2 + silence, False, True, 1), ([clear] * 2 + silence, True, True, 0),
                ([clear] * 3 + silence, True, True, 1), ([faint] * 9 + silence, True, True, 0),
                ([faint] * 9 + silence, False, True, 1), ([clear] * 9 + silence, True, False, 0)):
            with self.subTest(frames=len(frames), audible=audible, trained=trained):
                self.assertEqual(len(self.feed(frames, audible, trained)[1]), found)

    def test_an_utterance_keeps_its_beginning_and_is_bounded(self):
        clear, quiet = (0.9, 0.05), (0.0, 0.0)
        _, (utterance,) = self.feed([quiet] * 20 + [clear] * 10 + [quiet] * 40, False)
        self.assertEqual(utterance, [quiet] * 6 + [clear] * 10 + [quiet] * worker.SILENCE_FRAMES)
        self.assertEqual(len(self.feed([clear] * worker.MAX_FRAMES, False)[1][0]), worker.MAX_FRAMES)

    def test_only_the_latest_utterance_ends_the_pause(self):
        line = self.duplex.Line.__new__(self.duplex.Line)
        line.number, line.paused = 2, True
        line.release(1)
        self.assertTrue(line.paused)
        line.release(2)
        self.assertFalse(line.paused)

    def line(self, probability, blocks):
        """Line.utterances() on prepared 10 ms blocks, with numpy replaced by the few operations it uses."""
        line = self.duplex.Line.__new__(self.duplex.Line)
        line.number = line.forgotten = line.forgets = 0
        line.paused, line.player = False, None
        line.blocks = Mock(qsize=Mock(return_value=blocks))
        return line

    def test_two_close_utterances_do_not_share_their_beginning(self):
        a, b, quiet = (0.9, 0.05, "a"), (0.9, 0.05, "b"), (0.0, 0.0, "")
        silence = [quiet] * worker.SILENCE_FRAMES
        _, (_, second) = self.feed([a] * 10 + silence + [b] * 3 + silence, False)
        self.assertNotIn(a, second)
        self.assertEqual(second.count(b), 3)

    def test_typing_drops_what_is_being_said(self):
        line = self.line(None, 0)
        line.number, line.paused = 5, True
        line.forget()
        self.assertEqual((line.forgotten, line.forgets, line.paused), (5, 1, False))

    def test_a_backlog_ends_duplex_with_a_reason(self):
        line = self.line(None, self.duplex.LONGEST_BACKLOG_BLOCKS + 1)
        line.blocks.get.return_value = (Mock(), Mock())
        line.np, line.rate = Mock(), worker.RATE
        line.np.ones.return_value = [1]
        with patch.dict(sys.modules, {"scipy": Mock(), "scipy.signal": Mock()}), self.assertRaisesRegex(RuntimeError, "keep up"):
            next(line.utterances(None))

    def test_release_reaches_the_line_ahead_of_queued_speech(self):
        both = worker.Worker(Mock(), Mock())
        both.line = Mock()
        both.receive(json.dumps(job) for job in (("say", 1, "a"), ("release", 4, "")))
        both.line.release.assert_called_once_with(4)
        self.assertEqual(both.jobs.qsize(), 1)


class InterruptionTests(unittest.TestCase):
    def test_what_people_say_over_an_answer(self):
        said = "Ibu kota Indonesia adalah Jakarta. Kota ini terletak di pulau Jawa."
        for expected, texts in {
            "ignore": ("", "Iya, oke.", "Hmm", "Ya ya", "iyaaa", "Got it.", "嗯。", "kota ini terletak di", "e"),
            "stop": ("Stop.", "Stop, berhenti.", "Ya sudah.", "Raven, berhenti dulu ya.", "Oke, cukup.", "Stop talking!"),
            "hold": ("Tunggu sebentar.", "Bentar ya.", "Oke, tunggu.", "Hold on."),
            "resume": ("Lanjut.", "Oke lanjut.", "Silakan lanjutkan.", "Go on."),
            "ask": ("Bukan, maksud saya Malaysia.", "Iya, tapi bukan itu.", "Kenapa?", "Tidak.", "Apa ibu kota Jepang?",
                    "Stop, ganti ke Bandung.", "Sudah?", "Lanjutkan tentang sejarahnya."),
        }.items():
            for text in texts:
                with self.subTest(text):
                    self.assertEqual(interruption(text, 1.0, said), expected)

    def test_a_short_foreign_sound_is_not_a_message(self):
        self.assertTrue(nothing_said("嗯。", 0.8))
        self.assertFalse(nothing_said("今日の天気はどうですか", 3.0))
        self.assertFalse(nothing_said("Halo", 0.8))


class PhraseTests(unittest.TestCase):
    def split(self, text, size=3):
        phrases = Phrases()
        out = [p for i in range(0, len(text), size) for p in phrases.feed(text[i:i + size])]
        return out + phrases.feed("", final=True)

    def test_sentences_numbers_and_markup(self):
        self.assertEqual(self.split("Harganya 3.5 juta. **Murah** sekali! [Lihat](https://a.b/c) ya"),
                         ["Harganya 3.5 juta.", "Murah sekali!", "Lihat ya"])
        self.assertEqual(self.split("Contoh:\n```py\nx = 1. \n```\nSelesai."), ["Contoh:", "Selesai."])
        self.assertEqual(self.split("1. Buka pintu. 2. Masuk."), ["1. Buka pintu.", "2. Masuk."])

    def test_only_the_first_phrase_ends_at_a_comma(self):
        self.assertEqual(self.split("Kalau besok pagi hujan turun, kita berangkat siang, bukan pagi. Ya."),
                         ["Kalau besok pagi hujan turun,", "kita berangkat siang, bukan pagi.", "Ya."])

    def test_long_text_is_bounded_and_complete(self):
        text = "kata " * 200
        phrases = self.split(text)
        self.assertLessEqual(max(map(len, phrases)), Phrases.LIMIT)
        self.assertEqual(" ".join(phrases), text.strip())


def fake_voice(*heard, looping=False, duplex=False):
    voice = Mock(problem="", looping=looping, duplex=duplex, held=None, said=[], forgets=0)
    voice.converse.side_effect = heard
    voice.hush.return_value = False
    voice.typed.side_effect = lambda: setattr(voice, "looping", False)
    return voice


class TerminalTests(unittest.TestCase):
    def test_duplex_does_not_submit_over_unfinished_typing(self):
        ui = app.Terminal.__new__(app.Terminal)
        ui.peers = Peers(None, self.fail)
        voice = ui.peers.voice = fake_voice(duplex=True)
        voice.speaking.return_value = False
        voice.message.side_effect = Speech.message
        ui.status = "Ready"
        ui.foreground = ui.approval = ui.picker = None
        ui.composer = Mock()
        ui.composer.buffer.text = "alread"
        ui.start_turn = Mock()
        ui.overheard(voice, 1, {"text": "hapus file", "seconds": 1.0, "forgets": 0})
        ui.start_turn.assert_not_called()
        voice.release.assert_called_once()

    def test_typing_during_generation_denies_new_approval(self):
        ui = app.Terminal.__new__(app.Terminal)
        ui.composer = Mock()
        ui.composer.buffer.text = "alread"
        decision = Future()
        ui.request_approval(Mock(), decision)
        self.assertFalse(decision.result(timeout=0).approved)

    def test_spoken_message_expires_owner_draft(self):
        ui = app.Terminal.__new__(app.Terminal)
        ui.peers = Peers(None, self.fail)
        ui.peers.voice = fake_voice()
        ui.chat = Mock()
        ui.composer = Mock()
        ui.composer.buffer.text = ""
        ui.join_worker = ui.schedule = ui.start_turn = Mock()
        ui.cancel_event = threading.Event()
        ui.finish_listen("halo", "")
        self.assertIsNone(ui.chat.owner.draft)

    def test_voice_closes_before_loading_memory_sensitive_model(self):
        ui = app.Terminal.__new__(app.Terminal)
        ui.chat = Mock()
        ui.peers = Peers(ui.chat.manager, Mock())
        voice = ui.peers.voice = fake_voice()
        ui.post, ui.cancel_event = Mock(), threading.Event()

        def switch(settings, **options):
            voice.close.assert_called_once()
            return True, "Ready"

        ui.chat.manager.switch.side_effect = switch
        with patch("raven.engine.profiles.for_settings") as profile:
            profile.return_value.needs_normal_pressure = True
            ui.switch_model(Mock())
        self.assertIsNone(ui.peers.voice)
        ui.post.assert_called_once_with(ui.finish_switch, True, "Ready")

    def with_voice(self, module, voice):
        def peers(*args, **options):
            made = Peers(*args, **options)
            made.voice = voice
            return made

        return patch.object(module, "Peers", side_effect=peers)

    def run_plain(self, voice, inputs):
        child, sent = Mock(), []
        child.poll.return_value = None

        def run(_port, _alias, _child, prompt, on_visible, **_options):
            sent.append(prompt)
            on_visible("jawab")
            return int(prompt == "gagal")

        with self.with_voice(plain, voice), patch("builtins.input", side_effect=inputs) as asked, \
                patch.object(plain, "_run_turn", side_effect=run), redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(plain._plain_interactive(1, "raven", child, "model"), 0)
        voice.close.assert_called_once_with()
        return sent, asked.call_count, shown.getvalue()

    def test_plain_sends_speech_as_a_message_and_never_as_a_command(self):
        voice = fake_voice("halo", "confirm draft", "quit", Unusable("No speech"), KeyboardInterrupt)
        sent, _, shown = self.run_plain(voice, ["", "", "", "", "", "gagal", "/quit"])
        self.assertEqual(sent, ["halo", "confirm draft", "quit", "gagal"])
        self.assertIn("No speech", shown)
        self.assertEqual((voice.begin.call_count, voice.end.call_count, voice.hush.call_count), (4, 3, 1))

    def test_plain_listen_continues_until_stopped_or_failed(self):
        voice = fake_voice("satu", "dua", "gagal", "tiga", KeyboardInterrupt)

        def handle(peers, line, _cancel=None):
            peers.voice.looping = line == "/listen"
            return ""

        with patch.object(Peers, "handle", autospec=True, side_effect=handle):
            sent, asked, _ = self.run_plain(voice, ["/listen", "", "ketikan", "", "/quit"])
        self.assertEqual(sent, ["satu", "dua", "gagal", "tiga", "ketikan"])
        self.assertEqual(asked, 5)  # the failed turn ended the loop, so each later turn needs a key

    def test_plain_ctrl_c_right_after_a_reply_stops_the_voice_not_raven(self):
        voice = fake_voice("satu", looping=True)
        voice.end.side_effect = [None, KeyboardInterrupt]
        voice.converse.side_effect = ["satu"]
        sent, asked, shown = self.run_plain(voice, ["halo", "dua", "/quit"])
        self.assertEqual((sent, asked), (["halo", "dua"], 3))
        self.assertIn("Voice stopped.", shown)
        self.assertFalse(voice.looping)

    def test_plain_ctrl_c_silences_first_and_a_failed_voice_is_turned_off(self):
        voice = fake_voice()
        voice.hush.side_effect = [True, False]
        with self.with_voice(plain, voice), redirect_stdout(io.StringIO()), \
                patch("builtins.input", side_effect=[KeyboardInterrupt, KeyboardInterrupt]), \
                self.assertRaises(KeyboardInterrupt):
            plain._plain_interactive(1, "raven", Mock(), "model")
        self.assertEqual(voice.hush.call_count, 2)
        voice = fake_voice(RavenError("lost"))
        voice.problem = "device lost"
        with self.with_voice(plain, voice), redirect_stdout(io.StringIO()) as shown, \
                patch("builtins.input", side_effect=["", "", "/quit"]):
            plain._plain_interactive(1, "raven", Mock(), "model")
        voice.converse.assert_called_once()  # the second Enter is an ordinary empty line
        self.assertIn("Voice stopped. device lost", shown.getvalue())

    @unittest.skipUnless(importlib.util.find_spec("prompt_toolkit") or (Path(__file__).parents[1] / ".raven/tui-3.0.52").is_dir(),
                         "prompt_toolkit is not installed")
    def test_full_screen_conversation(self):
        from raven.tui.dependencies import _load_tui
        _load_tui()
        from prompt_toolkit.application import create_app_session
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        voice, prompts, made, failures = fake_voice("halo dunia", "confirm draft", KeyboardInterrupt), [], [], []
        child = Mock()
        child.poll.return_value = None
        build = app.Terminal

        def terminal(*args):
            made.append(build(*args))
            return made[0]

        def stream(_port, _alias, prompt, on_text, **_options):
            prompts.append(prompt)
            on_text("Halo juga. ")
            return Reply("Halo juga.", "length" if prompt == "panjang" else "stop")

        def until(check):
            deadline = time.monotonic() + 5
            while not (made and made[0].app.is_running and check(made[0])):
                if time.monotonic() > deadline:
                    raise AssertionError("timed out")
                time.sleep(0.01)

        with create_pipe_input() as pipe:
            def send():
                try:
                    until(lambda ui: ui.app.renderer.last_rendered_screen)
                    voice.looping = True
                    made[0].app.loop.call_soon_threadsafe(made[0].listen)
                    pipe.send_text("ketikan")
                    # Two spoken turns follow each other, and Esc or Ctrl+C ends the loop.
                    until(lambda ui: voice.converse.call_count == 3 and not ui.busy)
                    self.assertEqual(made[0].composer.buffer.text, "ketikan")
                    self.assertFalse(voice.looping)
                    pipe.send_text("\r")
                    until(lambda ui: voice.end.call_count == 3 and not ui.busy)
                    voice.looping = True
                    made[0].app.loop.call_soon_threadsafe(partial(made[0].start_turn, "panjang", submitted=0.0))
                    until(lambda ui: prompts[-1] == "panjang" and not ui.busy)  # cut off by the token limit
                    self.assertFalse(voice.looping)
                    self.assertEqual(voice.end.call_count, 3)
                    voice.looping = True
                    pipe.send_text("ketikan\r")
                    until(lambda ui: voice.end.call_count == 4 and not ui.busy)
                    self.assertFalse(voice.looping)  # typed input never reopens the microphone
                    self.assertEqual(voice.converse.call_count, 3)
                    voice.looping, made[0].approval = True, Future()
                    pipe.send_text("\x1b")  # Esc denies the operation and ends /listen
                    until(lambda ui: ui.approval is None)
                    self.assertFalse(voice.looping)
                    self.assertEqual(voice.converse.call_count, 3)
                    made[0].peers.talking = ("key", "Mira")
                    self.assertFalse(made[0].can_listen())
                    made[0].peers.talking = None
                except Exception as error:
                    failures.append(error)
                finally:
                    made[0].app.loop.call_soon_threadsafe(lambda: made[0].app.exit(result=0))

            sender = threading.Thread(target=send, daemon=True)
            sender.start()
            with create_app_session(input=pipe, output=DummyOutput()), self.with_voice(app, voice), \
                    patch.object(app, "Terminal", side_effect=terminal), \
                    patch("raven.agent.loop.stream_chat", side_effect=stream):
                self.assertEqual(app._tui(1, "raven", child, "model", max_tokens=20), 0)
            sender.join(5)
        self.assertEqual(failures, [])
        self.assertEqual(prompts, ["halo dunia", "confirm draft", "ketikan", "panjang", "ketikan"])
        voice.feed.assert_called_with("Halo juga. ")
        voice.close.assert_called_once_with()

    @unittest.skipUnless(importlib.util.find_spec("prompt_toolkit") or (Path(__file__).parents[1] / ".raven/tui-3.0.52").is_dir(),
                         "prompt_toolkit is not installed")
    def test_full_screen_duplex(self):
        """Speech over an answer: ignore, hold, continue, stop and replace. It never answers an approval."""
        from raven.tui.dependencies import _load_tui
        _load_tui()
        from prompt_toolkit.application import create_app_session
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        voice, prompts, made, failures, answer = fake_voice(duplex=True), [], [], [], threading.Event()
        second = fake_voice(duplex=True)
        voice.message.side_effect = Speech.message
        voice.speaking.return_value = False
        child = Mock()
        child.poll.return_value = None
        build = app.Terminal

        def terminal(*args):
            made.append(build(*args))
            return made[0]

        def stream(_port, _alias, prompt, on_text, cancel_event, **_options):
            prompts.append(prompt)
            on_text("Baik. ")
            while prompt == "panjang" and not answer.wait(0.01):
                if cancel_event.is_set():
                    raise KeyboardInterrupt
            return Reply("Baik.", "stop")

        def on_loop(action, *args):
            done = Future()
            made[0].app.loop.call_soon_threadsafe(lambda: done.set_result(action(*args)))
            return done.result(5)

        def until(check):
            deadline = time.monotonic() + 5
            while not (made and made[0].app.is_running and check(made[0])):
                if time.monotonic() > deadline:
                    raise AssertionError("timed out")
                time.sleep(0.01)

        def say(text, number=1, forgets=0):
            voice.release.reset_mock()
            on_loop(made[0].overheard, voice, number, {"text": text, "seconds": 1.0, "forgets": forgets})
            return voice.release.call_count

        with create_pipe_input() as pipe:
            def send():
                try:
                    until(lambda ui: ui.app.renderer.last_rendered_screen)
                    ui = made[0]
                    self.assertEqual(say("hmm"), 1)
                    self.assertEqual(prompts, [])
                    say("Raven, halo")
                    until(lambda ui: voice.end.call_count == 1 and not ui.busy)
                    voice.speaking.return_value = True  # the answer is being read aloud
                    self.assertEqual(say("iya"), 1)
                    self.assertEqual(say("tunggu sebentar", 7), 0)  # stays paused
                    self.assertTrue(voice.held)
                    self.assertEqual(voice.heard, 7)
                    self.assertEqual(say("hmm"), 0)
                    self.assertEqual(say("lanjut"), 1)
                    first, voice.held = voice.held, None
                    say("tunggu")
                    voice.hush.reset_mock()
                    on_loop(ui.end_hold, voice, first)  # the timer of the first hold leaves the second alone
                    voice.hush.assert_not_called()
                    on_loop(ui.end_hold, voice, voice.held)
                    voice.hush.assert_called_once_with()
                    voice.held = None
                    voice.hush.reset_mock()
                    say("stop")
                    voice.hush.assert_called_once_with()
                    self.assertEqual(prompts, ["halo"])
                    voice.speaking.return_value = False
                    ui.approval = Future()
                    say("ya")
                    self.assertFalse(ui.approval.done())
                    ui.approval = None
                    pipe.send_text("panjang\r")
                    until(lambda ui: prompts[-1] == "panjang" and ui.foreground)
                    say("bukan, yang pendek")  # cancels the answer being generated and asks instead
                    until(lambda ui: prompts[-1] == "bukan, yang pendek" and not ui.busy)
                    say("jawaban lama", forgets=-1)  # said before the last typed message
                    self.assertEqual(prompts[-1], "bukan, yang pendek")
                    pipe.send_text("panjang\r")
                    until(lambda ui: ui.foreground)
                    say("tunggu")
                    on_loop(ui.end_hold, voice, voice.held)  # nothing was read aloud yet, so the answer itself ends
                    until(lambda ui: not ui.busy)
                    self.assertEqual(prompts.pop(), "panjang")
                    voice.held = None
                    ui.composer.reset()
                    pipe.send_text("panjang\r")
                    until(lambda ui: ui.foreground)
                    on_loop(lambda: (ui.overheard(voice, 1, {"text": "jangan dijawab", "seconds": 1.0, "forgets": 0}), ui.cancel()))
                    until(lambda ui: not ui.busy)  # Esc also drops the question that was waiting
                    self.assertEqual(prompts.pop(), "panjang")
                    on_loop(ui.overheard, Mock(), 1, {"text": "dari sesi lama", "seconds": 1.0, "forgets": 0})
                    self.assertEqual(prompts, ["halo", "panjang", "bukan, yang pendek"])
                    pipe.send_text("panjang\r")
                    until(lambda ui: ui.foreground)
                    ui.peers.network, ui.peers.during_turn = Mock(), lambda _line: setattr(
                        ui.peers, "talking", ("key", "Mira")) or "Talking to Mira."
                    pipe.send_text("/talk\r")  # choosing a friend closes the microphone while Raven still answers
                    until(lambda ui: ui.peers.voice is None)
                    self.assertTrue(ui.foreground)
                    ui.peers.talking = ui.peers.network = None
                    answer.set()
                    until(lambda ui: not ui.busy)
                    self.assertFalse(ui.fatal)
                    ui.peers.voice = second
                    second.speaking.side_effect = lambda: setattr(second, "problem", "device lost")
                    on_loop(ui.overheard, second, 0, None)
                    self.assertIsNone(ui.peers.voice)
                except Exception as error:
                    failures.append(error)
                finally:
                    made[0].app.loop.call_soon_threadsafe(lambda: made[0].app.exit(result=0))

            sender = threading.Thread(target=send, daemon=True)
            sender.start()
            with create_app_session(input=pipe, output=DummyOutput()), self.with_voice(app, voice), \
                    patch("raven.tui.app._confirm_idle"), patch.object(app, "Terminal", side_effect=terminal), \
                    patch("raven.agent.loop.stream_chat", side_effect=stream):
                self.assertEqual(app._tui(1, "raven", child, "model", max_tokens=20), 0)
            sender.join(5)
        self.assertEqual(failures, [])
        voice.close.assert_called_once_with()


class StyleTests(unittest.TestCase):
    def test_short_answers_only_while_voice_is_on(self):
        chat = InteractiveSession(None, None, 64)
        self.assertEqual(chat.history.state.system_instructions, "")
        chat.set_spoken(True)
        self.assertEqual(chat.history.state.system_instructions, SPOKEN_STYLE)
        self.assertIn(SPOKEN_STYLE, make_request(chat.history.state, "halo", 64, 8192).system)
        revision = chat.history.state.context_revision
        chat.set_spoken(True)
        self.assertEqual(chat.history.state.context_revision, revision)
        chat.reset()
        self.assertEqual(chat.history.state.system_instructions, SPOKEN_STYLE)
        chat.set_spoken(False)
        self.assertEqual(chat.history.state.system_instructions, "")

    def test_the_style_waits_for_a_running_turn(self):
        chat = InteractiveSession(None, None, 64)
        context = chat.history.begin()
        chat.set_spoken(True)
        self.assertEqual(chat.history.state.system_instructions, "")
        chat.history.discard(context)
        chat.set_spoken(True)
        self.assertEqual(chat.history.state.system_instructions, SPOKEN_STYLE)

    def test_another_interface_keeps_its_own_instructions(self):
        chat = InteractiveSession(None, None, 64)
        chat.history.set_system_instructions("Speak like a pirate.")
        chat.set_spoken(True)
        self.assertEqual(chat.history.state.system_instructions, "Speak like a pirate.")

    def test_the_style_waits_for_startup_and_prepares_the_new_prefix(self):
        manager = Mock(session=ConversationSession(), starting=True)
        chat = InteractiveSession(manager, None, 64)
        chat.set_spoken(True)
        self.assertEqual(chat.history.state.system_instructions, "")
        manager.prepare.assert_not_called()
        manager.starting = False
        chat.set_spoken(True)
        manager.prepare.assert_called_once()
        manager.prepare.side_effect = RavenError("A foreground operation still owns the runtime")  # serving a peer
        chat.set_spoken(False)
        self.assertEqual(chat.history.state.system_instructions, "")

    def test_exact_answers_stay_exact(self):
        for style, model_calls in (("", 0), (SPOKEN_STYLE, 0), ("Speak like a pirate.", 1)):
            session = ConversationSession(system_instructions=style)
            with self.subTest(style[:20]), patch("raven.agent.loop.stream_chat", return_value=Reply("kira-kira", "stop")) as model:
                reply = run_agent_turn(1, "raven", "Hitung 3847 * 29", context=session.begin())
            self.assertEqual(model.call_count, model_calls)
            self.assertEqual(reply.text == "kira-kira", bool(model_calls))


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        (self.root / ".raven").mkdir()
        self.enterContext(patch("raven.paths._ROOT", self.root))
        self.enterContext(patch.dict(setup.FILES, {"a/x.bin": ("https://h/", hashlib.sha256(b"xxx").hexdigest(), 3)},
                                     clear=True))
        self.enterContext(patch("raven.peers.console.interactive", return_value=True))
        self.enterContext(patch.object(setup, "supported", return_value=True))
        self.speech = self.enterContext(patch.object(
            setup, "Speech", side_effect=lambda *_args, on_speech: Mock(duplex=on_speech is not None, problem="")))
        self.peers = Peers(None, self.fail)

    def voice(self, *answers):
        def download(_url, target, _digest, size, **_options):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"x" * size)

        def run(command, *_options):
            if "venv" in command:
                setup.python().parent.mkdir(parents=True)
                setup.python().touch()

        with patch.object(setup, "_interpreter", return_value="py"), \
                patch.object(setup, "_download", side_effect=download) as fetch, \
                patch.object(setup, "_run", side_effect=run) as process:
            said = [self.peers.handle(line) for line in ("/voice", *answers)]
            return said, fetch, process

    def test_nothing_happens_without_a_yes(self):
        said, fetch, process = self.voice("")
        self.assertIn("[y/N]", said[0])
        self.assertEqual(said[1], "Nothing was downloaded.")
        fetch.assert_not_called()
        process.assert_not_called()
        self.speech.assert_not_called()

    def test_install_toggle_and_repair_only_what_changed(self):
        said, fetch, process = self.voice("y")
        self.assertIn("Voice on.", said[1])
        self.assertEqual(fetch.call_args.args[0], "https://h/x.bin")
        self.assertIn("--require-hashes", process.call_args.args[0])
        worker_process = self.peers.voice
        self.assertFalse(worker_process.looping)
        self.assertIn("Speak after each reply.", self.peers.handle("/listen"))
        self.assertTrue(worker_process.looping)
        self.peers.talking = ("key", "Mira")
        self.assertIn("/leave", self.peers.handle("/listen"))
        self.peers.talking = None
        self.assertEqual(self.voice()[0], ["Voice off."])
        worker_process.close.assert_called_once_with()
        self.assertIn("Voice on.", self.voice()[0][0])  # installed: no question
        self.peers.close_voice()
        (setup.models() / "a/x.bin").write_bytes(b"xxy")  # same size, different content
        _, fetch, process = self.voice("y")
        fetch.assert_called_once()
        process.assert_not_called()
        self.peers.close_voice()
        with patch.object(setup, "_fingerprint", return_value=b"newer pins"):
            self.assertIn("Audio packages", self.voice()[0][0])

    def test_duplex_needs_a_terminal_that_can_be_interrupted(self):
        self.voice("y")
        turns = self.peers.voice
        self.assertIn("full-screen", self.peers.handle("/duplex"))
        self.assertIs(self.peers.voice, turns)
        self.peers.on_speech = Mock()
        with patch.object(setup, "_interpreter", return_value="py"):
            self.assertIn("microphone stays open", self.peers.handle("/duplex"))
        both = self.peers.voice
        self.assertTrue(both.duplex)
        turns.close.assert_called_once_with()
        self.peers.handle("/duplex")
        self.assertIs(self.peers.voice, both)
        self.assertIn("Speak after each reply", self.peers.handle("/listen"))  # the other audio streams
        both.close.assert_called_once_with()
        self.assertFalse(self.peers.voice.duplex)
        self.assertTrue(self.peers.voice.looping)

    def test_failed_start_leaves_no_worker(self):
        self.voice("y")
        self.peers.close_voice()
        broken = Mock(problem="")
        broken.ready.side_effect = RavenError("Audio failed.")
        self.speech.side_effect = lambda *_args, **_options: broken
        self.assertEqual(self.voice()[0], ["Audio failed."])
        self.assertIsNone(self.peers.voice)
        broken.close.assert_called_once_with()

    def test_voice_closes_for_a_model_that_needs_the_memory(self):
        self.peers.voice = running = Mock(problem="")
        self.assertIsNone(self.peers.voice_problem())
        self.peers.manager = Mock()
        self.assertIn("memory", self.peers.voice_problem())
        running.close.assert_called_once_with()

    @unittest.skipUnless(os.name == "posix", "POSIX links")
    def test_models_are_never_written_through_a_link_that_leaves_raven(self):
        with TemporaryDirectory() as outside:
            setup.models().mkdir(parents=True)
            (setup.models() / "a").symlink_to(outside)
            said, fetch, _ = self.voice()
        self.assertIn("outside Raven", said[0])
        fetch.assert_not_called()

    def test_unsupported_host(self):
        with patch.object(setup, "supported", return_value=False):
            self.assertIn("Apple Silicon", self.voice()[0][0])

    @unittest.skipUnless(os.name == "posix", "POSIX links")
    def test_a_linked_environment_is_never_deleted(self):
        kept = self.root / "project"
        kept.mkdir()
        (self.root / setup.ENVIRONMENT).symlink_to(kept)
        with self.assertRaisesRegex(RavenError, "link"):
            setup._install_packages("py", None, lambda _message: None)
        self.assertTrue(kept.is_dir())


class HostTests(unittest.TestCase):
    def test_supported_hosts(self):
        self.assertTrue(setup.supported("darwin", "arm64", "15.0"))
        for host in (("darwin", "arm64", "14.7"), ("darwin", "x86_64", "15.0"), ("linux", "aarch64", "")):
            self.assertFalse(setup.supported(*host))
