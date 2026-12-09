"""Installed model categories."""
from raven.models.registry import DEFAULT_MODEL, FAST_MODEL, list_artifacts, list_models


CATEGORIES = ("Fast", "Qwen4", "Custom")
DESCRIPTIONS = ("Qwen3.5-4B Q4_K_M, starter model", "Qwen4-35B-A3B IQ2, manual installation",
                "Installed GGUF models")

def local_choices(category, root=None):
    models = list_models(root)
    if category == "Qwen4":
        return tuple(p for p in models if p.name == DEFAULT_MODEL)
    if category == "Fast":
        return tuple(p for p in models if p.name == FAST_MODEL)
    if category == "Custom":
        return models
    raise ValueError("Not a local category")


def unavailable(category, root=None) -> str:
    """Why a local category is empty: missing, incomplete or no models."""
    name = {"Qwen4": DEFAULT_MODEL, "Fast": FAST_MODEL}.get(category)
    if name is None:
        return "No complete GGUF models in models/."
    for artifact in list_artifacts(root):
        if artifact.name == name and not artifact.complete:
            return (f"{name} is incomplete: {len(artifact.files)} of {artifact.expected} "
                    "shards present.")
    return f"{name} is not installed in models/."


def incomplete(root=None) -> tuple[str, ...]:
    """Split models that cannot be loaded because shards are missing."""
    return tuple(f"{a.name} ({len(a.files)}/{a.expected} shards)"
                 for a in list_artifacts(root) if not a.complete)
