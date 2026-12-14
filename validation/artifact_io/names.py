"""Portable names shared by inventories, checkpoints, fact sheets and readers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def artifact_slug(result: Mapping[str, Any]) -> str:
    """Derive a single filename component from a repository document.

    The optional ordinal disambiguates names that collide after sanitizing
    or case folding. The tilde is reserved for that suffix and cannot come
    from a display name. No path or free-form suffix is taken from the run.
    """
    def safe(value: Any) -> str:
        return "".join(
            c if c.isalnum() or c in "._-" else "_" for c in str(value or "unknown")
        )

    owner = safe(result.get("repository_owner"))
    name = safe(result.get("repository_name"))
    index = result.get("artifact_name_index")
    suffix = f"~{index}" if type(index) is int and index > 0 else ""
    return f"{owner}__{name}{suffix}"
