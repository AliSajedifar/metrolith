"""Versioned, internally reproducible refactoring and review evidence."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping

from archlens_json import EVIDENCE_JSON_LIMITS, dumps_strict
from modules.backtest.analysis import _check_source, diagnostic
from modules.backtest.population import edges
from modules.config import PROGRAM_VERSION
from modules.evolution.validation import same_json
from modules.sensitivity.analysis import evidence_hash
from modules.standalone_contracts import (
    EVOLUTION_MATCHING_VERSION,
    LINEAGE_CONTRACT_VERSION,
    LINEAGE_FORMAT,
    LINEAGE_FORMAT_VERSION,
)

from .accounting import account
from .agreement import compare
from .bindings import AFTER, BEFORE, index_syntax, resolve
from .events import require
from .measurement import prepare
from .ranking import comparisons, snapshot
from .review import freeze, observe
from .settings import MAX_WORK, Settings

_ERRORS = (
    KeyError,
    AttributeError,
    IndexError,
    TypeError,
    ValueError,
    OverflowError,
    RecursionError,
)
__all__ = ["LineageError", "analyze", "canonical_json", "diagnostic", "validate_document"]


class LineageError(ValueError):
    """The supplied event, history or analysis cannot be reconciled."""


def _summary(source, attempts, groups, windows):
    measured = [g for g in groups if g["status"] == "measured"]
    relations = [e for g in measured for e in g["relations"]]
    outcomes = [r for w in windows for r in w["followup"]["groups"]]
    files = [f for f in source["history"]["files"] if f["language"] == "Python"]
    dropping = [g for g in measured if g["effects"]["callers"]["delta"]["cc_sum"] < 0]
    deltas = [g["effects"]["group"]["delta"]["excess"] for g in dropping]
    return {
        "revisions": len(source["history"]["revisions"]),
        "python_file_versions": dict(Counter(f["status"] for f in files)),
        "inputs": len(source["inputs"]),
        "attempts": len(attempts),
        "dispositions": dict(Counter(row["status"] for row in attempts)),
        "agreement": compare(source, attempts),
        "problems": dict(Counter(issue for row in attempts for issue in row["problems"])),
        "groups": len(groups),
        "measured": len(measured),
        "by_action": dict(Counter(g["action"] for g in measured)),
        "relations": len(relations),
        "direct_calls": sum(bool(r["direct_call_lines"]) for r in relations),
        "call_and_syntax": sum(r["call_and_syntax"] for r in relations),
        "unique_transfers": sum(g["site_counts"][BEFORE]["cross_boundary"] for g in measured),
        "ambiguous_before": sum(g["site_counts"][BEFORE]["ambiguous"] for g in measured),
        "ambiguous_after": sum(g["site_counts"][AFTER]["ambiguous"] for g in measured),
        "falling_caller_cc": len(dropping),
        "excess_when_caller_falls": {
            "lower": sum(x < 0 for x in deltas),
            "unchanged": deltas.count(0),
            "higher": sum(x > 0 for x in deltas),
        },
        "cutoffs": len(windows),
        "observed_groups": len(outcomes),
        "outcomes": dict(Counter(row["any"] for row in outcomes)),
        "patterns": dict(Counter(row["pattern"] for row in outcomes)),
        "unknown_observations": sum(
            r["state"] == "unknown" for w in windows for r in w["followup"]["observations"]
        ),
    }


def _reasons(source, summary, windows):
    return [
        reason
        for condition, reason in (
            (not summary["attempts"], "no_matching_events"),
            (summary["groups"] > summary["measured"], "outside_joint_coverage"),
            (summary["dispositions"].get("withheld"), "withheld_relations"),
            (summary["python_file_versions"].get("unavailable"), "file_evidence_unavailable"),
            (
                any(s["adapter"] != "reviewed" and not s["version"] for s in source["inputs"]),
                "detector_version_unrecorded",
            ),
            (any(w["decision"]["reason"] for w in windows), "incomplete_cohort"),
            (
                any(w["followup"]["status"] == "insufficient_history" for w in windows),
                "insufficient_followup",
            ),
            (summary["unknown_observations"], "unknown_outcomes"),
        )
        if condition
    ]


def _derive(source, settings, version, progress=None):
    doc = {
        "format": LINEAGE_FORMAT,
        "format_version": LINEAGE_FORMAT_VERSION,
        "lineage_contract_version": LINEAGE_CONTRACT_VERSION,
        "matching_contract_version": EVOLUTION_MATCHING_VERSION,
        "program_version": version,
        "source": source,
        "source_sha256": evidence_hash(source),
        "settings": settings.as_dict(),
        "attempts": [],
        "groups": [],
        "windows": [],
        "summary": None,
    }
    if source.get("kind") == "diagnostic":
        _check_source(source)
        return {**doc, "status": source["status"], "reasons": [source["reason"]]}
    frames, specs = prepare(source)
    history = source["history"]
    if progress:
        progress(f"Checking {len(specs)} relations across {len(frames)} first-parent snapshots")
    syntax = index_syntax(source["syntax"], frames)
    exact = edges(frames, history, "exact")
    attempts, components = resolve(history, specs, exact, syntax)
    doc["attempts"] = attempts
    pending = defaultdict(list)
    work = 0
    for component in components:
        group = account(component, attempts, syntax)
        doc["groups"].append(group)
        if group["status"] == "measured":
            pending[component.cut].append((component, group))
            work += sum(len(s) for s in (group["sites"], group["relations"]))
            require(work <= MAX_WORK, "Too many repeated sites. Reduce the event set.")
    future = exact
    if settings.horizon and settings.follow_matching != "exact":
        future = edges(frames, history, settings.follow_matching)
    for cut, pairs in pending.items():
        n = len(frames[cut - 1].points) + len(frames[cut].points)
        work += (n + 1) * len(settings.metrics) * (len(settings.policy().budgets) + len(pairs) * 4)
        work += (n + 1) * (
            min(settings.lookback, cut) + min(settings.horizon or 0, len(frames) - cut - 1)
        )
        require(
            work <= MAX_WORK, "Too many review comparisons. Narrow the history, budgets or metrics."
        )
        if progress:
            progress(f"Freezing {len(pairs)} groups at {history['revisions'][cut]['commit_sha']}")
        pools, excluded = {}, {}
        for side, index in ((BEFORE, cut - 1), (AFTER, cut)):
            pools[side], excluded[side] = snapshot(frames[index], index, settings)
        for component, group in pairs:
            group["rankings"] = comparisons(component, pools, settings)
        decision, targets = freeze(
            history["revisions"][cut]["commit_sha"],
            cut,
            frames[cut],
            [g for g, _ in pairs],
            exact[:cut],
            settings,
        )
        decision_hash = evidence_hash(decision)
        followup = observe(decision, targets, future, history["revisions"], settings)
        doc["windows"].append(
            {
                "cut": cut,
                "snapshots": {
                    side: {"eligible": len(pools[side]), "excluded": excluded[side]}
                    for side in pools
                },
                "decision": decision,
                "decision_sha256": decision_hash,
                "followup": followup,
            }
        )
    summary = _summary(source, attempts, doc["groups"], doc["windows"])
    reasons = _reasons(source, summary, doc["windows"])
    return {
        **doc,
        "status": "partial" if reasons else "complete",
        "reasons": reasons,
        "summary": summary,
    }


def analyze(source: Mapping, settings: Settings | None = None, *, progress=None) -> dict:
    """Recalculate from a measured source or validate and replay an earlier study."""
    try:
        if source.get("format") == LINEAGE_FORMAT:
            validate_document(source)
            if settings is None or settings.as_dict() == source["settings"]:
                return dict(source)
            source = source["source"]
        return _derive(source, settings or Settings(), PROGRAM_VERSION, progress)
    except LineageError:
        raise
    except _ERRORS as exc:
        raise LineageError(f"Invalid lineage evidence ({exc})") from exc


def validate_document(document: Mapping) -> None:
    """Rebuild the graph, site matches, ranks, selections, charges and outcomes."""
    try:
        if (
            document["format"] != LINEAGE_FORMAT
            or document["format_version"] != LINEAGE_FORMAT_VERSION
            or document["lineage_contract_version"] != LINEAGE_CONTRACT_VERSION
            or document["matching_contract_version"] != EVOLUTION_MATCHING_VERSION
            or not isinstance(document["program_version"], str)
            or not document["program_version"].strip()
        ):
            raise LineageError("Incompatible lineage format or contract")
        source = document["source"]
        settings = Settings.from_dict(document["settings"])
        if document["source_sha256"] != evidence_hash(source):
            raise LineageError("Lineage source hash mismatch")
        expected = _derive(source, settings, document["program_version"])
        if document.keys() != expected.keys():
            raise LineageError("Unexpected or missing lineage fields")
        for key in expected:
            if key != "source" and not same_json(document[key], expected[key]):
                raise LineageError(f"Lineage evidence does not reconcile at {key}")
    except LineageError:
        raise
    except _ERRORS as exc:
        raise LineageError(f"Invalid lineage evidence ({exc})") from exc


def _serialize(document):
    return dumps_strict(
        document,
        source="lineage",
        limits=EVIDENCE_JSON_LIMITS,
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
        trailing_newline=True,
    )


def canonical_json(document: Mapping) -> str:
    validate_document(document)
    return _serialize(document)
