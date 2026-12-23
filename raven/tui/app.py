"""Terminal owner. Workers post stream fragments and results back to its event loop."""
import asyncio
from concurrent.futures import Future
from contextlib import suppress
from functools import partial
from pathlib import Path
import sys
import threading
import time

from raven.authorization import ActionClass, AuthorizationDecision
from raven.chat.context_projection import context_failure_outcome
from raven.chat.lifecycle import call_on_owner
from raven.chat.session import ArchiveCapacityError
from raven.engine.control import _confirm_idle
from raven.errors import RavenError, StreamCleanupError
from raven.models import performance
from raven.peers.console import Peers, format_ms
from raven.glyphs import _select_glyphs
from raven.text import _sanitize
from raven.voice.interrupt import interruption, nothing_said
from raven.voice.speech import Unusable
from .commands import WEB_USAGE, _copy_to_clipboard
from .composer import Composer
from .dependencies import _load_tui
from .foreground import Foreground, InteractiveSession
from .layout import _join_visual_lines, _truncate_width
from .render import (ConversationEntry, _format_welcome_card, _format_user_turn,
                     _format_turn_footer, _format_turn_footer_text, _format_help_block,
                     _format_model_block, _format_message, _format_event, _format_delivery,
                     _format_conversation, _format_operation, _format_verdict)
from .selector import ModelPicker, RuntimePicker
from .stream import _StreamBlockCommitter
from .view import build_application

HOLD_SECONDS = 15  # an answer on hold is dropped after this


def _tui(port, alias, child, label, *, max_tokens, manager=None, agent=None):
    _load_tui()
    chat = InteractiveSession(manager, agent, max_tokens)
    return Terminal(chat, (port, alias, child, label)).run()


def _label(name):
    return _sanitize(name).replace("\n", " ").replace("\t", " ")


class Terminal:
    def __init__(self, chat, runtime):
        from prompt_toolkit.application import get_app_session

        self.chat = chat
        self.pending_notice = None
        self.conversations: dict[str | None, list[ConversationEntry]] = {None: []}
        self.seeded_rowid: dict[str, int] = {}
        self.peer_disconnected: set[str] = set()
        self.peers = Peers(chat.manager, lambda msg: self.post(self.peer_notice, msg),
                           lambda msg: self.post(self.update_status, _label(msg)),
                           on_event=lambda ev: self.post(self.peer_event, ev),
                           on_speech=lambda *heard: self.post(self.overheard, *heard))
        self.spoken_next = None  # said over an answer that is still being cancelled
        self.runtime = runtime
        self.label = _label(runtime[3])
        output = get_app_session().output
        self.glyphs = _select_glyphs(output.encoding() if hasattr(output, "encoding") else None)
        self.composer = Composer()
        self.stream = _StreamBlockCommitter(self.glyphs)
        self.picker = None
        self.switching = None
        self.status = "Ready"
        self.fatal = ""
        self.worker = None
        self.foreground = None
        self.cancel_event = threading.Event()
        self.approval: Future | None = None
        self.ticker = self.alarm = None
        self.started = self.notice_until = 0.0
        self.submitted = 0.0
        self.first_visible = None
        self.spinner_tick = 0
        self.notice_text = self.last_reply = ""
        self.turns = self.input_tokens = self.output_tokens = 0
        self.app = build_application(self)

    @property
    def busy(self):
        return self.status != "Ready"

    @property
    def online(self) -> bool:
        return self.peers.network is not None

    def run(self):
        self.emit(_format_welcome_card(self.size()[0], self.glyphs))
        try:
            result = self.app.run(pre_run=lambda: self.app.loop.call_soon(self.begin_startup))
        finally:
            self.cancel()
            if self.alarm is not None:
                self.alarm.cancel()
            if self.ticker is not None:
                self.ticker.cancel()
            self.join_worker()
            self.peers.close()
            self.peers.close_voice()
        if self.fatal:
            print(_sanitize("Error: " + self.fatal), file=sys.stderr)
        return result

    def begin_startup(self):
        self.loop = self.app.loop
        if self.chat.manager and self.chat.manager.begin_startup():
            self.refresh()

    def size(self):
        size = self.app.output.get_size()
        return max(20, size.columns), max(10, size.rows)

    def preview_size(self):
        cols, rows = self.size()
        return cols, max(4, rows - 9)

    def menu(self):
        return [] if self.busy or self.picker else self.composer.matches()

    def notice(self, message, seconds=3.0):
        self.notice_text = message
        self.notice_until = time.monotonic() + seconds
        self.refresh()

    def refresh(self):
        loop = self.app.loop
        if loop and (self.ticker is None or self.ticker.done()):
            self.ticker = loop.create_task(self.tick())
        self.app.invalidate()

    async def tick(self):
        while self.app.is_running:
            if self.notice_text and time.monotonic() >= self.notice_until:
                self.notice_text = ""
                self.app.invalidate()
            preparing = self.chat.manager and self.chat.manager.startup_phase
            if not self.busy and not self.notice_text and not preparing:
                self.app.invalidate()
                return
            if self.busy or preparing:
                self.spinner_tick = (self.spinner_tick + 1) % len(self.glyphs.spinner)
                self.app.invalidate()
            await asyncio.sleep(0.1)

    def emit(self, fragments, *, clear=False):
        from prompt_toolkit.formatted_text import FormattedText

        if not fragments and not clear:
            self.app.invalidate()
            return
        if self.app.is_running and self.app.renderer.last_rendered_screen is not None:
            self.app.renderer.erase()
        if clear:
            self.app.output.erase_screen()
            self.app.output.cursor_goto(0, 0)
            self.app.output.flush()
        if fragments:
            self.app.print_text(FormattedText(fragments))
        if self.app.is_running:
            self.app._request_absolute_cursor_position()
            self.app._redraw()

    def clear_screen(self):
        header = _format_welcome_card(self.size()[0], self.glyphs) if self.active_recipient() is None else []
        self.emit(header, clear=True)

    def active_recipient(self):
        return self.peers.talking[0] if self.peers.talking else None

    def recipient_name(self):
        name = _label(self.peers.talking[1]) if self.peers.talking else "Raven"
        cols = self.size()[0]
        return _truncate_width(name, max(8, cols // 2), self.glyphs.ellipsis) if cols < 50 else name

    def ensure_peer_seeded(self, key, name):
        if key not in self.conversations:
            rows = self.peers.peer_history(key)
            self.conversations[key] = [
                ConversationEntry("message", text, sender="You" if outgoing else name)
                for _, outgoing, text in rows
            ]
            self.seeded_rowid[key] = max((rowid for rowid, _, _ in rows), default=0)
        return self.conversations[key]

    def _sync_resumed_raven_history(self):
        entries = self.conversations[None]
        if not any(e.kind == "message" for e in entries) and self.chat.history.state.turns:
            for turn in self.chat.history.state.turns:
                entries.append(ConversationEntry("message", turn.user, sender="You"))
                entries.append(ConversationEntry("message", turn.assistant, sender="Raven", markdown=True))

    def render_active_conversation(self):
        key = self.active_recipient()
        width = self.size()[0]
        if key is None:
            self._sync_resumed_raven_history()
            fragments = _format_conversation(
                self.conversations[None], width, self.glyphs,
                header=_format_welcome_card(width, self.glyphs),
                online=self.online,
            )
        else:
            name = self.peers.talking[1]
            entries = self.ensure_peer_seeded(key, name)
            if entries:
                fragments = _format_conversation(entries, width, self.glyphs, online=True)
            else:
                fragments = _format_event("info", f"No messages with {name} yet.")
        self.emit(fragments, clear=True)

    def switch_recipient(self, direction):
        if not self.online:
            return
        items = self.peers.recipients()
        if len(items) <= 1:
            return
        current = self.active_recipient()
        keys = [k for k, _ in items]
        idx = keys.index(current) if current in keys else 0
        next_key, next_name = items[(idx + direction) % len(items)]
        if next_key == current:
            return
        self.peers.talking = None if next_key is None else (next_key, next_name)
        if self.peers.talking:
            self.close_microphone()
        self.notice_text = ""
        self.render_active_conversation()

    def dismiss_peer_dialog(self):
        self.peers.dismiss()
        self.emit(_format_event("info", "Cancelled."))

    def schedule(self, fire=False):
        if self.alarm:
            self.alarm.cancel()
            self.alarm = None
        if not self.app.loop or self.busy:
            return
        if self.pending_notice:
            message, self.pending_notice = self.pending_notice, None
            self.peer_notice(message)
        owner = self.chat.owner
        if owner.agenda and (self.picker or self.composer.buffer.text):
            owner.agenda.last_input = time.time()
        delay, message = owner.timer(fire=fire)
        if message:
            self.emit([("class:muted", "  " + _sanitize(message) + "\n\n")])
        if delay is not None:
            self.alarm = self.app.loop.call_later(min(delay, 3600), self.schedule, True)

    def peer_notice(self, message, *, level="info"):
        if self.approval is not None:
            self.notice("Message received. Switch recipient after approval.")
            return
        self.emit(_format_event(level, message))

    def _can_emit_live(self):
        return self.approval is None and not self.busy and not self.peers.dialog

    def peer_event(self, event):
        kind = event[0]
        if kind == "message":
            _, peer_key, peer_name, text, rowid = event
            active = (self.active_recipient() == peer_key)
            sender = self.peers.talking[1] if active else peer_name
            if peer_key in self.conversations:
                if rowid == 0 or rowid > self.seeded_rowid.get(peer_key, 0):
                    self.seeded_rowid[peer_key] = max(self.seeded_rowid.get(peer_key, 0), rowid)
                    self.conversations[peer_key].append(ConversationEntry("message", text, sender=sender))
                else:
                    return
            elif active:
                self.ensure_peer_seeded(peer_key, sender)
            if active and self._can_emit_live():
                self.emit(_format_message(sender, text, self.size()[0], self.glyphs))
                return
            label = f"New message from {_label(peer_name)}."
            self.notice(label, 5.0)
            if not active and self._can_emit_live():
                self.emit(_format_event("info", label))
        elif kind == "ai_answered":
            _, peer_key, peer_name, sender_kind, reply_text = event
            who = f"{peer_name}'s Raven (AI)" if sender_kind == "raven" else peer_name
            if peer_key in self.conversations:
                self.conversations[peer_key].append(ConversationEntry("message", reply_text, sender="Your Raven (AI)"))
            if self.active_recipient() == peer_key and self._can_emit_live():
                self.emit(_format_message("Your Raven (AI)", reply_text, self.size()[0], self.glyphs))
            else:
                label = f"Your Raven (AI) answered {_label(who)}."
                self.notice(label, 4.0)
                if self._can_emit_live():
                    self.emit(_format_event("info", label))
        elif kind == "system":
            _, level, text = event
            if self.approval is not None or self.busy:
                self.notice(_label(text), 5.0)
                return
            self.emit(_format_event(level, text))

    def send_peer_message(self, prompt):
        if self.peers.talking is None:
            return
        key, name = self.peers.talking
        entries = self.ensure_peer_seeded(key, name)
        entry = ConversationEntry("message", prompt, sender="You", delivery=("sending", "Sending..."))
        entries.append(entry)
        self.notice_text = ""
        self.emit(_format_message("You", prompt, self.size()[0], self.glyphs))

        def work():
            outcome = self.peers.send_message(key, name, prompt, cancel=self.cancel_event)
            self.post(self.finish_peer_send, key, name, entry, outcome)

        self.launch(work, "Sending...", threading.Event())

    def finish_peer_send(self, key, name, entry, outcome):
        self.join_worker()
        self.status = "Ready"
        entries = self.conversations.setdefault(key, [])
        active = (self.active_recipient() == key)
        fragments: list[tuple[str, str]] = []
        if outcome.status == "delivered":
            if outcome.rowid:
                self.seeded_rowid[key] = max(self.seeded_rowid.get(key, 0), outcome.rowid)
            label = f"Delivered {self.glyphs.dot} {format_ms(outcome.ms)}"
            if outcome.path:
                label += f" {self.glyphs.dot} {outcome.path}"
            entry.delivery = ("delivered", label)
            fragments.extend(_format_delivery("delivered", label, blank_before=True, blank_after=True))
            if key in self.peer_disconnected:
                self.peer_disconnected.discard(key)
                entries.append(ConversationEntry("event", "Connection restored.", level="success"))
                fragments.extend(_format_event("success", "Connection restored.", blank_before=False, blank_after=True))
        elif outcome.status == "ai_reply":
            entry.delivery = None
            if outcome.crafted:
                entries.append(ConversationEntry("message", outcome.crafted, sender="Your Raven (AI)"))
                fragments.extend(_format_message("Your Raven (AI)", outcome.crafted, self.size()[0], self.glyphs))
            footer = f"Responded {self.glyphs.dot} {format_ms(outcome.ms)}"
            ai_sender = f"{name}'s Raven (AI)"
            entries.append(ConversationEntry("message", outcome.answer, sender=ai_sender, footer=footer))
            fragments.extend(_format_message(ai_sender, outcome.answer, self.size()[0], self.glyphs))
            fragments.extend(_format_event("delivery", footer, blank_before=True, blank_after=True))
        elif outcome.status == "unconfirmed":
            entry.delivery = ("unconfirmed", "Warning: Delivery unconfirmed.")
            fragments.extend(_format_delivery("unconfirmed", "Warning: Delivery unconfirmed.", blank_before=True, blank_after=True))
            if outcome.disconnected and key not in self.peer_disconnected:
                self.peer_disconnected.add(key)
                entries.append(ConversationEntry("event", "Warning: Connection interrupted.", level="warn"))
                fragments.extend(_format_event("warn", "Warning: Connection interrupted.", blank_before=False, blank_after=True))
        elif outcome.status == "usage":
            entry.delivery = ("unconfirmed", f"Warning: {outcome.detail}")
            fragments.extend(_format_event("warn", outcome.detail, blank_before=True, blank_after=True))
        else:
            err_label = f"Error: {outcome.detail}"
            entry.delivery = ("failed", err_label)
            if outcome.disconnected and key not in self.peer_disconnected:
                self.peer_disconnected.add(key)
                entries.append(ConversationEntry("event", "Warning: Connection interrupted.", level="warn"))
                fragments.extend(_format_delivery("failed", err_label, blank_before=True, blank_after=False))
                fragments.extend(_format_event("warn", "Warning: Connection interrupted.", blank_before=False, blank_after=True))
            else:
                fragments.extend(_format_delivery("failed", err_label, blank_before=True, blank_after=True))
        if active and fragments:
            self.emit(fragments)
        else:
            self.app.invalidate()
        self.schedule()

    def peer_command(self, line):
        was_online = self.online
        voice = self.peers.voice
        looping = voice is not None and voice.looping

        def work():
            message = self.peers.handle(line, self.cancel_event)
            self.post(self.finish_peer, message, was_online)
            if self.peers.voice and self.peers.voice.looping and not looping:
                self.post(self.listen_again)

        self.launch(work, "Connecting...", threading.Event())

    def finish_peer(self, message, was_online=False):
        self.join_worker()
        self.status = "Ready"
        if self.chat.manager:
            self.runtime = self.chat.manager.runtime
            self.label = _label(self.runtime[3] if self.runtime else self.chat.manager.idle_label)
        if self.peers.talking:
            self.close_microphone()
        self.chat.set_spoken(self.peers.voice is not None)
        became_online = not was_online and self.online
        if self.peers.last_offline:
            self.peers.last_offline = False
            self.conversations = {None: self.conversations[None]}
            self.seeded_rowid.clear()
            self.peer_disconnected.clear()
            self.render_active_conversation()
            self.emit(_format_event("info", message))
        elif self.peers.last_removed:
            removed = self.peers.last_removed
            self.peers.last_removed = None
            self.conversations.pop(removed, None)
            self.seeded_rowid.pop(removed, None)
            self.peer_disconnected.discard(removed)
            if self.peers.talking is None:
                self.render_active_conversation()
            self.emit(_format_event(self.peers.last_level, message))
        elif self.peers.last_connected:
            key, name, state, _just = self.peers.last_connected
            self.peers.last_connected = None
            entries = self.ensure_peer_seeded(key, name)
            conn_text = f"Connected to {name}."
            if not entries or entries[-1].kind != "event" or entries[-1].text != conn_text:
                entries.append(ConversationEntry("event", conn_text, level="success"))
            if state == "online+ai":
                ai_hint = "Raven AI available. Use @raven or @ravens."
                if entries[-1].text != ai_hint:
                    entries.append(ConversationEntry("event", ai_hint, level="info"))
            self.render_active_conversation()
        elif message == "Returned to personal Raven.":
            self.render_active_conversation()
        else:
            if became_online:
                self.render_active_conversation()
            self.peer_notice(message, level=self.peers.last_level)
        self.schedule()

    def command(self, line):
        cmd = line.casefold()
        head = cmd.partition(" ")[0]
        manager = self.chat.manager
        if cmd.split()[:1] == ["/debug"]:
            from raven import telemetry
            self.emit(_format_event("info", telemetry.command(line)))
            return True
        if self.peers.handles(line):
            self.chat.owner.draft = None
            self.peer_command(line)
            return True
        if cmd in ("/chat", "/help"):
            self.peers.dismiss()
        if cmd == "/chat":
            was_peer = self.peers.talking is not None
            self.peers.talking = None
            if was_peer:
                self.render_active_conversation()
        if cmd in ("/help", "/clear", "/status", "/model"):
            self.notice_text = ""
        if self.peers.talking is not None and head not in ("/exit", "/quit", "/help", "/clear", "/copy", "/model", "/models", "/runtime", "/status", "/chat"):
            if head in ("/reset", "/workspace", "/web") or head in self._owner_commands():
                self.emit(_format_event("info", "Switch to Raven (Up/Down) before using personal Raven commands."))
                return True
            return False
        turns_before = len(self.chat.history.state.turns)
        feedback = self.chat.owner.command(line, self.chat.agent, self.chat.history)
        if feedback is not None:
            self.schedule()
            if len(self.chat.history.state.turns) > turns_before:
                self._sync_resumed_raven_history()
                self.render_active_conversation()
            self.emit(_format_event("info", feedback))
            return True
        feedback = self.chat.workspace_command(line)
        if feedback is not None:
            if head in ("/workspace", "/recipe"):
                self.emit(_format_event("info", feedback))
            else:
                self.notice(_sanitize(feedback), 3.5)
        elif cmd in ("/exit", "/quit"):
            self.app.exit(result=0)
        elif cmd == "/help":
            self.emit(_format_help_block(self.glyphs))
        elif cmd == "/web":
            self.emit(_format_event("info", WEB_USAGE))
        elif cmd == "/clear":
            self.clear_screen()
        elif cmd == "/reset":
            self.chat.reset()
            self.conversations[None].clear()
            self.composer.reset()
            self.composer.history.clear()
            self.last_reply = ""
            self.turns = self.input_tokens = self.output_tokens = 0
            self.notice("Conversation reset.", 3.5)
        elif cmd == "/copy":
            self.notice(_copy_to_clipboard(self.last_reply)[1], 3.5)
        elif head == "/runtime":
            try:
                picker = RuntimePicker(manager)
                if value := cmd.partition(" ")[2].strip():
                    self.apply_selection(picker.settings(value))
                else:
                    self.picker = picker
            except RavenError as error:
                self.notice(str(error), 5.0)
        elif cmd in ("/model", "/models") and manager:
            self.picker = ModelPicker(manager)
        elif cmd == "/status" and manager and (manager.starting or manager.runtime is None):
            details = manager.startup_status() or manager.idle_label
            self.peer_notice(f"{details}\n{self.chat.history.status()}\n{self.chat.owner.status()}\n"
                             f"{self.chat.tools_status()}")
        elif cmd in ("/model", "/status"):
            session = self.chat.history
            limit = min(self.chat.max_tokens, session.context_size // 2)
            label = manager.runtime[3] if manager else self.label
            fragments = _format_model_block(label, limit, self.turns, self.input_tokens,
                                            self.output_tokens, self.glyphs, session.context_size,
                                            manager.status_lines() if manager else None)
            fragments.append(("class:muted", "  Context: " + session.status() + "\n\n"))
            fragments.append(("class:muted", "  " + _sanitize(self.chat.owner.status()) + "\n"))
            for line in self.chat.tools_status().splitlines():
                fragments.append(("class:muted", "  " + _sanitize(line) + "\n"))
            if manager:
                if details := manager.startup_status():
                    fragments.append(("class:muted", "  " + _sanitize(details) + "\n"))
                if state := manager.speculative_status():
                    fragments.append(("class:muted", "  Speculative: " + _sanitize(state) + "\n"))
                fragments.append(("class:muted", "  " + performance.summary(manager.running_settings) + "\n\n"))
            self.emit(fragments)
        else:
            return False
        return True

    @staticmethod
    def _owner_commands():
        from raven.owner.console import COMMANDS as OWNER_COMMANDS
        return OWNER_COMMANDS

    def post(self, callback, *args):
        with suppress(RuntimeError):  # owner loop already closed
            self.loop.call_soon_threadsafe(callback, *args)

    def join_worker(self):
        if self.worker is not None and self.worker.ident is not None:
            self.worker.join()
        self.worker = None

    def launch(self, target, status, cancel_event, *, submitted=None):
        self.loop = self.app.loop
        self.started = time.monotonic() if submitted is None else submitted
        self.status = status
        self.cancel_event = cancel_event
        self.refresh()
        self.worker = threading.Thread(target=target, daemon=True)
        try:
            self.worker.start()
        except BaseException:
            self.cancel()
            self.join_worker()
            if self.foreground:
                self.foreground.finish(fatal=True)
            raise

    def cancel(self):
        self.spoken_next = None
        if self.foreground:
            self.foreground.cancel()
            if self.peers.voice:
                self.peers.voice.hush()
        else:
            self.cancel_event.set()
        self.status = "Cancelling..."
        self.resolve_approval(False, "Cancelled by user.")
        self.app.invalidate()

    def select_model(self):
        if not self.picker.choices:
            try:
                self.picker.open_category()
            except (OSError, RavenError) as error:
                self.notice(_sanitize(str(error)), 5.0)
            return
        try:
            settings = self.picker.settings()
        except RavenError as error:
            self.notice(str(error), 5.0)
            return
        self.apply_selection(settings)

    def apply_selection(self, settings):
        self.switching = _label(Path(settings.model).stem)
        self.picker = None
        self.composer.reset()
        self.launch(partial(self.switch_model, settings), "Loading model...", threading.Event())

    def switch_model(self, settings):
        try:
            self.peers.prepare_voice_for_switch(settings)
            ok, message = self.chat.manager.switch(settings, cancel_event=self.cancel_event)
        except (Exception, KeyboardInterrupt) as error:
            ok, message = False, str(error) or "Model change cancelled."
        self.post(self.finish_switch, ok, message)

    def finish_switch(self, ok, message):
        self.join_worker()
        self.switching = None
        self.status = "Ready"
        self.schedule()
        self.runtime = self.chat.manager.runtime
        self.label = _label(self.runtime[3] if self.runtime else self.chat.manager.idle_label)
        self.emit(_format_event("success" if ok else "error", message))
        if problem := self.peers.voice_problem():
            self.peer_notice(problem, level="warn")

    def authorize(self, request):
        decision = Future()
        self.post(self.request_approval, request, decision)
        while not self.cancel_event.is_set():
            try:
                return decision.result(timeout=0.1)
            except TimeoutError:
                continue
        return AuthorizationDecision(False, "Cancelled.")

    def request_approval(self, request, decision):
        if self.composer.buffer.text:
            decision.set_result(AuthorizationDecision(False, "Unsent text in composer. Finish typing before approval."))
            return
        if self.peers.talking or self.peers.dialog:
            decision.set_result(AuthorizationDecision(False, "Direct chat active. Leave it before tool approvals."))
            return
        if self.cancel_event.is_set():
            decision.set_result(AuthorizationDecision(False, "Cancelled."))
            return
        self.approval = decision
        tag = "DESTRUCTIVE APPROVAL" if request.action_class == ActionClass.DESTRUCTIVE else "APPROVAL"
        fragments = [("class:warn", f"  [{tag}] {_sanitize(request.summary)}\n")]
        fragments.extend(("class:muted", f"    {_sanitize(line)}\n") for line in request.preview.splitlines()[:6])
        fragments.append(("class:warn", "  Press y to allow, n or Esc to deny.\n"))
        self.status = "Awaiting approval [y/n]..."
        self.emit(fragments)

    def resolve_approval(self, approved, reason=""):
        if self.approval is None:
            return
        self.approval.set_result(AuthorizationDecision(approved, reason))
        self.approval = None
        self.update_status("Running tool..." if approved else "Generating...")

    def update_status(self, value):
        if self.status != "Cancelling...":
            self.status = value
            self.refresh()

    def stream_text(self, chunk):
        size = self.preview_size()
        fragments = self.stream.feed(chunk, *size)
        if fragments:
            self.emit(fragments)
        elif self.first_visible is None and self.stream.render_live(*size):
            self.app._redraw()
        else:
            return  # The busy ticker already redraws the live preview every 100 ms.
        if self.first_visible is None:
            self.first_visible = time.monotonic()

    def tool_event(self, event):
        if event.state:
            self.post(self.show_operation, event)

    def show_operation(self, event):
        self.conversations[None].append(ConversationEntry("operation", "", operation=event))
        self.emit(_format_operation(event, self.size()[0], self.glyphs))

    def can_listen(self):
        return self.peers.voice is not None and self.peers.talking is None  # recordings are for Raven only

    def close_microphone(self):
        """End /duplex. Ending its process is the certain way to close the microphone."""
        if self.peers.voice is None or not self.peers.voice.duplex:
            return False
        self.peers.close_voice()
        self.chat.set_spoken(False)
        self.notice("Microphone closed. /duplex opens it again.", 5.0)
        return True

    def overheard(self, voice, number, heard):
        """/duplex: somebody spoke. Playback is paused until voice.release()."""
        if voice is not self.peers.voice:
            return  # from a session that was closed meanwhile
        if heard is None:
            voice.speaking()  # reads why it ended
            if problem := self.peers.voice_problem():
                self.chat.set_spoken(False)
                self.peer_notice(problem, level="error")
            return
        if not self.can_listen():
            self.close_microphone()
            return
        if heard["forgets"] != voice.forgets:
            return  # said before the message that was typed since
        voice.heard, text = number, heard["text"]
        answering = self.foreground is not None
        if (self.composer.buffer.text or self.approval is not None or self.picker or self.peers.dialog
                or (self.busy and not answering)):
            voice.release()  # speech never answers a question on screen
            return
        if answering or voice.speaking():
            action = interruption(text, heard["seconds"], " ".join(voice.said))
        else:
            action = "ignore" if nothing_said(text, heard["seconds"]) else "ask"
        if action == "ask":
            try:
                text = voice.message(text)
            except Unusable as error:
                self.notice(_label(str(error)), 5.0)
                action = "ignore"
        if action == "hold" or (action == "ignore" and voice.held):
            if not voice.held:
                voice.held = object()
                self.app.loop.call_later(HOLD_SECONDS, self.end_hold, voice, voice.held)
                self.notice("Waiting. Say \"lanjut\" to continue.", HOLD_SECONDS)
            return
        if action in ("stop", "ask"):
            if answering:
                self.cancel()
                self.spoken_next = text if action == "ask" else None
            else:
                voice.hush()
        voice.release()
        self.notice_text = ""
        if action == "ask" and not answering:
            self.submit_speech(text)

    def submit_speech(self, text):
        if self.peers.voice.duplex and self.composer.buffer.text:
            return  # typing may have begun while cancelling the previous answer
        self.chat.owner.draft = None
        self.composer.remember(text)
        self.start_turn(text, submitted=time.monotonic())

    def end_hold(self, voice, held):
        if voice is self.peers.voice and voice.held is held:
            self.cancel() if self.foreground else voice.hush()

    def listen(self):
        voice, cancel = self.peers.voice, threading.Event()
        if voice.duplex:
            return  # already listening

        def work():
            try:
                text = voice.converse(cancel, lambda status: self.post(self.update_status, status),
                                      lambda message: self.post(self.peer_notice, message))
                problem = ""
            except (Exception, KeyboardInterrupt) as error:
                text, problem = "", str(error)
            self.post(self.finish_listen, text, problem)

        self.launch(work, "Listening...", cancel)

    def finish_listen(self, text, problem):
        """Speech goes straight to the model as a message. It never passes through command handling."""
        self.join_worker()
        self.status = "Ready"
        self.schedule()
        if failure := self.peers.voice_problem():
            self.peer_notice(failure, level="error")
        elif text and not self.cancel_event.is_set():
            self.submit_speech(text)
        else:
            self.peers.voice.looping = False
            self.notice(_label(problem or "Listening stopped. Press Enter to speak."), 5.0)

    def listen_again(self):
        voice = self.peers.voice
        if voice and voice.looping and self.can_listen() and not self.busy:
            self.listen()

    def load_local(self, prompt):
        try:
            self.chat.manager.ensure_local(self.cancel_event)
        except (Exception, KeyboardInterrupt) as error:
            self.post(self.finish_load, prompt, str(error) or "Cancelled.")
        else:
            self.post(self.finish_load, prompt, None)

    def finish_load(self, prompt, error):
        self.join_worker()
        self.status = "Ready"
        self.schedule()
        self.runtime = self.chat.manager.runtime
        if error or self.cancel_event.is_set():
            self.peer_notice(f"{error or 'Cancelled.'} Use /model for setup or another model.")
            return
        self.label = _label(self.runtime[3])
        if self.chat.manager.notice:
            self.peer_notice(self.chat.manager.notice)
        self.start_turn(prompt, submitted=self.submitted)

    def start_turn(self, prompt, *, submitted):
        if self.peers.talking is not None:
            return
        self.submitted = submitted
        if problem := self.peers.inference_problem():
            self.peer_notice(problem, level="warn")
            return
        manager = self.chat.manager
        if manager:
            if manager.starting or manager.runtime is None:
                self.launch(partial(self.load_local, prompt), manager.startup_phase or "Loading model...",
                            threading.Event(), submitted=submitted)
                return
            self.runtime = manager.runtime
            self.label = _label(self.runtime[3])
        self.notice_text = ""
        self.stream.reset(sender="Raven" if self.online else None)
        self.first_visible = None
        chat = self.chat
        chat.set_spoken(self.peers.voice is not None)
        try:
            self.foreground = Foreground(chat.manager, chat.history, chat.agent, prompt, chat.max_tokens,
                                         chat.manager is not None and chat.manager.profile.prompt_reuse, owner=chat.owner)
        except StreamCleanupError as exc:
            self.fatal = str(exc)
            self.app.exit(result=1)
            return
        except RavenError as exc:
            self.emit(_format_event("error", str(exc)))
            return
        if self.peers.voice:
            self.peers.voice.begin()
        self.conversations[None].append(ConversationEntry("message", prompt, sender="You"))
        self.emit(_format_user_turn(prompt, self.size()[0], self.glyphs, online=self.online))
        phase = manager.startup_phase if manager and not (self.foreground.web or self.foreground.drafting) else ""
        self.launch(self.generate, phase or "Generating...", self.foreground.cancel_event, submitted=submitted)

    def generate(self):
        port, alias, child, _ = self.runtime
        manager, voice = self.chat.manager, self.peers.voice

        def on_text(text):
            self.post(self.stream_text, text)
            if voice:
                voice.feed(text)

        try:
            reply = self.foreground.generate(
                port, alias, child, on_event=self.tool_event, on_authorize=self.authorize,
                on_owner=lambda action: call_on_owner(self.loop.call_soon_threadsafe, action, self.cancel_event),
                on_text=on_text,
                on_status=lambda status: self.post(self.update_status, status),
                on_notice=lambda message: self.post(self.emit, [("class:warn", _sanitize(message) + "\n")]),
                timeout=manager.profile.turn_seconds if manager else None,
            )
        except (KeyboardInterrupt, Exception) as exc:
            fatal = isinstance(exc, StreamCleanupError) or not isinstance(exc, (KeyboardInterrupt, RavenError))
            error_message = ""
            if not manager and not fatal:
                try:
                    _confirm_idle(port, child)
                except Exception as error:
                    error_message = str(error) or type(error).__name__
            if fatal:
                error_message = str(exc) or type(exc).__name__
            self.post(self.finish_turn, None, exc, error_message)
        else:
            self.post(self.finish_turn, reply)

    def finish_turn(self, reply, failure=None, fatal=""):
        self.join_worker()
        self.fatal = fatal
        if reply is not None and self.cancel_event.is_set():
            reply, failure = None, KeyboardInterrupt()
        committed = False
        try:
            outcome = context_failure_outcome(failure) if failure else None
            committed = self.foreground.finish(reply, outcome=outcome, fatal=bool(self.fatal))
        except ArchiveCapacityError as exc:
            reply, failure = None, exc
        except (RavenError, OSError) as exc:
            self.fatal = str(exc) or type(exc).__name__
            reply = None

        fragments = self.stream.flush(self.size()[0])
        if reply is not None:
            if self.chat.manager:
                performance.record(self.chat.manager.running_settings, reply)
            self.last_reply = reply.text + (f"\n\n{reply.verification_status}" if reply.verification_status else "")
            self.turns += 1
            self.input_tokens += reply.input_tokens or 0
            self.output_tokens += reply.output_tokens or 0
            if fragments:
                self.emit(fragments)
                fragments = []
                if self.first_visible is None:
                    self.first_visible = time.monotonic()
            elapsed = time.monotonic() - self.submitted
            ttft = self.first_visible - self.submitted if self.first_visible is not None else None
            summary, warning = _format_turn_footer_text(elapsed, reply, self.glyphs, ttft=ttft)
            verdict = (reply.verification_status, reply.check_outcome) if reply.verification_status else None
            self.conversations[None].append(
                ConversationEntry("message", reply.text, sender="Raven", markdown=True,
                                  footer=summary, warning=warning, verdict=verdict)
            )
            if verdict:
                fragments.append(("", "\n"))
                fragments.extend(_format_verdict(*verdict, self.size()[0], self.glyphs))
            fragments.extend(_format_turn_footer(elapsed, reply, self.glyphs, ttft=ttft))
        elif failure:
            if fragments or self.stream.started_emitted:
                fragments.append(("", "\n"))
            level, text = self._interruption_event(failure)
            self.conversations[None].append(ConversationEntry("event", text, level=level))
            fragments.extend(self.interruption(failure))
        if self.foreground.storage_notice:
            fragments.extend(_format_event("warn", self.foreground.storage_notice, blank_after=False))
        self.foreground = None
        self.stream.reset()
        self.status = "Ready"
        if voice := self.peers.voice:
            if reply is not None and reply.finish != "length":
                voice.end()
            else:  # an incomplete answer is not read on, and /listen ends with it
                voice.hush()
                voice.looping = False
            if problem := self.peers.voice_problem():
                fragments.extend(_format_event("error", problem))
        self.emit(fragments)
        if self.fatal:
            self.app.exit(result=1)
        elif committed:
            self.chat.after_commit()
        if not self.fatal:
            self.schedule()
            text, self.spoken_next = self.spoken_next, None
            if text and self.can_listen():
                self.submit_speech(text)
            elif reply is not None:
                self.listen_again()

    def _interruption_event(self, failure):
        if isinstance(failure, ArchiveCapacityError):
            return "warn", f"Warning: {_sanitize(str(failure))}"
        if isinstance(failure, KeyboardInterrupt):
            return "warn", "Warning: [Cancelled]"
        message = "Error: [Incomplete response]"
        if isinstance(failure, RavenError):
            message += " " + _sanitize(str(failure))
        return "error", message

    def interruption(self, failure):
        level, message = self._interruption_event(failure)
        if isinstance(failure, ArchiveCapacityError):
            return _format_event("warn", message)
        style = "class:warn" if level == "warn" else "class:error"
        lines = [[(style, message)]]
        actions = self.foreground.completed_actions()
        if actions:
            lines.append([("class:warn", "Warning: Completed before interruption: " + ", ".join(map(_sanitize, actions)))])
        return _join_visual_lines([*lines, []], trailing_newline=True)
