"""Lossless keys for joining research CSVs without parsing display strings."""

from __future__ import annotations

import csv
import io
from urllib.parse import quote

from modules.evolution.table import spreadsheet_cell

from .accounting import SIDES, STATES
from .events import ACTORS
from .review import ARMS

SHARED = (
    "metrolith_lineage_format_version",
    "lineage_contract_version",
    "program_version",
    "status",
    "source_sha256",
    "repository",
    "cut",
    "parent",
    "child",
    "cohort",
    "lookback",
    "horizon",
    "follow_matching",
    "seed",
    "packing",
    "decision_sha256",
    "followup",
)
GROUP = (*SHARED, "group_id", "action", "coverage")
IDENTITY = ("path", "qualified_name", "start_line", "end_line", "callable_row_id", "body_sha256")
COST = ("metric", "budget", "model", "k", "percentage", "count_weight", "cap")
FOLLOW = ("outcome", "step", "terminal_commit", "terminal_reason")
MEASURES = (
    "functions",
    "cc_sum",
    "peak_cc",
    "decisions",
    "booleans",
    "excess",
    "cognitive_sum",
    "peak_cognitive",
    "nloc",
)
GROUPS = (
    *GROUP,
    "attempts",
    "relations",
    "problems",
    "callers",
    "helpers",
    *(
        f"{scope}_{name}_{side}"
        for scope in ("callers", "group")
        for name in MEASURES
        for side in (*SIDES, "delta")
    ),
    *(f"{side}_{state}" for side in SIDES for state in STATES),
    "caller_outcome",
    "helper_outcome",
    "group_outcome",
    "pattern",
    "first_edit",
    "first_loss",
)
HEADERS = {
    "agreement-csv": (
        "metrolith_lineage_format_version",
        "lineage_contract_version",
        "program_version",
        "status",
        "source_sha256",
        "repository",
        "reviewed_attempts",
        "unresolved_attempts",
        "uncertain_pairs",
        "conflicting_pairs",
        "positive_pairs",
        "negative_pairs",
        "method",
        "input_sha256",
        "tp",
        "fp",
        "tn",
        "fn",
        "abstained",
        *(
            f"{name}_{col}"
            for name in ("coverage", "precision", "recall")
            for col in ("numerator", "denominator")
        ),
    ),
    "csv": GROUPS,
    "groups-csv": GROUPS,
    "attempts-csv": (
        *GROUP,
        "event_id",
        "adapter",
        "tool",
        "version",
        "input_sha256",
        "review",
        "problems",
        "caller_basis",
        "helper_basis",
        "direct_call_lines",
        "pair_witness",
        *(
            f"{actor}_{key}"
            for actor in ACTORS
            for key in ("path", "qualified_name", "start_line", "end_line")
        ),
    ),
    "members-csv": (
        *GROUP,
        "side",
        "role",
        "commit",
        *IDENTITY,
        "url",
        "cc",
        "cognitive",
        "decisions",
        "booleans",
        "nloc",
        "eligible",
        *FOLLOW,
    ),
    "sites-csv": (
        *GROUP,
        "side",
        "role",
        "commit",
        *IDENTITY,
        "kind",
        "syntax_sha256",
        "correspondence",
        "before_count",
        "after_count",
        "line",
        "column",
        "last_line",
        "end_column",
        "url",
    ),
    "ranks-csv": (
        *GROUP,
        "side",
        "role",
        *IDENTITY,
        "metric",
        "score",
        "rank_first",
        "rank_last",
        "competitors",
        "population",
        "k",
        "required",
        "tie_size",
        "slots",
        *(
            f"{role}_{col}"
            for role in ("caller", "helper", "any", "all")
            for col in ("numerator", "denominator")
        ),
    ),
    "decisions-csv": (
        *SHARED,
        *COST,
        "arm",
        "eligible",
        "eligible_nloc",
        "count",
        "nloc",
        "spent",
        "remaining",
        "edited",
        "stable",
        "unknown",
        "hits_low",
        "hits_high",
        "first_edit",
        "first_loss",
        "indirect_count",
        "indirect_edited",
        "indirect_unknown",
        "groups_total",
        "groups_touched",
        "groups_fully_inspected",
        "groups_direct_hits",
        "groups_unknown",
        "complete_minus_individual_low",
        "complete_minus_individual_high",
        "reference_metric",
        "minus_reference_low",
        "minus_reference_high",
    ),
    "selections-csv": (
        *SHARED,
        *COST,
        *IDENTITY,
        "group_id",
        "role",
        "eligible",
        "nloc",
        "score",
        "order",
        "individual",
        "indirect",
        "complete_group",
        "individual_position",
        "complete_group_position",
        *FOLLOW,
    ),
}


def observation(doc, ref):
    return doc["source"]["history"]["files"][ref[0]]["rows"][ref[1]]


def commit(doc, index):
    return doc["source"]["history"]["revisions"][index]["commit_sha"]


def url(doc, sha, row, span=None):
    slug = doc["source"]["repository"]
    if not slug:
        return None
    start, end = (span[0], span[2]) if span else (row["start_line"], row["end_line"])
    return f"https://github.com/{slug}/blob/{sha}/{quote(row['path'])}#L{start}-L{end}"


def event_index(doc):
    return {
        (i, event["id"]): event
        for i, source in enumerate(doc["source"]["inputs"])
        for event in source["events"]
    }


def _identity(row):
    return {k: row[k] for k in IDENTITY}


def accepts(doc, group, function, path, events):
    if not function and not path:
        return True
    for i in group["attempts"]:
        attempt = doc["attempts"][i]
        event = events[attempt["source"], attempt["event_id"]]
        for actor in ACTORS:
            ref = attempt["bindings"].get(actor, {}).get("ref")
            row = observation(doc, ref) if ref else event[actor]
            if not row or path and row["path"] != path:
                continue
            name = row["qualified_name"] or ""
            if not function or function in (name, name.rsplit(".", 1)[-1]):
                return True
    return False


def _shared(doc, cut, window):
    return {
        "metrolith_lineage_format_version": doc["format_version"],
        "lineage_contract_version": doc["lineage_contract_version"],
        "program_version": doc["program_version"],
        "status": doc["status"],
        "source_sha256": doc["source_sha256"],
        "repository": doc["source"]["repository"],
        "cut": cut,
        "parent": commit(doc, cut - 1) if cut else None,
        "child": commit(doc, cut) if cut is not None else None,
        **{
            k: doc["settings"][k]
            for k in ("cohort", "lookback", "horizon", "follow_matching", "seed", "packing")
        },
        "decision_sha256": window["decision_sha256"] if window else None,
        "followup": window["followup"]["status"] if window else None,
    }


def _event_rows(doc, events, windows, function, path):
    for i, a in enumerate(doc["attempts"]):
        source = doc["source"]["inputs"][a["source"]]
        event = events[a["source"], a["event_id"]]
        if not accepts(doc, {"attempts": [i]}, function, path, events):
            continue
        row = _shared(doc, a["cut"], windows.get(a["cut"]))
        row.update(
            group_id=a["group"],
            action=a["action"],
            coverage=a["status"],
            event_id=a["event_id"],
            parent=event["parent"] or row["parent"],
            child=event["child"],
            adapter=source["adapter"],
            tool=source["tool"],
            version=source["version"],
            input_sha256=source["sha256"],
            review=a["review"],
            problems="|".join(a["problems"]),
            caller_basis=a["caller_basis"],
            helper_basis=a["helper_basis"],
            direct_call_lines="|".join(map(str, a["direct_call_lines"])),
            pair_witness=a["pair_witness"],
        )
        for actor in ACTORS:
            row.update({f"{actor}_{k}": value for k, value in (event[actor] or {}).items()})
        yield row


def _group_row(doc, group, window):
    attempts = [doc["attempts"][i] for i in group["attempts"]]
    result = {
        "attempts": len(attempts),
        "relations": len(group["relations"]),
        "problems": "|".join(sorted({p for a in attempts for p in a["problems"]})),
    }
    if not group["effects"]:
        return result
    for role in ("caller", "helper"):
        result[role + "s"] = "|".join(
            sorted(
                {
                    observation(doc, m["ref"])["qualified_name"]
                    for side in SIDES
                    for m in group["members"][side]
                    if m["role"] == role
                }
            )
        )
    for scope, changes in group["effects"].items():
        for side, values in changes.items():
            result.update({f"{scope}_{k}_{side}": v for k, v in values.items()})
    for side, counts in group["site_counts"].items():
        result.update({f"{side}_{k}": v for k, v in counts.items()})
    for record in window["followup"]["groups"]:
        if record["id"] == group["id"]:
            result.update(
                caller_outcome=record["caller"],
                helper_outcome=record["helper"],
                group_outcome=record["any"],
                pattern=record["pattern"],
                first_edit=record["first_edit"],
                first_loss=record["first_loss"],
            )
    return result


def _outcome(doc, window, i):
    outcomes = window["followup"]["observations"]
    if not outcomes:
        return {}
    outcome = outcomes[i]
    return {
        "outcome": outcome["state"],
        "step": outcome["step"],
        "terminal_commit": commit(doc, outcome["revision"]),
        "terminal_reason": outcome["reason"],
    }


def _members(doc, group, window, sites):
    if not group["effects"]:
        return
    decision = window["decision"]
    indices = {tuple(o["ref"]): i for i, o in enumerate(decision["observations"])}
    for side in SIDES:
        sha = commit(doc, group["cut"] - int(side == "before"))
        roles = {tuple(m["ref"]): m["role"] for m in group["members"][side]}
        if sites:
            for site in group["sites"]:
                for hit in site[side]:
                    row = observation(doc, hit["ref"])
                    span = hit["span"]
                    yield {
                        **_identity(row),
                        "side": side,
                        "role": roles[tuple(hit["ref"])],
                        "commit": sha,
                        "kind": site["kind"],
                        "syntax_sha256": site["sha256"],
                        "correspondence": site["status"],
                        "before_count": len(site["before"]),
                        "after_count": len(site["after"]),
                        "line": span[0],
                        "column": span[1],
                        "last_line": span[2],
                        "end_column": span[3],
                        "url": url(doc, sha, row, span),
                    }
        else:
            for ref, role in roles.items():
                row = observation(doc, ref)
                m = row["metrics"]
                item = {
                    **_identity(row),
                    "side": side,
                    "role": role,
                    "commit": sha,
                    "url": url(doc, sha, row),
                    "cc": m["cyclomatic_complexity"],
                    "cognitive": m["cognitive_complexity"],
                    "decisions": m["decision_point_count"],
                    "booleans": m["boolean_operator_count"],
                    "nloc": m["nloc"],
                }
                if side == "after":
                    item.update(
                        eligible=indices[ref] < decision["eligible"],
                        **_outcome(doc, window, indices[ref]),
                    )
                yield item


def _rank_rows(doc, group):
    for comparison in group["rankings"]:
        for member in comparison["members"]:
            row = observation(doc, member["ref"])
            start, end = member["rank"] or (None, None)
            for budget in comparison["budgets"]:
                item = {
                    **_identity(row),
                    "side": comparison["side"],
                    "role": member["role"],
                    "metric": comparison["metric"],
                    "score": member["score"],
                    "rank_first": start,
                    "rank_last": end,
                    "competitors": comparison["competitors"],
                    "population": comparison["population"],
                    **{k: budget[k] for k in ("k", "required", "tie_size", "slots")},
                }
                for role in ("caller", "helper", "any", "all"):
                    item[role + "_numerator"], item[role + "_denominator"] = budget[role] or (
                        None,
                        None,
                    )
                yield item


def _decision_rows(doc, window, selections):
    decision, followup = window["decision"], window["followup"]
    groups = {
        i: (g["id"], "caller" if i in g["callers"] else "helper")
        for g in decision["groups"]
        for i in g["indices"]
    }
    for j, choice in enumerate(decision["choices"]):
        b = choice["budget"]
        shared = {
            "metric": choice["metric"],
            "budget": b["label"],
            "cap": choice["cap"],
            **{k: b[k] for k in ("model", "k", "percentage", "count_weight")},
        }
        if selections:
            positions = {
                arm: {i: k for k, i in enumerate(choice[arm]["selected"], 1)} for arm in ARMS
            }
            indirect = set(choice["indirect"])
            order = {i: k for k, i in enumerate(decision["orders"][choice["metric"]], 1)}
            for i, entry in enumerate(decision["observations"]):
                group, role = groups.get(i, (None, None))
                yield {
                    **shared,
                    **_identity(observation(doc, entry["ref"])),
                    "group_id": group,
                    "role": role,
                    "eligible": i < decision["eligible"],
                    "nloc": entry["nloc"],
                    "score": (entry["scores"] or {}).get(choice["metric"]),
                    "order": order.get(i),
                    "indirect": i in indirect,
                    **{arm: i in positions[arm] for arm in ARMS},
                    **{arm + "_position": positions[arm].get(i) for arm in ARMS},
                    **_outcome(doc, window, i),
                }
        else:
            for arm in ARMS:
                item = {
                    **shared,
                    "arm": arm,
                    "eligible": decision["eligible"],
                    "eligible_nloc": decision["eligible_nloc"],
                    **{k: choice[arm][k] for k in ("count", "nloc", "spent", "remaining")},
                }
                if arm == "individual":
                    item["indirect_count"] = len(choice["indirect"])
                if followup["evaluations"]:
                    result = followup["evaluations"][j]
                    item.update(result[arm])
                    if arm == "individual":
                        item.update(
                            indirect_edited=result["indirect"]["edited"],
                            indirect_unknown=result["indirect"]["unknown"],
                        )
                    item.update(
                        {"groups_" + k: v for k, v in result["group_coverage"][arm].items()}
                    )
                    item["reference_metric"] = doc["settings"]["metrics"][0]
                    for end in ("low", "high"):
                        item["complete_minus_individual_" + end] = result[
                            "complete_minus_individual"
                        ][end]
                        item["minus_reference_" + end] = result["minus_first_metric"][arm][end]
                yield item


def _rows(doc, fmt, function, path):
    if not doc["summary"]:
        return
    if fmt == "agreement-csv":
        if function or path:
            raise ValueError("Agreement uses the full set of reviewed pairs")
        study = _shared(doc, None, None)
        common = {k: study[k] for k in HEADERS[fmt] if k in study}
        agreement = doc["summary"]["agreement"]
        common.update({k: v for k, v in agreement.items() if k != "comparisons"})
        for result in agreement["comparisons"]:
            row = {
                **common,
                **{k: result[k] for k in ("method", "tp", "fp", "tn", "fn", "abstained")},
            }
            if result["source"] is not None:
                row["input_sha256"] = doc["source"]["inputs"][result["source"]]["sha256"]
            for name in ("coverage", "precision", "recall"):
                row[name + "_numerator"], row[name + "_denominator"] = result[name] or (None, None)
            yield row
        return
    windows = {w["cut"]: w for w in doc["windows"]}
    if fmt in ("decisions-csv", "selections-csv"):
        if function or path:
            raise ValueError("Cutoff-wide decisions require full populations")
        for cut, window in windows.items():
            shared = _shared(doc, cut, window)
            for row in _decision_rows(doc, window, fmt == "selections-csv"):
                yield shared | row
        return
    events = event_index(doc)
    if fmt == "attempts-csv":
        yield from _event_rows(doc, events, windows, function, path)
        return
    for group in doc["groups"]:
        if not accepts(doc, group, function, path, events):
            continue
        window = windows.get(group["cut"])
        shared = _shared(doc, group["cut"], window)
        shared.update(group_id=group["id"], action=group["action"], coverage=group["status"])
        if fmt in ("csv", "groups-csv"):
            yield shared | _group_row(doc, group, window)
        elif fmt == "ranks-csv":
            for row in _rank_rows(doc, group):
                yield shared | row
        else:
            for row in _members(doc, group, window, fmt == "sites-csv"):
                yield shared | row


def chunks(document, fmt, function=None, path=None):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=HEADERS[fmt], lineterminator="\n")
    writer.writeheader()
    for row in _rows(document, fmt, function, path):
        writer.writerow({k: spreadsheet_cell(v) for k, v in row.items()})
        if stream.tell() >= 256 * 1024:
            yield stream.getvalue()
            stream.seek(0)
            stream.truncate()
    yield stream.getvalue()
