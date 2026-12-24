"""Model choice, runtime and mode options and their terminal presentation."""
from dataclasses import replace
from pathlib import Path

from raven.glyphs import _Glyphs
from raven.text import _sanitize
from raven.engine import kapitsa
from raven.engine.speculative import CHOICE, MODES, choice_of, modes, settings_for
from raven.models import performance
from raven.models.registry import default_reasoning, DEFAULT_MODEL, RUNTIMES, find_artifact
from raven.errors import RavenError
from .catalog import CATEGORIES, DESCRIPTIONS, incomplete, local_choices, unavailable
from .layout import _display_width, _truncate_width, _join_visual_lines


def _pad_selected(text: str, cols: int) -> str:
    """Stretch the selected row so its highlight bar spans the full width."""
    return text + " " * max(0, cols - _display_width(text))


def model_picker_fragments(cols: int, rows: int, glyphs: _Glyphs, *,
                           model_choices: tuple[Path, ...], model_index: int,
                           current_model: str, mode: str,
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
    for note in notes:
        lines.append([("class:menu.desc", _truncate_width(_sanitize(note), max(8, cols - 1), glyphs.ellipsis))])
    name = model_choices[model_index].name
    settings = settings_for(name, mode, runtime_choice or "auto")
    lines.append([("class:menu.desc", performance.summary(settings))])
    if runtime_choice is not None:
        label, description = _RUNTIMES[runtime_choice]
        if runtime_choice == "auto":
            if kapitsa.unavailable(settings) is not None:
                description = f"llama.cpp for {MODES[mode][0]}"
            elif mode == CHOICE:
                description = "Kapitsa DFlash tree"
        lines.append([("class:menu.desc", _field("Runtime", label, description, cols, glyphs))])
    label, description = MODES[mode]
    if mode == "on" and cap is not True:  # only the loaded model reports its template's thinking support
        description = "Reasoning on. Slower; thinking support unverified"
    lines.append([("class:menu.desc", _field("Mode", label, description, cols, glyphs))])
    lines.append([("class:menu.desc", "Up/Down model | Left/Right mode"
                   + (" | Tab runtime" if runtime_choice is not None else "") + " | Enter save | Esc cancel")])
    return _join_visual_lines(lines, trailing_newline=False)


def _field(name: str, value: str, description: str, cols: int, glyphs: _Glyphs) -> str:
    return _truncate_width(f"{name:<11}< {value} >  {description}", max(8, cols - 1), glyphs.ellipsis)


_RUNTIMES = {"auto": ("Auto", "Kapitsa MTP here, llama.cpp if it cannot start"),
             "kapitsa": ("Kapitsa", "MLX weights, no fallback"),
             "llama.cpp": ("llama.cpp", "GGUF weights")}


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
        self.mode = "off"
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
            self.mode = choice_of(active) if current else default_reasoning(self.selected.name)
            self.runtime = active.runtime if current else "auto"
            if self.mode == CHOICE and self.mode not in self.available_modes():
                self.mode = "off"
        else:
            self.category = (self.category + direction) % len(CATEGORIES)

    def available_modes(self):
        current = self.selected.name == self.current_model
        return modes(self.selected.name, self.runtime, self.manager.capabilities.reasoning if current else None)

    def change_mode(self, direction):
        choices = self.available_modes()
        index = choices.index(self.mode) if self.mode in choices else 0
        self.mode = choices[(index + direction) % len(choices)]

    def change_runtime(self, direction):
        if kapitsa.offered(self.selected.name):
            self.runtime = RUNTIMES[(RUNTIMES.index(self.runtime) + direction) % len(RUNTIMES)]
            if self.mode not in self.available_modes():  # e.g. Automatic on Kapitsa: never offer what cannot start
                self.mode = "off"

    def settings(self):
        return settings_for(self.selected.name, self.mode, self.runtime)

    def render(self, cols, rows, glyphs):
        if not self.choices:
            return category_fragments(cols, glyphs, self.category)
        return model_picker_fragments(cols, rows, glyphs, model_choices=self.choices, model_index=self.index,
                                      current_model=self.current_model, mode=self.mode,
                                      reasoning_supported=self.manager.capabilities.reasoning, notes=self.notes,
                                      runtime_choice=self.runtime if kapitsa.offered(self.selected.name) else None)


class RuntimePicker:
    """Change only the runtime of the selected Qwen3.5-4B."""

    def __init__(self, manager):
        self.active = manager.settings if manager else None
        if not self.active:
            raise RavenError("Select Qwen3.5-4B with /model first.")
        if self.active.model != DEFAULT_MODEL:
            raise RavenError("This model uses llama.cpp only. /runtime is for Qwen3.5-4B.")
        self.choices = RUNTIMES if kapitsa.offered(self.active.model) else ("auto", "llama.cpp")
        self.index = self.choices.index(self.active.runtime) if self.active.runtime in self.choices else 1

    def move(self, direction):
        self.index = (self.index + direction) % len(self.choices)

    change_runtime = change_mode = move

    def settings(self, value=None):
        runtime = self.choices[self.index] if value is None else value
        if runtime == "kapitsa" and runtime not in self.choices:
            raise RavenError("Kapitsa is unavailable. Check setup with /model.")
        if runtime not in self.choices:
            raise RavenError("Use /runtime kapitsa, /runtime llama.cpp or /runtime auto.")
        mode = choice_of(self.active)
        if ((mode == "auto" and runtime == "kapitsa")
                or (mode == CHOICE and mode not in modes(self.active.model, runtime))):
            raise RavenError(f"{MODES[mode][0]} is unavailable on {runtime}. Change mode with /model first.")
        return replace(self.active, runtime=runtime)

    def render(self, cols, rows, glyphs):
        lines = [[("class:md.h3", "Runtime for Qwen3.5-4B")]]
        for i, runtime in enumerate(self.choices):
            selected = i == self.index
            label = _RUNTIMES[runtime][0]
            text = ("> " if selected else "  ") + label
            if runtime == self.active.runtime:
                text += " (current selection)"
            lines.append([("class:menu.selected.cmd" if selected else "class:menu.cmd", text)])
        lines.append([("class:menu.desc", "Up/Down runtime | Enter save | Esc cancel")])
        return _join_visual_lines(lines, trailing_newline=False)
