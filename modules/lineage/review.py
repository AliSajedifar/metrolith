"""Freeze a priced, auditable choice before seeing any later body evidence."""

from __future__ import annotations

from collections import Counter

from modules.backtest.population import Window, decide, follow
from modules.sensitivity.analysis import evidence_hash

from .bindings import AFTER
from .events import require
from .ranking import python_points

ARMS = ("individual", "complete_group")


def _prices(sizes, count, total, budget):
    if budget.k is not None:
        return [1] * len(sizes), budget.k
    w = budget.count_weight
    costs = [w * total + (100 - w) * count * size for size in sizes]
    return costs, budget.percentage * count * total


def pack(order, sizes, costs, cap, groups, packing):
    """Expand each component once, triggered by its highest-ranked sponsor."""
    used, chosen, skipped, seen = 0, [], [], set()
    for i in order:
        if i in seen:
            continue
        batch = groups.get(i, (i,))
        seen.update(batch)
        price = sum(costs[j] for j in batch)
        if used + price > cap:
            skipped.append(i)
            if packing == "prefix":
                break
            continue
        used += price
        chosen.extend(batch)
        if used == cap:
            break
    require(
        len(chosen) == len(set(chosen)) and used <= cap, "Duplicate or over-budget review charge"
    )
    return {
        "selected": chosen,
        "count": len(chosen),
        "nloc": sum(sizes[i] for i in chosen),
        "spent": used,
        "remaining": cap - used,
        "oversized": skipped,
    }


def _orders(entries, metrics, seed, sha):
    # One seeded order for all ties, independent of metric and of later revisions.
    priority = sorted(
        range(len(entries)),
        key=lambda i: evidence_hash({"seed": seed, "cut": sha, "id": entries[i]["row_id"]}),
    )
    return {m: sorted(priority, key=lambda i: -entries[i]["scores"][m]) for m in metrics}


def _selections(entries, groups, orders, count, settings):
    sizes = [item["nloc"] for item in entries]
    total = sum(sizes[:count])
    batches = {}
    for group in groups:
        batch = tuple(group["indices"])
        for i in batch:
            require(i not in batches, "Overlapping groups must form one component")
            batches[i] = batch
    choices = []
    for metric, order in orders.items():
        for budget in settings.policy().budgets:
            costs, cap = _prices(sizes, count, total, budget)
            direct = pack(order, sizes, costs, cap, {}, settings.packing)
            whole = pack(order, sizes, costs, cap, batches, settings.packing)
            chosen = set(direct["selected"])
            indirect = {j for i in chosen for j in batches.get(i, ())} - chosen
            choices.append(
                {
                    "metric": metric,
                    "budget": budget.as_dict(),
                    "cap": cap,
                    "individual": direct,
                    "indirect": sorted(indirect),
                    "complete_group": whole,
                }
            )
    return choices


def freeze(sha, cut, frame, groups, past, settings):
    """The input links stop at the cutoff. Only eligible functions can initiate review.

    An established caller can sponsor a new helper. Such a helper is outside
    the ranking and still costs its full price in the complete-group arm.
    """
    require(len(past) == cut, "Only pre-cutoff links may enter a review decision")
    span = min(settings.lookback, cut)
    window = Window(cut - span, cut, cut)
    points = python_points(frame)
    if span < settings.lookback and settings.cohort == "established":
        eligible = []
        excluded = [
            {"ref": p.ref, "reason": "insufficient_lookback", "revision": 0} for p in points
        ]
        reason = "insufficient_lookback"
    else:
        eligible, excluded = decide(points, past, window, settings.policy())
        reason = None if eligible else "empty_cohort"
    targets, entries = [], []

    def add(point, fields):
        targets.append(point)
        entries.append(
            {
                **fields,
                "row_id": point.row["callable_row_id"],
                "nloc": point.row["metrics"]["nloc"],
                "body_sha256": point.row["body_sha256"],
            }
        )

    for point, entry in eligible:
        add(point, entry)
    count = len(entries)
    orders = _orders(entries, settings.metrics, settings.seed, sha)
    index = {p: i for i, p in enumerate(targets)}
    more = {p for group in groups for p in group.members(AFTER)} - index.keys()
    for point in sorted(more, key=lambda p: p.ref):
        index[point] = len(entries)
        add(point, {"ref": point.ref, "scores": None, "prior": None, "history_gap": None})
    components = []
    for group in groups:
        roles = group.members(AFTER)
        components.append(
            {
                "id": group.identifier,
                "indices": [index[p] for p in roles],
                "callers": [index[p] for p, role in roles.items() if role == "caller"],
                "helpers": [index[p] for p, role in roles.items() if role == "helper"],
            }
        )
    choices = _selections(entries, components, orders, count, settings) if count else []
    decision = {
        "cut": cut,
        "commit": sha,
        "start": cut - span,
        "cohort": settings.cohort,
        "lookback": settings.lookback,
        "packing": settings.packing,
        "seed": settings.seed,
        "reason": reason,
        "eligible": count,
        "eligible_nloc": sum(x["nloc"] for x in entries[:count]),
        "excluded": excluded,
        "observations": entries,
        "groups": components,
        "orders": orders,
        "choices": choices,
    }
    return decision, targets


def _state(ids, events):
    states = {events[i]["state"] for i in ids}
    if not states:
        return None
    if "edited" in states:
        return "edited"
    return "unknown" if "unknown" in states else "stable"


def _first(ids, events, state):
    return min((events[i]["step"] for i in ids if events[i]["state"] == state), default=None)


def _group_result(group, events):
    callers, helpers = (_state(group[k], events) for k in ("callers", "helpers"))
    if helpers is None:
        pattern = "no_post_helper"
    elif "unknown" in (callers, helpers):
        pattern = "uncertain"
    elif callers == helpers:
        pattern = "both" if callers == "edited" else "stable"
    else:
        pattern = "caller_only" if callers == "edited" else "helper_only"
    members = group["indices"]
    return {
        "id": group["id"],
        "caller": callers,
        "helper": helpers,
        "any": _state(members, events),
        "pattern": pattern,
        "first_edit": _first(members, events, "edited"),
        "first_loss": _first(members, events, "unknown"),
        "unknown": sum(events[i]["state"] == "unknown" for i in members),
    }


def _hits(ids, events):
    states = Counter(events[i]["state"] for i in ids)
    return {
        "count": len(ids),
        "edited": states["edited"],
        "stable": states["stable"],
        "unknown": states["unknown"],
        "hits_low": states["edited"],
        "hits_high": states["edited"] + states["unknown"],
        "first_edit": _first(ids, events, "edited"),
        "first_loss": _first(ids, events, "unknown"),
    }


def difference(left, right, events):
    """Bounds for left minus right. Common unknown outcomes cancel exactly."""
    left, right = set(left), set(right)
    a, b = _hits(left - right, events), _hits(right - left, events)
    return {"low": a["hits_low"] - b["hits_high"], "high": a["hits_high"] - b["hits_low"]}


def _score(choice, reference, groups, events):
    direct, whole = (choice[arm]["selected"] for arm in ARMS)
    indirect = choice["indirect"]
    result = {
        "individual": _hits(direct, events),
        "indirect": _hits(indirect, events),
        "exposed": _hits(direct + indirect, events),
        "complete_group": _hits(whole, events),
        "complete_minus_individual": difference(whole, direct, events),
        "minus_first_metric": {
            arm: difference(choice[arm]["selected"], reference[arm]["selected"], events)
            for arm in ARMS
        },
        "group_coverage": {},
    }
    for arm in ARMS:
        selected = set(choice[arm]["selected"])
        touched = [g for g in groups if selected.intersection(g["indices"])]
        states = Counter(_state(selected.intersection(g["indices"]), events) for g in touched)
        result["group_coverage"][arm] = {
            "total": len(groups),
            "touched": len(touched),
            "fully_inspected": sum(selected.issuperset(g["indices"]) for g in touched),
            "direct_hits": states["edited"],
            "unknown": states["unknown"],
        }
    return result


def observe(decision, targets, links, revisions, settings):
    """A missing suffix never fabricates a stable outcome or a partial horizon."""
    cut, horizon = decision["cut"], settings.horizon
    available = len(revisions) - 1 - cut
    result = {
        "status": "not_requested",
        "horizon": horizon,
        "available": available,
        "end": None,
        "observations": [],
        "groups": [],
        "evaluations": [],
    }
    if horizon is None:
        return result
    if horizon > available:
        result["status"] = "insufficient_history"
        return result
    window = Window(decision["start"], cut, cut + horizon)
    result.update(status="observed", end=window.end)
    outcomes = result["observations"]
    for p in targets:
        item = follow(p, links, window)
        outcomes.append({**item, "step": item["revision"] - cut})
    groups = decision["groups"]
    result["groups"] = [_group_result(g, outcomes) for g in groups]
    first = {}
    for choice in decision["choices"]:
        reference = first.setdefault(choice["budget"]["label"], choice)
        result["evaluations"].append(_score(choice, reference, groups, outcomes))
    return result
