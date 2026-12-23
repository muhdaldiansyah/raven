"""Terminal input, prompt recall and keyboard navigation."""
import time

from .commands import _matching_slash_commands


class Composer:
    def __init__(self):
        from prompt_toolkit.buffer import Buffer
        self.buffer = Buffer(multiline=True)
        self.buffer._history_loaded = True
        self.history = []
        self.index = None
        self.draft = ""
        self.menu_index = 0
        self.dismissed = None
        self.buffer.on_text_changed += self._changed

    def _changed(self, buffer):
        self.menu_index = 0
        if self.dismissed != buffer.text:
            self.dismissed = None
        if self.index is not None and self.history[self.index] != buffer.text:
            self.index = None

    def reset(self):
        self.index = self.dismissed = None
        self.draft = ""
        self.buffer.reset()

    def remember(self, prompt):
        if not self.history or self.history[-1] != prompt:
            self.history.append(prompt)
            del self.history[:-200]

    def matches(self):
        text = self.buffer.text
        return [] if text == self.dismissed else _matching_slash_commands(text)

    def select(self, text):
        from prompt_toolkit.document import Document
        self.buffer.set_document(Document(text, len(text)))

    def move_cursor(self, direction):
        doc = self.buffer.document
        if direction < 0 and doc.cursor_position_row:
            self.buffer.cursor_up(count=1)
        elif direction > 0 and doc.cursor_position_row < doc.line_count - 1:
            self.buffer.cursor_down(count=1)

    def recall(self, direction):
        if self.index is None:
            if direction < 0 and self.history:
                self.draft = self.buffer.text
                self.index = len(self.history) - 1
                self.select(self.history[self.index])
        elif self.index + direction >= len(self.history):
            self.index = None
            self.select(self.draft)
            self.draft = ""
        else:
            self.index = max(0, self.index + direction)
            self.select(self.history[self.index])

    def move(self, direction):
        doc = self.buffer.document
        if direction < 0 and doc.cursor_position_row:
            self.buffer.cursor_up(count=1)
        elif direction > 0 and doc.cursor_position_row < doc.line_count - 1:
            self.buffer.cursor_down(count=1)
        else:
            self.recall(direction)

    def submit(self, ui):
        if ui.picker:
            ui.select_model()
            return
        if ui.busy:
            line = self.buffer.text.strip()
            if line and ui.foreground and ui.approval is None:
                message = ui.peers.during_turn(line)
                if message is not None:
                    if ui.peers.voice:
                        ui.peers.voice.typed()
                    if ui.peers.talking:
                        ui.close_microphone()
                    self.reset()
                    ui.peer_notice(message)
                    return
            ui.notice("Wait for current turn or press Esc to cancel.", 2.0)
            return
        if ui.peers.voice:
            ui.peers.voice.looping = False  # /listen keeps Raven busy, so any input here comes after it
        if matches := self.matches():
            command = matches[self.menu_index % len(matches)][0]
            self.reset()
            ui.command(command)
            return
        doc = self.buffer.document
        if doc.text_before_cursor.endswith("\\") and not doc.text_after_cursor:
            self.buffer.delete_before_cursor(1)
            self.buffer.insert_text("\n")
            return
        prompt = self.buffer.text
        stripped = prompt.strip()
        if not stripped:
            if ui.peers.dialog:
                self.reset()
                ui.peer_command("")
            elif ui.can_listen():
                ui.listen()
            return
        if ui.peers.voice:
            ui.peers.voice.typed()
        submitted = time.monotonic()
        self.reset()
        if ui.peers.dialog is not None and not stripped.startswith("/"):
            ui.peer_command(stripped)
            return
        if stripped.startswith("/"):
            if ui.command(stripped):
                return
            if " " not in stripped and "\n" not in stripped:
                ui.notice(f"Unknown command: {stripped}  (type /help)")
                return
        if ui.peers.talking is not None:
            self.remember(prompt)
            ui.send_peer_message(prompt)
            return
        if ui.command(stripped):
            return
        self.remember(prompt)
        ui.start_turn(prompt, submitted=submitted)


def bindings(ui):
    from prompt_toolkit.filters import Condition
    from prompt_toolkit.key_binding import KeyBindings

    keys = KeyBindings()
    composer = ui.composer
    pending = Condition(lambda: ui.approval is not None)
    selecting = Condition(lambda: bool(ui.picker and ui.picker.choices))

    @keys.add("enter")
    def submit(event):
        composer.submit(ui)

    @keys.add("y", filter=pending)
    @keys.add("Y", filter=pending)
    def approve(event):
        ui.resolve_approval(True)

    @keys.add("n", filter=pending)
    @keys.add("N", filter=pending)
    def deny(event):
        ui.resolve_approval(False, "Denied by user.")

    @keys.add("c-j")
    @keys.add("escape", "enter")
    def newline(event):
        composer.buffer.insert_text("\n")

    @keys.add("tab")
    def complete(event):
        if ui.picker and ui.picker.choices:
            ui.picker.change_runtime(1)
        elif matches := ui.menu():
            composer.select(matches[composer.menu_index % len(matches)][0])

    @keys.add("up")
    @keys.add("down")
    def navigate(event):
        direction = -1 if event.key_sequence[-1].key == "up" else 1
        if ui.picker:
            ui.picker.move(direction)
        elif matches := ui.menu():
            composer.menu_index = (composer.menu_index + direction) % len(matches)
        elif not composer.buffer.text:
            if not ui.busy and ui.approval is None and not ui.peers.dialog and ui.online:
                ui.switch_recipient(direction)
        else:
            composer.move_cursor(direction)

    @keys.add("c-p")
    @keys.add("escape", "up")
    @keys.add("c-n")
    @keys.add("escape", "down")
    def history_nav(event):
        direction = -1 if event.key_sequence[-1].key in ("c-p", "up") else 1
        if ui.picker:
            ui.picker.move(direction)
        elif matches := ui.menu():
            composer.menu_index = (composer.menu_index + direction) % len(matches)
        elif not ui.busy and ui.approval is None:
            composer.recall(direction)

    @keys.add("left", filter=selecting)
    @keys.add("right", filter=selecting)
    def mode(event):
        ui.picker.change_mode(-1 if event.key_sequence[-1].key == "left" else 1)

    @keys.add("escape")
    def escape(event):
        if ui.approval is not None:
            if ui.peers.voice:
                ui.peers.voice.looping = False
            ui.resolve_approval(False, "Denied by user (Esc).")
        elif ui.picker:
            if ui.picker.choices and hasattr(ui.picker, "open_category"):
                ui.picker.choices = ()
            else:
                ui.picker = None
                composer.reset()
        elif ui.busy:
            ui.cancel()
        elif ui.peers.dialog:
            composer.reset()
            ui.dismiss_peer_dialog()
        elif ui.peers.voice and ui.peers.voice.hush():
            pass
        elif ui.menu():
            composer.dismissed = composer.buffer.text
        else:
            ui.close_microphone()

    @keys.add("c-c", eager=True)
    def interrupt(event):
        if ui.picker:
            ui.picker = None
            composer.reset()
        elif ui.busy:
            ui.cancel()
        elif ui.peers.voice and ui.peers.voice.hush():
            pass
        elif composer.buffer.text:
            composer.reset()
            ui.notice(f"Input cleared {ui.glyphs.dot} Press Ctrl+C again to exit")
        elif not ui.close_microphone():
            event.app.exit(result=130)

    @keys.add("c-d")
    def eof(event):
        if not ui.busy and not composer.buffer.text:
            event.app.exit(result=0)

    @keys.add("c-l")
    def clear(event):
        if not ui.busy:
            ui.clear_screen()

    return keys
