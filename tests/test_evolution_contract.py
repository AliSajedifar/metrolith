"""Deliberately small witnesses for coverage, abstentions, accounting and replay."""

import base64
import csv
import json
import re
from copy import deepcopy
from hashlib import sha256
from io import StringIO
from itertools import pairwise
from types import SimpleNamespace

import pytest

from modules.callable_analysis.model import CallableRecord, assign_row_ids
from modules.config import COMPLEXITY_CONTRACT_VERSION, METRIC_CONTRACT_VERSION, PROGRAM_VERSION
from modules.evolution import (
    FORMAT,
    FORMAT_VERSION,
    MATCHING_CONTRACT_VERSION,
    EvolutionInvariantError,
    canonical_json,
    diagnostic_document,
    render_csv,
    render_html,
    render_markdown,
    render_text,
    validate_document,
)
from modules.evolution.comparison import compare, overall_reasons, overall_summary, trace
from modules.evolution.evidence import (
    CC,
    COGNITIVE,
    FileEvidence,
    Observation,
    Snapshot,
    _bind_bodies,
    _file,
    symbol_of,
)
from modules.evolution.matching import Body, Candidate
from modules.git_change_extractor import GitFileChange
from modules.source_frontend import ParserRegistry


def _sha(index, width=40):
    return f"{index:0{width}x}"


def _snapshot(index, *, analysis="complete", policy="1.5.0"):
    return Snapshot({
        "commit_sha": _sha(index), "tree_sha": _sha(100 + index),
        "first_parent_sha": None if index == 1 else _sha(index - 1),
        "committed_at_unix": 1800000000 - index,  # Dates are intentionally out of order.
        "analysis_scope_hash": "sha256:" + _sha(index, 64), "analysis_status": analysis,
        "metric_contract_version": METRIC_CONTRACT_VERSION,
        "complexity_contract_version": COMPLEXITY_CONTRACT_VERSION,
        "exclusion_policy_version": policy, "exclusion_policy_sha256": _sha(512, 64),
    }, {})


def _population(snapshot, descriptions, *, path="app.py", status="complete", reason=None, bodies=None):
    digest = _sha(1000 + int(snapshot.metadata["commit_sha"], 16), 64)
    identities = [CallableRecord(key, key, "module_function") for key, _, _ in descriptions]
    assign_row_ids(identities, path, "Python")
    observations = []
    for i, (record, (key, cc, cognitive)) in enumerate(zip(identities, descriptions, strict=True)):
        body = bodies[i] if bodies else None
        data = {
            "path": path, "language": "Python", "name": key, "qualified_name": key,
            "callable_kind": record.callable_kind, "signature_discriminator": None,
            "callable_row_id": record.callable_row_id, "row_id_basis": record.row_id_basis,
            "ordinal": record.ordinal, "start_line": 1 + 2 * i, "end_line": 2 + 2 * i,
            "body_start_line": 2 + 2 * i, "body_end_line": 2 + 2 * i,
            "location_maps_to_original_source": True,
            "body_status": "available" if body else "no_unique_syntax",
            "body_sha256": body.digest if body else None,
            "metrics": {
                CC: cc, COGNITIVE: cognitive, "decision_point_count": cc - 1,
                "boolean_operator_count": 0, "max_condition_operator_count": 0,
                "max_nesting_depth": 0, "formal_parameter_count": 1, "nloc": None,
            },
        }
        observations.append(Observation(data, Candidate(symbol_of(data), body)))
    snapshot.files[path] = FileEvidence(path, "Python", digest, status, reason, observations)
    return snapshot


def _document(*snapshots, matching="exact"):
    steps = []
    for a, b in pairwise(snapshots):
        changes = []
        for path in sorted(a.files.keys() | b.files.keys()):
            old, new = a.files.get(path), b.files.get(path)
            kind = "modified" if old and new else "deleted" if old else "added"
            changes.append(GitFileChange(
                path if old else None, path if new else None, kind, "100644", "100644",
                old.content_sha256[-40:] if old else "0" * 40,
                new.content_sha256[-40:] if new else "0" * 40,
            ))
        steps.append(compare(a, b, changes, matching))
    revisions = [s.metadata for s in snapshots]
    trajectories = trace(steps)
    reasons = overall_reasons(revisions, steps)
    doc = {
        "format": FORMAT, "format_version": FORMAT_VERSION,
        "program_version": PROGRAM_VERSION, "matching_contract_version": MATCHING_CONTRACT_VERSION,
        "request": {"base": "v1", "head": "v2", "mode": "first_parent", "matching": matching,
                    "scope": "changed"},
        "subject_key": "test:local", "status": "partial" if reasons else "complete",
        "reasons": reasons, "summary": overall_summary(steps, trajectories),
        "revisions": revisions, "steps": steps, "trajectories": trajectories,
        "git": {"base_sha": revisions[0]["commit_sha"], "head_sha": revisions[-1]["commit_sha"],
                "ancestry": "ancestor", "shallow_repository": False, "uncommitted_content_excluded": True},
    }
    validate_document(doc)
    return doc


def test_distinct_measures_can_move_in_opposite_directions():
    a = _population(_snapshot(1), [("f", 4, 3), ("old", 3, 5)])
    b = _population(_snapshot(2), [("f", 3, 6), ("new", 1, 0)])
    doc = _document(a, b)
    step = doc["steps"][0]
    assert doc["summary"]["opposite_directions"] == 1
    pair, = step["matches"]
    assert pair["delta"][CC] == -1 and pair["delta"][COGNITIVE] == 3
    assert pair["delta"]["nloc"] is None
    assert {(r["side"], r["status"]) for r in step["unresolved"]} == {
        ("base", "unmatched"), ("head", "unmatched"),
    }
    assert step["files"][0]["cyclomatic_accounting"]["head_residual"] == 1
    assert step["files"][0]["persistence_bounds"]["all_paired_within_file"] is False
    assert "head  app.py / new" in render_text(doc)
    assert "opposite" in render_html(doc)


def test_empty_measured_population_is_different_from_an_unmeasured_one():
    a = _population(_snapshot(1), [])
    b = _population(_snapshot(2), [("new", 1, 0)])
    doc = _document(a, b)
    file = doc["steps"][0]["files"][0]
    assert file["base"]["callable_count"] == 0 and file["base"][CC]["total"] is None
    assert file["comparison_unavailable_reason"] == "empty_population"
    assert file["delta"] is None and file["increase_with_nonrising_max"] is None
    a = _population(_snapshot(1, analysis="partial"), [], status="unavailable", reason="parse_failed")
    doc = _document(a, b)
    assert "base_file_evidence_unavailable" in doc["reasons"]
    assert doc["steps"][0]["files"][0]["base"]["callable_count"] is None
    assert doc["steps"][0]["unresolved"][0]["status"] == "unavailable"
    assert doc["summary"]["head_unmatched"] == 0


def test_csv_keeps_numeric_deltas_separate_from_untrusted_labels_and_unpaired_rows():
    label = '=a,"b"\n'
    path = " +cost.py"
    a = _population(_snapshot(1), [(label, 4, 1), ("@removed", 8, 2)], path=path)
    b = _population(_snapshot(2), [(label, 2, 1), ("added", 3, 5)], path=path)
    doc = _document(a, b)
    table = list(csv.DictReader(StringIO(render_csv(doc))))
    initial, change, removed, added = table
    assert initial["path"] == "' +cost.py" and initial["qualified_name"] == "'=a,\"b\"\\u000a"
    assert not initial["delta_cyclomatic_complexity"]
    assert change["delta_cyclomatic_complexity"] == "-2"
    assert change["delta_cognitive_complexity"] == "0" and change["delta_nloc"] == ""
    assert change["track_id"] == initial["track_id"] == "T1"
    assert removed["qualified_name"] == "'@removed" and removed["side"] == "base"
    assert added["side"] == "head" and added["commit_sha"] == _sha(2)
    assert all(r["observation_status"] == "unmatched" and not r["track_id"]
               and not r["delta_cyclomatic_complexity"] for r in (removed, added))
    assert len(render_csv(doc, function=label).splitlines()) == 3
    assert len(render_csv(doc, path="unknown").splitlines()) == 1


def test_partial_run_keeps_complete_files_and_blocks_a_failed_counterpart():
    a = _population(_snapshot(1), [("stay", 1, 0)])
    b = _population(_snapshot(2, analysis="partial"), [("stay", 3, 2)])
    body = Body(_sha(21, 64))
    _population(a, [("old", 2, 1)], path="bad.py", bodies=[body])
    _population(b, [], path="bad.py", status="unavailable", reason="parse_failed")
    _population(b, [("other", 2, 1)], path="new.py", bodies=[body])
    doc = _document(a, b)
    assert doc["status"] == "partial"
    assert doc["summary"]["increases"] == doc["summary"]["matched_pairs"] == 1
    assert doc["summary"]["base_unavailable"] == 1 and not doc["summary"]["moved"]
    assert doc["steps"][0]["files"][0]["delta"][CC]["total"] == 2


def test_duplicate_declarations_are_ambiguous_even_with_bodies():
    body = Body(_sha(12, 64))
    a = _population(_snapshot(1), [("f", 1, 0), ("f", 2, 1)], bodies=[body, None])
    b = _population(_snapshot(2), [("f", 3, 2)], bodies=[body])
    doc = _document(a, b)
    assert doc["summary"]["base_ambiguous"] == 2 and doc["summary"]["head_ambiguous"] == 1
    assert all(r["reason"] == "duplicate_symbol" for r in doc["steps"][0]["unresolved"])
    assert doc["summary"]["matched_pairs"] == doc["summary"]["increases"] == 0
    assert "ambiguous" in render_markdown(doc)


def test_repeated_bodies_abstain_and_the_bound_survives_unknown_identity():
    body = Body(_sha(13, 64))
    a = _population(_snapshot(1), [("x", 1, 0), ("y", 1, 0)], bodies=[body, body])
    b = _population(_snapshot(2), [("z", 2, 1), ("w", 2, 1)], bodies=[body, body])
    doc = _document(a, b)
    assert not doc["trajectories"]
    assert all(r["reason"] == "duplicate_body" for r in doc["steps"][0]["unresolved"])
    bound = doc["steps"][0]["files"][0]["persistence_bounds"]
    assert (bound["minimum_increases"], bound["minimum_increases_with_one_replacement"]) == (2, 1)


def test_optional_similarity_is_explicit_and_never_uses_metric_closeness():
    old = Body(_sha(10, 64), frozenset(range(20)))
    new = Body(_sha(11, 64), frozenset(range(2, 22)))
    a = _population(_snapshot(1), [("old", 2, 1)], bodies=[old])
    b = _population(_snapshot(2), [("new", 5, 6)], bodies=[new])
    assert not _document(a, b)["trajectories"]
    doc = _document(a, b, matching="similar")
    pair = doc["steps"][0]["matches"][0]
    assert pair["similarity_bps"] == 9000 and pair["basis"] == "similar_body"
    evidence = pair["similarity_evidence"]
    assert evidence == {
        "base_triples": 20, "head_triples": 20, "shared_triples": 18,
        "base_runner_up_bps": None, "head_runner_up_bps": None,
    }
    assert "90.00%" in render_text(doc)
    evidence["base_runner_up_bps"] = 8001
    with pytest.raises(EvolutionInvariantError, match="margin"):
        validate_document(doc)
    evidence["base_runner_up_bps"] = None
    evidence["shared_triples"] = 19
    with pytest.raises(EvolutionInvariantError, match="score"):
        validate_document(doc)
    evidence["shared_triples"] = 18
    pair["similarity_bps"] = 7499
    with pytest.raises(EvolutionInvariantError):
        validate_document(doc)


@pytest.mark.parametrize("gap", ["delete", "ambiguous", "unavailable", "policy"])
def test_interrupted_trajectories_do_not_reconnect_on_a_reused_name(gap):
    snapshots = [_population(_snapshot(i), [("f", i, i - 1)]) for i in range(1, 6)]
    if gap == "delete":
        snapshots[2].files.clear()
    elif gap == "ambiguous":
        _population(snapshots[2], [("f", 1, 0), ("f", 3, 2)])
    elif gap == "unavailable":
        _population(snapshots[2], [], status="unavailable", reason="missing")
    else:
        snapshots[2].metadata["exclusion_policy_version"] = "9.0.0"
    doc = _document(*snapshots)
    assert [[p["revision"] for p in t["points"]] for t in doc["trajectories"]] == [[0, 1], [3, 4]]
    if gap == "policy":
        assert "exclusion_policy_version_incompatible" in doc["reasons"]
        assert doc["steps"][1]["files"][0]["delta"] is None


def test_equal_endpoints_and_diagnostics_are_different_questions():
    same = _document(_snapshot(1))
    assert same["summary"]["revision_count"] == 1 and same["summary"]["step_count"] == 0
    assert "same commit" in render_text(same)
    diagnostic = diagnostic_document(
        base="tag", head="HEAD", history=True, matching="exact", status="unavailable",
        reason="base_not_on_first_parent_chain",
    )
    assert json.loads(canonical_json(diagnostic))["summary"] is None
    assert "no measurements" in render_html(diagnostic)
    with pytest.raises(EvolutionInvariantError):
        validate_document({**diagnostic, "summary": same["summary"]})


def test_mismatched_ledgers_or_immutable_blobs_do_not_manufacture_body_evidence():
    side = SimpleNamespace(view=SimpleNamespace(has_contribution_ledger=True, has_callable_artifact=True),
                           revision=SimpleNamespace(sha=_sha(1)))
    contribution = {
        "detected_language": "Python", "analyzed_sha": _sha(1), "content_sha256": _sha(456, 64),
        "structural_complexity_status": "complete", "callable_count": 1, "methods_functions": 1,
    }
    assert _file("p.py", side, None, contribution, [], "exact").reason == "file_reconciliation_failed"
    assert _file("p.py", side, None, contribution, [{}], "exact").reason == "callable_evidence_inconsistent"
    side.view.has_callable_artifact = False
    assert _file("p.py", side, None, contribution, [], "exact").reason == "missing_callable_ledger"
    assert _file("p.py", side, None, None, [], "exact").status == "excluded"
    file = _population(_snapshot(1), [("f", 1, 0)]).files["app.py"]
    _bind_bodies(file, b"def f(x): return x", ParserRegistry(), "exact")
    assert file.rows[0].record["body_status"] == "blob_mismatch"
    assert file.rows[0].candidate.body is None


def test_untrusted_labels_remain_data_in_all_renderers():
    key = "a\n</script><img src=x onerror=alert(1)>|\u202e`"
    a = _population(_snapshot(1), [(key, 1, 0)], path="a<#>.py")
    b = _population(_snapshot(2), [(key, 3, 2)], path="a<#>.py")
    doc = _document(a, b)
    markup = render_html(doc)
    assert "<img" not in markup and markup.count("</script>") == 2
    assert "innerHTML" not in markup and "default-src 'none'" in markup
    assert "fetch(" not in markup and "<script src=" not in markup
    assert "\u202e" not in markup and "\u202e" not in render_markdown(doc)
    assert "a\n</script>" not in render_text(doc)
    assert json.loads(canonical_json(doc))["steps"][0]["matches"][0]["base"]["name"] == key
    for tag in ("script", "style"):
        source = re.search(f"<{tag}>(.*?)</{tag}>", markup, re.S).group(1).encode()
        token = base64.b64encode(sha256(source).digest()).decode()
        assert f"{tag}-src 'sha256-{token}'" in markup


def test_replay_rejects_repeated_rows_and_altered_intermediate_measurements():
    doc = _document(*[_population(_snapshot(i), [("f", 2, 2)]) for i in range(1, 4)])
    changed = deepcopy(doc)
    first = changed["steps"][0]["matches"]
    first.append(first[0])
    with pytest.raises(EvolutionInvariantError, match="Duplicate observation"):
        validate_document(changed)
    # Serialized copies of a shared revision can be altered independently.
    changed = json.loads(canonical_json(doc))
    changed["steps"][1]["matches"][0]["base"]["end_line"] += 1
    with pytest.raises(EvolutionInvariantError, match="shared observation"):
        validate_document(changed)
