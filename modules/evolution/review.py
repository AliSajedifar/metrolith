"""Presentation-only selection. Every renderer receives the same full analysis."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime


def name(row: Mapping) -> str:
    return row["qualified_name"] + (row["signature_discriminator"] or "")


def label(row: Mapping) -> str:
    return row["path"] + " / " + name(row)


def span(row: Mapping) -> str:
    if not row["location_maps_to_original_source"]:
        return "unmapped"
    return f"L{row['start_line']}-{row['end_line']}"


def date(revision: Mapping) -> str:
    timestamp = revision["committed_at_unix"]
    if timestamp is not None:
        try:
            return datetime.fromtimestamp(timestamp, UTC).date().isoformat()
        except (OverflowError, OSError, ValueError):
            pass
    return "undated"


def interesting(link: Mapping) -> bool:
    return bool(link["changes"]) or any(value not in (0, None) for value in link["delta"].values())


@dataclass(slots=True)
class Review:
    focused: bool
    tracks: list[dict]
    track_ids: dict[tuple[int, int], str]
    unresolved: list[list[dict]]
    files: list[list[dict]]


def select(
    doc: Mapping, *, show_unchanged: bool, function: str | None, path: str | None,
) -> Review:
    """Keep a whole trajectory when either endpoint satisfies both filters."""
    def selected(row):
        return (path is None or row["path"] == path) and (
            function is None or function in (row["name"], row["qualified_name"], name(row))
        )

    focused = function is not None or path is not None
    tracks = []
    track_ids = {}
    steps = doc["steps"]
    for track in doc["trajectories"]:
        pairs = [steps[ref["step"]]["matches"][ref["match"]] for ref in track["links"]]
        if focused:
            if not any(selected(m[s]) for m in pairs for s in ("base", "head")):
                continue
        elif not show_unchanged and not any(map(interesting, pairs)):
            continue
        tracks.append(track)
        for ref in track["links"]:
            track_ids[ref["step"], ref["match"]] = track["id"]
    unresolved = []
    files = []
    for index, edge in enumerate(steps):
        rest = [r for r in edge["unresolved"] if selected(r["observation"])]
        unresolved.append(rest)
        if not focused:
            files.append(edge["files"])
            continue
        paths = {m[s]["path"] for j, m in enumerate(edge["matches"])
                 if (index, j) in track_ids for s in ("base", "head")}
        paths.update(r["observation"]["path"] for r in rest)
        if function is None and path is not None:
            # Keep the cause of an absent population visible when the user
            # selected a path with no measurable functions.
            paths.add(path)
        files.append([file for file in edge["files"]
                      if any(file[s] and file[s]["path"] in paths for s in ("base", "head"))])
    return Review(focused, tracks, track_ids, unresolved, files)
