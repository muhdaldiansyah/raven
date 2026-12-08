"""Interactive terminal application and event coordination."""
import asyncio
from contextlib import suppress
import os
from pathlib import Path
import sys
import threading
import time

from raven.chat.session import ConversationSession, TurnContext, CONTEXT_SIZE
from raven.chat.turn import Reply, stream_chat
from raven.engine.control import _confirm_idle
from raven.errors import RavenError
from raven.models.manager import ModelManager
from raven.models.registry import ModelSettings, _REASONING_MODES, list_models
from raven.text import _sanitize
from raven.tools.evidence import SearchEvidence
from .dependencies import _load_tui
from .commands import _matching_slash_commands, _copy_to_clipboard
from .layout import _select_glyphs, _tui_style_dict, _merge_fragments, _join_visual_lines, _truncate_width, _display_width
from .stream import _StreamBlockCommitter
from .render import (_format_welcome_card, _format_user_turn, _format_search_result,
                     _format_search_info_line, _format_sources_block, _format_turn_footer,
                     _format_help_block, _format_model_block)


def _tui(port, alias, child, label, *, max_tokens, manager: ModelManager | None = None):
    _load_tui()
    from prompt_toolkit.application import Application, get_app_session
    from prompt_toolkit.buffer import Buffer
    from prompt_toolkit.document import Document
    from prompt_toolkit.filters import Condition
    from prompt_toolkit.formatted_text import FormattedText
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.layout import ConditionalContainer, Dimension, HSplit, Layout, Window
    from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
    from prompt_toolkit.layout.processors import AfterInput, ConditionalProcessor
    from prompt_toolkit.output import ColorDepth
    from prompt_toolkit.styles import Style

    session_output = get_app_session().output
    out_encoding = session_output.encoding() if hasattr(session_output, "encoding") else None
    glyphs = _select_glyphs(out_encoding)
    clean_label = _sanitize(label).replace("\n", " ").replace("\t", " ")
    no_color = "NO_COLOR" in os.environ

    composer_buf = Buffer(multiline=True)
    composer_buf._history_loaded = True

    status = "Ready"
    fatal = ""
    worker: threading.Thread | None = None
    cancel = threading.Event()
    committer = _StreamBlockCommitter(glyphs)
    turn_started = 0.0
    active_query: str | None = None
    search_event_seen = False
    spinner_tick = 0
    notice_text = ""
    notice_until = 0.0
    last_reply_text = ""
    turns_count = 0
    total_in_tokens = 0
    total_out_tokens = 0

    session = ConversationSession()
    prompt_history: list[str] = []
    hist_index: int | None = None
    hist_draft = ""

    model_choices: tuple[Path, ...] = ()
    model_index = 0
    reasoning_choice = "off"
    choosing_model = False
    switching_model = False

    menu_index = 0
    menu_dismissed_text: str | None = None
    ticker_task: asyncio.Task[None] | None = None

    def _on_text_changed(_buf: Buffer) -> None:
        nonlocal menu_index, menu_dismissed_text, hist_index
        menu_index = 0
        if composer_buf.text != menu_dismissed_text:
            menu_dismissed_text = None
        if hist_index is not None and prompt_history[hist_index] != composer_buf.text:
            hist_index = None

    composer_buf.on_text_changed += _on_text_changed

    def _term_size() -> tuple[int, int]:
        size = app.output.get_size()
        return max(20, size.columns), max(10, size.rows)

    def _max_live_lines() -> int:
        _, rows = _term_size()
        return max(4, rows - 9)

    def _active_menu() -> list[tuple[str, str]]:
        if status != "Ready" or choosing_model:
            return []
        text = composer_buf.text
        if menu_dismissed_text is not None and text == menu_dismissed_text:
            return []
        return _matching_slash_commands(text)

    def _set_notice(message: str, seconds: float = 3.0) -> None:
        nonlocal notice_text, notice_until
        notice_text = message
        notice_until = time.monotonic() + seconds
        _ensure_ticker()
        app.invalidate()

    def _ensure_ticker() -> None:
        nonlocal ticker_task
        loop = app.loop
        if loop is None:
            return
        if ticker_task is not None and not ticker_task.done():
            return

        async def _tick() -> None:
            nonlocal spinner_tick, notice_text, notice_until
            try:
                while app.is_running:
                    now = time.monotonic()
                    busy = status != "Ready"
                    has_notice = bool(notice_text) and now < notice_until
                    if notice_text and now >= notice_until:
                        notice_text = ""
                        notice_until = 0.0
                        app.invalidate()
                    if not busy and not has_notice:
                        return
                    if busy:
                        spinner_tick = (spinner_tick + 1) % len(glyphs.spinner)
                        app.invalidate()
                    await asyncio.sleep(0.1)
            except asyncio.CancelledError:
                return

        ticker_task = loop.create_task(_tick())

    def emit_above(fragments: list[tuple[str, str]]) -> None:
        if not fragments:
            return
        if app.is_running and app.renderer.last_rendered_screen is not None:
            app.renderer.erase()
        app.print_text(FormattedText(fragments))
        if app.is_running:
            app._request_absolute_cursor_position()
            app._redraw()

    def clear_screen() -> None:
        cols, _ = _term_size()
        if app.is_running and app.renderer.last_rendered_screen is not None:
            app.renderer.erase()
        app.output.erase_screen()
        app.output.cursor_goto(0, 0)
        app.output.flush()
        app.print_text(FormattedText(_format_welcome_card(cols, glyphs)))
        if app.is_running:
            app._request_absolute_cursor_position()
            app._redraw()

    def on_stream_text(chunk: str) -> None:
        cols, _ = _term_size()
        committed = committer.feed(chunk, cols, _max_live_lines())
        if committed:
            emit_above(committed)
        else:
            app.invalidate()

    def on_status_update(value: str) -> None:
        nonlocal status
        if status != "Cancelling...":
            status = value
            _ensure_ticker()
            app.invalidate()

    def on_search_evt(phase: str, query: str | None, evidence: SearchEvidence | None, seconds: float) -> None:
        nonlocal active_query, search_event_seen, status
        search_event_seen = True
        if phase == "start":
            active_query = query
            app.invalidate()
        elif phase == "done" and evidence is not None:
            active_query = None
            if status != "Cancelling...":
                status = "Generating..."
            emit_above(_format_search_result(query, evidence, seconds, glyphs))

    def on_search_fallback(info: str) -> None:
        if search_event_seen:
            return
        frags = _format_search_info_line(info, glyphs)
        if frags:
            emit_above(frags)

    def finish_turn(
        *,
        reply: Reply | None = None,
        elapsed: float = 0.0,
        notice_lines: list[list[tuple[str, str]]] | None = None,
        error: str = "",
        prompt: str = "",
        context: TurnContext | None = None,
    ) -> None:
        nonlocal status, fatal, active_query, last_reply_text, turns_count, total_in_tokens, total_out_tokens
        if reply is not None and cancel.is_set():
            reply = None
            notice_lines = [[("class:warn", "[Cancelled]")], []]
        if context is not None and reply is not None:
            session.commit(context, prompt, reply.text, finish=reply.finish,
                           evidence=reply.evidence, usage=reply.context_usage)
        elif session.pending is not None:
            session.discard(session.pending)
        cols, _ = _term_size()
        out_frags: list[tuple[str, str]] = []
        flushed = committer.flush(cols)
        out_frags.extend(flushed)
        if reply is not None:
            last_reply_text = reply.text
            turns_count += 1
            total_in_tokens += reply.input_tokens or 0
            total_out_tokens += reply.output_tokens or 0
            out_frags.extend(_format_sources_block(reply.sources, cols, glyphs))
            out_frags.extend(_format_turn_footer(elapsed, reply, glyphs))
        elif notice_lines:
            if flushed or committer.started_emitted:
                out_frags.append(("", "\n"))
            out_frags.extend(_join_visual_lines(notice_lines, trailing_newline=True))

        committer.reset()
        active_query = None
        status = "Ready"
        if out_frags:
            emit_above(out_frags)
        else:
            app.invalidate()
        if error:
            fatal = error
            app.exit(result=1)

    def _run_command(cmd_line: str) -> bool:
        nonlocal notice_text, notice_until, model_choices, model_index, reasoning_choice, choosing_model
        nonlocal last_reply_text, hist_index, hist_draft, turns_count, total_in_tokens, total_out_tokens
        cmd = cmd_line.strip().casefold()
        if cmd in ("/exit", "/quit"):
            app.exit(result=0)
            return True
        if cmd == "/help":
            notice_text, notice_until = "", 0.0
            emit_above(_format_help_block(glyphs))
            return True
        if cmd == "/clear":
            notice_text, notice_until = "", 0.0
            clear_screen()
            return True
        if cmd == "/reset":
            session.reset()
            prompt_history.clear()
            hist_index, hist_draft = None, ""
            last_reply_text = ""
            turns_count = total_in_tokens = total_out_tokens = 0
            _set_notice("Conversation reset.", 3.5)
            return True
        if cmd == "/copy":
            ok, msg = _copy_to_clipboard(last_reply_text)
            _set_notice(msg, 3.5)
            return True
        if cmd in ("/model", "/models") and manager is not None:
            try:
                model_choices = list_models()
            except (OSError, RavenError) as error:
                _set_notice(_sanitize(str(error)), 5.0)
                return True
            if not model_choices:
                _set_notice("No GGUF models found in models/.", 4.0)
                return True
            model_index = next((i for i, p in enumerate(model_choices) if p.name == manager.settings.model), 0)
            reasoning_choice = manager.settings.reasoning
            choosing_model = True
            app.invalidate()
            return True
        if cmd in ("/model", "/status"):
            notice_text, notice_until = "", 0.0
            emit_above(_format_model_block(clean_label, max_tokens, turns_count, total_in_tokens, total_out_tokens, glyphs))
            emit_above([("class:muted", "  Context: " + session.status() + "\n\n")])
            if manager is not None:
                reasoning = manager.settings.reasoning
                tool_state = "unverified" if manager.capabilities.tools is None else ("reported supported" if manager.capabilities.tools else "unavailable")
                emit_above([("class:muted", f"  Reasoning: {reasoning} | Native web tools: {tool_state}\n\n")])
            return True
        return False

    def _finish_model_switch(ok: bool, message: str) -> None:
        nonlocal port, alias, child, label, clean_label, status, switching_model, fatal
        switching_model = False
        status = "Ready"
        if manager.runtime is None:
            fatal = message
            app.exit(result=1)
            return
        port, alias, child, label = manager.runtime
        session.last_usage = None
        clean_label = _sanitize(label).replace("\n", " ").replace("\t", " ")
        emit_above([("class:muted" if ok else "class:warn", "\n" + _sanitize(message) + "\n\n")])
        app.invalidate()

    def _apply_model_selection() -> None:
        nonlocal choosing_model, switching_model, worker, status, turn_started
        settings = ModelSettings(model_choices[model_index].name, reasoning_choice)
        choosing_model = False
        composer_buf.reset()
        if worker is not None:
            worker.join()
        status = "Loading model..."
        switching_model = True
        turn_started = time.monotonic()
        cancel.clear()
        _ensure_ticker()
        loop = app.loop
        def change():
            try:
                ok, message = manager.switch(settings, cancel_event=cancel)
            except Exception as error:
                ok, message = False, str(error)
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(_finish_model_switch, ok, message)
        worker = threading.Thread(target=change, daemon=True)
        worker.start()
        app.invalidate()

    def _start_turn(prompt: str) -> None:
        nonlocal worker, status, turn_started, active_query, search_event_seen, notice_text, notice_until
        cols, _ = _term_size()
        notice_text = ""
        notice_until = 0.0
        committer.reset()
        active_query = None
        search_event_seen = False
        turn_started = time.monotonic()
        status = "Generating..."
        cancel.clear()
        emit_above(_format_user_turn(prompt, cols, glyphs))
        _ensure_ticker()
        loop = app.loop

        def post(callback, *args, **kwargs):
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(lambda: callback(*args, **kwargs))

        context = session.begin()

        def generate() -> None:
            started = time.monotonic()
            try:
                reply = stream_chat(
                    port, alias, prompt,
                    max_tokens=max_tokens,
                    on_text=lambda text: post(on_stream_text, text),
                    on_status=lambda value: post(on_status_update, value),
                    on_search_info=lambda info: post(on_search_fallback, info),
                    on_search_event=lambda p, q, e, s: post(on_search_evt, p, q, e, s),
                    child_poll=child.poll,
                    cancel_event=cancel,
                    tools_enabled=manager is None or manager.capabilities.tools is not False,
                    context=context,
                )
                post(finish_turn, reply=reply, elapsed=time.monotonic() - started, prompt=prompt, context=context)
            except (KeyboardInterrupt, RavenError) as exc:
                if isinstance(exc, KeyboardInterrupt):
                    msg_lines: list[list[tuple[str, str]]] = [
                        [("class:warn", f"{glyphs.tool_warn} "), ("class:warn", "[Cancelled]")],
                        [],
                    ]
                else:
                    msg_lines = [
                        [("class:error", f"{glyphs.tool_warn} "), ("class:error", "[Incomplete response] " + _sanitize(str(exc)))],
                        [],
                    ]
                try:
                    _confirm_idle(port, child)
                except Exception as confirm_err:
                    post(finish_turn, notice_lines=msg_lines, error=str(confirm_err) or type(confirm_err).__name__)
                else:
                    post(finish_turn, notice_lines=msg_lines)
            except Exception as exc:
                msg_lines = [
                    [("class:error", f"{glyphs.tool_warn} "), ("class:error", "[Incomplete response]")],
                    [],
                ]
                post(finish_turn, notice_lines=msg_lines, error=str(exc) or type(exc).__name__)

        worker = threading.Thread(target=generate, daemon=True)
        worker.start()

    keys = KeyBindings()

    @keys.add("enter")
    def submit(event) -> None:
        nonlocal hist_index, hist_draft, menu_dismissed_text
        if choosing_model:
            _apply_model_selection()
            return
        matches = _active_menu()
        if matches:
            selected_cmd = matches[menu_index % len(matches)][0]
            composer_buf.reset()
            hist_index = None
            hist_draft = ""
            menu_dismissed_text = None
            _run_command(selected_cmd)
            return

        if status != "Ready":
            _set_notice("Wait for current turn or press Esc to cancel.", 2.0)
            return

        # Backslash line continuation (like Claude Code): trailing `\` + Enter inserts newline.
        doc = composer_buf.document
        if doc.text_before_cursor.endswith("\\") and not doc.text_after_cursor:
            composer_buf.delete_before_cursor(1)
            composer_buf.insert_text("\n")
            return

        prompt = composer_buf.text
        if not prompt.strip():
            return
        composer_buf.reset()
        hist_index = None
        hist_draft = ""
        menu_dismissed_text = None

        stripped = prompt.strip()
        if _run_command(stripped):
            return
        if stripped.startswith("/") and " " not in stripped and "\n" not in stripped:
            _set_notice(f"Unknown command: {stripped}  (type /help)", 3.0)
            return

        if not prompt_history or prompt_history[-1] != prompt:
            prompt_history.append(prompt)
            if len(prompt_history) > 200:
                del prompt_history[:-200]
        _start_turn(prompt)

    @keys.add("c-j")
    @keys.add("escape", "enter")
    def insert_newline(event) -> None:
        composer_buf.insert_text("\n")

    @keys.add("tab")
    def complete_slash(event) -> None:
        matches = _active_menu()
        if matches:
            selected_cmd = matches[menu_index % len(matches)][0]
            composer_buf.set_document(Document(selected_cmd, len(selected_cmd)))

    @keys.add("up")
    def key_up(event) -> None:
        nonlocal menu_index, hist_index, hist_draft, model_index, reasoning_choice
        if choosing_model:
            model_index = (model_index - 1) % len(model_choices)
            reasoning_choice = manager.settings.reasoning if model_choices[model_index].name == manager.settings.model else "off"
            app.invalidate()
            return
        matches = _active_menu()
        if matches:
            menu_index = (menu_index - 1) % len(matches)
            return
        doc = composer_buf.document
        if doc.cursor_position_row > 0:
            composer_buf.cursor_up(count=1)
            return
        if not prompt_history:
            return
        if hist_index is None:
            hist_draft = composer_buf.text
            hist_index = len(prompt_history) - 1
        elif hist_index > 0:
            hist_index -= 1
        recalled = prompt_history[hist_index]
        composer_buf.set_document(Document(recalled, len(recalled)))

    @keys.add("down")
    def key_down(event) -> None:
        nonlocal menu_index, hist_index, model_index, reasoning_choice
        if choosing_model:
            model_index = (model_index + 1) % len(model_choices)
            reasoning_choice = manager.settings.reasoning if model_choices[model_index].name == manager.settings.model else "off"
            app.invalidate()
            return
        matches = _active_menu()
        if matches:
            menu_index = (menu_index + 1) % len(matches)
            return
        doc = composer_buf.document
        if doc.cursor_position_row < doc.line_count - 1:
            composer_buf.cursor_down(count=1)
            return
        if hist_index is None:
            return
        if hist_index < len(prompt_history) - 1:
            hist_index += 1
            recalled = prompt_history[hist_index]
            composer_buf.set_document(Document(recalled, len(recalled)))
        else:
            hist_index = None
            composer_buf.set_document(Document(hist_draft, len(hist_draft)))

    @keys.add("left", filter=Condition(lambda: choosing_model))
    @keys.add("right", filter=Condition(lambda: choosing_model))
    def reasoning_key(event) -> None:
        nonlocal reasoning_choice
        modes = _REASONING_MODES
        if model_choices[model_index].name == manager.settings.model and manager.capabilities.reasoning is False:
            modes = ("off", "auto")
        direction = -1 if event.key_sequence[-1].key == "left" else 1
        index = modes.index(reasoning_choice) if reasoning_choice in modes else 0
        reasoning_choice = modes[(index + direction) % len(modes)]
        app.invalidate()

    @keys.add("escape")
    def key_escape(event) -> None:
        nonlocal status, menu_dismissed_text, choosing_model
        if choosing_model:
            choosing_model = False
            composer_buf.reset()
            app.invalidate()
            return
        if status != "Ready":
            status = "Cancelling..."
            cancel.set()
            app.invalidate()
            return
        if _active_menu():
            menu_dismissed_text = composer_buf.text
            app.invalidate()

    @keys.add("c-c", eager=True)
    def interrupt(event) -> None:
        nonlocal status, hist_index, hist_draft, choosing_model
        if choosing_model:
            choosing_model = False
            composer_buf.reset()
            app.invalidate()
            return
        if status != "Ready":
            status = "Cancelling..."
            cancel.set()
            app.invalidate()
            return
        if composer_buf.text:
            composer_buf.reset()
            hist_index = None
            hist_draft = ""
            _set_notice(f"Input cleared {glyphs.dot} Press Ctrl+C again to exit", 3.0)
            return
        event.app.exit(result=130)

    @keys.add("c-d")
    def eof(event) -> None:
        if status == "Ready" and not composer_buf.text:
            event.app.exit(result=0)

    @keys.add("c-l")
    def key_clear(event) -> None:
        if status == "Ready":
            clear_screen()

    def _live_preview_fragments() -> list[tuple[str, str]]:
        cols, _ = _term_size()
        frags = committer.render_live(cols, _max_live_lines())
        if not frags:
            return []
        return [*frags, ("", "\n")]

    def _activity_fragments() -> list[tuple[str, str]]:
        cols, _ = _term_size()
        elapsed = max(0.0, time.monotonic() - turn_started)
        frame = glyphs.spinner[spinner_tick % len(glyphs.spinner)]
        if status == "Cancelling...":
            left: list[tuple[str, str]] = [("class:warn", f"{glyphs.tool_warn} "), ("class:warn", "Cancelling...")]
            right_txt = ""
        elif status == "Searching the web...":
            q_part = f' "{_truncate_width(_sanitize(active_query), max(12, cols - 44), glyphs.ellipsis)}"' if active_query else ""
            left = [
                ("class:status.spinner", f"{frame} "),
                ("class:tool.label", "Searching the web..."),
                ("class:tool.query", q_part),
                ("class:status.text", f"  {elapsed:.1f}s"),
            ]
            right_txt = "Esc cancel"
        else:
            phase = "Loading model..." if switching_model else ("Generating..." if committer.full_raw else "Thinking...")
            left = [
                ("class:status.spinner", f"{frame} "),
                ("class:status.text", f"{phase} {elapsed:.1f}s"),
            ]
            right_txt = "Esc cancel"
        left_w = sum(_display_width(t) for _, t in left)
        if right_txt and cols - left_w - len(right_txt) >= 3:
            pad = cols - left_w - len(right_txt) - 1
            return _merge_fragments([*left, ("", " " * pad), ("class:muted", right_txt)])
        return _merge_fragments(left)

    def _model_picker_fragments() -> list[tuple[str, str]]:
        cols, rows = _term_size()
        lines = [[("class:md.h3", "Select model")]]
        visible = max(1, rows - 10)
        first = min(max(0, model_index - visible + 1), max(0, len(model_choices) - visible))
        for i in range(first, min(len(model_choices), first + visible)):
            path = model_choices[i]
            active = " (current)" if path.name == manager.settings.model else ""
            try:
                size = f"  {path.stat().st_size / 1e9:.2f} GB"
            except OSError:
                size = "  unavailable"
            name = _truncate_width(_sanitize(path.name) + active, max(8, cols - len(size) - 5), glyphs.ellipsis)
            style = "class:menu.selected.cmd" if i == model_index else "class:menu.cmd"
            lines.append([(style, ("  > " if i == model_index else "    ") + name + size)])
        cap = manager.capabilities.reasoning if model_choices[model_index].name == manager.settings.model else None
        support = "reported supported" if cap is True else ("reported unsupported" if cap is False else "unverified")
        lines.extend([
            [("class:muted", f"Reasoning: < {reasoning_choice.title()} >  ({support})")],
            [("class:muted", "Up/Down model | Left/Right reasoning | Enter save | Esc cancel")],
        ])
        return _join_visual_lines(lines, trailing_newline=False)

    def _menu_fragments() -> list[tuple[str, str]]:
        matches = _active_menu()
        if not matches:
            return []
        cols, _ = _term_size()
        sel = menu_index % len(matches)
        lines: list[list[tuple[str, str]]] = []
        for idx, (cmd, desc) in enumerate(matches):
            desc_fit = _truncate_width(desc, max(8, cols - 15), glyphs.ellipsis)
            if idx == sel:
                row_txt = f"  {cmd:<10} {desc_fit}"
                pad = max(0, min(cols, 76) - _display_width(row_txt))
                lines.append([
                    ("class:menu.selected", "  "),
                    ("class:menu.selected.cmd", f"{cmd:<10}"),
                    ("class:menu.selected.desc", f" {desc_fit}{' ' * pad}"),
                ])
            else:
                lines.append([
                    ("", "  "),
                    ("class:menu.cmd", f"{cmd:<10}"),
                    ("class:menu.desc", f" {desc_fit}"),
                ])
        return _join_visual_lines(lines, trailing_newline=False)

    def _status_bar_fragments() -> list[tuple[str, str]]:
        cols, _ = _term_size()
        now = time.monotonic()
        if status != "Ready":
            dot_style = "class:warn" if status == "Cancelling..." else "class:status.spinner"
            dot_glyph = glyphs.tool_warn if status == "Cancelling..." else glyphs.tool_ok
            # While switching, the selected candidate is not yet the active model.
            display_label = (_sanitize(model_choices[model_index].stem).replace("\n", " ").replace("\t", " ")
                             if switching_model else clean_label)
            prefix = f"{status} {glyphs.dot} "
            model_short = _truncate_width(display_label, max(1, cols - _display_width(prefix) - _display_width(dot_glyph) - 2), glyphs.ellipsis)
            left: list[tuple[str, str]] = [
                (dot_style, f"{dot_glyph} "),
                ("class:status.text", prefix + model_short),
            ]
            right_txt = "Esc or ^C cancel"
        elif notice_text and now < notice_until:
            left = [("class:status.notice", f"{glyphs.tool_ok} {notice_text}")]
            right_txt = ""
        else:
            model_short = _truncate_width(clean_label, max(12, cols - 48), glyphs.ellipsis)
            left = [
                ("class:status.ready", f"{glyphs.tool_ok} "),
                ("class:muted", f"Ready {glyphs.dot} {model_short}"),
            ]
            if session.last_usage is not None and not choosing_model:
                tokens = session.last_usage[0]
                left.append(("class:muted", f" {glyphs.dot} input {100 * tokens // CONTEXT_SIZE}%"))
            if choosing_model:
                right_txt = "Enter save | Esc cancel"
            elif _active_menu():
                right_txt = f"Up/Down select {glyphs.dot} Tab complete {glyphs.dot} Enter run"
            elif composer_buf.text:
                right_txt = f"Enter send {glyphs.dot} ^J newline {glyphs.dot} ^C clear"
            else:
                right_txt = f"Enter send {glyphs.dot} ^J newline {glyphs.dot} /help"

        left_w = sum(_display_width(t) for _, t in left)
        if right_txt and cols - left_w - _display_width(right_txt) >= 3:
            pad = cols - left_w - _display_width(right_txt) - 1
            return _merge_fragments([*left, ("", " " * pad), ("class:muted", right_txt)])
        return _merge_fragments(left)

    def _composer_prefix(line_number: int, wrap_count: int) -> list[tuple[str, str]]:
        if line_number == 0 and wrap_count == 0:
            glyph_style = "class:prompt.glyph" if status == "Ready" else "class:prompt.busy"
            return [(glyph_style, f"{glyphs.prompt} ")]
        return [("", "  ")]

    placeholder_text = f"Ask Raven anything{glyphs.ellipsis}  (/help for commands)"
    composer_window = Window(
        content=BufferControl(
            buffer=composer_buf,
            input_processors=[
                ConditionalProcessor(
                    AfterInput(placeholder_text, style="class:placeholder"),
                    filter=Condition(lambda: not composer_buf.text),
                ),
            ],
        ),
        wrap_lines=True,
        dont_extend_height=True,
        get_line_prefix=_composer_prefix,
        height=Dimension(min=1, max=6),
    )

    live_preview = ConditionalContainer(
        Window(content=FormattedTextControl(_live_preview_fragments), dont_extend_height=True, wrap_lines=False),
        filter=Condition(lambda: bool(committer.pending_raw.strip())),
    )
    activity_row = ConditionalContainer(
        Window(content=FormattedTextControl(_activity_fragments), height=1, dont_extend_height=True),
        filter=Condition(lambda: status != "Ready"),
    )
    slash_menu = ConditionalContainer(
        Window(content=FormattedTextControl(_menu_fragments), dont_extend_height=True),
        filter=Condition(lambda: bool(_active_menu())),
    )

    layout = Layout(
        HSplit([
            live_preview,
            activity_row,
            Window(height=1, char=glyphs.h_rule, style="class:border"),
            composer_window,
            Window(height=1, char=glyphs.h_rule, style="class:border"),
            slash_menu,
            ConditionalContainer(Window(content=FormattedTextControl(_model_picker_fragments), dont_extend_height=True),
                                 filter=Condition(lambda: choosing_model)),
            Window(content=FormattedTextControl(_status_bar_fragments), height=1, dont_extend_height=True),
        ]),
        focused_element=composer_window,
    )

    style = Style.from_dict(_tui_style_dict(no_color))
    app = Application(
        layout=layout,
        key_bindings=keys,
        full_screen=False,
        erase_when_done=True,
        style=style,
        color_depth=ColorDepth.DEPTH_1_BIT if no_color else None,
        min_redraw_interval=0.03,
    )
    app.ttimeoutlen = 0.05
    app.timeoutlen = 0.1

    init_cols, _ = _term_size()
    app.print_text(FormattedText(_format_welcome_card(init_cols, glyphs)))

    try:
        result = app.run()
    finally:
        cancel.set()
        if ticker_task is not None and not ticker_task.done():
            ticker_task.cancel()
        if worker is not None and worker.ident is not None:
            worker.join()
    if fatal:
        print(_sanitize("Error: " + fatal), file=sys.stderr)
    return result
