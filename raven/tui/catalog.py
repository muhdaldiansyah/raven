"""Model categories: Default, Advanced and Custom."""
from raven.paths import _install_hint
from raven.models.registry import ADVANCED_MODEL, DEFAULT_MODEL, list_artifacts, list_models

CATEGORIES = ("Default", "Advanced", "Custom")
DESCRIPTIONS = ("Everyday intelligence", "More demanding tasks", "Your own GGUF models")


def local_choices(category, root=None):
    models = list_models(root)
    if category == "Default":
        return tuple(p for p in models if p.name == DEFAULT_MODEL)
    if category == "Advanced":
        return tuple(p for p in models if p.name == ADVANCED_MODEL)
    if category == "Custom":
        return models
    raise ValueError("Not a local category")


def unavailable(category, root=None) -> str:
    """Why a local category is empty: missing, incomplete or no models."""
    name = {"Default": DEFAULT_MODEL, "Advanced": ADVANCED_MODEL}.get(category)
    if name is None:
        return "No complete GGUF models in models/."
    for artifact in list_artifacts(root):
        if artifact.name == name and not artifact.complete:
            return (f"{name} is incomplete: {len(artifact.files)} of {artifact.expected} "
                    "shards present.")
    if category == "Advanced":
        return (f"{name} is not installed. Advanced is optional and never downloaded by Raven; "
                "place all its GGUF shards in models/ to use it.")
    return f"{name} is not installed in models/. Run `{_install_hint()}` to install it."


def incomplete(root=None) -> tuple[str, ...]:
    """Split models that cannot be loaded because shards are missing."""
    return tuple(f"{a.name} ({len(a.files)}/{a.expected} shards)"
                 for a in list_artifacts(root) if not a.complete)
