"""Interactive terminal application and event coordination."""
import asyncio
from contextlib import suppress
import os
from pathlib import Path
import sys
import threading
import time

from raven.chat.session import CONTEXT_SIZE, ConversationSession, TurnContext
from raven.chat.turn import Reply, stream_chat
from raven.engine.control import _confirm_idle
from raven.errors import RavenError
from raven.models.manager import ModelManager
from raven.models import performance
from raven.models.acquisition import acquire_recommendation
from raven.models.registry import ModelSettings, _REASONING_MODES, list_models, display_name
from raven.models import runtime_policy
from raven.engine.host import detect as detect_host, free_disk_bytes
from raven.paths import local_path
from raven.text import _sanitize
from raven.tools.evidence import SearchEvidence
from .dependencies import _load_tui
from .commands import _matching_slash_commands, _copy_to_clipboard
from .layout import _select_glyphs, _tui_style_dict, _merge_fragments, _join_visual_lines, _truncate_width, _display_width
from .stream import _StreamBlockCommitter
from .chrome import activity_fragments, menu_fragments, status_bar_fragments
from .selector import (model_picker_fragments, category_fragments, recommendation_fragments, confirmation_fragments,
                       runtime_picker_fragments, runtime_confirm_fragments)
from .catalog import CATEGORIES, RECOMMENDATIONS, Browse, browse, local_choices, unavailable, incomplete, PENDING
from .view import build_application
from .render import (_format_welcome_card, _format_user_turn, _format_search_result,
                     _format_search_info_line, _format_sources_block, _format_turn_footer,
                     _format_help_block, _format_model_block)


def _tui(port, alias, child, label, *, max_tokens, manager: ModelManager | None = None):
    _load_tui()
    from prompt_toolkit.application import get_app_session
    from prompt_toolkit.buffer import Buffer
    from prompt_toolkit.document import Document
    from prompt_toolkit.filters import Condition
    from prompt_toolkit.formatted_text import FormattedText
    from prompt_toolkit.key_binding import KeyBindings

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
    if manager is not None and manager.capabilities.context:
        session.context_size = manager.capabilities.context
    prompt_history: list[str] = []
    hist_index: int | None = None
    hist_draft = ""

    model_choices: tuple[Path, ...] = ()
    model_index = 0
    reasoning_choice = "off"
    choosing_model = False
    picker_page = 'categories'
    category_index = 0
    browser = Browse('Fast')
    switching_model = False
    acquiring_label = None
    runtime_options: tuple = ()
    runtime_index = 0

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
            session.commit(context, prompt, reply.history_text, finish=reply.finish,
                           evidence=reply.evidence, usage=reply.context_usage)
        elif session.pending is not None:
            session.discard(session.pending)
        cols, _ = _term_size()
        out_frags: list[tuple[str, str]] = []
        flushed = committer.flush(cols)
        out_frags.extend(flushed)
        if reply is not None:
            if manager is not None:
                performance.record(manager.settings, reply, runtime=manager.adapter.id)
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
        nonlocal notice_text, notice_until, choosing_model, picker_page, category_index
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
            if manager is not None:
                manager.warm()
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
            picker_page = 'categories'
            category_index = 0
            choosing_model = True
            app.invalidate()
            return True
        if cmd == "/runtime" and manager is not None:
            _open_runtime_picker()
            return True
        if cmd in ("/model", "/status"):
            notice_text, notice_until = "", 0.0
            artifact = manager.adapter.artifact(manager.settings) if manager is not None else None
            emit_above(_format_model_block(clean_label, min(max_tokens, session.context_size // 2), turns_count,
                                           total_in_tokens, total_out_tokens, glyphs, session.context_size,
                                           runtime=(f"{manager.adapter.name} {manager.adapter.version}"
                                                    if manager is not None else None),
                                           artifact=(f"{artifact.label} · {artifact.format} · {artifact.quantization}"
                                                     if artifact is not None else None)))
            emit_above([("class:muted", "  Context: " + session.status() + "\n\n")])
            if manager is not None:
                reasoning = manager.settings.reasoning
                tool_state = "unverified" if manager.capabilities.tools is None else ("reported supported" if manager.capabilities.tools else "unavailable")
                emit_above([("class:muted", f"  Reasoning: {reasoning} | Native web tools: {tool_state}\n")])
                emit_above([("class:muted", "  " + performance.summary(manager.settings, runtime=manager.adapter.id)
                             + "\n")])
                if manager.notice:
                    emit_above([("class:warn", "  " + _sanitize(manager.notice) + "\n")])
                emit_above([("", "\n")])
            return True
        return False

    def _finish_model_switch(ok: bool, message: str) -> None:
        nonlocal port, alias, child, label, clean_label, status, switching_model, fatal, acquiring_label
        switching_model = False
        acquiring_label = None
        status = "Ready"
        if manager.runtime is None:
            fatal = message
            app.exit(result=1)
            return
        port, alias, child, label = manager.runtime
        session.last_usage = None
        session.context_size = manager.capabilities.context or CONTEXT_SIZE
        clean_label = _sanitize(label).replace("\n", " ").replace("\t", " ")
        emit_above([("class:muted" if ok else "class:warn", "\n" + _sanitize(message) + "\n\n")])
        app.invalidate()

    def _open_runtime_picker() -> None:
        nonlocal choosing_model, picker_page, runtime_options, runtime_index
        try:
            runtime_options = runtime_policy.options(manager.settings.model, manager.settings.reasoning)
        except (OSError, RavenError) as error:
            _set_notice(_sanitize(str(error)), 5.0)
            return
        runtime_index = next((i for i, o in enumerate(runtime_options) if o.runtime is manager.adapter), 0)
        picker_page = "runtime"
        choosing_model = True
        app.invalidate()

    def _choose_runtime() -> None:
        nonlocal picker_page
        option = runtime_options[runtime_index]
        if not option.selectable:
            _set_notice(_sanitize(f"{option.runtime.name}: {option.reason or option.need.unavailable}"), 5.0)
            return
        if option.need.download_bytes and picker_page == "runtime":
            picker_page = "runtime-confirm"
            app.invalidate()
            return
        _activate_runtime(option)

    def _activate_runtime(option) -> None:
        nonlocal choosing_model, worker, status, turn_started, acquiring_label
        choosing_model = False
        composer_buf.reset()
        if worker is not None:
            worker.join()
        acquiring_label = f"{clean_label} {glyphs.dot} {option.runtime.name}"
        status = "Checking runtime..."
        turn_started = time.monotonic()
        cancel.clear()
        _ensure_ticker()
        loop = app.loop

        def set_progress(message):
            nonlocal status
            if not cancel.is_set():
                status = message
                app.invalidate()

        def progress(message):
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(set_progress, message)

        def change():
            try:
                ok, message = manager.activate_runtime(option.runtime.id, cancel_event=cancel, progress=progress)
            except Exception as error:
                ok, message = False, str(error)
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(_finish_model_switch, ok, message)

        worker = threading.Thread(target=change, daemon=True)
        worker.start()
        app.invalidate()

    def _open_category() -> None:
        nonlocal picker_page, model_choices, model_index, reasoning_choice, browser
        category = CATEGORIES[category_index]
        if category in RECOMMENDATIONS:
            browser = browse(category)
            picker_page = "recommendations"
        else:
            try:
                model_choices = local_choices(category)
            except (OSError, RavenError) as error:
                _set_notice(_sanitize(str(error)), 5.0)
                return
            if not model_choices:
                _set_notice(_sanitize(unavailable(category)), 5.0)
                return
            model_index = next((i for i, p in enumerate(model_choices) if p.name == manager.settings.model), 0)
            reasoning_choice = manager.settings.reasoning if model_choices[model_index].name == manager.settings.model else "off"
            picker_page = "local"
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

    def _acquire_selected_model() -> None:
        nonlocal choosing_model, worker, status, turn_started, acquiring_label
        rec = browser.selected
        if rec is None:
            return
        choosing_model = False
        composer_buf.reset()
        if worker is not None:
            worker.join()
        acquiring_label = rec.candidate["model_id"]
        status = "Checking model compatibility..."
        turn_started = time.monotonic()
        cancel.clear()
        _ensure_ticker()
        loop = app.loop

        def set_progress(message):
            nonlocal status
            if not cancel.is_set():
                status = message
                app.invalidate()

        def progress(message):
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(set_progress, message)

        def change():
            try:
                path = acquire_recommendation(rec, confirmed=True, cancel=cancel, progress=progress)
                if cancel.is_set():
                    raise KeyboardInterrupt
                progress("Loading model...")
                ok, message = manager.switch(ModelSettings(path.name, "off"), cancel_event=cancel)
            except KeyboardInterrupt:
                ok, message = False, "Model acquisition cancelled."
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
                    cache_prompt=manager is not None and manager.profile.prompt_reuse,
                    tool_guidance=manager.profile.tool_guidance if manager is not None else "",
                    runtime=manager.adapter if manager is not None else None,
                    request_fields=manager.request_fields if manager is not None else None,
                    **({"timeout_seconds": manager.profile.turn_seconds} if manager is not None else {}),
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
                    if manager is not None:
                        manager.confirm_idle()  # also frees a warm-up the turn queued behind
                    else:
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
        nonlocal hist_index, hist_draft, menu_dismissed_text, picker_page
        if choosing_model:
            if picker_page in ('runtime', 'runtime-confirm'):
                _choose_runtime()
            elif picker_page == 'categories':
                _open_category()
            elif picker_page == 'recommendations':
                message = browser.enter()
                if message == PENDING and browser.selected is not None:
                    picker_page = 'confirm'
                elif message:
                    _set_notice(message, 5.0)
                app.invalidate()
            elif picker_page == 'local':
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

    @keys.add("y", filter=Condition(lambda: choosing_model and picker_page == "confirm"))
    @keys.add("Y", filter=Condition(lambda: choosing_model and picker_page == "confirm"))
    def confirm_acquisition(event) -> None:
        _acquire_selected_model()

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
        nonlocal menu_index, hist_index, hist_draft, model_index, reasoning_choice, category_index, runtime_index
        if choosing_model:
            if picker_page == 'runtime':
                runtime_index = (runtime_index - 1) % len(runtime_options)
                app.invalidate()
                return
            if picker_page == 'runtime-confirm':
                return
            if picker_page == 'categories':
                category_index = (category_index - 1) % len(CATEGORIES)
                app.invalidate()
                return
            if picker_page == 'confirm':
                return
            if picker_page == 'recommendations':
                browser.move(-1)
                app.invalidate()
                return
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
        nonlocal menu_index, hist_index, model_index, reasoning_choice, category_index, runtime_index
        if choosing_model:
            if picker_page == 'runtime':
                runtime_index = (runtime_index + 1) % len(runtime_options)
                app.invalidate()
                return
            if picker_page == 'runtime-confirm':
                return
            if picker_page == 'categories':
                category_index = (category_index + 1) % len(CATEGORIES)
                app.invalidate()
                return
            if picker_page == 'confirm':
                return
            if picker_page == 'recommendations':
                browser.move(+1)
                app.invalidate()
                return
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

    @keys.add("left", filter=Condition(lambda: choosing_model and picker_page == "local"))
    @keys.add("right", filter=Condition(lambda: choosing_model and picker_page == "local"))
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
        nonlocal status, menu_dismissed_text, choosing_model, picker_page
        if choosing_model:
            if picker_page == 'confirm':
                picker_page = 'recommendations'
                composer_buf.reset()
                app.invalidate()
                return
            if picker_page == 'runtime-confirm':
                picker_page = 'runtime'
                app.invalidate()
                return
            if picker_page not in ('categories', 'runtime'):
                picker_page = 'categories'
                app.invalidate()
                return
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
        return activity_fragments(cols, glyphs, status=status,
                                  elapsed=max(0.0, time.monotonic() - turn_started),
                                  spinner_tick=spinner_tick, active_query=active_query,
                                  switching_model=switching_model, has_text=bool(committer.full_raw))

    def _model_picker_fragments() -> list[tuple[str, str]]:
        cols, rows = _term_size()
        if picker_page == 'runtime':
            return runtime_picker_fragments(cols, rows, glyphs, host_line=detect_host().summary(),
                                            model_line=display_name(manager.settings.model),
                                            options=runtime_options, index=runtime_index,
                                            active_id=manager.adapter.id)
        if picker_page == 'runtime-confirm':
            return runtime_confirm_fragments(cols, glyphs, runtime_options[runtime_index],
                                             free_disk_bytes(local_path(Path("."))))
        if picker_page == 'categories':
            return category_fragments(cols, glyphs, category_index)
        if picker_page == 'confirm':
            return confirmation_fragments(cols, glyphs, browser.selected)
        if picker_page == 'recommendations':
            return recommendation_fragments(cols, rows, glyphs, browser)
        return model_picker_fragments(cols, rows, glyphs, model_choices=model_choices,
                                      model_index=model_index, current_model=manager.settings.model,
                                      reasoning_choice=reasoning_choice,
                                      reasoning_supported=manager.capabilities.reasoning,
                                      notes=tuple("Not loadable, incomplete: " + item for item in incomplete())
                                      if CATEGORIES[category_index] == "Custom" else ())

    def _menu_fragments() -> list[tuple[str, str]]:
        cols, _ = _term_size()
        return menu_fragments(_active_menu(), menu_index, cols, glyphs)

    def _status_bar_fragments() -> list[tuple[str, str]]:
        cols, _ = _term_size()
        candidate_label = (_sanitize(model_choices[model_index].stem).replace("\n", " ").replace("\t", " ")
                           if switching_model else acquiring_label)
        return status_bar_fragments(cols, glyphs, status=status, clean_label=clean_label,
                                    candidate_label=candidate_label, notice_text=notice_text,
                                    notice_active=time.monotonic() < notice_until,
                                    last_usage=session.last_usage, choosing_model=choosing_model,
                                    has_menu=bool(_active_menu()), has_input=bool(composer_buf.text),
                                    context_size=session.context_size,
                                    detail=(f"{manager.adapter.name} {glyphs.dot} Thinking "
                                            f"{manager.settings.reasoning.title()}"
                                            if manager is not None and manager.settings is not None else ""))

    def _composer_prefix(line_number: int, wrap_count: int) -> list[tuple[str, str]]:
        if line_number == 0 and wrap_count == 0:
            glyph_style = "class:prompt.glyph" if status == "Ready" else "class:prompt.busy"
            return [(glyph_style, f"{glyphs.prompt} ")]
        return [("", "  ")]

    app = build_application(
        composer_buf=composer_buf, keys=keys, glyphs=glyphs, no_color=no_color,
        _composer_prefix=_composer_prefix, _live_preview_fragments=_live_preview_fragments,
        _activity_fragments=_activity_fragments, _menu_fragments=_menu_fragments,
        _model_picker_fragments=_model_picker_fragments, _status_bar_fragments=_status_bar_fragments,
        has_preview=lambda: bool(committer.pending_raw.strip()), is_busy=lambda: status != "Ready",
        has_menu=lambda: bool(_active_menu()), is_choosing_model=lambda: choosing_model,
    )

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
