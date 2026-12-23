"""Prompt-toolkit layout. Read live terminal state only while rendering."""
import os
import time

from raven.text import _sanitize
from .chrome import activity_fragments, menu_fragments, status_bar_fragments
from .composer import bindings
from .layout import _detect_light_background, _tui_style_dict


def build_application(ui):
    from prompt_toolkit.application import Application, get_app_session
    from prompt_toolkit.filters import Condition
    from prompt_toolkit.layout import ConditionalContainer, Dimension, HSplit, Layout, Window
    from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
    from prompt_toolkit.layout.processors import AfterInput, ConditionalProcessor
    from prompt_toolkit.output import ColorDepth
    from prompt_toolkit.styles import Style

    glyphs = ui.glyphs
    buffer = ui.composer.buffer
    no_color = "NO_COLOR" in os.environ
    session = get_app_session()
    light_bg = False if no_color else _detect_light_background(session.input, session.output)

    def prefix(line, wrap):
        if line or wrap:
            return [("", "  ")]
        text = f"To {ui.recipient_name()} {glyphs.prompt} " if ui.online else f"{glyphs.prompt} "
        return [("class:prompt.busy" if ui.busy else "class:prompt.glyph", text)]

    def preview():
        fragments = ui.stream.render_live(*ui.preview_size())
        return [*fragments, ("", "\n")] if fragments else []

    def activity():
        return activity_fragments(ui.size()[0], glyphs, status=ui.status,
                                  elapsed=max(0.0, time.monotonic() - ui.started),
                                  spinner_tick=ui.spinner_tick, switching_model=ui.switching is not None,
                                  has_text=ui.stream.has_text)

    def menu():
        return menu_fragments(ui.menu(), ui.composer.menu_index, ui.size()[0], glyphs)

    def status():
        history = ui.chat.history
        manager = ui.chat.manager
        phase = manager.startup_phase if manager else ""
        runtime = manager.runtime if manager else None
        label = _sanitize(runtime[3]).replace("\n", " ").replace("\t", " ") if runtime else ui.label
        if phase and not ui.busy:
            label = phase
        return status_bar_fragments(ui.size()[0], glyphs, status=ui.status, clean_label=label,
                                    candidate_label=ui.switching, notice_text=ui.notice_text,
                                    notice_active=time.monotonic() < ui.notice_until,
                                    last_usage=history.last_usage, choosing_model=bool(ui.picker),
                                    has_menu=bool(ui.menu()), has_input=bool(buffer.text),
                                    context_size=history.context_size,
                                    unloaded=bool(manager and (phase or runtime is None)))

    def row(render, visible=None, **options):
        window = Window(content=FormattedTextControl(render), dont_extend_height=True, **options)
        return ConditionalContainer(window, filter=Condition(visible)) if visible else window

    def placeholder():
        text = "Type a message..."
        if ui.can_listen():
            text = ("Microphone open. Speak or type..." if ui.peers.voice.duplex
                    else "Type a message, or press Enter to speak...")
        return [("class:placeholder", text)]

    hint = AfterInput(placeholder)
    composer = Window(
        content=BufferControl(buffer=buffer, input_processors=[
            ConditionalProcessor(hint, filter=Condition(lambda: not buffer.text)),
        ]),
        wrap_lines=True, dont_extend_height=True, get_line_prefix=prefix, height=Dimension(min=1, max=6),
    )
    layout = HSplit([
        row(preview, lambda: bool(ui.stream.pending_raw.strip()), wrap_lines=False),
        row(activity, lambda: ui.busy, height=1),
        Window(height=1, char=glyphs.h_rule, style="class:border"),
        composer,
        Window(height=1, char=glyphs.h_rule, style="class:border"),
        row(menu, lambda: bool(ui.menu())),
        row(lambda: ui.picker.render(*ui.size(), glyphs), lambda: bool(ui.picker)),
        row(status, height=1),
    ])
    app = Application(
        layout=Layout(layout, focused_element=composer), key_bindings=bindings(ui),
        full_screen=False, erase_when_done=True, style=Style.from_dict(_tui_style_dict(no_color, light_bg=light_bg)),
        color_depth=ColorDepth.DEPTH_1_BIT if no_color else None, min_redraw_interval=0.03,
    )
    app.ttimeoutlen = 0.05
    app.timeoutlen = 0.1
    return app
