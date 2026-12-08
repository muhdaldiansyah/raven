"""Build the prompt-toolkit application layout without owning session state."""
from .layout import _tui_style_dict


def build_application(*, composer_buf, keys, glyphs, no_color, _composer_prefix,
                      _live_preview_fragments, _activity_fragments, _menu_fragments,
                      _model_picker_fragments, _status_bar_fragments,
                      has_preview, is_busy, has_menu, is_choosing_model):
    from prompt_toolkit.application import Application
    from prompt_toolkit.filters import Condition
    from prompt_toolkit.layout import ConditionalContainer, Dimension, HSplit, Layout, Window
    from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
    from prompt_toolkit.layout.processors import AfterInput, ConditionalProcessor
    from prompt_toolkit.output import ColorDepth
    from prompt_toolkit.styles import Style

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
        filter=Condition(has_preview),
    )
    activity_row = ConditionalContainer(
        Window(content=FormattedTextControl(_activity_fragments), height=1, dont_extend_height=True),
        filter=Condition(is_busy),
    )
    slash_menu = ConditionalContainer(
        Window(content=FormattedTextControl(_menu_fragments), dont_extend_height=True),
        filter=Condition(has_menu),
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
                                 filter=Condition(is_choosing_model)),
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
    return app
