"""Live and counterfactual Top K membership for a single event component."""

from __future__ import annotations

from fractions import Fraction
from math import comb

from modules.backtest.population import Window, decide
from modules.sensitivity.statistics import boundary, ranking, ranks

from .accounting import SIDES


def python_points(frame):
    return [p for p in frame.points if p.row["language"] == "Python"]


def snapshot(frame, index, settings):
    pool, excluded = decide(
        python_points(frame),
        [],
        Window(index, index, index),
        settings.policy(snapshot=True),
    )
    return {p: entry["scores"] for p, entry in pool}, excluded


def _fraction(value):
    return [value.numerator, value.denominator]


def membership(selected, targets, *, all_members=False):
    """Exact joint inclusion under uniform sampling without replacement.

    Use the smaller group size in the binomial coefficients. This avoids
    giant intermediate integers when a large tie straddles the last slot.
    """
    if not targets:
        return None
    tied, slots = len(selected.optional), selected.slots
    optional = len(targets & selected.optional)
    if all_members:
        if len(targets & selected.required) + optional != len(targets) or optional > slots:
            return [0, 1]
        return _fraction(Fraction(comb(slots, optional), comb(tied, optional)))
    if targets & selected.required:
        return [1, 1]
    return _fraction(1 - Fraction(comb(tied - slots, optional), comb(tied, optional)))


def _budget(bands, actors, k):
    chosen = boundary(bands, k)
    callers = {i for i, role in actors.items() if role == "caller"}
    helpers = set(actors) - callers
    return {
        "k": k,
        "required": len(chosen.required),
        "tie_size": len(chosen.optional),
        "slots": chosen.slots,
        "caller": membership(chosen, callers),
        "helper": membership(chosen, helpers),
        "any": membership(chosen, set(actors)),
        "all": membership(chosen, set(actors), all_members=True),
    }


def comparisons(group, pools, settings):
    """Replace only the focal component. All background scores stay frozen."""
    members = {side: group.members(side) for side in SIDES}
    peers = {s: [p for p in pools[s] if p not in members[s]] for s in SIDES}
    result = []
    for metric in settings.metrics:
        for side in SIDES:
            for background in SIDES:
                # The candidate indices here are local to this one hypothetical
                # ranking. Never equate a row number between two snapshots.
                scores = [pools[background][p][metric] for p in peers[background]]
                actors, selected = {}, []
                for position, (p, role) in enumerate(members[side].items(), 1):
                    eligible = p in pools[side]
                    index = len(scores) if eligible else None
                    if eligible:
                        scores.append(pools[side][p][metric])
                    # Preserve ineligible roles in the target set. A negative
                    # index can never enter a ranking of eligible observations.
                    actors[index if eligible else -position] = role
                    selected.append((p, role, index))
                bands = ranking(dict(enumerate(scores)))
                intervals = ranks(bands)
                result.append(
                    {
                        "metric": metric,
                        "side": side,
                        "competitors": background,
                        "population": len(scores),
                        "members": [
                            {
                                "ref": p.ref,
                                "role": role,
                                "score": scores[i] if i is not None else None,
                                "rank": list(intervals[i]) if i is not None else None,
                            }
                            for p, role, i in selected
                        ],
                        "budgets": [_budget(bands, actors, k) for k in settings.top_k],
                    }
                )
    return result
