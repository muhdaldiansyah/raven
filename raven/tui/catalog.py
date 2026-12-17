"""Model choices: the recommended starter and every installed GGUF, listed by file name.

Selections persist by file name, so earlier Default, Advanced and Custom choices keep working
without migration. The large Qwen4 Ora model is still never chosen automatically.
"""
from raven.paths import _install_hint
from raven.models.registry import DEFAULT_MODEL, list_artifacts, list_models

CATEGORIES = ("Recommended", "Installed")
DESCRIPTIONS = ("Qwen3.5-4B starter verified on the reference Mac", "Every complete GGUF in models/")


def local_choices(category, root=None):
    models = list_models(root)
    if category == "Recommended":
        return tuple(p for p in models if p.name == DEFAULT_MODEL)
    if category == "Installed":
        return models
    raise ValueError("Not a local category")


def unavailable(category, root=None) -> str:
    """Why a local category is empty: missing, incomplete or no models."""
    if category == "Installed":
        return "No complete GGUF models in models/."
    return f"{DEFAULT_MODEL} is not installed in models/. Run `{_install_hint()}` to install it."


def incomplete(root=None) -> tuple[str, ...]:
    """Split models that cannot be loaded because shards are missing."""
    return tuple(f"{a.name} ({len(a.files)}/{a.expected} shards)"
                 for a in list_artifacts(root) if not a.complete)
