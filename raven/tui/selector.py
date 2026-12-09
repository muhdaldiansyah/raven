"""Render the local model and reasoning selector."""
from pathlib import Path

from raven.text import _sanitize
from raven.models import performance
from raven.models.registry import ModelSettings, find_artifact
from raven.errors import RavenError
from .layout import _Glyphs, _display_width, _truncate_width, _join_visual_lines


def _pad_selected(text: str, cols: int) -> str:
    """Stretch the selected row so its highlight bar spans the full width."""
    return text + " " * max(0, cols - _display_width(text))


def model_picker_fragments(cols: int, rows: int, glyphs: _Glyphs, *,
                           model_choices: tuple[Path, ...], model_index: int,
                           current_model: str, reasoning_choice: str,
                           reasoning_supported: bool | None,
                           notes: tuple[str, ...] = ()) -> list[tuple[str, str]]:
    lines = [[("class:md.h3", "Select model")]]
    visible = max(1, rows - 10)
    first = min(max(0, model_index - visible + 1), max(0, len(model_choices) - visible))
    for i in range(first, min(len(model_choices), first + visible)):
        path = model_choices[i]
        active = " (current)" if path.name == current_model else ""
        try:
            size = f"  {find_artifact(path.name, path.parent.parent).size / 1e9:.2f} GB"
        except (OSError, RavenError):
            size = "  unavailable"
        name = _truncate_width(_sanitize(path.name) + active, max(8, cols - len(size) - 5), glyphs.ellipsis)
        selected = i == model_index
        style = "class:menu.selected.cmd" if selected else "class:menu.cmd"
        text = ("  > " if selected else "    ") + name + size
        lines.append([(style, _pad_selected(text, cols) if selected else text)])
    cap = reasoning_supported if model_choices[model_index].name == current_model else None
    support = "reported supported" if cap is True else ("reported unsupported" if cap is False else "unverified")
    for note in notes:
        lines.append([("class:menu.desc", _truncate_width(_sanitize(note), max(8, cols - 1), glyphs.ellipsis))])
    lines.extend([
        [("class:menu.desc", performance.summary(ModelSettings(model_choices[model_index].name, reasoning_choice)))],
        [("class:menu.desc", f"Reasoning: < {reasoning_choice.title()} >  ({support})")],
        [("class:menu.desc", "Up/Down model | Left/Right reasoning | Enter save | Esc cancel")],
    ])
    return _join_visual_lines(lines, trailing_newline=False)


def category_fragments(cols, glyphs, index):
    from .catalog import CATEGORIES, DESCRIPTIONS
    lines = [[("class:md.h3", "Select model category")]]
    for i, (name, description) in enumerate(zip(CATEGORIES, DESCRIPTIONS)):
        selected = i == index
        style = "class:menu.selected.cmd" if selected else "class:menu.cmd"
        text = ("> " if selected else "  ") + name + "  " + description
        text = _truncate_width(text, cols, glyphs.ellipsis)
        lines.append([(style, _pad_selected(text, cols) if selected else text)])
    lines.append([("class:menu.desc", "Up/Down category | Enter open | Esc cancel")])
    return _join_visual_lines(lines)


def recommendation_fragments(cols, rows, glyphs, browser):
    from .catalog import EMPTY, candidate_label
    lines = [[("class:md.h3", browser.category + " (cached estimates)")]]
    options = [candidate_label(rec) for rec in browser.visible]
    if browser.has_more:
        options.append("Show more")
    if not options:
        lines.append([("class:menu.desc", _truncate_width(EMPTY, cols - 1, glyphs.ellipsis))])
    visible = max(1, rows - 10)
    first = min(max(0, browser.index - visible + 1), max(0, len(options) - visible))
    for i in range(first, min(len(options), first + visible)):
        selected = i == browser.index
        style = "class:menu.selected.cmd" if selected else "class:menu.cmd"
        text = ("> " if selected else "  ") + _sanitize(options[i])
        text = _truncate_width(text, cols, glyphs.ellipsis)
        lines.append([(style, _pad_selected(text, cols) if selected else text)])
    lines.append([("class:menu.desc", "Estimated only | Enter details | Esc back")])
    return _join_visual_lines(lines)


def confirmation_fragments(cols, glyphs, rec):
    import textwrap
    from .catalog import candidate_label
    row = rec.candidate
    lines = [[("class:md.h3", "Confirm download and activation")]]
    for text in (candidate_label(rec), "Source: huggingface.co/" + row["artifact_repo_id"],
                 "File: " + row["artifact_filename"],
                 f'Expected size: {row["file_size_bytes"]:,} bytes',
                 "Raven will verify revision, SHA-256, GGUF and current hardware.",
                 "The current model stays active until verification succeeds.",
                 "Press Y to download and activate | Esc back"):
        for segment in textwrap.wrap(_sanitize(text), width=max(12, cols-2)):
            lines.append([("class:menu.desc", segment)])
    return _join_visual_lines(lines)


_SOURCES = {"kapitsa": ("Kapitsa runtime from github.com/nace-ai/kapitsa",
                        "Qwen3.5-4B MLX 4-bit from huggingface.co/nace-ai/Qwen3.5-4B-MLX"),
            "llama.cpp": ("llama.cpp from github.com/ggml-org/llama.cpp",
                          "Qwen3.5-4B Q4_K_M GGUF from huggingface.co/ggml-org/Qwen3.5-4B-GGUF")}


def _runtime_tags(option, active: bool) -> str:
    tags = []
    if option.recommended:
        tags.append("Recommended")
    if option.support in ("experimental", "unverified"):
        tags.append(option.support.title())
    tags.append("Active" if active else option.state)
    return " · ".join(tags)


def runtime_picker_fragments(cols: int, rows: int, glyphs: _Glyphs, *, host_line: str, model_line: str,
                             options, index: int, active_id: str) -> list[tuple[str, str]]:
    """Runtime options for the active logical model: Up/Down, Enter activates, Esc cancels."""
    lines = [[("class:md.h3", "Select inference runtime")],
             [("class:menu.desc", _truncate_width(_sanitize(host_line), max(8, cols - 1), glyphs.ellipsis))],
             [("class:menu.desc", _truncate_width(_sanitize("Model: " + model_line), max(8, cols - 1),
                                                  glyphs.ellipsis))]]
    for i, option in enumerate(options):
        selected = i == index
        name = f"{option.runtime.name} {option.runtime.version}"
        text = ("  > " if selected else "    ") + f"{name:<18} " + _runtime_tags(option, option.runtime.id == active_id)
        text = _truncate_width(text, cols, glyphs.ellipsis)
        style = "class:menu.selected.cmd" if selected else ("class:menu.cmd" if option.selectable else "class:muted")
        lines.append([(style, _pad_selected(text, cols) if selected else text)])
    chosen = options[index]
    detail = chosen.reason or chosen.runtime.artifact(None).quantization
    if chosen.selectable and chosen.need.download_bytes:
        detail += f" · {chosen.need.download_bytes / 1e9:.2f} GB to download"
    lines.extend([
        [("class:menu.desc", _truncate_width(_sanitize(detail), max(8, cols - 1), glyphs.ellipsis))],
        [("class:menu.desc", "Up/Down select | Enter activate | Esc cancel")],
    ])
    return _join_visual_lines(lines, trailing_newline=False)


def runtime_confirm_fragments(cols: int, glyphs: _Glyphs, option, free_bytes: int) -> list[tuple[str, str]]:
    import textwrap
    runtime_src, model_src = _SOURCES.get(option.runtime.id, ("", ""))
    need = option.need
    lines = [[("class:md.h3", f"Download and activate {option.runtime.name} {option.runtime.version}")]]
    rows = []
    if need.runtime_bytes:
        rows.append(f"{runtime_src}: {need.runtime_bytes / 1e6:.1f} MB")
    if need.artifact_bytes:
        rows.append(f"{model_src}: {need.artifact_bytes / 1e9:.2f} GB")
    rows += [f"Free disk space: {free_bytes / 1e9:.1f} GB",
             "Pinned versions; Raven verifies SHA-256 of every file before use.",
             "The current runtime stays active until the new one is verified and running.",
             "Enter download and activate | Esc back"]
    for text in rows:
        for segment in textwrap.wrap(_sanitize(text), width=max(12, cols - 2)):
            lines.append([("class:menu.desc", segment)])
    return _join_visual_lines(lines)
