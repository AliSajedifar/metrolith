"""Exercise the Git boundary, chronology and the three historical bridges."""

import json
import subprocess
from dataclasses import replace
from unittest.mock import patch

import pytest

from modules import backtest, evolution, lineage, sensitivity
from modules.backtest.history import verified_blobs
from modules.config import AnalysisConfig
from modules.lineage import measurement
from modules.lineage.table import observation
from modules.revision_source import RevisionUnavailable
from modules.sensitivity.analysis import evidence_hash
from tests.lineage_support import POLICY, make_study, mapping, relation, save
from tests.test_changed_code import SyntheticRepository

BEFORE = """def compute(x):
    if x > 0 and x < 20:
        return x * 2
    return 0
"""
AFTER = """def compute(x):
    return tax(x)


def tax(x):
    if x > 0 and x < 20:
        return x * 2
    return 0
"""
PEERS = """def other(x):
    if x:
        return 2
    return 3
"""


def history(root):
    repo = SyntheticRepository(root)
    repo.write("subject.py", BEFORE)
    repo.write("peer.py", PEERS)
    repo.write("other.js", "function code(x) { return x ? x : 0; }\n")
    parent = repo.commit("Parent")
    repo.write("subject.py", AFTER)
    child = repo.commit("Extract")
    events = save(root / "events.json", mapping(relation(parent, child)))
    return repo, events, parent, child, AnalysisConfig.from_env(workspace=root / "workspace")


def outcomes(doc):
    (w,) = doc["windows"]
    return {
        observation(doc, row["ref"])["name"]: t
        for row, t in zip(w["decision"]["observations"], w["followup"]["observations"], strict=True)
    }


def test_future_replacement_preserves_every_cutoff_choice_despite_revert_split_and_name_reuse(
    tmp_path,
):
    repo, events, base, cut, cfg = history(tmp_path)

    def evaluate():
        source = lineage.measure(repo.path, config=cfg, events=events, base=base)
        return lineage.analyze(source, POLICY)

    repo.write("subject.py", AFTER.replace("x * 2", "x * 3"))
    repo.commit("Edit helper")
    repo.write("subject.py", AFTER)
    repo.commit("Revert helper")
    a = evaluate()
    repo.git("switch", "-q", "-c", "second-future", cut)
    repo.write(
        "subject.py",
        "def compute(x):\n    return split_later(x)\n\n\ndef split_later(x):\n    return x + 1\n",
    )
    repo.commit("Another split and removal of the helper")
    repo.write("subject.py", AFTER)
    repo.commit("Reintroduce the old names")
    b = evaluate()
    assert a["source_sha256"] != b["source_sha256"]
    assert a["attempts"] == b["attempts"] and a["groups"] == b["groups"]
    left, right = a["windows"][0], b["windows"][0]
    assert left["decision"] == right["decision"]
    assert left["decision_sha256"] == right["decision_sha256"]
    assert left["decision"]["eligible"] == 3
    assert {observation(b, p["ref"])["name"] for p in right["decision"]["observations"]} == {
        "compute",
        "tax",
        "other",
    }
    assert outcomes(a)["tax"]["step"] == 1 and outcomes(a)["tax"]["state"] == "edited"
    assert outcomes(b)["tax"]["step"] == 1 and outcomes(b)["tax"]["state"] == "unknown"
    assert outcomes(b)["compute"]["state"] == "edited"
    assert right["followup"]["groups"][0]["pattern"] == "uncertain"
    assert right["followup"]["groups"][0]["first_loss"] == 1
    assert right["followup"]["groups"][0]["any"] == "edited"
    assert b["summary"]["unknown_observations"] == 1
    assert b["status"] == "partial"
    # The extraction itself does not count as a future edit.
    assert outcomes(a)["compute"]["state"] == "stable"


def test_realized_lists_do_not_depend_on_endpoint_length_or_later_annotations(tmp_path):
    repo, events, base, cut, cfg = history(tmp_path)
    pair = lineage.analyze(lineage.measure(repo.path, config=cfg, events=events, head=cut), POLICY)
    assert pair["windows"][0]["followup"]["status"] == "insufficient_history"
    repo.write("subject.py", AFTER.replace("tax", "amount"))
    rename = repo.commit("Rename a function without editing its body")
    repo.write("subject.py", AFTER.replace("tax", "amount").replace("x * 2", "x * 4"))
    repo.commit("Change the renamed body")
    rows = json.loads(events.read_bytes())["events"]
    rows.append({**relation(cut, rename), "id": "future", "review": "rejected"})
    save(events, mapping(*rows))
    data = lineage.measure(repo.path, config=cfg, events=events, base=base)
    full = lineage.analyze(data, POLICY)
    symbol = lineage.analyze(full, replace(POLICY, follow_matching="symbol"))
    expected = pair["windows"][0]["decision_sha256"]
    assert (
        expected == full["windows"][0]["decision_sha256"] == symbol["windows"][0]["decision_sha256"]
    )
    assert outcomes(full)["tax"]["moves"][0]["basis"] == "exact_body"
    assert outcomes(full)["tax"]["state"] == "edited" and outcomes(full)["tax"]["step"] == 2
    assert outcomes(symbol)["tax"]["state"] == "unknown"
    assert outcomes(symbol)["tax"]["step"] == 1


def test_git_objects_only_same_in_bare_clone_and_dirty_tree(tmp_path):
    repo, events, _, child, cfg = history(tmp_path)
    bare = tmp_path / "mirror.git"
    subprocess.run(
        ["git", "clone", "--no-local", "--bare", "--quiet", str(repo.path), str(bare)], check=True
    )
    repo.write("subject.py", "uncommitted source must never reach the report")
    repo.git("add", "subject.py")
    repo.write("extra.py", "def untracked(): return 10")
    before = repo.git("status", "--porcelain").stdout
    kwargs = {"events": events, "config": cfg, "head": child}
    measured = lineage.measure(repo.path, **kwargs)
    assert measured == lineage.measure(bare, **kwargs)
    doc = lineage.analyze(measured)
    assert "untracked" not in lineage.canonical_json(doc)
    assert repo.git("status", "--porcelain").stdout == before
    assert not (tmp_path / "workspace").exists()
    assert doc["windows"][0]["snapshots"]["after"]["eligible"] == 3
    excluded = lineage.analyze(lineage.measure(repo.path, exclude=["subject.py"], **kwargs))
    assert (
        not excluded["windows"] and "caller_before.outside_scope" in excluded["summary"]["problems"]
    )
    narrowed = lineage.analyze(lineage.measure(repo.path, include=["subject.py"], **kwargs))
    assert narrowed["windows"][0]["snapshots"]["after"]["eligible"] == 2
    assert narrowed["groups"][0]["effects"] == doc["groups"][0]["effects"]


def test_missing_or_changed_site_bytes_are_refused(tmp_path):
    repo, events, _, _, cfg = history(tmp_path)

    def forged(*args):
        for oid, raw in verified_blobs(*args):
            yield oid, raw + b"# altered\n"

    with (
        patch("modules.lineage.sites.verified_blobs", side_effect=forged),
        pytest.raises(ValueError, match="hash mismatch"),
    ):
        lineage.measure(repo.path, events=events, config=cfg)
    with pytest.raises(RevisionUnavailable):
        lineage.measure(repo.path, events=events, config=cfg, head="missing")
    with pytest.raises(ValueError, match="matching local Git"):
        lineage.measure(None, events=events, config=cfg)


def test_git_bridge_reconciles_evolution_sensitivity_and_backtest_without_changing_metrics(
    tmp_path,
):
    repo, events, base, child, cfg = history(tmp_path)
    direct = lineage.measure(repo.path, events=events, config=cfg, base=base, head=child)
    old = evolution.analyze(
        repo.path, config=cfg, base=base, head=child, history=True, all_files=True
    )
    before = evidence_hash(old)
    measured = backtest.analyze(direct["history"], backtest.Settings(lookback=1, horizon=1))
    for saved in (old, sensitivity.analyze(old), measured):
        bridge = lineage.measure(repo.path, events=events, config=cfg, history_document=saved)
        assert bridge["upstream"] == {"format": saved["format"], "sha256": evidence_hash(saved)}
        assert bridge == {**direct, "upstream": bridge["upstream"]}
        assert lineage.analyze(bridge)["groups"] == lineage.analyze(direct)["groups"]
    assert evidence_hash(old) == before
    detached = measurement.from_evolution(old)
    detached["revisions"][1]["tree_sha"] = "b" * 40
    with pytest.raises(ValueError, match="does not agree"):
        measurement._check_anchor(detached, direct["history"])
    with pytest.raises(ValueError, match="already fixes"):
        lineage.measure(repo.path, events=events, config=cfg, history_document=old, base=base)
    changed_only = evolution.analyze(repo.path, config=cfg, base=base, head=child, history=True)
    with pytest.raises(ValueError, match="--all-files"):
        lineage.measure(repo.path, events=events, config=cfg, history_document=changed_only)


def test_multiple_event_cutoffs_are_bound_to_adjacency_not_elapsed_time(tmp_path):
    repo, path, cfg, full = make_study(tmp_path)
    partial = lineage.analyze(lineage.measure(repo, events=path, config=cfg, head="HEAD~5"), POLICY)
    assert [w["cut"] for w in partial["windows"]] == [1]
    assert partial["attempts"][-1]["problems"] == ["outside_history"]
    assert partial["windows"][0]["decision"] == full["windows"][0]["decision"]
    pair = json.loads(path.read_bytes())["events"][0]
    pair["parent"] = full["source"]["history"]["revisions"][2]["commit_sha"]
    changed = lineage.analyze(
        lineage.measure(
            repo, config=cfg, events=save(tmp_path / "wrong.json", mapping(pair)), base="HEAD~6"
        )
    )
    assert changed["attempts"][0]["problems"] == ["not_first_parent"]
    assert not changed["windows"] and not changed["source"]["syntax"]
