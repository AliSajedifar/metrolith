"""Identity-free, finite-population sensitivity checks on cyclomatic values."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any


def rise_bound(before: Sequence[int], after: Sequence[int]) -> dict[str, Any]:
    """Sharp minimum number of strict increases across all bijections.

    At any cut, each excess head value above the cut forces a rise. The
    largest excess d is attainable: in sorted order b[i] <= a[i+d] for all
    i < n-d, or that a[i+d] would witness an excess greater than d.
    A replacement frees one pair. This is a count conditional on continuity,
    never a probability or a method for selecting individual matches.
    """
    if not before or len(before) != len(after):
        raise ValueError("The bound requires equal, nonempty populations")
    if any(type(x) is not int or x < 1 for values in (before, after) for x in values):
        raise ValueError("Expected complete positive integer cyclomatic measurements")
    left, right = Counter(before), Counter(after)
    old = new = len(before)
    minimum, witness = 0, None
    for cut in sorted(left.keys() | right.keys()):
        old -= left[cut]
        new -= right[cut]
        if new - old > minimum:
            minimum = new - old
            witness = {"cut": cut, "base_above": old, "head_above": new}
    return {
        "minimum_increases": minimum,
        "minimum_increases_with_one_replacement": max(0, minimum - 1),
        "witness": witness,
    }
