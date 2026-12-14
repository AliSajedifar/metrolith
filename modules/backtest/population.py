"""Build shared decision cohorts, then follow frozen candidates through time."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass

from modules.config import SUPPORTED_LANGUAGES
from modules.evolution.evidence import CC, COGNITIVE, symbol_of
from modules.evolution.matching import Body, Candidate, match
from modules.sensitivity.settings import value

from .settings import Settings

DAY = 86400
MAX_ACTIVE_CELLS = 6_000_000


@dataclass(frozen=True, slots=True)
class Window:
    start: int
    cut: int
    end: int


def schedule(revisions: list[dict], settings: Settings) -> list[Window]:
    """Calendar boundaries include all commits at the same timestamp."""
    stride = settings.stride or settings.horizon
    if settings.unit == "commits":
        return [
            Window(t - settings.lookback, t, t + settings.horizon)
            for t in range(settings.lookback, len(revisions) - settings.horizon, stride)
        ]
    times = [r["committed_at_unix"] for r in revisions]
    if None in times or any(x > y for x, y in zip(times, times[1:], strict=False)):
        raise ValueError(
            "Day windows require nondecreasing committer times. Use --unit commits for skewed clocks."
        )
    target = times[0] + settings.lookback * DAY
    windows = []
    for t, stamp in enumerate(times):
        if stamp < target or (t + 1 < len(times) and times[t + 1] == stamp):
            continue
        until = stamp + settings.horizon * DAY
        if until > times[-1]:
            break
        start = bisect_right(times, stamp - settings.lookback * DAY) - 1
        windows.append(Window(start, t, bisect_right(times, until) - 1))
        target = stamp + stride * DAY
    return windows


@dataclass(frozen=True, slots=True, eq=False)
class Point:
    """One measurement in one file version, reused until the version changes."""

    file: int
    offset: int
    row: dict
    candidate: Candidate

    @property
    def ref(self):
        return [self.file, self.offset]


@dataclass(slots=True)
class Frame:
    files: dict[str, int]
    points: list[Point]


@dataclass(slots=True)
class Edge:
    forward: dict[Point, tuple[Point | None, str]]
    backward: dict[Point, tuple[Point | None, str]]


def frames(source: dict) -> list[Frame]:
    files = source["files"]
    versions = []
    for i, file in enumerate(files):
        points = []
        for j, row in enumerate(file["rows"]):
            body = Body(row["body_sha256"]) if row["body_sha256"] else None
            points.append(Point(i, j, row, Candidate(symbol_of(row), body)))
        versions.append(points)
    result, current, cells = [], {}, 0
    for rev in source["revisions"]:
        if result and not rev["removed"] and not rev["changed"]:
            result.append(result[-1])
            continue
        current = current.copy()
        for path in rev["removed"]:
            del current[path]
        for i in rev["changed"]:
            current[files[i]["path"]] = i
        cells += len(current) + sum(len(versions[i]) for i in current.values())
        if cells > MAX_ACTIVE_CELLS:
            raise ValueError(
                "Too many active file and function versions. Narrow --include or shorten history."
            )
        result.append(
            Frame(current, [p for name in sorted(current) for p in versions[current[name]]])
        )
    return result


def _renames(a, b, files):
    def removed(left, right):
        names = defaultdict(list)
        for path in left.keys() - right.keys():
            f = files[left[path]]
            names[f["git_object_id"]].append(path)
        return names

    old, new = removed(a, b), removed(b, a)
    return {
        old[oid][0]: new[oid][0]
        for oid in old.keys() & new.keys()
        if len(old[oid]) == len(new[oid]) == 1
        and files[a[old[oid][0]]]["status"] == files[b[new[oid][0]]]["status"] == "complete"
        and files[a[old[oid][0]]]["language"] == files[b[new[oid][0]]]["language"]
    }


def _edge(a: Frame, b: Frame, files, strategy, revision) -> Edge:
    edge = Edge({}, {})
    if a is b:
        return edge

    # Block the counterpart of a failed or excluded file before proposing moves.
    def side(frame, other, pending, crossings, reason):
        pool = []
        for point in frame.points:
            path = point.row["path"]
            target = other.files.get(path)
            if path in crossings:
                pending[point] = (None, reason)
            elif target is not None and files[target]["status"] != "complete":
                pending[point] = (None, "file_" + files[target]["status"])
            else:
                pool.append(point)
        return pool

    left = side(a, b, edge.forward, set(revision["scope_exits"]), "moved_out_of_scope")
    right = side(b, a, edge.backward, set(revision["scope_entries"]), "moved_into_scope")
    pairs = match(
        [x.candidate for x in left],
        [y.candidate for y in right],
        renames=_renames(a.files, b.files, files),
        strategy=strategy,
    )
    for link in pairs.links:
        x, y = left[link.base], right[link.head]
        if x is not y:
            edge.forward[x] = y, link.basis
            edge.backward[y] = x, link.basis
    for pool, other, pending, reasons in (
        (left, b, edge.forward, pairs.base_reasons),
        (right, a, edge.backward, pairs.head_reasons),
    ):
        for i, point in enumerate(pool):
            if point in pending:
                continue
            path = point.row["path"]
            if i in reasons:
                pending[point] = None, reasons[i]
            elif other.files.get(path) != point.file:
                reason = "file_absent" if path not in other.files else "no_unique_counterpart"
                pending[point] = None, reason
    return edge


def edges(snapshots: list[Frame], source: dict, strategy: str) -> list[Edge]:
    return [
        _edge(snapshots[i], snapshots[i + 1], source["files"], strategy, source["revisions"][i + 1])
        for i in range(len(snapshots) - 1)
    ]


def _prior(point, links, window):
    current = point
    edits, recency, moves = 0, 0, []
    for j in range(window.cut - 1, window.start - 1, -1):
        change = links[j].backward.get(current)
        if change is None:
            # An omitted link reuses the same Point and its already checked body.
            continue
        previous, basis = change
        if previous is None:
            return None, {"reason": "prior_" + basis, "revision": j}
        if not previous.row["body_sha256"]:
            return None, {"reason": "prior_body_unavailable", "revision": j}
        if previous.row["body_sha256"] != current.row["body_sha256"]:
            edits += 1
            if not recency:
                recency = j - window.start + 1
        if basis != "symbol":
            moves.append(
                {"revision": j + 1, "basis": basis, "from": previous.ref, "to": current.ref}
            )
        current = previous
    return {
        "start": current.ref,
        "moves": list(reversed(moves)),
        "past-edits": edits,
        "recency": recency,
        "cc-delta": point.row["metrics"][CC] - current.row["metrics"][CC],
        "cognitive-delta": point.row["metrics"][COGNITIVE] - current.row["metrics"][COGNITIVE],
    }, None


def _score(point, prior, metric):
    if metric == "random":
        return 0
    if metric == "shortest":
        return -point.row["metrics"]["nloc"]
    if prior and metric in prior:
        return prior[metric]
    return value(point.row, metric)


def decide(points, links, window, settings):
    """Use only the cutoff snapshot and backwards links. No follow-up argument."""
    accepted, excluded = [], []
    for point in points:
        row = point.row
        if point.candidate.symbol.positional:
            excluded.append(
                {"ref": point.ref, "reason": "ambiguous_at_cutoff", "revision": window.cut}
            )
            continue
        if not row["body_sha256"]:
            excluded.append(
                {"ref": point.ref, "reason": "body_unavailable", "revision": window.cut}
            )
            continue
        if not row["metrics"]["nloc"]:
            excluded.append(
                {"ref": point.ref, "reason": "size_unavailable", "revision": window.cut}
            )
            continue
        prior, problem = _prior(point, links, window)
        if problem and settings.cohort == "established":
            excluded.append({"ref": point.ref, **problem})
            continue
        if settings.cohort == "entrants":
            if not problem:
                excluded.append(
                    {"ref": point.ref, "reason": "already_established", "revision": window.start}
                )
                continue
            if problem["reason"] not in (
                "prior_file_absent",
                "prior_no_unique_counterpart",
                "prior_moved_into_scope",
            ):
                excluded.append({"ref": point.ref, **problem})
                continue
        scores = {m: _score(point, prior, m) for m in settings.metrics}
        if None in scores.values():
            excluded.append(
                {"ref": point.ref, "reason": "missing_measurement", "revision": window.cut}
            )
            continue
        accepted.append(
            (point, {"ref": point.ref, "prior": prior, "history_gap": problem, "scores": scores})
        )
    return accepted, excluded


def follow(point: Point, links: list[Edge], window: Window) -> dict:
    """Stop at the first event or loss of evidence. A subsequent revert cannot erase it."""
    moves = []
    basis = "at_cutoff"
    body = point.row["body_sha256"]
    for j in range(window.cut, window.end):
        change = links[j].forward.get(point)
        if change is None and body:
            # A stable step after a move still ends with symbol evidence.
            basis = "symbol"
            continue
        target, basis = change or (point, "symbol")
        if target is None:
            return {
                "state": "unknown",
                "revision": j + 1,
                "reason": basis,
                "basis": None,
                "ref": None,
                "moves": moves,
            }
        if basis != "symbol":
            moves.append({"revision": j + 1, "basis": basis, "from": point.ref, "to": target.ref})
        if not target.row["body_sha256"]:
            return {
                "state": "unknown",
                "revision": j + 1,
                "reason": "body_unavailable",
                "basis": basis,
                "ref": target.ref,
                "moves": moves,
            }
        if target.row["body_sha256"] != body:
            return {
                "state": "edited",
                "revision": j + 1,
                "reason": "body_changed",
                "basis": basis,
                "ref": target.ref,
                "moves": moves,
            }
        point = target
    return {
        "state": "stable",
        "revision": window.end,
        "reason": "horizon_reached",
        "basis": basis,
        "ref": point.ref,
        "moves": moves,
    }


def populations(snapshot: Frame, files: list[dict], settings: Settings):
    if settings.grouping == "by_language":
        present = {files[i]["language"] for i in snapshot.files.values()}
        groups = [name for name in SUPPORTED_LANGUAGES if name in present]
    else:
        groups = [settings.language]
    for label in groups or [None]:
        points = [p for p in snapshot.points if label is None or p.row["language"] == label]
        yield label, points
