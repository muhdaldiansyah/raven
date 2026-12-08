"""Render the local model and reasoning selector."""
from pathlib import Path

from raven.text import _sanitize
from .layout import _Glyphs, _truncate_width, _join_visual_lines


def model_picker_fragments(cols: int, rows: int, glyphs: _Glyphs, *,
                           model_choices: tuple[Path, ...], model_index: int,
                           current_model: str, reasoning_choice: str,
                           reasoning_supported: bool | None) -> list[tuple[str, str]]:
    lines = [[("class:md.h3", "Select model")]]
    visible = max(1, rows - 10)
    first = min(max(0, model_index - visible + 1), max(0, len(model_choices) - visible))
    for i in range(first, min(len(model_choices), first + visible)):
        path = model_choices[i]
        active = " (current)" if path.name == current_model else ""
        try:
            size = f"  {path.stat().st_size / 1e9:.2f} GB"
        except OSError:
            size = "  unavailable"
        name = _truncate_width(_sanitize(path.name) + active, max(8, cols - len(size) - 5), glyphs.ellipsis)
        style = "class:menu.selected.cmd" if i == model_index else "class:menu.cmd"
        lines.append([(style, ("  > " if i == model_index else "    ") + name + size)])
    cap = reasoning_supported if model_choices[model_index].name == current_model else None
    support = "reported supported" if cap is True else ("reported unsupported" if cap is False else "unverified")
    lines.extend([
        [("class:muted", f"Reasoning: < {reasoning_choice.title()} >  ({support})")],
        [("class:muted", "Up/Down model | Left/Right reasoning | Enter save | Esc cancel")],
    ])
    return _join_visual_lines(lines, trailing_newline=False)
