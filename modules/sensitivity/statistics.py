"""Tie-aware rankings on the *same* observations for each metric.

Ranks are descending, one-based and inclusive. There is deliberately no
secondary ordering rule that could turn a filename into a review decision.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import chain, groupby
from math import sqrt
from typing import Any

from .settings import MAX_VALUE

# Each index addresses a candidate in its source step (or the snapshot).
Scores = Mapping[int, int]
Bands = list[list[Any]]


def ranking(scores: Scores) -> Bands:
    """Group equal values and retain source indices, including measured zeros."""
    buckets: dict[int, list[int]] = defaultdict(list)
    for index, value in scores.items():
        buckets[value].append(index)
    return [[value, sorted(buckets[value])] for value in sorted(buckets, reverse=True)]


def ranks(bands: Bands) -> dict[int, tuple[int, int]]:
    """Each candidate can occupy any position in its tied block."""
    result = {}
    start = 1
    for _, indices in bands:
        last = start + len(indices) - 1
        for index in indices:
            result[index] = (start, last)
        start = last + 1
    return result


def _choose_two(size: int) -> int:
    return size * (size - 1) // 2


def _orders(left: Scores, right: Scores) -> dict[str, int]:
    """Kendall pair counts in O(n log n) time and O(n) space.

    Query the Fenwick tree before inserting an entire block of equal left
    scores. This excludes left ties. Only strictly larger prior right scores
    are discordances, so right ties do not enter either.
    """
    positions = {v: i for i, v in enumerate(sorted(set(right.values())), 1)}
    tree = [0] * (len(positions) + 1)
    inserted = discordant = both = same_left = 0
    for _, items in groupby(sorted(left, key=left.__getitem__), key=left.__getitem__):
        block = [positions[right[i]] for i in items]
        same_left += _choose_two(len(block))
        if len(block) > 1:
            both += sum(_choose_two(n) for n in Counter(block).values())
        for pos in block:
            discordant += inserted
            while pos > 0:
                discordant -= tree[pos]
                pos -= pos & -pos
        for pos in block:
            while pos < len(tree):
                tree[pos] += 1
                pos += pos & -pos
        inserted += len(block)
    same_right = sum(_choose_two(n) for n in Counter(right.values()).values())
    comparable = _choose_two(len(left)) - same_left - same_right + both
    return {
        "concordant": comparable - discordant, "discordant": discordant,
        "tied_left_only": same_left - both, "tied_right_only": same_right - both,
        "tied_both": both,
    }


def _correlation(numerator: int, product: int) -> float | None:
    if not product:
        return None
    return round(numerator / sqrt(product), 8) or 0.0


def agreement(left: Scores, right: Scores) -> dict:
    """Spearman on midranks and Kendall tau-b, with explicit undefined states."""
    if left.keys() != right.keys():
        raise ValueError("Both rankings must use the same observation IDs")
    n = len(left)
    # Twice the centered midrank avoids half-integer and centering roundoff.
    center = n + 1
    x, y = ranks(ranking(left)), ranks(ranking(right))
    xy = xx = yy = 0
    for index in left:
        a, b = sum(x[index]) - center, sum(y[index]) - center
        xy += a * b
        xx += a * a
        yy += b * b
    counts = _orders(left, right)
    c, d = counts["concordant"], counts["discordant"]
    product = (c + d + counts["tied_left_only"]) * (c + d + counts["tied_right_only"])
    reason = None
    if n < 2:
        reason = "fewer_than_two_observations"
    elif not xx or not yy:
        reason = "both_constant" if not xx and not yy else "left_constant" if not xx else "right_constant"
    return {
        "spearman": _correlation(xy, xx * yy),
        "kendall_tau_b": _correlation(c - d, product),
        "undefined_reason": reason, **counts,
    }


@dataclass(frozen=True, slots=True)
class Boundary:
    """An exact budget takes the whole prefix and some of the boundary."""

    required: frozenset[int]
    optional: frozenset[int]
    slots: int

    @property
    def possible(self) -> frozenset[int]:
        return self.required | self.optional

    @property
    def count(self) -> int:
        return len(self.required) + self.slots

    def summary(self) -> dict:
        return {
            "selected": self.count,
            "required": len(self.required),
            "optional": len(self.optional),
            "including_ties": len(self.required) + len(self.optional),
        }


def boundary(bands: Bands, k: int, *, increases: bool = False) -> Boundary:
    """Never fill a review budget with unchanged or decreasing scores."""
    if type(k) is not int or k < 1:
        raise ValueError("A budget must be a positive integer")
    required: set[int] = set()
    for score, indices in bands:
        if len(required) == k or (increases and score <= 0):
            break
        if len(required) + len(indices) > k:
            return Boundary(frozenset(required), frozenset(indices), k - len(required))
        required.update(indices)
    return Boundary(frozenset(required), frozenset(), 0)


def overlap_bounds(a: Boundary, b: Boundary) -> tuple[int, int]:
    """Sharp intersection limits over independent choices within the two ties.

    For the minimum, first spend optional slots outside the other possible set.
    The remaining slots on both sides can avoid one overlap per shared optional
    element. For the maximum, consume opposite required elements first. Each
    leftover slot can only add overlap by sharing a boundary element.
    """
    fixed = len(a.required & b.required)
    shared = len(a.optional & b.optional)
    forced_a = max(0, a.slots - len(a.optional - b.possible))
    forced_b = max(0, b.slots - len(b.optional - a.possible))
    minimum = fixed + max(0, forced_a + forced_b - shared)
    take_a = min(a.slots, len(a.optional & b.required))
    take_b = min(b.slots, len(b.optional & a.required))
    maximum = fixed + take_a + take_b + min(shared, a.slots - take_a, b.slots - take_b)
    return minimum, maximum


def decisions(a: set | frozenset, b: set | frozenset, count: int) -> dict:
    """A two-by-two table. Empty unions have no Jaccard coefficient."""
    both = len(a & b)
    union = len(a) + len(b) - both
    return {
        "both": both, "left_only": len(a) - both, "right_only": len(b) - both,
        "neither": count - union, "jaccard": round(both / union, 8) if union else None,
    }


def budget(a: Boundary, b: Boundary, count: int) -> dict:
    low, high = overlap_bounds(a, b)
    return {
        "left": a.summary(), "right": b.summary(),
        "including_ties": decisions(a.possible, b.possible, count),
        "min_overlap": low, "max_overlap": high,
        "min_changed_memberships": a.count + b.count - 2 * high,
        "max_changed_memberships": a.count + b.count - 2 * low,
    }


DIRECTIONS = ("down", "flat", "up")
THRESHOLD_DECISIONS = ("above", "entered", "cleared")


def direction(delta: int) -> str:
    return "up" if delta > 0 else "down" if delta < 0 else "flat"


def direction_table(left: Scores, right: Scores) -> dict:
    """Keep the entire three-by-three contingency table, including double zeros."""
    table = {a: dict.fromkeys(DIRECTIONS, 0) for a in DIRECTIONS}
    for i, delta in left.items():
        table[direction(delta)][direction(right[i])] += 1
    return table


def direction_counts(table: Mapping[str, Mapping[str, int]]) -> dict[str, int]:
    opposite = table["up"]["down"] + table["down"]["up"]
    left_only = table["up"]["flat"] + table["up"]["down"]
    right_only = table["flat"]["up"] + table["down"]["up"]
    one_flat = sum(table[d]["flat"] + table["flat"][d] for d in ("up", "down"))
    return {
        "opposite": opposite, "one_flat": one_flat, "different": opposite + one_flat,
        "both_flat": table["flat"]["flat"], "both_increase": table["up"]["up"],
        "both_decrease": table["down"]["down"],
        "left_only_increase": left_only, "right_only_increase": right_only,
        "increase_disagreements": left_only + right_only,
    }


def threshold_sets(head: Scores, base: Scores | None, limit: int) -> dict[str, set[int]]:
    """Limits are supplied by the user. Equality stays below the trigger."""
    after = {i for i, v in head.items() if v > limit}
    result = {"above": after}
    if base is not None:
        before = {i for i, v in base.items() if v > limit}
        result.update(entered=after - before, cleared=before - after)
    return result


def threshold_stability(head: Scores, base: Scores | None, limit: int) -> dict | None:
    """Largest integer interval preserving every observed threshold decision.

    With a strict trigger, an unflagged score v requires T >= v and a flagged
    score requires T < v. Intersect these constraints for every side. At either
    adjacent cutoff count observations once even if both endpoints switch.
    """
    if not head:
        return None
    low, high = 0, MAX_VALUE
    for score in chain(head.values(), base.values() if base is not None else ()):
        if score <= limit:
            low = max(low, score)
        else:
            high = min(high, score - 1)

    def adjacent(cutoff, value):
        if not 0 <= cutoff <= MAX_VALUE:
            return None
        affected = sum(
            score == value or (base is not None and base[i] == value)
            for i, score in head.items()
        )
        return {"limit": cutoff, "affected": affected}

    return {
        "lowest": low, "highest": high,
        "lower": adjacent(low - 1, low), "higher": adjacent(high + 1, high + 1),
    }
