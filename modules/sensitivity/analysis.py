"""Reproducible, paired decision comparisons over canonical evidence."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import combinations

from archlens_json import EVIDENCE_JSON_LIMITS, dumps_strict
from modules import evolution
from modules.config import PROGRAM_VERSION
from modules.evolution.validation import same_json
from modules.standalone_contracts import (
    SENSITIVITY_CONTRACT_VERSION,
    SENSITIVITY_FORMAT,
    SENSITIVITY_FORMAT_VERSION,
)

from .population import Population, populations
from .settings import Settings, value
from .snapshot import SNAPSHOT, validate_snapshot
from .statistics import (
    DIRECTIONS,
    THRESHOLD_DECISIONS,
    agreement,
    boundary,
    budget,
    decisions,
    direction_counts,
    direction_table,
    ranking,
    threshold_sets,
    threshold_stability,
)


class SensitivityError(ValueError):
    """The supplied evidence or decisions violate the standalone contract."""


def _check_source(source: Mapping) -> None:
    if source.get("format") == SNAPSHOT:
        validate_snapshot(source)
    elif source.get("format") == evolution.FORMAT:
        evolution.validate_document(source)
    else:
        raise SensitivityError("Expected evolution evidence or a callable snapshot")


def evidence_hash(source: Mapping) -> str:
    """Bind the settings-independent input, including unmatched observations."""
    encoded = json.dumps(source, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


@dataclass(slots=True)
class _Series:
    """One metric over the common population. Only the rankings are persisted."""

    head: dict[int, int]
    change: dict[int, int] | None
    flags: dict[str, set[int]] | None
    rankings: dict


def _measurements(candidates, name, transition, limit) -> _Series:
    head = {c.index: value(c.head, name) for c in candidates}
    base = change = None
    if transition:
        base = {c.index: value(c.base, name) for c in candidates}
        change = {i: x - base[i] for i, x in head.items()}
    flags = counts = stability = None
    if limit is not None:
        flags = threshold_sets(head, base, limit)
        counts = {k: len(v) for k, v in flags.items()}
        stability = threshold_stability(head, base, limit)
    return _Series(head, change, flags, {
        "level": ranking(head),
        "change": ranking(change) if change is not None else None,
        "threshold_counts": counts,
        "threshold_stability": stability,
    })


def _compare(a: str, b: str, series: Mapping[str, _Series]) -> dict:
    left, right = series[a], series[b]
    directions = changes = thresholds = None
    if left.change is not None and right.change is not None:
        directions = direction_table(left.change, right.change)
        changes = agreement(left.change, right.change)
    if left.flags is not None and right.flags is not None:
        thresholds = {
            k: decisions(items, right.flags[k], len(left.head)) for k, items in left.flags.items()
        }
    return {
        "left": a, "right": b,
        "level_agreement": agreement(left.head, right.head),
        "change_agreement": changes, "directions": directions,
        "direction_counts": direction_counts(directions) if directions is not None else None,
        "thresholds": thresholds, "budgets": [],
    }


def _add_budget(pairs, rankings, k, size, transition):
    """Build each metric's boundary once per budget. Retain only the summaries."""
    levels = {m: boundary(r["level"], k) for m, r in rankings.items()}
    rises = {m: boundary(r["change"], k, increases=True) for m, r in rankings.items()} if transition else None
    for pair in pairs:
        a, b = pair["left"], pair["right"]
        pair["budgets"].append({
            "k": k, "level": budget(levels[a], levels[b], size),
            "increase": budget(rises[a], rises[b], size) if rises is not None else None,
        })


def _group(unit: Population, settings: Settings) -> dict:
    missing = {c.index: names for c in unit.candidates if (names := c.missing(settings))}
    candidates = [c for c in unit.candidates if c.index not in missing]
    limits = dict(settings.thresholds)
    series = {
        m: _measurements(candidates, m, unit.transition, limits.get(m)) for m in settings.metrics
    }
    rankings = {name: data.rankings for name, data in series.items()}
    pairs = [_compare(a, b, series) for a, b in combinations(settings.metrics, 2)]
    for k in settings.top_k:
        _add_budget(pairs, rankings, k, len(candidates), unit.transition)
    return {
        "step": unit.step, "language": unit.language, "coverage": unit.coverage(missing),
        "withheld": [{"index": i, "missing": names} for i, names in missing.items()],
        "rankings": rankings, "pairs": pairs,
    }


def _budget_sum(rows: list[dict]) -> dict:
    totals = {
        key: sum(r[key] for r in rows) for key in
        ("min_overlap", "max_overlap", "min_changed_memberships", "max_changed_memberships")
    }
    for side in ("left", "right"):
        totals[side + "_selected"] = sum(r[side]["selected"] for r in rows)
    # A micro-average across distinct group-local decisions. Never average
    # correlations or rank raw scores across different commits.
    totals["including_ties"] = _decision_sum([r["including_ties"] for r in rows])
    return totals


def _decision_sum(rows: list[dict]) -> dict:
    total = {k: sum(row[k] for row in rows) for k in ("both", "left_only", "right_only", "neither")}
    union = total["both"] + total["left_only"] + total["right_only"]
    total["jaccard"] = round(total["both"] / union, 8) if union else None
    return total


def _direction_sum(rows):
    return {
        x: {y: sum(p["directions"][x][y] for p in rows) for y in DIRECTIONS}
        for x in DIRECTIONS
    }


def _budget_totals(rows, top_k, transition):
    for j, k in enumerate(top_k):
        selections = [p["budgets"][j] for p in rows]
        yield {
            "k": k,
            "level": _budget_sum([d["level"] for d in selections]),
            "increase": _budget_sum([d["increase"] for d in selections]) if transition else None,
        }


def _pair_totals(a, b, rows, settings, transition):
    table = _direction_sum(rows) if transition else None
    thresholds = None
    limits = dict(settings.thresholds)
    if a in limits and b in limits:
        keys = THRESHOLD_DECISIONS if transition else ("above",)
        thresholds = {key: _decision_sum([p["thresholds"][key] for p in rows]) for key in keys}
    return {
        "left": a, "right": b, "directions": table,
        "direction_counts": direction_counts(table) if table is not None else None,
        "thresholds": thresholds,
        "budgets": list(_budget_totals(rows, settings.top_k, transition)),
    }


def _summary(source: Mapping, settings: Settings, groups: list[dict]) -> dict:
    transition = source["format"] == evolution.FORMAT
    # Retain all zero-valued coverage fields even for an empty Git history.
    counts = Counter(Population(None, None, [], [], []).coverage({}))
    for group in groups:
        counts.update(group["coverage"])
    totals = []
    for pos, (a, b) in enumerate(combinations(settings.metrics, 2)):
        rows = [g["pairs"][pos] for g in groups]
        totals.append(_pair_totals(a, b, rows, settings, transition))
    return {
        "group_count": len(groups),
        "step_count": len(source["steps"]) if transition else None,
        "coverage": dict(counts), "pairs": totals,
    }


def _derive(source: Mapping, settings: Settings, program: str) -> dict:
    if source["format"] == SNAPSHOT:
        reasons = [] if source["analysis_status"] == "complete" else ["snapshot_analysis_partial"]
        if any(f["status"] == "unavailable" for f in source["files"]):
            reasons.append("snapshot_files_unavailable")
        status = "partial" if reasons else "complete"
    else:
        status, reasons = source["status"], list(source["reasons"])
    groups = []
    summary = None
    if status in ("complete", "partial"):
        groups = [_group(unit, settings) for unit in populations(source, settings)]
        summary = _summary(source, settings, groups)
        if summary["coverage"]["missing_measurement"]:
            reasons.append("selected_measurement_unavailable")
            status = "partial"
    return {
        "format": SENSITIVITY_FORMAT, "format_version": SENSITIVITY_FORMAT_VERSION,
        "sensitivity_contract_version": SENSITIVITY_CONTRACT_VERSION, "program_version": program,
        "status": status, "reasons": sorted(set(reasons)),
        "settings": settings.as_dict(), "source": source, "source_sha256": evidence_hash(source),
        "groups": groups, "summary": summary,
    }


def analyze(source: Mapping, settings: Settings | None = None) -> dict:
    """Analyze a snapshot, an evolution report or a previously saved study.

    Input evidence is preserved, including all unavailable and unpaired rows.
    A saved study is checked before any changes to its settings take effect.
    """
    if source.get("format") == SENSITIVITY_FORMAT:
        validate_document(source)
        if settings is None or settings.as_dict() == source["settings"]:
            return dict(source)
        source = source["source"]
    else:
        _check_source(source)
    return _derive(source, settings or Settings(), PROGRAM_VERSION)


def validate_document(document: Mapping) -> None:
    """Rebuild rankings, decisions and summaries before trusting an export."""
    try:
        if (document["format"] != SENSITIVITY_FORMAT
                or document["format_version"] != SENSITIVITY_FORMAT_VERSION
                or document["sensitivity_contract_version"] != SENSITIVITY_CONTRACT_VERSION
                or not isinstance(document["program_version"], str) or not document["program_version"]):
            raise SensitivityError("Incompatible sensitivity format or contract")
        source = document["source"]
        settings = Settings.from_dict(document["settings"])
        _check_source(source)
        expected = _derive(source, settings, document["program_version"])
        if document.keys() != expected.keys():
            raise SensitivityError("Unexpected or missing sensitivity fields")
        for key in expected:
            if key != "source" and not same_json(document[key], expected[key]):
                raise SensitivityError(f"Sensitivity evidence does not reconcile at {key}")
    except SensitivityError:
        raise
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise SensitivityError("Invalid sensitivity evidence") from exc


def canonical_json(document: Mapping) -> str:
    """Preserve the complete source and use the same bounds on both sides."""
    validate_document(document)
    return dumps_strict(
        document, source="sensitivity", limits=EVIDENCE_JSON_LIMITS,
        sort_keys=True, ensure_ascii=True, separators=(",", ":"), trailing_newline=True,
    )
