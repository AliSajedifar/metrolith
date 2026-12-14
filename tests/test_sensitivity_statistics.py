"""Independent, small-population oracles for the statistics in a study."""

from __future__ import annotations

import math
import random
from itertools import combinations, product
from statistics import correlation

import pytest

from modules.sensitivity.review import membership
from modules.sensitivity.settings import MAX_VALUE
from modules.sensitivity.statistics import (
    Boundary,
    agreement,
    boundary,
    budget,
    decisions,
    direction_counts,
    direction_table,
    overlap_bounds,
    ranking,
    ranks,
    threshold_sets,
    threshold_stability,
)


def _midranks(values):
    return [
        sum(y > x for y in values) + (1 + values.count(x)) / 2
        for x in values
    ]


def _direct(x, y):
    """Count every unordered pair by inspection, independent of the tree."""
    c = d = tx = ty = txy = 0
    for i, j in combinations(range(len(x)), 2):
        a, b = x[i] - x[j], y[i] - y[j]
        if a == b == 0:
            txy += 1
        elif a == 0:
            tx += 1
        elif b == 0:
            ty += 1
        elif a * b < 0:
            d += 1
        else:
            c += 1
    scale = math.sqrt((c + d + tx) * (c + d + ty))
    return {
        "concordant": c, "discordant": d, "tied_left_only": tx, "tied_right_only": ty,
        "tied_both": txy, "kendall_tau_b": round((c - d) / scale, 8) if scale else None,
        "spearman": round(correlation(_midranks(x), _midranks(y)), 8) if scale else None,
    }


def test_tied_signed_rank_statistics_against_quadratic_reference():
    rng = random.Random(7411)
    for n in (0, 1, 2, 3, 5, 11, 17, 64):
        for _ in range(24):
            x = [rng.randrange(-3, 3) for _ in range(n)]
            y = [rng.randrange(-1, 6) for _ in range(n)]
            expected = _direct(x, y)
            left = {i * 3: x[i] for i in range(n)}
            right = {i * 3: y[i] for i in reversed(range(n))}
            actual = agreement(left, right)
            assert {k: actual[k] for k in expected} == expected
            assert bool(actual["undefined_reason"]) == (expected["spearman"] is None)


@pytest.mark.parametrize(("a", "b", "reason"), [
    ([], [], "fewer_than_two_observations"),
    ([0], [1], "fewer_than_two_observations"),
    ([3, 3], [0, 0], "both_constant"),
    ([3, 3], [1, 2], "left_constant"),
    ([1, 2], [3, 3], "right_constant"),
])
def test_constant_or_tiny_populations_are_not_zero_agreement(a, b, reason):
    result = agreement(dict(enumerate(a)), dict(enumerate(b)))
    assert result["undefined_reason"] == reason
    assert result["spearman"] is result["kendall_tau_b"] is None


def test_perfect_agreement_reversal_and_different_populations():
    a = {88: 3, 5: 1, 17: 0, 6: 1}
    for scale, sign in ((7, 1.0), (-22, -1.0)):
        r = agreement(a, {i: scale * v for i, v in a.items()})
        assert r["spearman"] == r["kendall_tau_b"] == sign
    with pytest.raises(ValueError, match="same observation"):
        agreement({1: 2}, {2: 2})


def _choices(n):
    for states in product(range(3), repeat=n):
        fixed = frozenset(i for i, state in enumerate(states) if state == 2)
        tied = frozenset(i for i, state in enumerate(states) if state == 1)
        for k in range(len(tied) + 1):
            yield Boundary(fixed, tied, k), [fixed.union(option) for option in combinations(tied, k)]


def test_exact_bounds_are_attainable_for_every_small_pair_of_ties():
    count = 0
    for n in range(5):
        cases = list(_choices(n))
        for (a, xs), (b, ys) in product(cases, repeat=2):
            intersections = [len(x & y) for x, y in product(xs, ys)]
            assert overlap_bounds(a, b) == (min(intersections), max(intersections))
            count += 1
    assert count == 38_879


def test_independent_ties_allow_different_lists_even_when_rankings_agree():
    bands = ranking({9: 2, 1: 2, 0: 3, 6: 2, 8: -1})
    assert bands == [[3, [0]], [2, [1, 6, 9]], [-1, [8]]]
    assert ranks(bands) == {0: (1, 1), 1: (2, 4), 6: (2, 4), 9: (2, 4), 8: (5, 5)}
    a = boundary(bands, 2)
    result = budget(a, a, 5)
    assert a.summary() == {"selected": 2, "required": 1, "optional": 3, "including_ties": 4}
    assert (result["min_overlap"], result["max_overlap"]) == (1, 2)
    assert (result["min_changed_memberships"], result["max_changed_memberships"]) == (0, 2)
    assert result["including_ties"]["both"] == 4
    assert result["including_ties"]["jaccard"] == 1.0
    assert membership((2, 4), 2) == "boundary_tie"
    assert membership((2, 4), 4) == "required"
    assert membership((2, 4), 1) == "outside"
    assert membership((2, 4), 5, delta=0) == "not_increased"
    assert membership(None, 1) is None


def test_empty_and_unequal_increase_queues_do_not_consume_the_whole_budget():
    negative = boundary(ranking({0: 0, 1: -3}), 4, increases=True)
    positive = boundary(ranking({0: 1, 1: 0}), 4, increases=True)
    assert (negative.count, positive.count) == (0, 1)
    assert budget(negative, negative, 2)["including_ties"]["jaccard"] is None
    changed = budget(negative, positive, 2)
    assert changed["min_changed_memberships"] == changed["max_changed_memberships"] == 1
    assert changed["including_ties"] == {
        "both": 0, "left_only": 0, "right_only": 1, "neither": 1, "jaccard": 0.0,
    }
    assert boundary(ranking({0: 0, 1: -3}), 4).count == 2
    with pytest.raises(ValueError):
        boundary([], False)


def test_all_nine_direction_cells_and_strict_thresholds():
    a, b = zip(*product((-1, 0, 1), repeat=2), strict=True)
    table = direction_table(dict(enumerate(a)), dict(enumerate(b)))
    assert [v for row in table.values() for v in row.values()] == [1] * 9
    assert direction_counts(table) == {
        "opposite": 2, "one_flat": 4, "different": 6, "both_flat": 1,
        "both_increase": 1, "both_decrease": 1, "left_only_increase": 2,
        "right_only_increase": 2, "increase_disagreements": 4,
    }
    base = {0: 2, 1: 3, 2: 1, 3: 4}
    head = {0: 3, 1: 2, 2: 2, 3: 5}
    assert threshold_sets(head, base, 2) == {"above": {0, 3}, "entered": {0}, "cleared": {1}}
    assert threshold_sets(head, None, 2) == {"above": {0, 3}}
    assert decisions({0, 3}, {1, 3}, 4)["jaccard"] == 0.33333333


@pytest.mark.parametrize("with_base", [False, True])
def test_threshold_stability_preserves_each_flag_and_reports_both_nearest_changes(with_base):
    rng = random.Random(127)
    for n in range(1, 16):
        head = {i: rng.randrange(0, 11) for i in range(n)}
        base = {i: rng.randrange(0, 11) for i in range(n)} if with_base else None
        tables = {t: threshold_sets(head, base, t) for t in range(12)}
        for t, flags in tables.items():
            block = threshold_stability(head, base, t)
            same = [v for v, other in tables.items() if other == flags]
            assert block["lowest"] == min(same)
            assert block["highest"] == (MAX_VALUE if max(same) == 11 else max(same))
            for name, next_t in (("lower", min(same) - 1), ("higher", max(same) + 1)):
                if next_t not in tables:
                    assert block[name] is None
                else:
                    other = tables[next_t]
                    changed = set().union(*(flags[key] ^ other[key] for key in flags))
                    assert block[name] == {"limit": next_t, "affected": len(changed)}
                    assert changed


def test_stability_at_extremes_and_empty_measurements():
    assert threshold_stability({}, None, 2) is None
    assert threshold_stability({0: 0}, None, 0) == {
        "lowest": 0, "highest": MAX_VALUE, "lower": None, "higher": None,
    }
    assert threshold_stability({0: 8}, {0: 8}, MAX_VALUE) == {
        "lowest": 8, "highest": MAX_VALUE, "lower": {"limit": 7, "affected": 1}, "higher": None,
    }
