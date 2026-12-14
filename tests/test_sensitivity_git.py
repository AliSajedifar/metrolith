"""Real snapshots, dirty worktrees, multiple languages and the published demo."""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
from copy import deepcopy
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pytest

from examples.sensitivity_demo import create_history
from modules import sensitivity
from modules.benchmark_runner import run_benchmark
from modules.config import AnalysisConfig
from modules.repository_input import RepositorySpec
from modules.sensitivity.review import reviews
from tests.test_changed_code import SyntheticRepository
from tests.test_sensitivity_cli import invoke


def _runs(workspace):
    return sorted((workspace / "metrolith-output" / "runs").iterdir())


def _git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def test_documented_two_commit_experiment_measures_opposites_and_budget_ties(tmp_path):
    root, ws = tmp_path / "orders", tmp_path / "study-results"
    create_history(root)
    with pytest.raises(FileExistsError):
        create_history(root)
    (root / "orders.py").write_text("def dirty(:\n", encoding="utf-8")
    (root / "private.py").write_text("def private(): return 42\n", encoding="utf-8")
    before = _git(root, "status", "--porcelain=v1", "-z")
    out = ws / "orders.json"
    code, stdout, stderr = invoke(
        root, "--base", "HEAD~1", "--head", "HEAD", "--workspace", ws,
        "--metrics", "cc,cognitive,cc-no-boolean", "--top-k", "1,2,3,5",
        "--threshold", "cc=4", "--threshold", "cognitive=4", "--format", "json",
        "--output", out, "--progress",
    )
    assert code == 0 and not stdout and "[2/2]" in stderr
    assert _git(root, "status", "--porcelain=v1", "-z") == before
    assert len(_runs(ws)) == 2
    doc = json.loads(out.read_bytes())
    sensitivity.validate_document(doc)
    assert doc["status"] == "complete" and doc["summary"]["coverage"]["compared"] == 6
    pair = doc["groups"][0]["pairs"][0]
    assert pair["direction_counts"]["opposite"] == pair["direction_counts"]["both_increase"] == 1
    assert pair["direction_counts"]["both_flat"] == 4
    assert doc["groups"][0]["rankings"]["cognitive"]["threshold_stability"] == {
        "lowest": 4, "highest": 5, "lower": {"limit": 3, "affected": 1},
        "higher": {"limit": 6, "affected": 1},
    }
    row = next(csv.DictReader(StringIO(sensitivity.render_csv(doc, summary=True))))
    assert (row["right_lowest_limit"], row["right_highest_limit"]) == ("4", "5")
    assert row["right_lower_affected"] == row["right_higher_affected"] == "1"
    assert "Same flags for T=4-5." in sensitivity.render_text(doc)
    first, second, third, fifth = (item["level"] for item in pair["budgets"])
    assert (first["min_overlap"], second["min_overlap"], fifth["min_overlap"]) == (0, 1, 5)
    assert (third["min_overlap"], third["max_overlap"]) == (2, 3)
    assert third["including_ties"]["both"] == 4
    assert pair["level_agreement"]["spearman"] == 0.72058824
    assert pair["level_agreement"]["kendall_tau_b"] == 0.64285714
    entries = {e.candidate.head["name"]: e for e in next(reviews(doc)).entries}
    eligible = entries["eligible"].scores
    assert (eligible["cc"].base, eligible["cc"].head, eligible["cc"].crossing) == (5, 4, "cleared")
    assert (eligible["cognitive"].base, eligible["cognitive"].head) == (4, 6)
    assert eligible["cognitive"].crossing == "entered"
    redeem = entries["can_redeem"].scores
    assert redeem["cc"].head == 6 and redeem["cc-no-boolean"].head == 2
    assert redeem["cc"].selected(1) == eligible["cognitive"].selected(1) == "required"
    assert invoke("--from-json", out, "--format", "json") == (0, out.read_text(encoding="utf-8"), "")
    rows = list(csv.DictReader(StringIO(invoke("--from-json", out, "--format", "csv",
                                              "--function", "eligible")[1])))
    assert len(rows) == 3 and rows[0]["level_rank_first"] == "2"
    assert len(_runs(ws)) == 2


def test_history_reuses_snapshots_and_separates_unchanged_files_at_a_merge(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("helper.py", "def helper(x): return x\n")
    repo.write("a.py", "def f(x): return x\n")
    start = repo.commit("initial")
    branch = repo.git("branch", "--show-current").stdout.strip().decode()
    repo.git("checkout", "-q", "-b", "side")
    repo.write("new.py", "def added(x): return x + 1\n")
    side = repo.commit("side")
    repo.git("checkout", "-q", branch)
    repo.write("a.py", "def f(x):\n    if x:\n        return x\n    return 0\n")
    first = repo.commit("main")
    repo.git("merge", "--no-ff", "-m", "merge", "side")
    ws = tmp_path / "work"
    args = [repo.path, "--head", "HEAD", "--history", "--all-files", "--matching", "symbol",
            "--workspace", ws, "--format", "json"]
    with patch("modules.evolution.analysis.analyze_evolution_revisions") as measurement:
        for base, maximum in ((start, 1), (side, 2)):
            code, out, _ = invoke(*args, "--base", base, "--max-steps", maximum)
            assert code == 3 and json.loads(out)["summary"] is None
        measurement.assert_not_called()
    code, out, err = invoke(*args, "--base", start, "--max-steps", 2)
    assert code == 0 and not err
    study = json.loads(out)
    assert [r["commit_sha"] for r in study["source"]["revisions"]] == [
        start, first, repo.git("rev-parse", "HEAD").stdout.strip().decode(),
    ]
    assert len(_runs(ws)) == 3
    assert study["summary"]["step_count"] == 2
    assert study["summary"]["coverage"]["compared"] == 4
    assert study["summary"]["coverage"]["unpaired_head"] == 1
    assert study["summary"]["pairs"][0]["direction_counts"]["both_flat"] == 3


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    base = tmp_path_factory.mktemp("snap")
    source = base / "mixed"
    source.mkdir()
    content = {
        "valid.py": "def check(a, b, c):\n    if a and (b or c):\n        return 2\n    return 0\n",
        "invalid.py": "def bad(:\n",
        "empty.py": "# no observations\n",
        "extra.go": "package demo\nfunc X(x int) int { return x }\n",
        "client.js": "function call() { return 1; }\n",
        "Amount.java": "class Amount { int amount() { return 0; } }\n",
        "price.ts": "function cost(n: number) { return n+1; }\n",
    }
    for path, code in content.items():
        (source / path).write_text(code, encoding="utf-8")
    ws = base / "analysis"
    code, stdout, stderr = invoke(source, "--workspace", ws, "--format", "json", "--progress")
    assert code == 0 and "Measuring local snapshot" in stderr
    run, = _runs(ws)
    return run, json.loads(stdout)


def test_partial_five_language_run_has_separate_level_rankings_and_no_changes(snapshot):
    run, doc = snapshot
    subject = doc["source"]["subject_key"]
    assert doc["status"] == "partial"
    assert doc["summary"]["coverage"]["compared"] == 5
    assert doc["summary"]["coverage"]["unavailable_file_sides"] == 1
    assert doc["summary"]["step_count"] is None
    pair = doc["groups"][0]["pairs"][0]
    assert pair["directions"] is pair["change_agreement"] is pair["budgets"][0]["increase"] is None
    source = sensitivity.read_snapshot(run, subject_key=subject)
    assert source == doc["source"] and source["commit_sha"] is None
    with pytest.raises(sensitivity.SnapshotError, match="subject key"):
        sensitivity.read_snapshot(run, subject_key="missing")
    with (patch("modules.sensitivity.measure_snapshot") as live, patch("subprocess.run") as git):
        code, stdout, stderr = invoke(
            "--run", run, "--subject-key", subject, "--by-language", "--format", "json",
            "--threshold", "cc=1", "--threshold", "cognitive=1",
        )
        assert code == 0 and not stderr
        live.assert_not_called()
        git.assert_not_called()
    grouped = json.loads(stdout)
    assert [g["language"] for g in grouped["groups"]] == ["Go", "Java", "JavaScript", "Python", "TypeScript"]
    for group in grouped["groups"]:
        assert group["coverage"]["compared"] == 1
        assert group["pairs"][0]["level_agreement"]["spearman"] is None
        assert set(group["pairs"][0]["thresholds"]) == {"above"}
    rows = list(csv.DictReader(StringIO(sensitivity.render_csv(grouped))))
    assert len(rows) == 11 and all(not row["delta"] and not row["base_value"] for row in rows)
    assert all(not row["crossing"] for row in rows)
    assert sum(row["observation_status"] == "unavailable_file" for row in rows) == 1
    good = next(e for e in next(reviews(doc)).entries if e.candidate.head["name"] == "check")
    assert good.scores["cc"].head == 4 and good.scores["cc"].base is None
    original = (run / "callables.csv").read_bytes()
    assert invoke("--run", run, "--output", run / "callables.csv", "--overwrite")[0] == 2
    assert (run / "callables.csv").read_bytes() == original


@pytest.mark.parametrize("filename", ["callables.csv", "contributions.csv"])
def test_mismatched_ledgers_cannot_supply_a_snapshot(snapshot, tmp_path, filename):
    run, _ = snapshot
    altered = tmp_path / "bad"
    shutil.copytree(run, altered)
    ledger = altered / filename
    data = ledger.read_bytes()
    assert b"valid.py" in data
    ledger.write_bytes(data.replace(b"valid.py", b"other.py"))
    with pytest.raises(sensitivity.SnapshotError):
        sensitivity.read_snapshot(altered)


def test_snapshot_replay_checks_duplicate_rows_provenance_and_cc(snapshot):
    _, doc = snapshot
    for change in ("duplicate", "content", "mode", "cc", "language", "count", "unavailable"):
        src = deepcopy(doc["source"])
        file = next(f for f in src["files"] if f["path"] == "valid.py")
        if change == "duplicate":
            file["rows"].append(deepcopy(file["rows"][0]))
            file["reported_count"] += 1
        elif change == "content":
            file["content_sha256"] = "wrong"
        elif change == "mode":
            src["commit_sha"] = "a" * 40
        elif change == "cc":
            file["rows"][0]["metrics"]["boolean_operator_count"] += 1
        elif change == "language":
            file["language"] = "Java"
        elif change == "count":
            file["reported_count"] = True
        else:
            file["status"] = "unavailable"
        with pytest.raises(ValueError):
            sensitivity.analyze(src)


def test_exact_tree_dirty_worktree_and_tracked_selection_are_distinct(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("core.py", "def f(x): return x\n")
    sha = repo.commit("base")
    repo.write("core.py", "def f(x):\n    if x: return x\n    return 0\n")
    repo.write("free.py", "def free(x): return 4\n")
    initial = repo.git("status", "--porcelain=v1", "-z").stdout
    for key, flags, expected in (
        ("pinned", ["--revision", "HEAD"], {"f": 1}),
        ("tracked", ["--tracked-only"], {"f": 2}),
        ("live", [], {"f": 2, "free": 1}),
    ):
        code, stdout, err = invoke(repo.path, "--workspace", tmp_path / key, "--format", "json", *flags)
        assert code == 0 and not err
        doc = json.loads(stdout)
        assert doc["source"]["commit_sha"] == (sha if key == "pinned" else None)
        assert {e.candidate.head["name"]: e.scores["cc"].head for e in next(reviews(doc)).entries} == expected
        run, = _runs(tmp_path / key)
        assert sensitivity.read_snapshot(run) == doc["source"]
    assert repo.git("status", "--porcelain=v1", "-z").stdout == initial


def test_multi_subject_run_requires_exact_selection_and_preserves_a_measured_empty_group(tmp_path):
    specs = []
    for key, code in (("blank", "value = 1\n"), ("present", "def f(): pass\n")):
        folder = tmp_path / key
        folder.mkdir()
        (folder / "main.py").write_text(code, encoding="utf-8")
        specs.append(RepositorySpec(url="", architecture_type="unknown", local_path=str(folder)))
    result = run_benchmark(
        repository_specs=specs, config=AnalysisConfig.from_env(workspace=tmp_path / "ws"),
        acquisition_mode="offline", execution_mode="metrics", command_line_arguments=["run"],
    )
    run = Path(result["run_directory"])
    with pytest.raises(sensitivity.SnapshotError, match="subject-key"):
        sensitivity.read_snapshot(run)
    subjects = list(csv.DictReader(StringIO((run / "catalog.csv").read_text(encoding="utf-8-sig"))))
    assert len(subjects) == 2
    studies = [
        sensitivity.analyze(sensitivity.read_snapshot(run, subject_key=r["subject_key"]))
        for r in subjects
    ]
    assert sorted(s["summary"]["coverage"]["compared"] for s in studies) == [0, 1]
    empty = next(s for s in studies if not s["summary"]["coverage"]["compared"])
    assert empty["status"] == "complete" and "No comparable observations" in sensitivity.render_text(empty)
    grouped = sensitivity.analyze(empty, sensitivity.options(grouping="by_language"))
    assert [g["language"] for g in grouped["groups"]] == ["Python"]
