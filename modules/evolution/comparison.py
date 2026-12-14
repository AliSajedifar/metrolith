"""Compare complete ledgers. Keep population effects apart from paired deltas."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from modules.callable_ledger import lower_median
from modules.config import COMPLEXITY_CONTRACT_VERSION
from modules.git_change_extractor import GitFileChange

from .bounds import rise_bound
from .evidence import CC, COGNITIVE, CONTRACTS, METRICS, FileEvidence, Snapshot, symbol_of
from .matching import match

AMBIGUOUS = frozenset({"duplicate_symbol", "duplicate_body", "competing_bodies"})


def contract_errors(base: Mapping, head: Mapping) -> list[str]:
    errors = [field + "_incompatible" for field in CONTRACTS
              if not base.get(field) or base[field] != head.get(field)]
    if base.get("complexity_contract_version") != COMPLEXITY_CONTRACT_VERSION:
        errors.append("unsupported_complexity_contract")
    return sorted(errors)


def deltas(base: Mapping, head: Mapping) -> dict[str, int | None]:
    before, after = base["metrics"], head["metrics"]
    return {
        key: (after[key] - before[key] if None not in (before[key], after[key]) else None)
        for key in METRICS
    }


def changes(base: Mapping, head: Mapping) -> list[str]:
    result = []
    if base["path"] != head["path"]:
        result.append("moved")
    if base["name"] != head["name"]:
        result.append("renamed")
    if base["qualified_name"].removesuffix(base["name"]) != head["qualified_name"].removesuffix(head["name"]):
        result.append("owner_changed")
    if base["signature_discriminator"] != head["signature_discriminator"]:
        result.append("signature_changed")
    if base["metrics"]["formal_parameter_count"] != head["metrics"]["formal_parameter_count"]:
        result.append("parameter_count_changed")
    return result


def _file_metadata(file: FileEvidence | None, oid: str) -> dict[str, Any] | None:
    if file is None:
        return None
    return {
        "path": file.path,
        "language": file.language,
        "status": file.status,
        "reason": file.reason,
        "content_sha256": file.content_sha256,
        "git_object_id": oid,
    }


def file_comparison_reason(base: Mapping | None, head: Mapping | None, blocked: bool) -> str | None:
    if blocked:
        return "incompatible_contracts"
    for name, side in (("base", base), ("head", head)):
        if side is None:
            return name + "_absent"
        if side["status"] != "complete":
            return name + "_" + side["status"]
    if base["language"] != head["language"]:
        return "language_changed"
    return None


def _aggregate(meta: Mapping | None, rows: list[dict]) -> dict | None:
    if meta is None:
        return None
    summary = dict(meta)
    summary["callable_count"] = len(rows) if meta["status"] == "complete" else None
    for name in (CC, COGNITIVE):
        values = [r["metrics"][name] for r in rows]
        summary[name] = {
            "total": sum(values) if values else None,
            "max": max(values, default=None),
            "median": lower_median(values),
        }
    return summary


def _file_report(
    unit: dict, old: list[dict], new: list[dict], local: list[dict],
) -> dict[str, Any]:
    """Local pairs stay in the same file unit, including exact file renames.

    Departures, arrivals and abstentions contribute to the residuals. A move
    must never be subtracted from the destination file's old population.
    """
    a = _aggregate(unit["base"], old)
    b = _aggregate(unit["head"], new)
    reason = unit["comparison_unavailable_reason"]
    delta = accounting = bounds = None
    masked_total = masked_max = None
    if reason is None and (not old or not new):
        reason = "empty_population"
    bounds_reason = reason
    if reason is None:
        delta = {
            name: {stat: b[name][stat] - a[name][stat] for stat in ("total", "max", "median")}
            for name in (CC, COGNITIVE)
        }
        differences = [item["delta"][CC] for item in local]
        accounting = {
            "within_file_pairs": len(local),
            "increases": sum(d > 0 for d in differences),
            "decreases": sum(d < 0 for d in differences),
            "increase_sum": sum(d for d in differences if d > 0),
            "decrease_magnitude": sum(-d for d in differences if d < 0),
            "base_residual": a[CC]["total"] - sum(m["base"]["metrics"][CC] for m in local),
            "head_residual": b[CC]["total"] - sum(m["head"]["metrics"][CC] for m in local),
        }
        if accounting["increases"]:
            masked_total = delta[CC]["total"] <= 0
            masked_max = delta[CC]["max"] <= 0
        if len(old) != len(new):
            bounds_reason = "different_population_sizes"
        else:
            bounds = rise_bound([r["metrics"][CC] for r in old], [r["metrics"][CC] for r in new])
            bounds["all_paired_within_file"] = len(local) == len(old)
    return {
        "change_kind": unit["change_kind"], "base": a, "head": b,
        "comparison_unavailable_reason": reason, "delta": delta,
        "cyclomatic_accounting": accounting,
        "increase_with_nonrising_total": masked_total,
        "increase_with_nonrising_max": masked_max,
        "persistence_bounds": bounds, "bounds_unavailable_reason": bounds_reason,
    }


def file_reports(units: list[dict], matches: list[dict], unresolved: list[dict]) -> list[dict]:
    by_path = {"base": defaultdict(list), "head": defaultdict(list)}
    same_file = defaultdict(list)
    for link in matches:
        for side in by_path:
            row = link[side]
            by_path[side][row["path"]].append(row)
        same_file[link["base"]["path"], link["head"]["path"]].append(link)
    for item in unresolved:
        row = item["observation"]
        by_path[item["side"]][row["path"]].append(row)
    reports = []
    for unit in units:
        a = (unit["base"] or {}).get("path")
        b = (unit["head"] or {}).get("path")
        reports.append(_file_report(
            unit, by_path["base"][a], by_path["head"][b], same_file[a, b],
        ))
    return reports


def summarize(files: list[dict], matches: list[dict], unresolved: list[dict]) -> dict[str, int]:
    """All counts are observations on one edge, never distinct functions."""
    counts = {
        "changed_files": sum(f["change_kind"] != "unchanged" for f in files),
        "unchanged_files": sum(f["change_kind"] == "unchanged" for f in files),
        "comparable_files": sum(f["delta"] is not None for f in files),
        "matched_pairs": len(matches),
        "increases": sum(m["delta"][CC] > 0 for m in matches),
        "decreases": sum(m["delta"][CC] < 0 for m in matches),
        "unchanged_cc": sum(m["delta"][CC] == 0 for m in matches),
        "cognitive_increases": sum(m["delta"][COGNITIVE] > 0 for m in matches),
        "cognitive_decreases": sum(m["delta"][COGNITIVE] < 0 for m in matches),
        "opposite_directions": sum(m["delta"][CC] * m["delta"][COGNITIVE] < 0 for m in matches),
        "renamed": sum("renamed" in m["changes"] for m in matches),
        "moved": sum("moved" in m["changes"] for m in matches),
        "masked_by_total": sum(f["increase_with_nonrising_total"] is True for f in files),
        "masked_by_max": sum(f["increase_with_nonrising_max"] is True for f in files),
    }
    for side in ("base", "head"):
        statuses = Counter(r["status"] for r in unresolved if r["side"] == side)
        counts[side + "_observations"] = len(matches) + sum(statuses.values())
        for status in ("unmatched", "ambiguous", "unavailable"):
            counts[side + "_" + status] = statuses[status]
    return counts


def edge_reasons(base: Mapping, head: Mapping, files: list[dict], unresolved: list[dict]) -> list[str]:
    reasons = set(contract_errors(base, head))
    for side, meta in (("base", base), ("head", head)):
        if meta["analysis_status"] != "complete":
            reasons.add(side + "_analysis_" + meta["analysis_status"])
        if any(f[side] and f[side]["status"] == "unavailable" for f in files):
            reasons.add(side + "_file_evidence_unavailable")
    if any(r["reason"] == "similarity_budget_exceeded" for r in unresolved):
        reasons.add("similarity_budget_exceeded")
    if any(r["observation"]["body_status"] in {"blob_mismatch", "unavailable"} for r in unresolved):
        reasons.add("body_evidence_unavailable")
    return sorted(reasons)


def compare(
    base: Snapshot, head: Snapshot, files: Sequence[GitFileChange], strategy: str,
) -> dict[str, Any]:
    blocked = bool(contract_errors(base.metadata, head.metadata))
    rows = ([], [])
    units, unresolved = [], []
    renames = {}
    for change in files:
        a, b = base.files.get(change.base_path), head.files.get(change.head_path)
        if change.change_kind == "unchanged" and a.status == b.status == "excluded":
            # Keep excluded *changes* visible. An untouched excluded source
            # contributes no measured population on either side.
            continue
        left = _file_metadata(a, change.old_object)
        right = _file_metadata(b, change.new_object)
        reason = file_comparison_reason(left, right, blocked)
        units.append({
            "change_kind": change.change_kind, "base": left, "head": right,
            "comparison_unavailable_reason": reason,
        })
        if change.change_kind == "renamed_exact" and reason is None:
            renames[a.path] = b.path
        for index, file in enumerate((a, b)):
            if file is None:
                continue
            if blocked or (a is not None and b is not None and reason is not None):
                # Do not let a failed or excluded counterpart manufacture a
                # move. Real file additions/deletions can supply move evidence.
                unresolved.extend({
                    "side": ("base", "head")[index], "observation": row.record,
                    "status": "unavailable", "reason": reason,
                } for row in file.rows)
            else:
                rows[index].extend(file.rows)

    candidates = match(
        [r.candidate for r in rows[0]], [r.candidate for r in rows[1]],
        renames=renames, strategy=strategy,
    )
    matched = set(), set()
    links = []
    for link in candidates.links:
        x, y = rows[0][link.base].record, rows[1][link.head].record
        matched[0].add(link.base)
        matched[1].add(link.head)
        links.append({
            "base": x, "head": y, "basis": link.basis,
            "similarity_bps": link.similarity_bps,
            "changes": changes(x, y), "delta": deltas(x, y),
        })
        if link.similarity_evidence is not None:
            links[-1]["similarity_evidence"] = dict(link.similarity_evidence)
    for index, side in enumerate(("base", "head")):
        reasons = (candidates.base_reasons, candidates.head_reasons)[index]
        for i, row in enumerate(rows[index]):
            if i in matched[index]:
                continue
            reason = reasons.get(i, "no_unique_counterpart")
            status = "ambiguous" if reason in AMBIGUOUS else (
                "unavailable" if reason == "similarity_budget_exceeded" else "unmatched"
            )
            unresolved.append({
                "side": side, "observation": row.record, "status": status, "reason": reason,
            })
    reports = file_reports(units, links, unresolved)
    reasons = edge_reasons(base.metadata, head.metadata, reports, unresolved)
    return {
        "base_sha": base.metadata["commit_sha"], "head_sha": head.metadata["commit_sha"],
        "status": "partial" if reasons else "complete", "reasons": reasons,
        "summary": summarize(reports, links, unresolved),
        "files": reports, "matches": links, "unresolved": unresolved,
    }


@dataclass(frozen=True, slots=True)
class TrackPoint:
    """One real observation, with the incoming proposal when there is one."""

    revision: int
    row: Mapping
    status: str
    incoming: Mapping | None = None


def track_points(steps: Sequence[dict], track: Mapping) -> Iterator[TrackPoint]:
    """Two adjacent matches share a single measurement at their middle commit."""
    previous = None
    for ref in track["links"]:
        index = ref["step"]
        link = steps[index]["matches"][ref["match"]]
        if index != previous:
            yield TrackPoint(index, link["base"], "initial" if previous is None else "untouched")
        previous = index + 1
        yield TrackPoint(previous, link["head"], "paired", link)


def trace(steps: Sequence[dict]) -> list[dict]:
    """Join consecutive proposals, carrying a symbol only over untouched paths.

    A touched file invalidates its active keys. Only this edge's accepted
    one-to-one links can reintroduce them. Deletions, failed parses and
    ambiguous transitions break a track even if the name later reappears.
    """
    active = {}
    tracks = []
    for index, step in enumerate(steps):
        digests = {
            side: {f[side]["path"]: f[side]["content_sha256"] for f in step["files"] if f[side]}
            for side in ("base", "head")
        }
        paths = digests["base"].keys() | digests["head"].keys()
        previous = active
        active = {key: value for key, value in previous.items() if key[0] not in paths}
        if any(reason.endswith("_incompatible") or reason == "unsupported_complexity_contract"
               for reason in step["reasons"]):
            active.clear()
        for offset, link in enumerate(step["matches"]):
            old, new = link["base"], link["head"]
            track, digest = previous.get(symbol_of(old).key(), (None, None))
            if track is None or digest != digests["base"][old["path"]]:
                track = {"id": f"T{len(tracks) + 1}", "links": [], "points": []}
                tracks.append(track)
            track["links"].append({"step": index, "match": offset})
            active[symbol_of(new).key()] = track, digests["head"][new["path"]]
    for track in tracks:
        points = track["points"]
        for point in track_points(steps, track):
            row = point.row
            points.append({
                "revision": point.revision, "path": row["path"], "qualified_name": row["qualified_name"],
                "language": row["language"], "callable_kind": row["callable_kind"],
                "signature_discriminator": row["signature_discriminator"],
                CC: row["metrics"][CC], COGNITIVE: row["metrics"][COGNITIVE],
            })
        track["net_delta"] = {m: points[-1][m] - points[0][m] for m in (CC, COGNITIVE)}
        track["peak"] = {m: max(p[m] for p in points) for m in (CC, COGNITIVE)}
    return tracks


def overall_summary(steps: Sequence[dict], tracks: Sequence[dict]) -> dict[str, int]:
    totals = summarize([], [], [])
    for step in steps:
        for key in totals:
            totals[key] += step["summary"][key]
    return {
        "revision_count": len(steps) + 1,
        "step_count": len(steps),
        "trajectory_count": len(tracks),
        **totals,
    }


def overall_reasons(revisions: Sequence[dict], steps: Sequence[dict]) -> list[str]:
    reasons = {reason for edge in steps for reason in edge["reasons"]}
    if not steps and revisions[0]["analysis_status"] != "complete":
        reasons.add("base_analysis_" + revisions[0]["analysis_status"])
    return sorted(reasons)
