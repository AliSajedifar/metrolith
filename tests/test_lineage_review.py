"""Independent enumeration of ties, budgets and paired missing-outcome bounds."""

from fractions import Fraction
from itertools import combinations, permutations, product

import pytest

from modules.backtest.settings import Budget
from modules.lineage import Settings
from modules.lineage.ranking import _budget, membership
from modules.lineage.review import _prices, difference, pack
from modules.sensitivity.statistics import boundary, ranking


def test_any_and_all_probabilities_match_every_uniform_subset_in_small_ties():
    for n in range(1, 8):
        bands = ranking({0: 20, **dict.fromkeys(range(1, n + 1), 10), n + 1: 0})
        for k in range(1, n + 4):
            cut = boundary(bands, k)
            choices = [cut.required | set(s) for s in combinations(cut.optional, cut.slots)]
            for size in range(n + 1):
                group = set(range(1, size + 1))
                for targets in (group, {0, *group}, {n + 1, *group}):
                    any_p = membership(cut, targets)
                    all_p = membership(cut, targets, all_members=True)
                    if not targets:
                        assert any_p is all_p is None
                        continue
                    assert Fraction(*any_p) == Fraction(
                        sum(bool(s & targets) for s in choices), len(choices)
                    )
                    assert Fraction(*all_p) == Fraction(
                        sum(targets <= s for s in choices), len(choices)
                    )


def test_joint_probability_is_not_the_sum_of_marginals():
    cut = boundary(ranking(dict.fromkeys(range(4), 1)), 3)
    assert membership(cut, {0, 1}) == [1, 1]
    assert membership(cut, {0, 1}, all_members=True) == [1, 2]
    assert membership(cut, {0}) == [3, 4]
    cut = boundary(ranking(dict.fromkeys(range(5000), 0)), 1)
    assert membership(cut, set(range(100))) == [1, 50]


def test_ineligible_helper_and_absent_helper_have_different_membership():
    bands = ranking({0: 4, 1: 2})
    a = _budget(bands, {0: "caller"}, 1)
    b = _budget(bands, {0: "caller", -1: "helper"}, 1)
    assert a["helper"] is None and a["all"] == [1, 1]
    assert b["helper"] == b["all"] == [0, 1] and b["any"] == [1, 1]


@pytest.mark.parametrize("packing", ["skip", "prefix"])
@pytest.mark.parametrize(
    "budget",
    [
        Budget(1, None, 100),
        Budget(3, None, 100),
        Budget(None, 42, 0),
        Budget(None, 40, 100),
        Budget(None, 65, 20),
        Budget(None, 75, 50),
        Budget(None, 100, 50),
    ],
)
def test_every_proposal_order_against_a_fractional_packing_reference(packing, budget):
    sizes = [1, 3, 6, 12]
    groups = {0: (0, 2), 2: (0, 2)}
    costs, cap = _prices(sizes, len(sizes), sum(sizes), budget)
    if budget.k is None:
        w = Fraction(budget.count_weight, 100)
        prices = [w / len(sizes) + (1 - w) * Fraction(s, sum(sizes)) for s in sizes]
        budget_cap = Fraction(budget.percentage, 100)
    else:
        prices, budget_cap = [1] * len(sizes), budget.k
    for order in permutations(range(len(sizes))):
        expected, balance = set(), budget_cap
        for i in order:
            batch = set(groups.get(i, [i])) - expected
            fee = sum(prices[j] for j in batch)
            if fee <= balance:
                expected.update(batch)
                balance -= fee
            elif packing == "prefix":
                break
        got = pack(order, sizes, costs, cap, groups, packing)
        assert set(got["selected"]) == expected
        assert got["count"] == len(expected) and got["nloc"] == sum(sizes[i] for i in expected)
        assert got["remaining"] >= 0 and got["spent"] == cap - got["remaining"]
        assert got["spent"] == sum(costs[i] for i in expected)


def test_paired_bounds_are_sharp_for_all_unknown_assignments():
    events = [
        {"state": state, "step": 2}
        for state in ("unknown", "unknown", "unknown", "edited", "stable")
    ]
    left, right = [0, 1, 3], [0, 2, 4]
    possible = []
    for assignment in product((False, True), repeat=3):
        truth = (*assignment, True, False)
        possible.append(sum(truth[i] for i in left) - sum(truth[i] for i in right))
    assert (
        difference(left, right, events)
        == {"low": min(possible), "high": max(possible)}
        == {"low": 0, "high": 2}
    )
    assert difference(left, left, events) == {"low": 0, "high": 0}


@pytest.mark.parametrize(
    "bad",
    [
        {"lookback": 0},
        {"lookback": 10_001},
        {"horizon": 0},
        {"horizon": True},
        {"horizon": 10_001},
        {"metrics": ("past-edits",)},
        {"metrics": ("cc", "cc")},
        {"metrics": ()},
        {"metrics": ("unknown",)},
        {"cohort": "entrants"},
        {"cohort": "all"},
        {"top_k": ()},
        {"top_k": (2, 1)},
        {"top_k": (True,)},
        {"percentages": (101,)},
        {"count_weights": (0,)},
        {"cost_model": "points"},
        {"packing": "cheapest"},
        {"follow_matching": None},
        {"follow_matching": "similar"},
        {"seed": -1},
    ],
)
def test_unsupported_policy_is_rejected(bad):
    with pytest.raises(ValueError):
        Settings(**bad)


def test_only_versioned_policy_choices_round_trip():
    original = Settings(
        metrics=("cc", "cc-no-boolean", "decisions", "parameters"), percentages=(15,)
    )
    assert Settings.from_dict(original.as_dict()) == original
    with pytest.raises(ValueError):
        Settings.from_dict({**original.as_dict(), "seed_hint": 123})
