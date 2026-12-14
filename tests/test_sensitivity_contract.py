"""Versioned evidence, fixed denominators, exclusion handling and presentation."""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import re
from copy import deepcopy
from io import StringIO

import pytest

from modules import evolution
from modules.evolution.matching import Body
from modules.sensitivity import (
    SensitivityError,
    Settings,
    analyze,
    canonical_json,
    options,
    render_csv,
    render_html,
    render_markdown,
    render_text,
    validate_document,
)
from modules.sensitivity.review import reviews
from modules.sensitivity.settings import FIELDS
from modules.standalone_contracts import validate_standalone_document
from tests.test_evolution_contract import _document, _population, _sha, _snapshot


def _source():
    return _document(
        _population(_snapshot(1), [("a", 5, 4), ("b", 1, 0), ("c", 2, 1), ("removed", 31, 15)]),
        _population(_snapshot(2), [("a", 4, 6), ("b", 2, 1), ("c", 2, 1), ("new", 40, 100)]),
    )


def _read(payload):
    return list(csv.DictReader(StringIO(payload)))


def _data(html):
    return json.loads(re.search(r'<script id="evidence" type="application/json">(.*?)</script>', html).group(1))


def test_matched_population_is_fixed_across_directions_levels_and_thresholds():
    doc = analyze(_source(), options(top_k=[3, 1], thresholds={"cc": 4, "cognitive": 4}))
    validate_standalone_document(doc)
    g, = doc["groups"]
    assert doc["settings"]["top_k"] == [1, 3]
    assert g["coverage"] == {
        "candidates": 3, "compared": 3, "missing_measurement": 0, "unpaired_base": 1,
        "unpaired_head": 1, "ambiguous": 0, "unavailable_file_sides": 0,
    }
    assert g["rankings"]["cc"]["level"] == [[4, [0]], [2, [1, 2]]]
    assert g["rankings"]["cc"]["change"] == [[1, [1]], [0, [2]], [-1, [0]]]
    p, = g["pairs"]
    assert p["level_agreement"]["spearman"] == 1
    assert p["direction_counts"]["opposite"] == p["directions"]["down"]["up"] == 1
    assert p["direction_counts"]["both_increase"] == p["direction_counts"]["both_flat"] == 1
    assert p["thresholds"]["cleared"]["left_only"] == 1
    assert p["thresholds"]["entered"]["right_only"] == 1
    assert p["thresholds"]["above"]["right_only"] == 1
    first, last = p["budgets"]
    assert first["level"]["min_changed_memberships"] == 0
    assert first["increase"]["min_changed_memberships"] == 2
    assert last["increase"]["min_changed_memberships"] == 1
    view = next(reviews(doc))
    a, b, c = view.entries
    assert a.scores["cc"].crossing == "cleared"
    assert a.scores["cognitive"].crossing == "entered"
    assert b.scores["cc"].crossing == "remained_within"
    assert c.scores["cc"].selected(10, True) == "not_increased"
    assert {r["observation"]["name"] for r in view.unresolved} == {"new", "removed"}


def test_missing_metric_drops_the_same_candidate_from_all_pairs_and_can_be_reconsidered():
    src = _source()
    wide = analyze(src, options(metrics=list(FIELDS)))
    g, = wide["groups"]
    assert wide["status"] == "partial" and "selected_measurement_unavailable" in wide["reasons"]
    assert g["coverage"]["compared"] == 0
    assert len(g["pairs"]) == 36
    assert g["withheld"] == [{"index": n, "missing": ["nloc"]} for n in range(3)]
    assert all(not x["level"] for x in g["rankings"].values())
    assert all(p["level_agreement"]["spearman"] is None for p in g["pairs"])
    assert all(p["direction_counts"]["both_flat"] == 0 for p in g["pairs"])
    row = _read(render_csv(wide, function="a"))[0]
    assert row["head_value"] == "4" and row["observation_status"] == "withheld"
    assert row["level_rank_first"] == row["level_by_budget"] == row["delta"] == ""
    assert _data(render_html(wide))["groups"][0]["rows"] == []
    replay = analyze(wide, options(metrics=["cc", "cognitive"]))
    assert replay == analyze(src)
    assert replay["source_sha256"] == wide["source_sha256"]


def test_history_repeats_a_track_but_never_pools_or_averages_ranks():
    src = _document(
        _population(_snapshot(1), [("a", 3, 1), ("b", 1, 2)]),
        _population(_snapshot(2), [("a", 4, 2), ("b", 1, 3)]),
        _population(_snapshot(3), [("a", 7, 9), ("b", 1, 1)]),
    )
    doc = analyze(src, options(top_k=[1]))
    assert [g["pairs"][0]["level_agreement"]["spearman"] for g in doc["groups"]] == [-1, 1]
    summary = doc["summary"]
    assert summary["step_count"] == summary["group_count"] == 2
    assert summary["coverage"]["compared"] == 4
    pair, = summary["pairs"]
    assert "level_agreement" not in pair
    item = pair["budgets"][0]["level"]
    assert item["min_changed_memberships"] == item["max_changed_memberships"] == 2
    assert item["including_ties"]["jaccard"] == 0.33333333
    assert "Across groups" in render_text(doc)
    assert [row["step"] for row in _read(render_csv(doc, summary=True))] == ["0", "1"]


def test_language_selection_and_name_filter_do_different_jobs():
    body = Body(_sha(237, 64))
    src = _document(
        _population(_snapshot(1), [("old", 2, 1), ("high", 9, 8)], bodies=[body, None]),
        _population(_snapshot(2), [("renamed", 2, 1), ("high", 9, 8)], bodies=[body, None]),
        _population(_snapshot(3), [("renamed", 3, 2), ("high", 9, 8)], bodies=[body, None]),
    )
    doc = analyze(src, options(grouping="by_language"))
    assert [g["language"] for g in doc["groups"]] == ["Python", "Python"]
    assert analyze(src, options(language="Go"))["summary"]["coverage"]["compared"] == 0
    rows = _read(render_csv(doc, function="old", path="app.py"))
    assert len(rows) == 4 and len({r["track_id"] for r in rows}) == 1
    assert all(r["head_qualified_name"] == "renamed" and r["level_rank_first"] == "2" for r in rows)
    html = _data(render_html(doc, function="old"))
    assert all(g["coverage"]["compared"] == 2 and len(g["rows"]) == 1 for g in html["groups"])
    assert _read(render_csv(doc, function="none")) == []
    with pytest.raises(ValueError):
        render_csv(doc, summary=True, path="app.py")
    assert "No candidates match" in render_markdown(doc, path="absent.py")


def test_unavailable_ambiguous_and_empty_populations_are_not_measured_zeros():
    old = _population(_snapshot(1, analysis="partial"), [], status="unavailable", reason="parse_failed")
    new = _population(_snapshot(2), [("a", 2, 1)])
    doc = analyze(_document(old, new))
    assert doc["status"] == "partial"
    c = doc["summary"]["coverage"]
    assert c["unavailable_file_sides"] == c["unpaired_head"] == 1 and c["compared"] == 0
    rows = _read(render_csv(doc))
    assert {r["observation_status"] for r in rows} == {"unavailable", "unavailable_file"}
    assert all(not r["delta"] for r in rows)
    assert "parse_failed" in render_text(doc)
    assert "No comparable observations" in render_markdown(doc)
    x = _population(_snapshot(1), [("x", 3, 1), ("x", 4, 2)])
    y = _population(_snapshot(2), [("x", 1, 0), ("x", 1, 0)])
    ambiguous = analyze(_document(x, y))
    assert ambiguous["summary"]["coverage"]["ambiguous"] == 4
    assert ambiguous["groups"][0]["pairs"][0]["direction_counts"]["both_flat"] == 0
    empty = analyze(_document(_snapshot(1)))
    assert empty["summary"]["step_count"] == 0 and not empty["groups"]
    assert "No comparison groups" in render_html(empty)
    assert _read(render_csv(empty, summary=True)) == []


def test_by_language_keeps_zero_function_measurements_and_missing_language_evidence():
    settings = options(grouping="by_language")
    old = _population(_snapshot(1), [])
    new = _population(_snapshot(2), [])
    result = analyze(_document(old, new), settings)
    group, = result["groups"]
    assert group["language"] == "Python" and group["coverage"]["compared"] == 0
    broken = _population(_snapshot(1, analysis="partial"), [], status="unavailable", reason="missing")
    broken.files["app.py"].language = None
    partial = analyze(_document(broken, new), settings)
    assert [g["language"] for g in partial["groups"]] == ["Python", "Unassigned"]
    assert partial["summary"]["coverage"]["unavailable_file_sides"] == 1
    assert "Unavailable file sides in this selection" in render_html(partial)


@pytest.mark.parametrize("status", ["unavailable", "failed"])
def test_failed_measurement_carries_reasons_and_no_estimates(status):
    src = evolution.diagnostic_document(
        base="tag", head="HEAD", history=True, matching="exact", status=status,
        reason="base_not_on_first_parent_chain" if status == "unavailable" else "evolution_analysis_failed",
    )
    study = analyze(src)
    assert study["status"] == status and study["reasons"] == src["reasons"]
    assert study["summary"] is None and not study["groups"]
    for renderer in (render_html, render_text, render_markdown):
        assert "No comparison is available" in renderer(study)
    validate_document(json.loads(canonical_json(study)))


def test_replay_preserves_report_bytes_after_json_reorders_object_keys():
    settings = options(
        metrics=["cognitive", "cc", "cc-no-boolean"], top_k=[1, 3],
        thresholds={"cognitive": 4, "cc": 4},
    )
    live = analyze(_source(), settings)
    replay = analyze(json.loads(canonical_json(live)))
    for render in (render_html, render_text, render_markdown, render_csv, canonical_json):
        assert render(replay) == render(live), render.__name__
    assert render_csv(replay, summary=True) == render_csv(live, summary=True)


def test_settings_are_explicit_and_saved_results_are_reproducible():
    src = _source()
    settings = options(
        metrics=["cyclomatic_complexity", "cognitive", "cc-no-boolean"], top_k=[5, 2],
        thresholds={"cc": 5, "cognitive": 10}, language="Python",
    )
    doc = analyze(src, settings)
    initial = canonical_json(doc)
    saved = json.loads(initial)
    assert canonical_json(analyze(saved)) == initial and initial.endswith("\n")
    assert Settings.from_dict(saved["settings"]) == settings
    assert options(previous=settings) == settings
    new = options(metrics=["cc", "nloc"], grouping="pooled", previous=settings)
    assert new.language is None and new.thresholds == (("cc", 5),)
    assert options(previous=settings, thresholds={}).thresholds == ()
    assert doc["source"] == src and doc["source_sha256"] == analyze(src)["source_sha256"]
    assert len(_read(render_csv(doc, summary=True))) == 6
    row = _read(render_csv(doc, summary=True))[0]
    assert row["level_spearman"] == "1.0" and row["above_both"] == "0"
    assert row["down_up"] == row["opposite"] == "1"
    assert row["increase_left_selected"] == "1"
    assert row["increase_right_selected"] == "2"
    assert _read(render_csv(doc, summary=True))[2]["above_both"] == ""


@pytest.mark.parametrize("kwargs", [
    {"metrics": ["cc"]}, {"metrics": ["cc", "cyclomatic_complexity"]},
    {"metrics": ["cc", "bogus"]}, {"top_k": []}, {"top_k": [3, 3]}, {"top_k": [True]},
    {"top_k": [0]}, {"top_k": [2**31]}, {"top_k": list(range(1, 22))},
    {"thresholds": {"cc": -1}}, {"thresholds": {"cc": True}}, {"thresholds": {"nesting": 1}},
    {"thresholds": {"cc": 1, "cyclomatic_complexity": 2}},
    {"grouping": "unrecognized"}, {"grouping": "pooled", "language": "Go"}, {"language": "Unknown"},
])
def test_bad_options_do_not_change_the_population_silently(kwargs):
    with pytest.raises(ValueError):
        options(**kwargs)


def test_tampering_with_types_inputs_parameters_or_derived_evidence_fails_before_replay():
    doc = analyze(_source())
    changes = [
        (("format_version",), "1.0.1"), (("sensitivity_contract_version",), "2.0.0"),
        (("settings", "metrics"), ["cc", "unknown"]), (("settings", "top_k"), [2]),
        (("source_sha256",), "0" * 64), (("status",), "failed"),
        (("groups", 0, "coverage", "compared"), 3.0),
        (("groups", 0, "rankings", "cc", "level", 0, 1, 0), False),
        (("groups", 0, "pairs", 0, "level_agreement", "spearman"), True),
        (("groups", 0, "pairs", 0, "directions", "flat", "up"), 17),
        (("summary", "pairs", 0, "budgets", 0, "level", "min_overlap"), 99),
        (("source", "steps", 0, "matches", 0, "base", "metrics", "cyclomatic_complexity"), 20),
    ]
    for keys, value in changes:
        tampered = deepcopy(doc)
        target = tampered
        for key in keys[:-1]:
            target = target[key]
        target[keys[-1]] = value
        with pytest.raises(SensitivityError):
            analyze(tampered, options(top_k=[10]))
    with pytest.raises(SensitivityError):
        canonical_json(dict(doc, extra=True))
    with pytest.raises(SensitivityError):
        analyze({"format": "foreign"})


def test_untrusted_labels_remain_data_only_even_in_embedded_json_and_spreadsheets():
    name = '="n"\n</script><img src=x onerror=alert(1)>|\u202e`'
    src = _document(
        _population(_snapshot(1), [(name, 4, 1)], path=" +helper.py"),
        _population(_snapshot(2), [(name, 2, 3)], path=" +helper.py"),
    )
    doc = analyze(src)
    html = render_html(doc)
    assert "innerHTML" not in html and "<img" not in html and html.count("</script>") == 2
    assert "fetch(" not in html and "<script src=" not in html
    assert "\u202e" not in html and "\u202e" not in render_markdown(doc)
    assert "\n</script>" not in render_text(doc)
    assert _data(html)["groups"][0]["rows"][0]["head"]["name"].endswith("\\u202e`")
    assert "default-src 'none'" in html and "base-uri 'none'" in html
    for tag in ("script", "style"):
        text = re.search(f"<{tag}>(.*?)</{tag}>", html, re.S).group(1)
        token = base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()
        assert f"{tag}-src 'sha256-{token}'" in html
    row = _read(render_csv(doc))[0]
    assert row["base_path"] == "' +helper.py" and row["head_qualified_name"].startswith("'=")
    assert row["delta"] == "-2"
    assert json.loads(canonical_json(doc))["source"]["steps"][0]["matches"][0]["head"]["name"] == name
