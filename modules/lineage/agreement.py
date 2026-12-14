"""Conditional agreement on explicit human labels. No implicit negatives."""

from __future__ import annotations

from collections import defaultdict
from fractions import Fraction

from .events import ACTORS


def _identity(attempt):
    if attempt["pair_witness"] is None:
        return None
    return (
        attempt["cut"],
        attempt["action"],
        *(tuple(attempt["bindings"][a]["ref"]) for a in ACTORS),
    )


def _ratio(x, y):
    if not y:
        return None
    f = Fraction(x, y)
    return [f.numerator, f.denominator]


def _counts(method, index, references, predict):
    tp = fp = tn = fn = abstained = 0
    for identity, positive, attempt in references:
        result = predict(identity, attempt)
        if result is None:
            abstained += 1
        elif positive:
            tp += int(result)
            fn += int(not result)
        else:
            fp += int(result)
            tn += int(not result)
    return {
        "method": method,
        "source": index,
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "abstained": abstained,
        "coverage": _ratio(tp + fp + tn + fn, len(references)),
        # A collection of positive examples alone cannot estimate precision.
        "precision": _ratio(tp, tp + fp) if fp + tn else None,
        "recall": _ratio(tp, tp + fn),
    }


def compare(source, attempts):
    """Count each resolved tuple once, retaining uncertainty and conflicting votes.

    The syntax screen is deliberately pair-local. Group accounting can be
    more conservative when several callers contain the same predicate.
    """
    votes, positive, gaps = defaultdict(list), defaultdict(set), defaultdict(set)
    unresolved = reviewed = 0
    for item in attempts:
        index = item["source"]
        kind = source["inputs"][index]["adapter"]
        key = _identity(item)
        if kind == "reviewed":
            reviewed += 1
            if key is None:
                unresolved += 1
            else:
                votes[key].append(item)
        if kind == "refactoringminer":
            if key is None:
                gaps[index].add(item["cut"])
            else:
                positive[index].add(key)
    references, uncertain, conflicts = [], 0, 0
    for key, rows in votes.items():
        labels = {a["review"] for a in rows}
        if len(labels) != 1:
            conflicts += 1
        elif "uncertain" in labels:
            uncertain += 1
        else:
            references.append((key, "accepted" in labels, rows[0]))
    results = []
    if references:
        results.append(
            _counts("direct_call", None, references, lambda _, a: bool(a["direct_call_lines"]))
        )
        results.append(
            _counts(
                "call_and_site",
                None,
                references,
                lambda _, a: bool(a["direct_call_lines"]) and a["pair_witness"],
            )
        )
        for index, inp in enumerate(source["inputs"]):
            if inp["adapter"] != "refactoringminer":
                continue
            covered = set(inp["reported_children"])

            def detector(key, _, i=index, children=covered):
                if key in positive[i]:
                    return True
                cut = key[0]
                if (
                    cut in gaps[i]
                    or source["history"]["revisions"][cut]["commit_sha"] not in children
                ):
                    return None
                return False

            results.append(_counts("refactoringminer", index, references, detector))
    positives = sum(yes for _, yes, _ in references)
    return {
        "reviewed_attempts": reviewed,
        "unresolved_attempts": unresolved,
        "uncertain_pairs": uncertain,
        "conflicting_pairs": conflicts,
        "positive_pairs": positives,
        "negative_pairs": len(references) - positives,
        "comparisons": results,
    }
