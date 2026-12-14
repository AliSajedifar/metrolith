"""Separate candidate identity from selection and from within-group ranking."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from modules.config import SUPPORTED_LANGUAGES

from .settings import Settings, value
from .snapshot import SNAPSHOT


@dataclass(frozen=True, slots=True)
class Candidate:
    index: int
    head: Mapping
    base: Mapping | None = None
    track: str | None = None
    basis: str | None = None
    similarity_bps: int | None = None

    def missing(self, settings: Settings) -> list[str]:
        return [
            name for name in settings.metrics
            if value(self.head, name) is None or (self.base is not None and value(self.base, name) is None)
        ]


@dataclass(slots=True)
class Population:
    step: int | None
    language: str | None
    candidates: list[Candidate]
    unresolved: list[Mapping]
    unavailable: list[Mapping]

    @property
    def transition(self) -> bool:
        return self.step is not None

    def coverage(self, missing: dict[int, list[str]]) -> dict[str, int]:
        return {
            "candidates": len(self.candidates),
            "compared": len(self.candidates) - len(missing),
            "missing_measurement": len(missing),
            "unavailable_file_sides": len(self.unavailable),
            "unpaired_base": sum(item["side"] == "base" for item in self.unresolved),
            "unpaired_head": sum(item["side"] == "head" for item in self.unresolved),
            "ambiguous": sum(item["status"] == "ambiguous" for item in self.unresolved),
        }


def _units(source: Mapping) -> Iterator[Population]:
    if source["format"] == SNAPSHOT:
        files = source["files"]
        members = (row for f in files for row in f["rows"])
        yield Population(
            None, None, [Candidate(i, row) for i, row in enumerate(members)], [],
            [{"side": "head", "path": f["path"], "language": f["language"],
              "reason": "structural_measurement_" + f["structural_status"]}
             for f in files if f["status"] != "complete"],
        )
        return

    tracks = {
        (ref["step"], ref["match"]): track["id"]
        for track in source["trajectories"] for ref in track["links"]
    }
    for i, step in enumerate(source["steps"]):
        candidates = [
            Candidate(j, link["head"], link["base"], tracks[i, j], link["basis"], link["similarity_bps"])
            for j, link in enumerate(step["matches"])
        ]
        unavailable = []
        for unit in step["files"]:
            for side in ("base", "head"):
                file = unit[side]
                if file and file["status"] == "unavailable":
                    unavailable.append({
                        "side": side, "path": file["path"],
                        "language": file["language"], "reason": file["reason"],
                    })
        yield Population(i, None, candidates, step["unresolved"], unavailable)


def _measured_languages(source: Mapping, step: int | None) -> set[str]:
    """Keep groups with complete files and no functions distinguishable."""
    if step is None:
        files = source["files"]
    else:
        files = (
            pair[side] for pair in source["steps"][step]["files"]
            for side in ("base", "head") if pair[side] is not None
        )
    return {f["language"] for f in files if f["status"] == "complete"}


def populations(source: Mapping, settings: Settings) -> Iterator[Population]:
    """Filtering on language changes the denominator. Search never does."""
    for unit in _units(source):
        if settings.grouping == "pooled":
            yield unit
            continue
        groups: dict[str, Population] = defaultdict(
            lambda step=unit.step: Population(step, None, [], [], [])
        )
        for candidate in unit.candidates:
            groups[candidate.head["language"]].candidates.append(candidate)
        for item in unit.unresolved:
            groups[item["observation"]["language"]].unresolved.append(item)
        for item in unit.unavailable:
            # Do not silently drop an unavailable side lacking a language.
            key = item["language"] if item["language"] in SUPPORTED_LANGUAGES else "Unassigned"
            groups[key].unavailable.append(item)
        languages = ([settings.language] if settings.language else
                     sorted(set(groups) | _measured_languages(source, unit.step)))
        for language in languages:
            group = groups[language]
            group.language = language
            yield group
