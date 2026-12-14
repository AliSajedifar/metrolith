"""Replay, component accounting, paid coverage and evidence integrity."""

import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

import pytest

from modules import lineage
from modules.lineage.render import FORMATS, render_prepared
from modules.lineage.table import observation
from modules.sensitivity.analysis import evidence_hash
from modules.standalone_contracts import validate_standalone_document
from tests.lineage_support import POLICY, make_study


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return make_study(tmp_path_factory.mktemp("lineage_contract"))


def test_demo_counts_unique_members_and_keeps_repeated_sites_ambiguous(demo):
    repo, mapping, _, doc = demo
    with pytest.raises(FileExistsError):
        from examples.lineage_demo import create_history

        create_history(repo.parent)
    assert doc["source"]["inputs"][0]["sha256"] == hashlib.sha256(mapping.read_bytes()).hexdigest()
    assert doc["status"] == "complete" and doc["reasons"] == []
    assert doc["summary"]["by_action"] == {"extract": 1, "inline": 1}
    assert doc["summary"]["relations"] == doc["summary"]["direct_calls"] == 4
    assert doc["summary"]["call_and_syntax"] == 2
    g, inline = doc["groups"]
    assert g["action"] == "extract" and g["cut"] == 1
    assert len(g["members"]["before"]) == 2 and len(g["members"]["after"]) == 4
    assert len(g["relations"]) == 3 and all(e["caller_basis"] == "symbol" for e in g["relations"])
    assert sorted(e["unique_transfers"] for e in g["relations"]) == [0, 0, 2]
    assert g["effects"]["callers"]["delta"]["cc_sum"] == -8
    assert g["effects"]["group"]["delta"] == {
        "functions": 2,
        "cc_sum": -1,
        "peak_cc": -2,
        "decisions": -2,
        "booleans": -1,
        "excess": -3,
        "cognitive_sum": -3,
        "peak_cognitive": -2,
        "nloc": 0,
    }
    assert g["site_counts"]["before"]["ambiguous"] == 6
    assert g["site_counts"]["after"]["ambiguous"] == 3
    assert sum(r["status"] == "ambiguous" for r in g["sites"]) == 3
    assert all(
        len(s["before"]) == 2 and len(s["after"]) == 1
        for s in g["sites"]
        if s["status"] == "ambiguous"
    )
    assert inline["action"] == "inline" and inline["cut"] == 4
    assert inline["effects"]["group"]["delta"]["excess"] == 0
    assert inline["effects"]["group"]["delta"]["cc_sum"] == -1
    assert inline["site_counts"]["before"]["cross_boundary"] == 2
    assert sorted(m["role"] for m in inline["members"]["before"]) == ["caller", "helper"]
    assert [m["role"] for m in inline["members"]["after"]] == ["caller"]


def test_group_and_member_probabilities_use_the_same_universe_and_both_fixed_comparisons(demo):
    doc = demo[-1]
    g = doc["groups"][0]
    cc = {(r["side"], r["competitors"]): r for r in g["rankings"] if r["metric"] == "cc"}
    assert len(cc) == 4
    assert cc["before", "after"]["population"] == cc["before", "before"]["population"] == 5
    assert cc["after", "before"]["population"] == cc["after", "after"]["population"] == 7
    before = cc["before", "before"]["budgets"][0]
    after = cc["after", "after"]["budgets"][0]
    assert before["helper"] is None and before["caller"] == [1, 1]
    assert after["caller"] == [0, 1] and after["helper"] == after["any"] == [1, 1]
    assert after["all"] == [0, 1]
    for r in g["rankings"]:
        for m in r["members"]:
            assert 1 <= m["rank"][0] <= m["rank"][1] <= r["population"]


def test_complete_review_does_not_get_free_helpers_or_double_charge_shared_members(demo):
    doc = demo[-1]
    window = doc["windows"][0]
    d = window["decision"]
    assert d["eligible"] == 7 and len(d["groups"]) == 1
    group = set(d["groups"][0]["indices"])
    first = d["choices"][0]
    assert (
        observation(doc, d["observations"][first["individual"]["selected"][0]]["ref"])["name"]
        == "shipping"
    )
    assert first["complete_group"]["count"] == 0 and first["complete_group"]["spent"] == 0
    assert len(first["indirect"]) == 3
    for choice in d["choices"]:
        direct, whole = (set(choice[k]["selected"]) for k in ("individual", "complete_group"))
        assert set(choice["indirect"]) == (group - direct if group & direct else set())
        assert not group.intersection(whole) or group <= whole
        for arm in ("individual", "complete_group"):
            paid = choice[arm]
            assert paid["spent"] <= choice["cap"]
            assert paid["count"] == len(set(paid["selected"]))
            assert paid["nloc"] == sum(d["observations"][i]["nloc"] for i in paid["selected"])
            if choice["budget"]["percentage"] == 100:
                assert paid["count"] == 7 and paid["remaining"] == 0
    r = window["followup"]["evaluations"][0]
    assert r["individual"]["edited"] == 1 and r["complete_group"]["edited"] == 0
    assert r["group_coverage"]["individual"]["fully_inspected"] == 0
    assert r["complete_minus_individual"] == {"low": -1, "high": -1}


def test_established_history_limits_sponsors_but_group_members_still_cost_their_full_price(demo):
    previous = demo[-1]
    doc = lineage.analyze(
        previous, replace(POLICY, cohort="established", top_k=(5, 7), packing="skip")
    )
    assert doc["groups"][0]["effects"] == previous["groups"][0]["effects"]
    w = doc["windows"][0]
    d = w["decision"]
    assert d["eligible"] == 5 and len(d["observations"]) == 7
    assert len(d["excluded"]) == 2
    assert all(i >= 5 for i in d["groups"][0]["helpers"])
    assert all(sorted(order) == list(range(5)) for order in d["orders"].values())
    five, seven = d["choices"][:2]
    assert five["individual"]["count"] == 5 and len(five["indirect"]) == 2
    result = w["followup"]["evaluations"][0]
    assert result["individual"]["edited"] == 0 and result["indirect"]["edited"] == 1
    assert five["complete_group"]["spent"] <= 5
    assert seven["complete_group"]["spent"] == 7
    assert seven["complete_group"]["nloc"] == d["eligible_nloc"] + 10
    assert doc["source_sha256"] == previous["source_sha256"]


def test_offline_round_trip_matches_standalone_contract_without_git_or_parser(demo):
    doc = demo[-1]
    raw = lineage.canonical_json(doc)
    assert raw.endswith("\n") and "order.member" not in raw and "order.paid" not in raw
    assert str(demo[0]) not in raw
    with (
        patch("subprocess.run", side_effect=AssertionError),
        patch("ast.parse", side_effect=AssertionError),
    ):
        assert lineage.canonical_json(lineage.analyze(json.loads(raw))) == raw
        validate_standalone_document(json.loads(raw))
    assert doc["source_sha256"] == evidence_hash(doc["source"])
    assert all(w["decision_sha256"] == evidence_hash(w["decision"]) for w in doc["windows"])


def test_direct_cohort_change_and_replay_produce_identical_exports(demo):
    source = deepcopy(demo[-1]["source"])
    # Two distinct ignored categories exercise the ordered HTML provenance list.
    records = [
        {"type": "Rename Method"},
        {"type": "Extract Method"},
    ]
    raw = json.dumps({"commits": [{"sha1": "a" * 40, "refactorings": records}]}).encode()
    commits = {r["commit_sha"] for r in source["history"]["revisions"][1:]}
    source["inputs"].append(lineage.parse_events(raw, commits, tool_version="test"))
    snapshot = lineage.analyze(source, POLICY)
    direct = lineage.analyze(snapshot, replace(POLICY, cohort="established"))
    saved = lineage.canonical_json(direct)
    expected = {fmt: render_prepared(direct, fmt) for fmt in FORMATS}
    # Input JSON object order is immaterial, including inside the HTML fallback.
    for data in (
        json.loads(saved),
        json.loads(saved, object_pairs_hook=lambda pairs: dict(reversed(pairs))),
    ):
        replay = lineage.analyze(data)
        for fmt, content in expected.items():
            assert render_prepared(replay, fmt) == content, fmt


def test_horizon_starts_strictly_after_the_child_and_incomplete_history_is_explicit(demo):
    doc = demo[-1]
    x, y = [w["followup"]["groups"][0] for w in doc["windows"]]
    assert x["pattern"] == "helper_only" and x["first_edit"] == 1 and x["caller"] == "stable"
    assert y["pattern"] == "no_post_helper" and y["helper"] is None and y["caller"] == "edited"
    for horizon, state in ((None, "not_requested"), (9, "insufficient_history")):
        new = lineage.analyze(doc, replace(POLICY, horizon=horizon))
        for a, b in zip(doc["windows"], new["windows"], strict=True):
            assert a["decision_sha256"] == b["decision_sha256"] and a["decision"] == b["decision"]
            assert b["followup"]["status"] == state and not b["followup"]["observations"]
            assert not b["followup"]["evaluations"] and b["followup"]["end"] is None
        assert new["summary"]["observed_groups"] == 0
    gap = lineage.analyze(doc, replace(POLICY, cohort="established", lookback=2))
    assert gap["windows"][0]["decision"]["reason"] == "insufficient_lookback"
    assert not gap["windows"][0]["decision"]["choices"] and gap["windows"][1]["decision"]["choices"]


@pytest.mark.parametrize(
    "path,value",
    [
        ("format", "other"),
        ("format_version", "0.9.9"),
        ("lineage_contract_version", "2.0.0"),
        ("matching_contract_version", "2.0.0"),
        ("source_sha256", "0" * 64),
        ("summary.attempts", 4.0),
        ("attempts.0.cut", True),
        ("attempts.0.bindings.helper.ref", [5, 0]),
        ("attempts.0.caller_basis", "exact_body"),
        ("groups.0.sites.0.status", "invented"),
        ("groups.0.site_counts.before.ambiguous", 0),
        ("groups.0.effects.group.delta.excess", 2),
        ("groups.0.rankings.0.population", 50),
        ("groups.0.rankings.0.budgets.0.any", [2, 2]),
        ("windows.0.decision_sha256", "3" * 64),
        ("windows.0.decision.choices.0.individual.selected", [0, 0]),
        ("windows.0.decision.choices.0.complete_group.spent", 1),
        ("windows.0.decision.orders.cc", [0, 1]),
        ("windows.0.decision.observations.0.ref", [5, 0]),
        ("windows.0.decision.groups.0.indices", [0, 0]),
        ("windows.0.followup.observations.0.revision", 1),
        ("windows.0.followup.groups.0.pattern", "both"),
        ("windows.0.followup.evaluations.0.individual.edited", 19),
        ("settings.seed", False),
        ("settings.extra", True),
        ("unexpected", True),
    ],
)
def test_contract_rebuilds_every_derived_layer(demo, path, value):
    changed = deepcopy(demo[-1])
    target, keys = changed, path.split(".")
    for key in keys[:-1]:
        target = target[int(key) if key.isdigit() else key]
    target[keys[-1]] = value
    if path.startswith("windows.0.decision."):
        changed["windows"][0]["decision_sha256"] = evidence_hash(changed["windows"][0]["decision"])
    with pytest.raises(lineage.LineageError):
        lineage.validate_document(changed)
    with pytest.raises(lineage.LineageError):
        lineage.analyze(changed, replace(POLICY, seed=7))


@pytest.mark.parametrize(
    "damage",
    [
        "site",
        "span",
        "ref",
        "commit",
        "version",
        "digest",
        "file",
        "cost",
        "path",
        "call",
        "function",
        "duplicate",
        "omission",
    ],
)
def test_resigning_a_broken_catalog_does_not_make_it_valid(demo, damage):
    changed = deepcopy(demo[-1])
    s = changed["source"]
    item = s["syntax"][0]
    function = item["functions"][0]
    if damage == "site":
        function["sites"].pop()
    elif damage == "span":
        function["sites"][0]["span"][0] = 0
    elif damage == "ref":
        function["offset"] = False
    elif damage == "commit":
        s["history"]["revisions"][1]["first_parent_sha"] = "b" * 40
    elif damage == "version":
        s["history"]["contracts"]["metric_contract_version"] = "9.0.0"
    elif damage == "digest":
        s["inputs"][0]["sha256"] = "invalid"
    elif damage == "file":
        item["file"] = 10**8
    elif damage == "cost":
        s["history"]["files"][item["file"]]["rows"][function["offset"]]["metrics"]["nloc"] = -1
    elif damage == "path":
        s["inputs"][0]["events"][0]["helper"]["path"] = "../orders.py"
    elif damage == "call":
        function["calls"] = [[-1, "f" * 64]]
    elif damage == "function":
        item["functions"].pop()
    elif damage == "omission":
        item["omitted"].append(["alien", 1, 2, "nested_declaration"])
    else:
        s["inputs"].append(deepcopy(s["inputs"][0]))
    changed["source_sha256"] = evidence_hash(s)
    with pytest.raises(lineage.LineageError):
        lineage.validate_document(changed)


def test_diagnostic_never_claims_empty_measurements_or_success():
    doc = lineage.analyze(lineage.diagnostic("missing_commit"))
    assert doc["status"] == "unavailable" and doc["summary"] is None and not doc["windows"]
    assert json.loads(lineage.canonical_json(doc)) == doc
    with pytest.raises(lineage.LineageError):
        lineage.analyze({"kind": "diagnostic", "status": "complete"})
