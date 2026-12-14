"""Temporal separation, coverage, reconstruction and standalone evidence tests."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

import pytest

from modules import backtest, evolution, sensitivity
from modules.backtest.evidence import from_evolution
from modules.backtest.population import DAY, Window, schedule
from modules.backtest.settings import Settings
from modules.backtest.table import observation
from modules.evolution.matching import Body
from modules.standalone_contracts import validate_standalone_document
from tests.test_evolution_contract import _document, _population, _sha, _snapshot

STUDY = Settings(
    lookback=1,
    horizon=2,
    top_k=(1, 2),
    percentages=(25, 50),
    draws=12,
    metrics=("cognitive", "past-edits", "cc-delta", "cc", "recency", "shortest", "random"),
)
FIRST = [("a", 3, 5, 1, 2), ("b", 1, 0, 2, 1), ("c", 2, 2, 3, 2)]
CUT = [("a", 3, 5, 1, 2), ("b", 3, 2, 4, 1), ("c", 2, 2, 3, 2)]
NEXT = [("a", 4, 6, 5, 2), ("b", 3, 2, 4, 1), ("c", 2, 2, 3, 2)]


def history(*frames, path="app.py"):
    snapshots = []
    for i, entries in enumerate(frames, 1):
        snap = _snapshot(i)
        snap.metadata["committed_at_unix"] = 1000000000 + i * DAY
        _population(
            snap,
            [(n, cc, cog) for n, cc, cog, _, _ in entries],
            path=path,
            bodies=[Body(_sha(d, 64)) if d else None for _, _, _, d, _ in entries],
        )
        for item, entry in zip(snap.files[path].rows, entries, strict=True):
            item.record["metrics"]["nloc"] = entry[-1]
        snapshots.append(snap)
    source = _document(*snapshots)
    source["request"]["scope"] = "all"
    evolution.validate_document(source)
    return source


def entries(doc, index=0):
    window = doc["windows"][index]
    return {
        observation(doc, entry["ref"])["name"]: entry
        for entry in (*window["observations"], *window["excluded"])
    }


def test_first_event_survives_revert_and_post_event_loss():
    for last in (CUT, CUT[1:]):
        doc = backtest.analyze(history(FIRST, CUT, NEXT, last), STUDY)
        validate_standalone_document(doc)
        row = entries(doc)
        assert row["a"]["outcome"]["state"] == "edited"
        assert row["a"]["outcome"]["revision"] == 2
        assert row["b"]["outcome"]["state"] == "stable"
        assert row["b"]["scores"]["past-edits"] == 1
        assert row["b"]["scores"]["cc-delta"] == 2
        assert row["b"]["scores"]["recency"] == 1
        assert row["a"]["scores"]["recency"] == 0
        assert row["b"]["scores"]["shortest"] == -1
        assert doc["windows"][0]["results"][0]["pairs"][0]["difference"] == 1


def test_future_replacement_cannot_change_scores_order_or_any_inclusion_weight():
    control = backtest.analyze(history(FIRST, CUT, CUT, CUT), STUDY)
    intervention = backtest.analyze(history(FIRST, CUT, NEXT[:1], []), STUDY)
    a, b = [study["windows"][0] for study in (control, intervention)]
    assert a["decision_sha256"] == b["decision_sha256"]
    assert a["coverage"] != b["coverage"]
    assert a["coverage"]["stable"] == 3
    assert b["coverage"]["unknown"] == 2 and b["coverage"]["edited"] == 1
    assert control["source_sha256"] != intervention["source_sha256"]
    for left, right in zip(a["results"], b["results"], strict=True):
        for m in STUDY.metrics:
            for field in ("counts", "denominator", "nloc", "cost_pct", "selected"):
                assert left["policies"][m][field] == right["policies"][m][field]
    shorter = backtest.analyze(intervention, replace(STUDY, horizon=1))
    assert a["decision_sha256"] == shorter["windows"][0]["decision_sha256"]


def test_exact_moves_symbol_only_follow_up_and_history_gap_are_separate():
    moved = [("new_a", 3, 5, 1, 2), *CUT[1:]]
    doc = backtest.analyze(history(FIRST, CUT, moved, moved, moved), replace(STUDY, stride=1))
    first = entries(doc)["a"]
    assert first["outcome"]["state"] == "stable"
    assert first["outcome"]["moves"][0]["basis"] == "exact_body"
    assert first["outcome"]["basis"] == "symbol"
    assert entries(doc, 1)["new_a"]["prior"]["moves"][0]["revision"] == 2
    replay = backtest.analyze(doc, replace(STUDY, stride=1, follow_matching="symbol"))
    assert [w["decision_sha256"] for w in doc["windows"]] == [
        w["decision_sha256"] for w in replay["windows"]
    ]
    lost = entries(replay)["a"]["outcome"]
    assert (lost["state"], lost["revision"], lost["ref"]) == ("unknown", 2, None)
    assert replay["summary"]["unknown_reasons"] == {"no_unique_counterpart": 1}
    assert entries(replay, 1)["new_a"]["prior"] is not None


def test_no_body_ambiguous_names_and_unlinked_history_are_visible():
    duplicate = [("dup", 2, 3, 33, 2), ("dup", 3, 4, 34, 1)]
    cut = [
        *CUT,
        *duplicate,
        ("fresh", 3, 4, 99, 2),
        ("empty", 1, 0, None, 2),
        ("no_size", 1, 0, 12, None),
    ]
    study = backtest.analyze(history(FIRST, cut, cut, cut), STUDY)
    c = study["summary"]["coverage"]
    assert c == {
        "functions": 8,
        "edited": 0,
        "eligible": 3,
        "excluded": 5,
        "stable": 3,
        "unknown": 0,
    }
    assert study["summary"]["excluded_reasons"] == {
        "ambiguous_at_cutoff": 2,
        "body_unavailable": 1,
        "size_unavailable": 1,
        "prior_no_unique_counterpart": 1,
    }
    snapshot = backtest.analyze(study, replace(STUDY, cohort="snapshot", metrics=("cc", "nloc")))
    assert snapshot["summary"]["coverage"]["eligible"] == 4
    fresh = entries(snapshot)["fresh"]
    assert (
        fresh["prior"] is None and fresh["history_gap"]["reason"] == "prior_no_unique_counterpart"
    )
    assert fresh["outcome"]["state"] == "stable"
    newcomers = backtest.analyze(
        snapshot, replace(STUDY, cohort="entrants", metrics=("cc", "nloc"))
    )
    assert newcomers["summary"]["coverage"]["eligible"] == 1
    assert newcomers["summary"]["excluded_reasons"]["already_established"] == 3
    assert entries(newcomers)["fresh"]["history_gap"]["revision"] == 0


def test_entrants_never_group_missing_body_evidence_with_new_symbols():
    incomplete = [("a", 3, 5, None, 2), *FIRST[1:]]
    doc = backtest.analyze(
        history(incomplete, CUT, NEXT, CUT), replace(STUDY, cohort="entrants", metrics=("cc",))
    )
    assert doc["summary"]["coverage"]["eligible"] == 0
    assert entries(doc)["a"]["reason"] == "prior_body_unavailable"


@pytest.mark.parametrize(
    "name", ["MAX_LINK_VISITS", "MAX_WEIGHT_CELLS", "MAX_COMPARISONS", "MAX_SAMPLE_VISITS"]
)
def test_cost_limits_are_checked_before_ranking(monkeypatch, name):
    monkeypatch.setattr("modules.backtest.analysis." + name, 1)
    with (
        patch("modules.backtest.analysis.select", side_effect=AssertionError("too late")),
        pytest.raises(backtest.BacktestError, match="Too many"),
    ):
        backtest.analyze(history(FIRST, CUT, NEXT, CUT), STUDY)


def test_sparse_cutoffs_count_only_scored_decisions_and_sampled_ties(monkeypatch):
    first = FIRST + [("d", 2, 1, 4, 1), ("e", 2, 1, 5, 2)]
    second = first + [("f", 3, 1, 6, 2), ("g", 3, 1, 7, 3)]
    source = history(FIRST, first, second, second, second, second)
    settings = replace(
        STUDY,
        stride=1,
        cohort="entrants",
        metrics=("cc", "nloc"),
        top_k=(),
        percentages=(50,),
        cost_model="nloc",
    )
    expected = backtest.analyze(source, settings)
    assert [w["coverage"]["eligible"] for w in expected["windows"]] == [2, 2, 0]
    # Fifteen exclusions, four observations under two rankings, two paired
    # comparisons. Only CC has ties, so NLOC uses no permutation draws.
    limits = {
        "MAX_WEIGHT_CELLS": 15 + 4 * 2,
        "MAX_COMPARISONS": 2,
        "MAX_SAMPLE_VISITS": 4 * settings.draws,
    }
    for name, value in limits.items():
        monkeypatch.setattr("modules.backtest.analysis." + name, value)
    assert backtest.analyze(source, settings) == expected
    backtest.validate_document(expected)

    for name, value in limits.items():
        with monkeypatch.context() as change:
            change.setattr("modules.backtest.analysis." + name, value - 1)
            with (
                patch("modules.backtest.analysis.select", side_effect=AssertionError("too late")),
                pytest.raises(backtest.BacktestError, match="Too many"),
            ):
                backtest.analyze(source, settings)


def test_first_missing_body_is_a_boundary_and_never_uses_reappearance():
    incomplete = [("a", 3, 5, None, 2), *CUT[1:]]
    doc = backtest.analyze(history(FIRST, CUT, incomplete, NEXT), STUDY)
    x = entries(doc)["a"]["outcome"]
    assert (x["state"], x["reason"], x["revision"]) == ("unknown", "body_unavailable", 2)
    assert doc["status"] == "partial"
    assert doc["windows"][0]["results"][0]["pairs"][0]["verdict"] == "unresolved"
    assert doc["summary"]["groups"][0]["results"][0]["pairs"][0]["unresolved"] == 1


def test_empty_windows_do_not_become_zero_scores_and_short_input_can_be_replayed():
    doc = backtest.analyze(history([], CUT, CUT, CUT, NEXT), replace(STUDY, stride=1))
    (group,) = doc["summary"]["groups"]
    assert group["scored_windows"] == 1 and group["windows"] == 2
    assert doc["windows"][0]["results"] == []
    assert group["results"][0]["policies"]["cognitive"]["hits_low"] == 1
    empty = backtest.analyze(doc, replace(STUDY, grouping="language", language="Java"))
    assert empty["status"] == "partial" and "empty_cohort" in empty["reasons"]
    assert empty["summary"]["groups"][0]["results"] == []
    short = backtest.analyze(doc, replace(STUDY, lookback=500))
    assert short["status"] == "unavailable" and not short["windows"] and short["summary"] is None
    assert backtest.analyze(short, replace(STUDY, stride=1)) == doc


def test_calendar_windows_include_the_whole_boundary_second_and_require_observed_horizon():
    series = [{"committed_at_unix": t * DAY} for t in (0, 1, 2, 2, 5, 6, 7, 8)]
    settings = replace(STUDY, lookback=2, horizon=2, unit="days")
    assert schedule(series, settings) == [Window(0, 3, 3), Window(3, 4, 6)]
    assert schedule(series, replace(settings, unit="commits")) == [Window(0, 2, 4), Window(2, 4, 6)]
    for invalid in (None, 0):
        series[4]["committed_at_unix"] = invalid
        with pytest.raises(ValueError, match="nondecreasing"):
            schedule(series, settings)
        assert schedule(series, STUDY)


def test_all_files_history_can_be_replayed_from_either_existing_surface_offline():
    original = history(FIRST, CUT, NEXT, CUT)
    wrapped = sensitivity.analyze(original)
    with patch("subprocess.run", side_effect=AssertionError("Git ran during offline replay")):
        direct = backtest.analyze(original, STUDY)
        assert backtest.analyze(wrapped, STUDY) == direct
        assert backtest.analyze(json.loads(backtest.canonical_json(direct))) == direct
    for field, val in (("scope", "changed"), ("mode", "direct"), ("matching", "symbol")):
        changed = deepcopy(original)
        changed["request"][field] = val
        with pytest.raises(ValueError):
            backtest.analyze(changed, STUDY)
    with pytest.raises(ValueError):
        backtest.analyze({"format": "metrolith-snapshot"}, STUDY)


def test_prior_evidence_must_be_validated_even_when_overriding_scores():
    doc = backtest.analyze(history(FIRST, CUT, NEXT, CUT), STUDY)
    replacements = [
        (("format_version",), "100.0.0"),
        (("backtest_contract_version",), "0"),
        (("matching_contract_version",), None),
        (("status",), "partial"),
        (("settings", "draws"), False),
        (("source_sha256",), "f" * 64),
        (("windows", 0, "decision_sha256"), "d" * 64),
        (("windows", 0, "cut"), True),
        (("windows", 0, "observations", 0, "outcome", "state"), "unexpected"),
        (("windows", 0, "results", 0, "policies", "cc", "counts", 0), 999),
        (("windows", 0, "results", 0, "pairs", 0, "verdict"), "invalid"),
        (("summary", "coverage", "eligible"), 3.0),
        (("source", "revisions", 1, "first_parent_sha"), _sha(111)),
        (("source", "revisions", 2, "changed"), [999]),
        (("source", "revisions", 3, "removed"), ["missing.py"]),
        (("source", "files", 0, "rows", 0, "metrics", "cyclomatic_complexity"), True),
        (("source", "files", 0, "rows", 0, "body_sha256"), "broken"),
    ]
    for keys, bad in replacements:
        changed = deepcopy(doc)
        target = changed
        for key in keys[:-1]:
            target = target[key]
        target[keys[-1]] = bad
        if keys[0] == "source":
            from modules.sensitivity.analysis import evidence_hash

            changed["source_sha256"] = evidence_hash(changed["source"])
        with pytest.raises(backtest.BacktestError):
            backtest.analyze(changed, replace(STUDY, metrics=("cc",)))
    doc["unexpected"] = True
    with pytest.raises(backtest.BacktestError):
        backtest.render_html(doc)


def test_incompatible_contract_and_orphan_catalog_rows_are_rejected():
    source = from_evolution(history(FIRST, CUT, NEXT, CUT))
    source["files"].append(deepcopy(source["files"][0]))
    with pytest.raises(ValueError, match="Unreferenced"):
        backtest.analyze(source, STUDY)
    source["files"].pop()
    source["contracts"]["complexity_contract_version"] = "1.0.0"
    with pytest.raises(ValueError, match="Incompatible"):
        backtest.analyze(source, STUDY)
