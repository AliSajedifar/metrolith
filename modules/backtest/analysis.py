"""Temporal evaluation over immutable evidence, with offline replay."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict
from itertools import combinations
from math import hypot
from statistics import fmean

from archlens_json import EVIDENCE_JSON_LIMITS, dumps_strict
from modules import evolution, sensitivity
from modules.config import PROGRAM_VERSION
from modules.evolution.validation import same_json
from modules.sensitivity.analysis import evidence_hash
from modules.standalone_contracts import (
    BACKTEST_CONTRACT_VERSION,
    BACKTEST_FORMAT,
    BACKTEST_FORMAT_VERSION,
    EVOLUTION_MATCHING_VERSION,
)

from .budgets import evaluate, rounded, select
from .evidence import from_evolution, validate_source
from .population import decide, edges, follow, frames, populations, schedule
from .settings import Settings

POLICY_FIELDS = (
    "selected",
    "nloc",
    "cost_pct",
    "hits_low",
    "hits_high",
    "unknown_selected",
    "precision_low",
    "precision_high",
    "observed_recall",
)
COUNT_FIELDS = ("functions", "eligible", "excluded", "edited", "stable", "unknown")
MAX_WEIGHT_CELLS = 4_000_000
MAX_SAMPLE_VISITS = 300_000_000
MAX_COMPARISONS = 400_000
MAX_LINK_VISITS = 100_000_000


class BacktestError(ValueError):
    """The evidence or settings cannot support a consistent temporal evaluation."""


def diagnostic(reason: str, *, base=None, head="HEAD", status="unavailable") -> dict:
    """Preserve refusal as a separate outcome, with no fabricated observations."""
    return {"kind": "diagnostic", "status": status, "reason": reason, "base": base, "head": head}


def _check_source(source):
    if source.get("kind") == "diagnostic":
        if (
            set(source) != {"kind", "status", "reason", "base", "head"}
            or source["status"] not in ("failed", "unavailable")
            or not all(isinstance(s, str) and s.strip() for s in (source["reason"], source["head"]))
            or source["base"] is not None
            and not (isinstance(source["base"], str) and source["base"].strip())
        ):
            raise BacktestError("Malformed backtest diagnostic")
    else:
        validate_source(source)


def _mean(values):
    observed = [x for x in values if x is not None]
    return rounded(fmean(observed)) if observed else None


def _coverage(rows):
    return {k: sum(row[k] for row in rows) for k in COUNT_FIELDS}


def _mean_mcse(rows, field):
    # Tie streams have distinct cutoff seeds. The historical windows themselves
    # may overlap, so this measures simulation noise alone.
    errors = [row[field] for row in rows]
    return None if None in errors else rounded(hypot(*errors) / len(errors))


def _pair_summary(x, y, pairs):
    verdicts = Counter(p["verdict"] for p in pairs)
    return {
        "left": x,
        "right": y,
        "difference_mcse": _mean_mcse(pairs, "difference_mcse"),
        **{k: _mean(p[k] for p in pairs) for k in ("difference", "low", "high")},
        "wins": verdicts["left"],
        "losses": verdicts["right"],
        "ties": verdicts["tie"],
        "unresolved": verdicts["unresolved"],
    }


def _summary_result(results, metrics):
    policies = {}
    for m in metrics:
        rows = [r["policies"][m] for r in results]
        policies[m] = {
            **{field: _mean(row[field] for row in rows) for field in POLICY_FIELDS},
            "hits_mcse": _mean_mcse(rows, "hits_mcse"),
            "sampled_windows": sum(p["method"] == "sampled" for p in rows),
            "precision_windows": sum(p["precision_low"] is not None for p in rows),
            "recall_windows": sum(p["observed_recall"] is not None for p in rows),
        }
    pairs = [
        _pair_summary(x, y, [r["pairs"][j] for r in results])
        for j, (x, y) in enumerate(combinations(metrics, 2))
    ]
    return {"policies": policies, "pairs": pairs}


def _summary(source, windows, settings):
    groups = []
    for label in dict.fromkeys(w["language"] for w in windows):
        batch = [w for w in windows if w["language"] == label]
        counted = [w for w in batch if w["coverage"]["eligible"]]
        groups.append(
            {
                "language": label,
                "windows": len(batch),
                "scored_windows": len(counted),
                "coverage": _coverage([w["coverage"] for w in batch]),
                "results": [
                    _summary_result([w["results"][j] for w in counted], settings.metrics)
                    for j in range(len(settings.budgets))
                ]
                if counted
                else [],
            }
        )
    files = source["files"]
    return {
        "commits": len(source["revisions"]),
        "cutoffs": len({w["cut"] for w in windows}),
        "windows": len(windows),
        "coverage": _coverage([w["coverage"] for w in windows]),
        "excluded_reasons": dict(
            sorted(Counter(r["reason"] for w in windows for r in w["excluded"]).items())
        ),
        "unknown_reasons": dict(
            sorted(
                Counter(
                    r["outcome"]["reason"]
                    for w in windows
                    for r in w["observations"]
                    if r["outcome"]["state"] == "unknown"
                ).items()
            )
        ),
        "file_versions": {
            name: sum(f["status"] == name for f in files)
            for name in ("complete", "excluded", "unavailable")
        },
        "file_reasons": dict(sorted(Counter(f["reason"] for f in files if f["reason"]).items())),
        "groups": groups,
    }


def _window(source, points, language, window, past, future, settings):
    accepted, excluded = decide(points, past[: window.cut], window, settings)
    revisions = source["revisions"]
    sha = revisions[window.cut]["commit_sha"]
    sizes = [p.row["metrics"]["nloc"] for p, _ in accepted]
    scores = {m: [r["scores"][m] for _, r in accepted] for m in settings.metrics}
    weights = select(scores, sizes, settings, f"{sha}|{language or 'pooled'}")
    # The fingerprint intentionally excludes head, horizon, outcome, and future
    # matching choices. The source catalog is numbered in first-appearance order.
    fingerprint = evidence_hash(
        {
            "cutoff_sha": sha,
            "start_sha": revisions[window.start]["commit_sha"],
            "language": language,
            "decisions": [
                [p.row["callable_row_id"], s, r["scores"]]
                for (p, r), s in zip(accepted, sizes, strict=True)
            ],
            "budgets": [b.as_dict() for b in settings.budgets],
            "weights": [
                {k: [v.denominator, v.counts] for k, v in cols.items()} for cols in weights
            ],
        }
    )
    observations = []
    for point, data in accepted:
        observations.append({**data, "outcome": follow(point, future, window)})
    states = [r["outcome"]["state"] for r in observations]
    return {
        **asdict(window),
        "language": language,
        "decision_sha256": fingerprint,
        "coverage": {
            "functions": len(points),
            "eligible": len(accepted),
            "excluded": len(excluded),
            "edited": states.count("edited"),
            "stable": states.count("stable"),
            "unknown": states.count("unknown"),
        },
        "total_nloc": sum(sizes),
        "observations": observations,
        "excluded": excluded,
        "results": evaluate(weights, sizes, states, settings) if accepted else [],
    }


def _uses_tie_draws(budgets):
    return any(b.count_weight != 100 and b.percentage != 100 for b in budgets)


def _needs_cohort_check(plan, snapshots, settings):
    """Bound traversal first. A worst-case ranking estimate can prove a study fits."""
    n = groups = visits = 0
    counts = {}
    for window in plan:
        frame = snapshots[window.cut]
        if id(frame) not in counts:
            if settings.grouping == "pooled":
                counts[id(frame)] = (len(frame.points), 1)
            else:
                languages = Counter(p.row["language"] for p in frame.points)
                counts[id(frame)] = (
                    (languages[settings.language], 1)
                    if settings.language
                    else (len(frame.points), len(languages))
                )
        population, active_groups = counts[id(frame)]
        n += population
        groups += active_groups
        visits += population * (window.end - window.start)
    if visits > MAX_LINK_VISITS:
        raise BacktestError(
            "Too many history links. Shorten the windows, increase --stride or narrow the scope."
        )
    # Even an excluded point needs one retained record.
    if n > MAX_WEIGHT_CELLS:
        raise BacktestError("Too many decisions. Narrow the history, scope, rankings or budgets.")
    budgets = settings.budgets
    m, b = len(settings.metrics), len(budgets)
    return (
        n * m * b > MAX_WEIGHT_CELLS
        or groups * b * m * (m - 1) // 2 > MAX_COMPARISONS
        or (_uses_tie_draws(budgets) and n * m * settings.draws > MAX_SAMPLE_VISITS)
    )


def _check_cohorts(plan, snapshots, files, past, settings):
    """Refine a large estimate before any ranking, draw or outcome evaluation."""
    budgets = settings.budgets
    m, b = len(settings.metrics), len(budgets)
    sampling_possible = _uses_tie_draws(budgets)
    cells = comparisons = samples = 0
    for window in plan:
        for _, points in populations(snapshots[window.cut], files, settings):
            accepted, excluded = decide(points, past[: window.cut], window, settings)
            n = len(accepted)
            cells += len(excluded) + n * m * b
            if n:
                comparisons += b * m * (m - 1) // 2
            if cells > MAX_WEIGHT_CELLS or comparisons > MAX_COMPARISONS:
                raise BacktestError(
                    "Too many decisions. Narrow the history, scope, rankings or budgets."
                )
            if sampling_possible and n > 1:
                # select() shares permutations across size budgets and computes
                # untied rankings exactly. Count each sampled ranking once.
                tied = sum(
                    len({row["scores"][metric] for _, row in accepted}) < n
                    for metric in settings.metrics
                )
                samples += n * tied * settings.draws
                if samples > MAX_SAMPLE_VISITS:
                    raise BacktestError(
                        "Too many tie simulations. Reduce --draws, rankings or history length."
                    )


def _derive(source, settings, program, progress=None):
    doc = {
        "format": BACKTEST_FORMAT,
        "format_version": BACKTEST_FORMAT_VERSION,
        "backtest_contract_version": BACKTEST_CONTRACT_VERSION,
        "matching_contract_version": EVOLUTION_MATCHING_VERSION,
        "program_version": program,
        "settings": settings.as_dict(),
        "budgets": [b.as_dict() for b in settings.budgets],
        "source": source,
        "source_sha256": evidence_hash(source),
        "windows": [],
        "summary": None,
    }
    if source["kind"] == "diagnostic":
        return {**doc, "status": source["status"], "reasons": [source["reason"]]}
    plan = schedule(source["revisions"], settings)
    if not plan:
        return {**doc, "status": "unavailable", "reasons": ["insufficient_history"]}
    snapshots = frames(source)
    check_cohorts = _needs_cohort_check(plan, snapshots, settings)
    if progress:
        progress(f"Matching functions across {len(snapshots) - 1} first-parent transitions")
    past = edges(snapshots, source, settings.matching)
    if check_cohorts:
        if progress:
            progress("Checking eligible cohorts and tied rankings against study limits")
        _check_cohorts(plan, snapshots, source["files"], past, settings)
    mode = settings.follow_matching or settings.matching
    future = past if mode == settings.matching else edges(snapshots, source, mode)
    windows = doc["windows"]
    for i, win in enumerate(plan, 1):
        if progress:
            progress(
                f"Evaluating cutoff {i}/{len(plan)} at {source['revisions'][win.cut]['commit_sha']}"
            )
        for language, points in populations(snapshots[win.cut], source["files"], settings):
            windows.append(_window(source, points, language, win, past, future, settings))
    summary = _summary(source, windows, settings)
    reasons = [
        reason
        for condition, reason in (
            (source["upstream_partial"], "upstream_partial"),
            (summary["file_versions"]["unavailable"], "file_evidence_unavailable"),
            (summary["coverage"]["unknown"], "unknown_outcomes"),
            (any(not w["observations"] for w in windows), "empty_cohort"),
            (
                summary["excluded_reasons"].get("missing_measurement"),
                "selected_measurement_unavailable",
            ),
        )
        if condition
    ]
    return {
        **doc,
        "status": "partial" if reasons else "complete",
        "reasons": reasons,
        "summary": summary,
    }


def analyze(source: Mapping, settings: Settings | None = None, *, progress=None) -> dict:
    """Evaluate a measured history, Evolution study or checked prior backtest."""
    if not isinstance(source, Mapping):
        raise BacktestError("Expected historical evidence")
    if source.get("format") == BACKTEST_FORMAT:
        validate_document(source)
        if settings is None or settings.as_dict() == source["settings"]:
            return dict(source)
        source = source["source"]
    elif source.get("format") == sensitivity.FORMAT:
        sensitivity.validate_document(source)
        source = source["source"]
        if source.get("format") != evolution.FORMAT:
            raise BacktestError("A single sensitivity snapshot cannot supply a historical backtest")
    if source.get("format") == evolution.FORMAT:
        source = from_evolution(source)
    try:
        _check_source(source)
    except (AttributeError, IndexError, KeyError, TypeError, RecursionError) as exc:
        raise BacktestError("Invalid history evidence") from exc
    return _derive(source, settings or Settings(), PROGRAM_VERSION, progress)


def validate_document(document: Mapping) -> None:
    """Check all snapshots, cohorts, link evidence, inclusion vectors and summaries."""
    try:
        if (
            document["format"] != BACKTEST_FORMAT
            or document["format_version"] != BACKTEST_FORMAT_VERSION
            or document["backtest_contract_version"] != BACKTEST_CONTRACT_VERSION
            or document["matching_contract_version"] != EVOLUTION_MATCHING_VERSION
            or not isinstance(document["program_version"], str)
            or not document["program_version"]
        ):
            raise BacktestError("Incompatible backtest format or contract")
        source = document["source"]
        settings = Settings.from_dict(document["settings"])
        _check_source(source)
        if evidence_hash(source) != document["source_sha256"]:
            raise BacktestError("Backtest source hash mismatch")
        expected = _derive(source, settings, document["program_version"])
        if document.keys() != expected.keys():
            raise BacktestError("Unexpected or missing backtest fields")
        for key in expected:
            if key != "source" and not same_json(document[key], expected[key]):
                raise BacktestError(f"Backtest evidence does not reconcile at {key}")
    except BacktestError:
        raise
    except (
        AttributeError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise BacktestError("Invalid backtest evidence") from exc


def _serialize(document):
    return dumps_strict(
        document,
        source="backtest",
        limits=EVIDENCE_JSON_LIMITS,
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
        trailing_newline=True,
    )


def canonical_json(document: Mapping) -> str:
    validate_document(document)
    return _serialize(document)
