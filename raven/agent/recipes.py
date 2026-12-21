"""Verified recipes: replay the read-only steps of a verified answer with new values, without the model.

A recipe is saved only by the person, only from a turn Raven verified, and only after replaying it
with the original values gives the same results. Replays use the registry, so each step is validated,
authorized, executed and checked as before. Only read-only tools: replays never write, delete or run.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import PurePath
import re

from raven.chat.table import mentions
from .read_validation import _NAME

_REPLAYABLE = frozenset({"list_files", "search_files", "read_file", "query_csv", "calculate"})
_ID = re.compile(r"\bE[1-9][0-9]*\b")
MAX_RECIPES = 16


@dataclass(frozen=True)
class Step:
    tool: str
    arguments: str
    keys: tuple[str, ...]      # result IDs this step produced in the recorded run
    values: tuple[str, ...]    # their exact values
    groups: tuple[tuple, ...] = ()  # untrusted keys, never rendered as instructions


@dataclass(frozen=True)
class Recipe:
    prompt: str
    steps: tuple[Step, ...]
    slots: tuple[str, ...]     # literals of the request that the steps use, in request order


def record(trace, prompt) -> tuple | None:
    """The run a recipe may come from: every operation read-only and successful."""
    steps = tuple(trace)
    if not steps or any(step.tool not in _REPLAYABLE for step in steps):
        return None
    return prompt, steps


def save(agent, name: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
        return "Name a recipe with up to 32 lowercase letters, digits, - or _."
    if agent.last_run is None:
        return "No verified answer to save. Recipes come from answers Raven verified with read-only steps."
    prompt, steps = agent.last_run
    used = " ".join(step.arguments for step in steps)
    literals = sorted({*_NAME.findall(prompt), *mentions(prompt)}, key=prompt.find)
    slots = tuple(v for v in literals if re.search(_token(v), used) or any(_path(s) == PurePath(v).name for s in steps))
    recipe = Recipe(prompt, steps, slots)
    # The replay gate: the same values must give the same results before anything is kept.
    replayed, report = replay(agent, recipe, slots)
    if replayed is None:
        return f"Not saved: replay failed. {report}"
    if replayed != tuple(v for step in steps for v in step.values):
        return "Not saved: replaying gave different results. A file may have changed; ask again first."
    if name not in agent.recipes and len(agent.recipes) >= MAX_RECIPES:
        return f"At most {MAX_RECIPES} recipes per session."
    agent.recipes[name] = recipe
    usage = " ".join(f"<{slot}>" for slot in slots)
    return f"Saved recipe {name} ({len(steps)} steps, replay verified). Run: /recipe {name} {usage}".rstrip()


def run(agent, name: str, values: list[str]) -> str:
    recipe = agent.recipes.get(name)
    if recipe is None:
        return f"No recipe {name}. " + listing(agent)
    if len(values) != len(recipe.slots):
        return f"{name} takes {len(recipe.slots)} value(s): " + " ".join(f"<{s}>" for s in recipe.slots)
    _, report = replay(agent, recipe, tuple(values))
    return report


def listing(agent) -> str:
    if not agent.recipes:
        return "No recipes. After a verified answer, /recipe save NAME keeps its steps for reuse."
    return "Recipes: " + "; ".join(f"{name} " + " ".join(f"<{s}>" for s in r.slots)
                                  for name, r in agent.recipes.items())


def replay(agent, recipe: Recipe, values) -> tuple[tuple[str, ...] | None, str]:
    """Run the steps with values substituted for the slots. Stop at the first failed step."""
    swap = dict(zip(recipe.slots, values))
    prompt = _substitute(recipe.prompt, swap)
    ids: dict[str, str] = {}
    produced, lines = [], []
    for step in recipe.steps:
        args = json.loads(step.arguments)
        for key, value in args.items():
            if isinstance(value, str):
                value = _substitute(value, swap, path=key == "path")
                if unknown := [m for m in _ID.findall(value) if m not in ids]:
                    return None, f"Step {step.tool} uses {', '.join(unknown)}, which this replay did not produce."
                args[key] = _ID.sub(lambda m: ids[m.group()], value)
        result, effect = agent.registry.dispatch(
            step.tool, json.dumps(args), question=prompt, workspace_root=str(agent.workspace.root),
            ledger=agent.ledger, evidence=dict(agent.results))
        if not result.ok:
            lines.append(f"✗ {step.tool}  {effect.summary}: {result.error}")
            return None, "\n".join(lines)
        if step.groups and step.groups != tuple(item.group for item in result.evidence):
            return None, "Result groups changed. Ask again before using row references."
        keys = [agent.remember(item) for item in result.evidence]
        ids.update(zip(step.keys, keys))
        produced.extend(item.value for item in result.evidence)
        shown = "  ".join(f"{k} = {item.value}" for k, item in zip(keys, result.evidence))
        lines.append(f"✓ {step.tool}  {result.summary or effect.summary}" + (f"\n    {shown}" if shown else ""))
    return tuple(produced), "\n".join(lines) + "\nNo model call. Values come from Raven's checked operations."


def _path(step: Step) -> str:
    try:
        path = json.loads(step.arguments).get("path", "")
    except (ValueError, AttributeError):
        return ""
    return PurePath(path).name if isinstance(path, str) else ""


def _substitute(text: str, swap: dict[str, str], *, path=False) -> str:
    for old, new in swap.items():
        if old == new:
            continue
        if path and PurePath(text).name == PurePath(old).name:
            return new
        text = re.sub(_token(old), lambda _: new, text)
    return text


def _token(value: str) -> str:
    return rf"(?<![\w.]){re.escape(value)}(?![\w]|\.\d)"
