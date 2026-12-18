"""Model choice, reasoning options and their terminal presentation."""
from pathlib import Path

from raven.glyphs import _Glyphs
from raven.text import _sanitize
from raven.engine import kapitsa
from raven.engine.speculative import CHOICE, choice_of, offered, settings_for
from raven.models import performance
from raven.models.registry import _REASONING_MODES, RUNTIMES, find_artifact
from raven.errors import RavenError
from .catalog import CATEGORIES, DESCRIPTIONS, incomplete, local_choices, unavailable
from .layout import _display_width, _truncate_width, _join_visual_lines


def _pad_selected(text: str, cols: int) -> str:
    """Stretch the selected row so its highlight bar spans the full width."""
    return text + " " * max(0, cols - _display_width(text))


def model_picker_fragments(cols: int, rows: int, glyphs: _Glyphs, *,
                           model_choices: tuple[Path, ...], model_index: int,
                           current_model: str, reasoning_choice: str,
                           reasoning_supported: bool | None,
                           notes: tuple[str, ...] = (), runtime_choice: str | None = None) -> list[tuple[str, str]]:
    """runtime_choice: None when the selected model has no runtime choice on this host."""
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
    name = model_choices[model_index].name
    lines.extend([
        [("class:menu.desc", performance.summary(settings_for(name, reasoning_choice, runtime_choice or "auto")))],
        [("class:menu.desc", "Reasoning: < Off + DFlash >  (faster on code/JSON, can slow down prose)"
                             if reasoning_choice == CHOICE else f"Reasoning: < {reasoning_choice.title()} >  ({support})")],
    ])
    if runtime_choice is not None:
        label = _RUNTIME_LABELS[runtime_choice]
        if reasoning_choice == CHOICE and runtime_choice == "auto":
            label = "Auto  (llama.cpp for DFlash)"
        lines.append([("class:menu.desc", f"Runtime: < {label} >")])
    lines.append([("class:menu.desc", "Up/Down model | Left/Right reasoning"
                   + (" | Tab runtime" if runtime_choice is not None else "") + " | Enter save | Esc cancel")])
    return _join_visual_lines(lines, trailing_newline=False)


_RUNTIME_LABELS = {"auto": "Auto  (Kapitsa MTP here, llama.cpp if it cannot start)",
                   "kapitsa": "Kapitsa  (MLX weights, no fallback)",
                   "llama.cpp": "llama.cpp  (GGUF weights)"}


def category_fragments(cols, glyphs, index):
    lines = [[("class:md.h3", "Select model")]]
    for i, (name, description) in enumerate(zip(CATEGORIES, DESCRIPTIONS)):
        selected = i == index
        style = "class:menu.selected.cmd" if selected else "class:menu.cmd"
        text = ("> " if selected else "  ") + name + "  " + description
        text = _truncate_width(text, cols, glyphs.ellipsis)
        lines.append([(style, _pad_selected(text, cols) if selected else text)])
    lines.append([("class:menu.desc", "Up/Down category | Enter open | Esc cancel")])
    return _join_visual_lines(lines)


class ModelPicker:
    """An uncommitted selection. Only the runtime owner can apply it."""

    def __init__(self, manager):
        self.manager = manager
        self.category = 0
        self.choices = ()
        self.index = 0
        self.reasoning = "off"
        self.runtime = "auto"
        self.notes = ()

    @property
    def selected(self):
        return self.choices[self.index]

    @property
    def current_model(self):
        return self.manager.settings.model if self.manager.settings else ""

    def open_category(self):
        category = CATEGORIES[self.category]
        choices = local_choices(category)
        if not choices:
            raise RavenError(unavailable(category))
        self.notes = tuple("Not loadable, incomplete: " + item for item in incomplete()) if category == "Installed" else ()
        self.choices = choices
        self.index = next((i for i, path in enumerate(choices) if path.name == self.current_model), 0)
        self.move(0)

    def move(self, direction):
        if self.choices:
            self.index = (self.index + direction) % len(self.choices)
            active = self.manager.settings
            current = self.selected.name == self.current_model
            self.reasoning = choice_of(active) if current else "off"
            self.runtime = active.runtime if current else "auto"
        else:
            self.category = (self.category + direction) % len(CATEGORIES)

    def change_reasoning(self, direction):
        modes = _REASONING_MODES
        if self.selected.name == self.current_model and self.manager.capabilities.reasoning is False:
            modes = ("off", "auto")
        if offered(self.selected.name):
            modes = (*modes, CHOICE)
        index = modes.index(self.reasoning) if self.reasoning in modes else 0
        self.reasoning = modes[(index + direction) % len(modes)]

    def change_runtime(self, direction):
        if kapitsa.offered(self.selected.name):
            self.runtime = RUNTIMES[(RUNTIMES.index(self.runtime) + direction) % len(RUNTIMES)]

    def settings(self):
        return settings_for(self.selected.name, self.reasoning, self.runtime)

    def render(self, cols, rows, glyphs):
        if not self.choices:
            return category_fragments(cols, glyphs, self.category)
        return model_picker_fragments(cols, rows, glyphs, model_choices=self.choices, model_index=self.index,
                                      current_model=self.current_model, reasoning_choice=self.reasoning,
                                      reasoning_supported=self.manager.capabilities.reasoning, notes=self.notes,
                                      runtime_choice=self.runtime if kapitsa.offered(self.selected.name) else None)
