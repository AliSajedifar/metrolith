"""Select functions without reading their future outcomes.

A count boundary has a closed form. With heterogeneous costs even a tie
well above the final slot can affect packing. Use the same permutation for
all policies and cost models at a cutoff. Retain integer inclusion counts
so paired comparisons never infer a win from floating point noise.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from math import gcd, sqrt
from random import Random

from modules.sensitivity.statistics import boundary, ranking

from .settings import Budget, Settings

MAX_MASK_BYTES = 64 * 1024 * 1024


@dataclass(slots=True)
class Weights:
    counts: list[int]
    denominator: int
    method: str
    # Keep one bit per candidate per permutation until the outcome pass.
    # This transient data never enters the public evidence or the next window.
    masks: list[int] = field(default_factory=list, compare=False, repr=False)


def _count(bands, size: int, k: int) -> Weights:
    if not k:
        return Weights([0] * size, 1, "exact")
    selected = boundary(bands, k)
    denominator = len(selected.optional) or 1
    counts = [0] * size
    for i in selected.required:
        counts[i] = denominator
    for i in selected.optional:
        counts[i] = selected.slots
    return Weights(counts, denominator, "exact")


def _pack(order, costs, caps, skip):
    """Emit the accepted indices per cap. Smaller prefixes are reused."""
    used = stop = 0
    for key, cap in caps:
        while stop < len(order) and used + costs[order[stop]] <= cap:
            used += costs[order[stop]]
            stop += 1
        chosen = order[:stop]
        if skip and used < cap:
            spare = cap - used
            for pos in range(stop + 1, len(order)):
                i = order[pos]
                if costs[i] <= spare:
                    chosen.append(i)
                    spare -= costs[i]
                    if not spare:
                        break
        yield key, chosen


def _costs(sizes, budgets):
    n, total = len(sizes), sum(sizes)
    models = {}
    for j, b in enumerate(budgets):
        if b.count_weight == 100 or b.percentage == 100:
            continue
        w = b.count_weight
        if w not in models:
            # Multiply w/100/n + (1-w/100)*s_i/total by 100*n*total.
            models[w] = ([w * total + (100 - w) * n * s for s in sizes], [])
        models[w][1].append((j, b.percentage * n * total))
    return models


def select(
    scores: dict[str, list[int]],
    sizes: list[int],
    settings: Settings,
    key: str,
) -> list[dict[str, Weights]]:
    """Return one inclusion vector per budget and ranking, in candidate order."""
    n = len(sizes)
    if any(type(s) is not int or s < 1 for s in sizes):
        raise ValueError("Cost models require positive callable NLOC")
    budgets = settings.budgets
    result = [{} for _ in budgets]
    models = _costs(sizes, budgets)
    simulated = {}
    indices = list(range(n))
    for name in settings.metrics:
        values = scores[name]
        if len(values) != n:
            raise ValueError("All rankings must have the same eligible population")
        bands = ranking(dict(enumerate(values)))
        for j, b in enumerate(budgets):
            if b.count_weight == 100 or b.percentage == 100 or not n:
                k = min(n, b.k) if b.k is not None else n * b.percentage // 100
                result[j][name] = _count(bands, n, k)
        if not n or not models:
            continue
        order = [i for _, ids in bands for i in ids]
        ties = len(bands) != n
        for costs, caps in models.values():
            if ties:
                for j, _ in caps:
                    result[j][name] = Weights([0] * n, settings.draws, "sampled")
                simulated[name] = values
            else:
                for j, ids in _pack(order, costs, caps, settings.packing == "skip"):
                    w = Weights([0] * n, 1, "exact")
                    for i in ids:
                        w.counts[i] = 1
                    result[j][name] = w

    if simulated:
        width = (n + 7) // 8
        columns = len(simulated) * sum(len(caps) for _, caps in models.values())
        if (48 + (n + 6) // 7) * settings.draws * columns > MAX_MASK_BYTES:
            raise ValueError(
                "Too many tie permutations per cutoff. Reduce --draws, rankings or size budgets."
            )
        for trial in range(settings.draws):
            order = indices.copy()
            Random(f"metrolith-backtest-1|{settings.seed}|{key}|{trial}").shuffle(order)
            for name, values in simulated.items():
                ranked = sorted(order, key=values.__getitem__, reverse=True)
                for costs, caps in models.values():
                    for j, chosen in _pack(ranked, costs, caps, settings.packing == "skip"):
                        w = result[j][name]
                        mask = bytearray(width)
                        for i in chosen:
                            w.counts[i] += 1
                            mask[i // 8] |= 1 << (i % 8)
                        w.masks.append(int.from_bytes(mask, "little"))
    return result


def rounded(value):
    return round(value, 8) or 0.0


def _ratio(num, denom):
    return rounded(num / denom) if denom else None


def _policy(w: Weights, sizes, hits, unknown, b: Budget):
    a, d = w.counts, w.denominator
    selected = sum(a)
    volume = sum(x * s for x, s in zip(a, sizes, strict=True))
    observed = sum(a[i] for i in hits)
    missing = sum(a[i] for i in unknown)
    cost = None
    if sizes:
        cost = rounded(
            (b.count_weight * selected / len(sizes) + (100 - b.count_weight) * volume / sum(sizes))
            / d
        )
    return {
        "method": w.method,
        "counts": a,
        "denominator": d,
        "selected": rounded(selected / d),
        "nloc": rounded(volume / d),
        "cost_pct": cost,
        "hits_low": rounded(observed / d),
        "hits_high": rounded((observed + missing) / d),
        "unknown_selected": rounded(missing / d),
        "precision_low": _ratio(observed, selected),
        "precision_high": _ratio(observed + missing, selected),
        "observed_recall": _ratio(observed, d * len(hits)),
    }


def contrast(a: Weights, b: Weights, hits, unknown):
    """Bound a paired difference over a shared, partially observed label vector."""
    common = a.denominator * b.denominator // gcd(a.denominator, b.denominator)
    u, v = common // a.denominator, common // b.denominator

    def delta(i):
        return a.counts[i] * u - b.counts[i] * v

    gap = sum(delta(i) for i in hits)
    lower = upper = gap
    for i in unknown:
        diff = delta(i)
        lower += min(diff, 0)
        upper += max(diff, 0)
    return {
        "difference": rounded(gap / common),
        "low": rounded(lower / common),
        "high": rounded(upper / common),
        "verdict": (
            "left"
            if lower > 0
            else "right"
            if upper < 0
            else "tie"
            if lower == upper
            else "unresolved"
        ),
    }


def _mcse(draws):
    """Standard error of the Monte Carlo mean, conditional on observed labels."""
    n = len(draws)
    if not n:
        return 0.0
    if n == 1:
        return None
    numerator = n * sum(x * x for x in draws) - sum(draws) ** 2
    return rounded(sqrt(numerator / (n * n * (n - 1))))


def _paired_mcse(a, b):
    # An analytical expectation has zero sampling variance. For two sampled
    # policies use paired observations to retain the common-order covariance.
    if not a or not b:
        return _mcse(a or b)
    return _mcse([x - y for x, y in zip(a, b, strict=True)])


def evaluate(weights: list[dict[str, Weights]], sizes, outcomes, settings: Settings):
    """Only this scoring step needs any outcome evidence."""
    hits = [i for i, status in enumerate(outcomes) if status == "edited"]
    unknown = [i for i, status in enumerate(outcomes) if status == "unknown"]
    bits = bytearray((len(sizes) + 7) // 8)
    for i in hits:
        bits[i // 8] |= 1 << (i % 8)
    hit_mask = int.from_bytes(bits, "little")
    result = []
    for b, columns in zip(settings.budgets, weights, strict=True):
        samples = {
            m: [(mask & hit_mask).bit_count() for mask in w.masks] for m, w in columns.items()
        }
        policies = {
            m: {**_policy(columns[m], sizes, hits, unknown, b), "hits_mcse": _mcse(samples[m])}
            for m in settings.metrics
        }
        pairs = [
            {
                "left": x,
                "right": y,
                **contrast(columns[x], columns[y], hits, unknown),
                "difference_mcse": _paired_mcse(samples[x], samples[y]),
            }
            for x, y in combinations(settings.metrics, 2)
        ]
        result.append({"policies": policies, "pairs": pairs})
    return result
