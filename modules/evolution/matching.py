"""One-to-one correspondence proposals over metric-blind observations.

The matcher cannot see row IDs, positions, declaration order or measurements.
Indices address the two input lists only. They are never used to break a tie.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

STRATEGIES = ("symbol", "exact", "similar")
MIN_SHINGLES = 8
MAX_SHINGLES = 4096
MIN_SIMILARITY = 7500
MIN_MARGIN = 1000
MAX_COMPARISONS = 50_000


@dataclass(frozen=True, slots=True)
class Symbol:
    path: str
    language: str
    kind: str
    qualified_name: str
    signature: str | None
    positional: bool = False

    def key(self, path: str | None = None) -> tuple:
        return (path or self.path, self.language, self.kind, self.qualified_name, self.signature)


@dataclass(frozen=True, slots=True)
class Body:
    digest: str
    shingles: frozenset[int] = frozenset()


@dataclass(frozen=True, slots=True)
class Candidate:
    symbol: Symbol
    body: Body | None = None


@dataclass(frozen=True, slots=True)
class Link:
    base: int
    head: int
    basis: str
    similarity_bps: int | None = None
    similarity_evidence: Mapping[str, int | None] | None = None


@dataclass(slots=True)
class Pairing:
    links: list[Link] = field(default_factory=list)
    base_reasons: dict[int, str] = field(default_factory=dict)
    head_reasons: dict[int, str] = field(default_factory=dict)


def _symbols(rows: Sequence[Candidate], renames: Mapping[str, str]) -> dict[tuple, list[int]]:
    groups: dict[tuple, list[int]] = defaultdict(list)
    for i, candidate in enumerate(rows):
        symbol = candidate.symbol
        groups[symbol.key(renames.get(symbol.path))].append(i)
    return groups


def _bodies(rows: Sequence[Candidate]) -> dict[tuple, list[int]]:
    groups: dict[tuple, list[int]] = defaultdict(list)
    for i, row in enumerate(rows):
        if row.body is not None:
            groups[(row.symbol.language, row.symbol.kind, row.body.digest)].append(i)
    return groups


def dice_bps(shared: int, left: int, right: int) -> int:
    return 20_000 * shared // (left + right)


def _winners(options: Mapping[int, list[tuple[int, int]]], reasons: dict[int, str]):
    """Keep the runner-up even below threshold. A 75 vs 74 decision is contested."""
    selected = {}
    for index, choices in options.items():
        choices.sort(reverse=True)
        best, other = choices[0]
        if best < MIN_SIMILARITY:
            continue
        reasons[index] = "competing_bodies"
        second = choices[1][0] if len(choices) > 1 else None
        if second is None or best - second >= MIN_MARGIN:
            selected[index] = other, best, second
    return selected


def _similar_group(left, right, a, b, result: Pairing) -> None:
    if len(a) * len(b) > MAX_COMPARISONS:
        for indices, reasons in ((a, result.base_reasons), (b, result.head_reasons)):
            for i in indices:
                reasons[i] = "similarity_budget_exceeded"
        return
    forward: dict[int, list[tuple[int, int]]] = defaultdict(list)
    backward: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for i in a:
        x = left[i].body.shingles
        for j in b:
            y = right[j].body.shingles
            score = dice_bps(len(x & y), len(x), len(y))
            forward[i].append((score, j))
            backward[j].append((score, i))
    fwd = _winners(forward, result.base_reasons)
    rev = _winners(backward, result.head_reasons)
    for i, (j, score, runner) in fwd.items():
        if j not in rev or rev[j][0] != i:
            continue
        x, y = left[i].body.shingles, right[j].body.shingles
        result.links.append(Link(i, j, "similar_body", score, {
            "base_triples": len(x), "head_triples": len(y), "shared_triples": len(x & y),
            "base_runner_up_bps": runner, "head_runner_up_bps": rev[j][2],
        }))
        del result.base_reasons[i]
        del result.head_reasons[j]


def _similar(
    left: Sequence[Candidate],
    right: Sequence[Candidate],
    remaining: tuple[set[int], set[int]],
    result: Pairing,
) -> None:
    """Mutual nearest neighbors, with an explicit margin on *both* sides."""
    groups = []
    for rows, pending in zip((left, right), remaining, strict=True):
        by_kind: dict[tuple[str, str], list[int]] = defaultdict(list)
        for i in sorted(pending):
            candidate = rows[i]
            if candidate.body and MIN_SHINGLES <= len(candidate.body.shingles) <= MAX_SHINGLES:
                by_kind[(candidate.symbol.language, candidate.symbol.kind)].append(i)
        groups.append(by_kind)
    for kind in sorted(groups[0].keys() & groups[1].keys()):
        _similar_group(left, right, groups[0][kind], groups[1][kind], result)


def match(
    left: Sequence[Candidate],
    right: Sequence[Candidate],
    *,
    renames: Mapping[str, str],
    strategy: str,
) -> Pairing:
    """Suggest links in tiers. Reserve conflicting symbols before body matching."""
    if strategy not in STRATEGIES:
        raise ValueError(f"Unknown matching strategy {strategy!r}")
    result = Pairing()
    pending = set(range(len(left))), set(range(len(right)))
    reasons = result.base_reasons, result.head_reasons
    groups = _symbols(left, renames if strategy != "symbol" else {}), _symbols(right, {})

    def reserve(a, b, reason):
        for side, indices in enumerate((a, b)):
            for i in indices:
                if i in pending[side]:
                    reasons[side][i] = reason
                    pending[side].remove(i)

    for key in groups[0].keys() | groups[1].keys():
        a, b = groups[0].get(key, []), groups[1].get(key, [])
        if (len(a) > 1 or len(b) > 1
                or any(left[i].symbol.positional for i in a)
                or any(right[j].symbol.positional for j in b)):
            reserve(a, b, "duplicate_symbol")
        elif a and b:
            i, j = a[0], b[0]
            basis = "symbol" if left[i].symbol.path == right[j].symbol.path else "exact_file_rename"
            result.links.append(Link(i, j, basis))
            pending[0].remove(i)
            pending[1].remove(j)

    if strategy != "symbol" and all(pending):
        # Count occurrences even among already-linked symbols. Otherwise
        # removing the first copy could manufacture a unique body match.
        old, new = _bodies(left), _bodies(right)
        for key in old.keys() & new.keys():
            a, b = old[key], new[key]
            if len(a) != 1 or len(b) != 1:
                reserve(a, b, "duplicate_body")
            elif a[0] in pending[0] and b[0] in pending[1]:
                result.links.append(Link(a[0], b[0], "exact_body"))
                pending[0].remove(a[0])
                pending[1].remove(b[0])
        if strategy == "similar":
            _similar(left, right, pending, result)

    result.links.sort(key=lambda link: link.base)
    return result
