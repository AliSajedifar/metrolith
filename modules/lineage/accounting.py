"""Conservation checks over sets of measured callables and syntax fingerprints."""

from __future__ import annotations

from collections import Counter, defaultdict

from modules.evolution.evidence import CC, COGNITIVE

from .bindings import AFTER, BEFORE
from .events import require

SIDES = (BEFORE, AFTER)
STATES = (
    "same_function",
    "cross_boundary",
    "other_group_member",
    "ambiguous",
    "pre_only",
    "post_only",
)


def totals(members):
    values = [p.row["metrics"] for p in members]
    cc = [m[CC] for m in values]
    cognitive = [m[COGNITIVE] for m in values]
    decisions = sum(m["decision_point_count"] for m in values)
    booleans = sum(m["boolean_operator_count"] for m in values)
    require(sum(cc) - len(cc) == decisions + booleans, "Decision accounting does not reconcile")
    return {
        "functions": len(cc),
        "cc_sum": sum(cc),
        "peak_cc": max(cc),
        "decisions": decisions,
        "booleans": booleans,
        "excess": decisions + booleans,
        "cognitive_sum": sum(cognitive),
        "peak_cognitive": max(cognitive),
        "nloc": sum(m["nloc"] for m in values),
    }


def _changes(a, b):
    before, after = totals(a), totals(b)
    return {
        BEFORE: before,
        AFTER: after,
        "delta": {k: after[k] - before[k] for k in before},
    }


def _status(left, right, retained, transfers):
    if not left:
        return "post_only"
    if not right:
        return "pre_only"
    if len(left) != 1 or len(right) != 1:
        return "ambiguous"
    pair = left[0][0], right[0][0]
    if pair in retained:
        return "same_function"
    if pair in transfers:
        return "cross_boundary"
    return "other_group_member"


def _sites(group, members, syntax):
    occurrences = defaultdict(lambda: {BEFORE: [], AFTER: []})
    for side in SIDES:
        for point in members[side]:
            for i, site in enumerate(syntax.get(point)["sites"]):
                occurrences[site["kind"], site["sha256"]][side].append((point, i, site["span"]))
    retained = set(group.callers.items())
    transfers = {(a, h) if action == "extract" else (h, b) for action, a, b, h in group.relations}
    counts = {side: Counter(dict.fromkeys(STATES, 0)) for side in SIDES}
    rows, by_pair = [], Counter()
    for (kind, sha), sides in sorted(occurrences.items()):
        status = _status(sides[BEFORE], sides[AFTER], retained, transfers)
        row = {"kind": kind, "sha256": sha, "status": status}
        if status == "cross_boundary":
            by_pair[sides[BEFORE][0][0], sides[AFTER][0][0]] += 1
        for side in SIDES:
            counts[side][status] += len(sides[side])
            row[side] = [{"ref": p.ref, "site": i, "span": span} for p, i, span in sides[side]]
        rows.append(row)
    return rows, {side: dict(counts[side]) for side in SIDES}, by_pair


def account(group, attempts, syntax):
    result = {
        "id": group.identifier,
        "cut": group.cut,
        "action": group.action,
        "attempts": group.attempts,
        "status": "outside_joint_coverage",
        "members": {BEFORE: [], AFTER: []},
        "relations": [],
        "effects": None,
        "sites": [],
        "site_counts": None,
        "rankings": [],
    }
    if any(attempts[i]["status"] != "measured" for i in group.attempts):
        return result
    members = {side: group.members(side) for side in SIDES}
    result["members"] = {
        side: [{"ref": p.ref, "role": role} for p, role in members[side].items()] for side in SIDES
    }
    result["effects"] = {
        "group": _changes(members[BEFORE], members[AFTER]),
        "callers": _changes(group.callers, group.callers.values()),
    }
    result["sites"], result["site_counts"], crossed = _sites(group, members, syntax)
    for side in SIDES:
        require(
            sum(result["site_counts"][side].values()) == result["effects"]["group"][side]["excess"],
            "Unaccounted decision sites",
        )
    sources = defaultdict(list)
    for i in group.attempts:
        claims = attempts[i]["bindings"]
        sources[
            attempts[i]["action"],
            tuple(claims["caller_before"]["ref"]),
            tuple(claims["helper"]["ref"]),
        ].append(i)
    for action, a, b, h in sorted(
        group.relations, key=lambda row: (row[0], *(p.ref for p in row[1:]))
    ):
        evidence = sources[action, tuple(a.ref), tuple(h.ref)]
        lines = attempts[evidence[0]]["direct_call_lines"]
        count = crossed[a, h] if action == "extract" else crossed[h, b]
        result["relations"].append(
            {
                "action": action,
                "caller_before": a.ref,
                "caller_after": b.ref,
                "helper": h.ref,
                "attempts": evidence,
                "caller_basis": attempts[evidence[0]]["caller_basis"],
                "helper_basis": attempts[evidence[0]]["helper_basis"],
                "direct_call_lines": lines,
                "unique_transfers": count,
                "call_and_syntax": bool(lines and count),
            }
        )
    result["status"] = "measured"
    return result
