"""Review projections keep the original cohort, including when a name changes."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from modules.evolution.review import name
from modules.summary import visible_text

from .population import Candidate, Population, populations
from .settings import Settings, value
from .snapshot import SNAPSHOT
from .statistics import direction, ranks


def source_mode(source: Mapping) -> str:
    if source["format"] == SNAPSHOT:
        return source["source_mode"]
    return source["request"]["mode"]


def source_scope(source: Mapping) -> str:
    if source["format"] == SNAPSHOT:
        return "snapshot"
    return source["request"]["scope"]


def source_label(source: Mapping) -> str:
    subject = visible_text(source["subject_key"] or "Unavailable subject")
    if source["format"] == SNAPSHOT:
        identity = source["commit_sha"] or source["analysis_scope_hash"]
        return f"{subject} | {source_mode(source)} | {identity}"
    request = source["request"]
    if source["git"] is None:
        return f"{subject} | {visible_text(request['base'])} -> {visible_text(request['head'])}"
    git = source["git"]
    return (
        f"{subject} | {git['base_sha'][:12]} -> {git['head_sha'][:12]}"
        f" | {request['mode']} | {request['matching']} matching | {request['scope']} files"
    )


def revisions(source, step):
    if step is None:
        return None, source["commit_sha"]
    return source["steps"][step]["base_sha"], source["steps"][step]["head_sha"]


def group_label(source: Mapping, group: Mapping) -> str:
    step, language = group["step"], group["language"] or "All languages"
    if step is None:
        return f"Snapshot / {language}"
    base, head = revisions(source, step)
    return f"r{step} to r{step + 1} / {base[:9]} to {head[:9]} / {language}"


def matches(row: Mapping, function: str | None, path: str | None) -> bool:
    return (path is None or path == row["path"]) and (
        function is None or function in (row["name"], row["qualified_name"], name(row))
    )


def _selected_tracks(source: Mapping, function: str | None, path: str | None) -> set[str] | None:
    if source["format"] == SNAPSHOT or (function is None and path is None):
        return None
    selected = set()
    for track in source["trajectories"]:
        for ref in track["links"]:
            pair = source["steps"][ref["step"]]["matches"][ref["match"]]
            if any(matches(pair[side], function, path) for side in ("base", "head")):
                selected.add(track["id"])
                break
    return selected


def membership(rank: tuple[int, int] | None, k: int, *, delta: int | None = None) -> str | None:
    if rank is None:
        return None
    if delta is not None and delta <= 0:
        return "not_increased"
    if rank[0] > k:
        return "outside"
    return "required" if rank[1] <= k else "boundary_tie"


@dataclass(frozen=True, slots=True)
class Score:
    base: int | None
    head: int | None
    level_rank: tuple[int, int] | None
    change_rank: tuple[int, int] | None
    threshold: int | None

    @property
    def delta(self):
        return None if self.head is None or self.base is None else self.head - self.base

    @property
    def trend(self):
        return None if self.delta is None else direction(self.delta)

    @property
    def above(self):
        if self.level_rank is None or self.threshold is None:
            return None
        return self.head > self.threshold

    @property
    def crossing(self):
        if self.above is None or self.base is None:
            return None
        if self.base <= self.threshold < self.head:
            return "entered"
        if self.head <= self.threshold < self.base:
            return "cleared"
        return "remained_above" if self.above else "remained_within"

    def selected(self, k: int, increase: bool = False) -> str | None:
        if increase:
            return membership(self.change_rank, k, delta=self.delta)
        return membership(self.level_rank, k)


@dataclass(slots=True)
class Entry:
    candidate: Candidate
    scores: dict[str, Score]
    missing: list[str]


@dataclass(slots=True)
class Review:
    group: Mapping
    population: Population
    entries: list[Entry]
    unresolved: list[Mapping]
    unavailable: list[Mapping]


def _entries(unit, group, settings, selected, function, path) -> Iterator[Entry]:
    """Look up ranks in the full group before applying any detail filters."""
    limits = dict(settings.thresholds)
    ranks_by_metric = {
        metric: (ranks(items["level"]), ranks(items["change"] or []))
        for metric, items in group["rankings"].items()
    }
    missing = {item["index"]: item["missing"] for item in group["withheld"]}
    for candidate in unit.candidates:
        if selected is not None:
            if candidate.track not in selected:
                continue
        elif not matches(candidate.head, function, path):
            continue
        index = candidate.index
        scores = {
            metric: Score(
                value(candidate.base, metric) if candidate.base is not None else None,
                value(candidate.head, metric),
                ranks_by_metric[metric][0].get(index), ranks_by_metric[metric][1].get(index),
                limits.get(metric),
            )
            for metric in settings.metrics
        }
        yield Entry(candidate, scores, missing.get(index, []))


def reviews(
    document: Mapping, *, function: str | None = None, path: str | None = None,
) -> Iterator[Review]:
    settings = Settings.from_dict(document["settings"])
    source = document["source"]
    selected = _selected_tracks(source, function, path)
    for unit, group in zip(populations(source, settings), document["groups"], strict=True):
        entries = list(_entries(unit, group, settings, selected, function, path))
        unresolved = [r for r in unit.unresolved if matches(r["observation"], function, path)]
        unavailable = [f for f in unit.unavailable if path is None or f["path"] == path]
        yield Review(group, unit, entries, unresolved, unavailable)


def priority(entry: Entry, a: str, b: str, k: int) -> tuple:
    """Surface decision disagreements first. The sort never breaks rank ties."""
    if entry.missing:
        return (2, 0, 0, 0, entry.candidate.index)
    x, y = entry.scores[a], entry.scores[b]
    opposite = (x.delta or 0) * (y.delta or 0) < 0
    switches = (x.selected(k) != y.selected(k) or x.selected(k, True) != y.selected(k, True)
                or (x.above is not None and y.above is not None and x.above != y.above))
    return (
        0 if opposite else 1, x.trend == y.trend, not switches,
        min(x.level_rank[0], y.level_rank[0]), entry.candidate.index,
    )
