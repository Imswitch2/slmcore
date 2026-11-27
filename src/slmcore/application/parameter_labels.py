"""Stable display names derived from SLMCore parameter schemas, not raw paths."""
from __future__ import annotations

from ..core.engine.parameters.spec import make_display_name


def parameter_display_name(path, catalog=None) -> str:
    """Prefer the same label the parameter editor uses, with context as needed.

    A lone parameter in a pattern (e.g. lens focal) remains short. Other
    registered pattern/target/aberration fields include their item name to
    disambiguate repeated labels (Period X, Period Y, etc.).
    """
    path = tuple(path)
    if not path:
        return "Parameter"
    entry = None if catalog is None else catalog.get(path)
    label = entry.label if entry is not None else make_display_name(path[-1])
    if path == ("cgh", "selected_target"):
        return "Selected target"
    if len(path) >= 4 and path[0] in {"patterns", "cgh", "aberrations"} and path[2] == "params":
        siblings = () if catalog is None else tuple(
            member for member in catalog.entries
            if member.path[:3] == path[:3] and member.path[-1] != "active"
        )
        if len(siblings) != 1:
            return f"{make_display_name(path[1])} — {label}"
    return label


def path_display_name(path) -> str:
    """Human readable fallback for non-ParamSpec serialized fields."""
    parts = [make_display_name(part) for part in path if part not in ("items", "params")]
    return " — ".join(parts) if parts else "Other change"
