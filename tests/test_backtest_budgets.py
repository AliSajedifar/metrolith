"""Independent small-population oracles for cost, ties and unresolved outcomes."""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction
from itertools import permutations, product
from math import sqrt
from random import Random
from statistics import stdev

import pytest

from modules.backtest.budgets import Weights, contrast, evaluate, select
from modules.backtest.settings import Settings


def test_count_boundaries_include_zero_scores_large_k_and_subunit_percentages():
    s = Settings(
        metrics=("cc", "random"), top_k=(2, 20), percentages=(5, 50, 100), cost_model="count"
    )
    w = select({"cc": [3, 0, 0, 0], "random": [0] * 4}, [3, 5, 2, 1], s, "A")
    assert w[0]["cc"] == Weights([3, 1, 1, 1], 3, "exact")
    assert w[0]["random"] == Weights([2] * 4, 4, "exact")
    assert w[1]["cc"] == w[4]["cc"] == Weights([1] * 4, 1, "exact")
    assert w[2]["cc"] == Weights([0] * 4, 1, "exact")
    assert w[3] == w[0]
    assert w == select(
        {"cc": [3, 0, 0, 0], "random": [0] * 4}, [1] * 4, replace(s, seed=9, draws=1), "B"
    )


def test_budget_does_not_split_a_large_function_or_silently_refill():
    s = Settings(metrics=("cc",), top_k=(), percentages=(20, 70, 100), cost_model="nloc")
    scores = {"cc": [5, 4, 1]}
    sizes = [7, 2, 1]
    prefix = select(scores, sizes, s, "x")
    skip = select(scores, sizes, replace(s, packing="skip"), "x")
    assert prefix[0]["cc"] == Weights([0, 0, 0], 1, "exact")
    assert skip[0]["cc"] == Weights([0, 1, 0], 1, "exact")
    assert prefix[1]["cc"] == Weights([1, 0, 0], 1, "exact")
    assert prefix[2]["cc"] == Weights([1, 1, 1], 1, "exact")
    row = evaluate(prefix, sizes, ["stable"] * 3, s)[0]["policies"]["cc"]
    assert row["selected"] == 0 and row["cost_pct"] == 0
    assert row["precision_low"] is row["precision_high"] is row["observed_recall"] is None


def _oracle(order, sizes, b, skip):
    """Slow exact rationals. Do not use any production cost or packing helper."""
    if b.k is not None:
        return set(order[: b.k])
    total = sum(sizes)
    remaining = Fraction(b.percentage, 100)
    w = Fraction(b.count_weight, 100)
    chosen = set()
    for i in order:
        needed = w / len(order) + (1 - w) * Fraction(sizes[i], total)
        if needed <= remaining:
            remaining -= needed
            chosen.add(i)
        elif not skip:
            break
    return chosen


@pytest.mark.parametrize("packing", ["prefix", "skip"])
def test_all_orderings_of_tied_scores_and_exact_cost_arithmetic(monkeypatch, packing):
    # Force all 24 permutations exactly once. Tie orders, random lists and
    # every shared comparison can be checked without statistical tolerance.
    orders = list(permutations(range(4)))

    class Shuffle:
        def __init__(self, seed):
            self.i = int(seed.split("|")[-1])

        def shuffle(self, output):
            output[:] = orders[self.i]

    monkeypatch.setattr("modules.backtest.budgets.Random", Shuffle)
    s = Settings(
        metrics=("cc", "past-edits", "random"),
        top_k=(1, 3),
        percentages=(1, 25, 50, 75, 100),
        count_weights=(1, 50, 99),
        draws=len(orders),
        packing=packing,
    )
    scores = {"cc": [8, 8, 1, 1], "past-edits": [0, 1, 1, 0], "random": [0] * 4}
    for sizes in ([2, 4, 1, 1], [1] * 4, [17, 1, 2, 5]):
        actual = select(scores, sizes, s, "cohort")
        results = evaluate(actual, sizes, ["edited", "stable", "unknown", "edited"], s)
        for j, b in enumerate(s.budgets):
            samples = {}
            for m, values in scores.items():
                reference = [
                    _oracle(sorted(p, key=lambda i: -values[i]), sizes, b, packing == "skip")
                    for p in orders
                ]
                w = actual[j][m]
                assert [Fraction(v, w.denominator) for v in w.counts] == [
                    Fraction(sum(i in case for case in reference), len(reference)) for i in range(4)
                ], (b, m, sizes)
                samples[m] = [len(case & {0, 3}) for case in reference]
                expected = stdev(samples[m]) / sqrt(len(orders)) if w.method == "sampled" else 0
                assert results[j]["policies"][m]["hits_mcse"] == round(expected, 8)
            for pair in results[j]["pairs"]:
                x, y = samples[pair["left"]], samples[pair["right"]]
                delta = [a - b for a, b in zip(x, y, strict=True)]
                expected = (
                    stdev(delta) / sqrt(len(orders)) if actual[j]["cc"].method == "sampled" else 0
                )
                assert pair["difference_mcse"] == round(expected, 8)


def test_sampling_is_seeded_and_shared_across_rankings_and_budgets():
    s = Settings(metrics=("cc", "cognitive"), top_k=(), percentages=(25, 50), draws=61)
    tied = {"cc": [0] * 6, "cognitive": [2] * 6}
    sizes = [1, 3, 5, 7, 9, 11]
    actual = select(tied, sizes, s, "a")
    assert actual == select(tied, sizes, s, "a")
    assert actual != select(tied, sizes, replace(s, seed=1), "a")
    for result in actual:
        assert result["cc"] == result["cognitive"]
    narrower = replace(s, metrics=("cc",), percentages=(50,), cost_model="nloc")
    assert select(tied, sizes, narrower, "a")[0]["cc"] == actual[3]["cc"]
    # Reconstruct the sampling schedule from its public definition.
    counts = [0] * 6
    for j in range(61):
        ids = list(range(6))
        Random(f"metrolith-backtest-1|0|a|{j}").shuffle(ids)
        for i in _oracle(ids, sizes, s.budgets[0], False):
            counts[i] += 1
    assert actual[0]["cc"] == Weights(counts, 61, "sampled")


def test_one_draw_does_not_claim_precision_and_exact_methods_have_no_sampling_error():
    s = Settings(
        metrics=("cc", "random"), top_k=(1,), percentages=(20,), cost_model="nloc", draws=1
    )
    weights = select({"cc": [3, 2, 1], "random": [0] * 3}, [1, 1, 3], s, "cut")
    exact, mixed = evaluate(weights, [1, 1, 3], ["edited", "unknown", "stable"], s)
    assert exact["pairs"][0]["difference_mcse"] == 0
    assert mixed["policies"]["cc"]["hits_mcse"] == 0
    assert mixed["policies"]["random"]["hits_mcse"] is None
    assert mixed["pairs"][0]["difference_mcse"] is None


def test_transient_simulation_memory_is_bounded(monkeypatch):
    s = Settings(metrics=("random",), top_k=(), percentages=(20,), cost_model="nloc")
    monkeypatch.setattr("modules.backtest.budgets.MAX_MASK_BYTES", 1)
    with pytest.raises(ValueError, match="tie permutations"):
        select({"random": [0, 0]}, [1, 2], s, "cut")


def test_paired_bounds_match_every_possible_completion_and_cancel_shared_missingness():
    a, b = Weights([1, 2, 3, 0], 3, "exact"), Weights([1, 1, 0, 2], 2, "exact")
    actual = contrast(a, b, [0], [1, 2, 3])
    values = []
    for completion in product((0, 1), repeat=3):
        y = [1, *completion]
        values.append(
            sum(y[i] * (Fraction(a.counts[i], 3) - Fraction(b.counts[i], 2)) for i in range(4))
        )
    assert actual["low"] == round(float(min(values)), 8)
    assert actual["high"] == round(float(max(values)), 8)
    assert actual["verdict"] == "unresolved"
    assert contrast(a, a, [], [0, 1, 2, 3]) == {
        "difference": 0,
        "low": 0,
        "high": 0,
        "verdict": "tie",
    }
    # A missing label with only positive weight permits a tie, not a definite win.
    assert contrast(a, b, [], [2])["verdict"] == "unresolved"


def test_precision_recall_and_expected_volume_have_separate_denominators():
    s = Settings(metrics=("cc", "random"), top_k=(2,), percentages=())
    costs = [10, 1, 3]
    w = select({"cc": [5, 4, 4], "random": [0, 0, 0]}, costs, s, "time")
    (r,) = evaluate(w, costs, ["edited", "unknown", "stable"], s)
    p = r["policies"]["cc"]
    assert (p["selected"], p["nloc"], p["hits_low"], p["hits_high"]) == (2, 12, 1, 1.5)
    assert (p["precision_low"], p["precision_high"], p["observed_recall"]) == (0.5, 0.75, 1)
    assert r["pairs"][0]["verdict"] == "left"
    assert r["pairs"][0]["low"] == round(1 / 6, 8)


@pytest.mark.parametrize(
    "bad",
    [
        {"lookback": 0},
        {"horizon": True},
        {"stride": -1},
        {"unit": "hours"},
        {"matching": "similar"},
        {"follow_matching": "none"},
        {"metrics": ()},
        {"metrics": ("cc", "cc")},
        {"metrics": ("invalid",)},
        {"cohort": "snapshot"},
        {"top_k": (2, 1)},
        {"top_k": (0,)},
        {"top_k": (True,)},
        {"percentages": (101,)},
        {"percentages": (1, 1)},
        {"percentages": (), "top_k": ()},
        {"cost_model": "time"},
        {"count_weights": (0,)},
        {"count_weights": (100,)},
        {"count_weights": tuple(range(1, 20))},
        {"draws": 0},
        {"draws": 4097},
        {"seed": -2},
        {"packing": "fractional"},
        {"language": "Python"},
        {"grouping": "language"},
        {"grouping": "package"},
    ],
)
def test_bad_public_settings_fail_before_ranking(bad):
    with pytest.raises(ValueError):
        Settings(**bad)
