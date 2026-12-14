"""Exercise first-parent Git measurement against independent committed snapshots."""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
from dataclasses import replace
from unittest.mock import patch

import pytest

from examples.backtest_demo import create_history
from modules import backtest, evolution
from modules.backtest.history import object_sizes, verified_blobs
from modules.backtest.population import frames
from modules.backtest.settings import Settings
from modules.config import AnalysisConfig
from modules.revision_source import RevisionUnavailable
from tests.test_backtest_cli import invoke
from tests.test_backtest_contract import entries
from tests.test_changed_code import SyntheticRepository
from tests.test_evolution_git import MULTILINGUAL, SIMPLE, STEADY

SMALL = Settings(
    lookback=1, horizon=1, metrics=("cc", "cognitive", "past-edits"), top_k=(1,), percentages=()
)


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("backtest")
    repo = root / "store"
    create_history(repo)
    with pytest.raises(FileExistsError):
        create_history(repo)
    cfg = AnalysisConfig.from_env(workspace=root / "workspace")
    source = backtest.measure(repo, config=cfg)
    return repo, cfg, source


def test_example_has_expected_timeline_first_events_and_gap(demo):
    repo, _, source = demo
    doc = backtest.analyze(
        source, Settings(lookback=3, horizon=3, top_k=(1, 3), percentages=(20, 50))
    )
    assert doc["status"] == "partial" and doc["reasons"] == ["unknown_outcomes"]
    assert doc["summary"]["coverage"] == {
        "functions": 33,
        "eligible": 32,
        "excluded": 1,
        "edited": 6,
        "stable": 25,
        "unknown": 1,
    }
    assert len(source["revisions"]) == 13 and len(source["files"]) == 16
    assert [w["cut"] for w in doc["windows"]] == [3, 6, 9]
    assert not source["revisions"][3]["changed"] and not source["revisions"][3]["removed"]
    assert source["revisions"][6]["removed"] == ["rates.py"]
    windows = [entries(doc, i) for i in range(3)]
    assert windows[0]["quote"]["outcome"]["revision"] == 4
    assert windows[0]["service_fee"]["prior"]["past-edits"] == 2
    assert windows[0]["service_fee"]["outcome"]["moves"][0]["basis"] == "exact_file_rename"
    assert windows[1]["service_fee"]["outcome"]["state"] == "edited"
    assert windows[1]["legacy_limit"]["outcome"]["state"] == "unknown"
    assert windows[2]["loyalty_credit"]["reason"].startswith("prior_")
    results = doc["summary"]["groups"][0]["results"]
    assert results[0]["policies"]["cognitive"]["hits_low"] == 1
    assert results[0]["policies"]["past-edits"]["hits_low"] == 0.5
    assert (
        results[2]["policies"]["cognitive"]["hits_low"]
        < results[2]["policies"]["past-edits"]["hits_low"]
    )
    by_day = backtest.analyze(doc, replace(Settings.from_dict(doc["settings"]), unit="days"))
    assert by_day["windows"] == doc["windows"]
    backtest.validate_document(doc)
    assert not (repo / ".metrolith").exists()


def test_explicit_and_truncated_ranges_agree_with_the_same_git_suffix(demo):
    repo, cfg, source = demo
    tail = backtest.measure(repo, config=cfg, max_steps=3)
    explicit = backtest.measure(repo, config=cfg, base="HEAD~3", head="HEAD", max_steps=3)
    assert tail == {**explicit, "base": None}
    assert [r["commit_sha"] for r in tail["revisions"]] == [
        r["commit_sha"] for r in source["revisions"][-4:]
    ]
    first = backtest.measure(repo, config=cfg, head="HEAD~12")
    assert len(first["revisions"]) == 1
    assert backtest.analyze(first, SMALL)["reasons"] == ["insufficient_history"]
    with pytest.raises(RevisionUnavailable):
        backtest.measure(repo, config=cfg, base="HEAD~4", max_steps=3)
    with pytest.raises(RevisionUnavailable):
        backtest.measure(repo, config=cfg, head="missing")
    with pytest.raises(ValueError):
        backtest.measure(repo, config=cfg, include=["/orders.py"])


def test_git_arguments_progress_bare_source_and_protected_export(demo, tmp_path):
    repo, cfg, _ = demo
    bare = tmp_path / "store.git"
    subprocess.run(["git", "clone", "--no-local", "--bare", "-q", str(repo), str(bare)], check=True)
    kwargs = {"include": ["rates.py", "pricing.py", "labels.js"], "exclude": ["labels.js"]}
    history = backtest.measure(repo, config=cfg, **kwargs)
    assert {f["path"] for f in history["files"]} == {"rates.py", "pricing.py"}
    assert backtest.measure(bare, config=cfg, **kwargs) == history
    workspace = tmp_path / "scratch"
    args = [
        repo,
        "--workspace",
        workspace,
        "--lookback",
        "3",
        "--horizon",
        "3",
        "--budgets",
        "1",
        "--include",
        "rates.py",
        "--include",
        "pricing.py",
        "--include",
        "labels.js",
        "--exclude",
        "labels.js",
        "--format",
        "json",
        "--progress",
        "--timings",
    ]
    code, out, err = invoke(*args)
    assert code == 0 and "measurement_seconds=" in err and "3/3" in err
    assert json.loads(out)["source"] == history
    assert not workspace.exists()
    before = (repo / "pricing.py").read_bytes()
    assert invoke(*args, "--output", repo / "pricing.py", "--overwrite")[0] == 2
    assert (repo / "pricing.py").read_bytes() == before
    assert invoke(*args, "--output", repo / ".git" / "HEAD", "--overwrite")[0] == 2


def test_permissions_do_not_change_measurements_and_special_git_entries_are_never_read(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("calculate.py", SIMPLE)
    repo.write("target.txt", "calculate.py")
    root = repo.commit("Initial file")
    link = repo.git("rev-parse", "HEAD:target.txt").stdout.strip().decode("ascii")
    repo.git("update-index", "--add", "--cacheinfo", f"120000,{link},alias.py")
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{root},child.py")
    repo.git("commit", "-q", "-m", "Record a link and a gitlink")
    repo.git("update-index", "--chmod=+x", "calculate.py")
    repo.git("commit", "-q", "-m", "Make executable")
    repo.git("update-index", "--chmod=-x", "calculate.py")
    repo.git("commit", "-q", "-m", "Restore permissions")
    cfg = AnalysisConfig.from_env(workspace=tmp_path / "workspace")
    data = backtest.measure(repo.path, config=cfg)
    assert len(data["files"]) == 3
    assert [r["changed"] for r in data["revisions"]] == [[0], [1, 2], [], []]
    assert [f["reason"] for f in data["files"]] == [None, "git_symlink", "git_submodule"]
    assert all(f["content_sha256"] is None for f in data["files"][1:])
    study = backtest.analyze(data, SMALL)
    assert study["summary"]["coverage"]["stable"] == 2
    assert study["summary"]["coverage"]["edited"] == 0


def test_cutoff_decisions_do_not_depend_on_the_chosen_future_head(demo):
    repo, cfg, source = demo
    cropped = backtest.measure(repo, config=cfg, head="HEAD~6")
    settings = Settings(lookback=3, horizon=3, draws=15)
    assert (
        backtest.analyze(cropped, settings)["windows"]
        == backtest.analyze(source, settings)["windows"][:1]
    )


def test_exact_scope_crossings_have_a_reason_without_exporting_outside_paths(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("src/fees.py", SIMPLE)
    repo.commit("Start in scope")
    repo.commit("Decision")
    repo.remove("src/fees.py")
    repo.write("other/private.py", SIMPLE)
    repo.commit("Leave the measured subtree")
    repo.remove("other/private.py")
    repo.write("src/new.py", SIMPLE)
    repo.commit("Come back")
    repo.commit("Observe again")
    cfg = AnalysisConfig.from_env(workspace=tmp_path / "workspace")
    source = backtest.measure(repo.path, config=cfg, include=["src"])
    doc = backtest.analyze(source, SMALL)
    assert source["revisions"][2]["scope_exits"] == ["src/fees.py"]
    assert source["revisions"][3]["scope_entries"] == ["src/new.py"]
    assert entries(doc)["recalc"]["outcome"]["reason"] == "moved_out_of_scope"
    assert entries(doc, 2)["recalc"]["reason"] == "prior_moved_into_scope"
    assert "private.py" not in backtest.canonical_json(doc)
    all_paths = backtest.analyze(backtest.measure(repo.path, config=cfg), SMALL)
    assert entries(all_paths)["recalc"]["outcome"]["basis"] == "exact_file_rename"
    assert all_paths["summary"]["coverage"]["stable"] == 3


def test_catalog_validation_rejects_repeated_blobs_with_conflicting_hashes_and_false_scope_changes(
    demo,
):
    _, _, measured = demo
    source = json.loads(json.dumps(measured))
    source["revisions"][0]["scope_entries"] = ["orders.py"]
    with pytest.raises(ValueError, match="scope crossing"):
        backtest.analyze(source, SMALL)
    source["revisions"][0]["scope_entries"] = []
    seen = set()
    for file in source["files"]:
        oid = file["git_object_id"]
        if oid in seen:
            file["content_sha256"] = "b" * 64
            with pytest.raises(ValueError, match="blob content hash"):
                backtest.analyze(source, SMALL)
            break
        seen.add(oid)
    else:
        pytest.fail("The demo must contain an identical file rename")


def test_fingerprints_reuse_only_the_tree_of_the_original_git_bytes(tmp_path):
    from modules.backtest.measurement import _file_record, _measure
    from modules.evolution.bodies import index_bodies
    from modules.inventory import GitBlobInventory
    from modules.source_frontend import ParserRegistry

    inventory = GitBlobInventory(tmp_path, AnalysisConfig.from_env(workspace=tmp_path))
    registry = ParserRegistry()
    for path, language, data, mapped in (
        ("math.py", "Python", b"def f(x): return x+1\n", True),
        ("math.py", "Python", b"\xef\xbb\xbfdef f(x): return x+1\n", False),
        ("math.js", "JavaScript", b"function f(x) { return x+1; }", True),
        ("math.js", "JavaScript", b"\xef\xbb\xbffunction f(x) { return x+1; }", False),
    ):
        standalone = index_bodies(data, language, path, registry, similar=False)
        expected = next(iter(standalone.values())).digest
        file = _file_record((path, "file", "a" * 40, False))
        with (
            patch.object(ast, "parse", wraps=ast.parse) as python,
            patch.object(registry, "get", wraps=registry.get) as trees,
        ):
            _measure(file, data, [], inventory, registry)
        assert (python if language == "Python" else trees).call_count == 1
        row, = file["rows"]
        assert row["location_maps_to_original_source"] is mapped
        assert row["body_status"] == ("available" if mapped else "unmapped")
        assert row["body_sha256"] == (expected if mapped else None)


def test_five_languages_agree_with_full_evolution_import_including_unchanged_files(tmp_path):
    repo = SyntheticRepository(tmp_path)
    for name, text in MULTILINGUAL.items():
        repo.write(name, text)
    repo.write("calculator.py", SIMPLE)
    repo.write("steady.py", STEADY)
    repo.commit("Original implementations")
    repo.write("calculator.py", SIMPLE.replace("* 5", "* 6"))
    repo.commit("Adjust one computation")
    for name, text in MULTILINGUAL.items():
        repo.write(name, text.replace("* 2", "* 3"))
    repo.commit("Edit a body in each of four languages")
    repo.write("calculator.py", "def unfinished(:\n")
    repo.write("staged.py", "def secret(): return 42\n")
    repo.git("add", "staged.py")
    repo.write("untracked.py", "def private_data(): pass\n")
    before = repo.git("status", "--porcelain=v1", "-z").stdout
    config = AnalysisConfig.from_env(workspace=tmp_path / "workspace")
    measured = backtest.measure(repo.path, config=config)
    direct = backtest.analyze(measured, SMALL)
    assert direct["summary"]["coverage"] == {
        "functions": 7,
        "eligible": 7,
        "excluded": 0,
        "edited": 4,
        "stable": 3,
        "unknown": 0,
    }
    assert not any(
        token in backtest.canonical_json(direct)
        for token in ("unfinished", "staged.py", "untracked.py")
    )
    historical = evolution.analyze(
        repo.path, base="HEAD~2", head="HEAD", history=True, all_files=True, config=config
    )
    via_import = backtest.analyze(historical, SMALL)
    assert via_import["source"]["kind"] == "evolution"
    assert direct["windows"] == via_import["windows"]
    assert direct["summary"] == via_import["summary"]
    languages = backtest.analyze(measured, replace(SMALL, grouping="by_language"))
    assert {g["language"] for g in languages["summary"]["groups"]} == {
        "Python",
        "Java",
        "Go",
        "JavaScript",
        "TypeScript",
    }
    assert languages["summary"]["coverage"] == direct["summary"]["coverage"]
    assert repo.git("status", "--porcelain=v1", "-z").stdout == before


def test_merge_changes_are_attributed_to_parent_one_and_empty_commits_remain(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("calculator.py", SIMPLE)
    first = repo.commit("Original version")
    branch = repo.git("branch", "--show-current").stdout.decode().strip()
    repo.git("checkout", "-q", "-b", "topic")
    repo.write("calculator.py", SIMPLE.replace("* 5", "* 10"))
    second = repo.commit("Side branch change")
    repo.git("checkout", "-q", branch)
    cut = repo.commit("Empty decision commit")
    repo.git("merge", "--no-ff", "-m", "Bring the change to the mainline", "topic")
    end = repo.git("rev-parse", "HEAD").stdout.strip().decode("ascii")
    cfg = AnalysisConfig.from_env(workspace=tmp_path / "workspace")
    source = backtest.measure(repo.path, config=cfg)
    assert [r["commit_sha"] for r in source["revisions"]] == [first, cut, end]
    assert entries(backtest.analyze(source, SMALL))["recalc"]["outcome"]["state"] == "edited"
    with pytest.raises(RevisionUnavailable, match="first_parent"):
        backtest.measure(repo.path, config=cfg, base=second)


def test_scoping_includes_exact_subtrees_and_never_uses_archive_or_worktree_bytes(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write(".gitattributes", "src/** export-ignore\n")
    repo.write("src/é.py", SIMPLE)
    repo.write("src/ignore/also.py", STEADY)
    repo.write("src/libraries/node_modules/dependency/lib.js", MULTILINGUAL["app.js"])
    repo.write("src2/other.py", STEADY)
    repo.commit("Add an implementation and a dependency")
    repo.commit("No source change")
    repo.write("src/é.py", SIMPLE.replace(" * 5", " * 7"))
    repo.commit("Change a hidden implementation")
    config = AnalysisConfig.from_env(workspace=tmp_path / "workspace")
    source = backtest.measure(repo.path, config=config, include=["src"], exclude=["src/ignore"])
    assert {f["path"] for f in source["files"]} == {
        "src/é.py",
        "src/libraries/node_modules/dependency/lib.js",
    }
    assert {f["status"] for f in source["files"]} == {"complete", "excluded"}
    assert backtest.analyze(source, SMALL)["summary"]["coverage"]["edited"] == 1
    assert (
        next(f for f in source["files"] if f["path"] == "src/é.py")["content_sha256"]
        == hashlib.sha256(SIMPLE.encode()).hexdigest()
    )


def test_lost_measurement_and_size_limits_are_visible_before_reappearance(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("calculator.py", SIMPLE)
    repo.commit("Healthy version")
    repo.commit("No change")
    repo.write("calculator.py", "def missing(:\n")
    repo.commit("Invalid syntax")
    repo.write("calculator.py", SIMPLE)
    repo.commit("Restore file")
    cfg = AnalysisConfig.from_env(workspace=tmp_path / "workspace")
    source = backtest.measure(repo.path, config=cfg)
    doc = backtest.analyze(source, replace(SMALL, horizon=2))
    assert len(source["files"]) == 2
    assert doc["summary"]["file_versions"]["unavailable"] == 1
    assert entries(doc)["recalc"]["outcome"]["reason"] == "file_unavailable"
    assert "file_evidence_unavailable" in doc["reasons"]
    cfg = replace(cfg, max_source_file_size_bytes=5)
    limited = backtest.measure(repo.path, config=cfg)
    assert {f["reason"] for f in limited["files"]} == {"source_size_limit"}
    assert "empty_cohort" in backtest.analyze(limited, SMALL)["reasons"]


def test_dialect_changes_remeasure_unchanged_javascript_only_for_the_relevant_commits(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("src/label.js", "export function label(x: string): string { return x; }\n")
    repo.commit("Typed syntax with no explicit configuration")
    repo.write(".flowconfig", "[options]\n")
    repo.commit("Declare supported dialect")
    repo.remove(".flowconfig")
    repo.commit("Remove dialect support")
    cfg = AnalysisConfig.from_env(workspace=tmp_path / "workspace")
    source = backtest.measure(repo.path, config=cfg, include=["src"])
    assert [r["dialect_paths"] for r in source["revisions"]] == [[], [".flowconfig"], []]
    assert [r["changed"] for r in source["revisions"]] == [[0], [1], [0]]
    assert [f["typed_javascript"] for f in source["files"]] == [False, True]
    assert len(frames(source)[1].points) == 1 and not frames(source)[0].points
    # The compatibility parser can measure this function, while the exact
    # JavaScript body contract cannot establish a unique syntax fingerprint.
    assert source["files"][1]["rows"][0]["body_status"] == "no_unique_syntax"
    study = backtest.analyze(source, replace(SMALL, cohort="snapshot", metrics=("cc",)))
    assert study["summary"]["excluded_reasons"] == {"body_unavailable": 1}
    assert study["summary"]["coverage"]["unknown"] == 0


@pytest.mark.parametrize("algorithm", ["sha1", "sha256"])
def test_verify_every_git_object_before_using_it(tmp_path, algorithm):
    data = b"def f(): pass\n"
    oid = hashlib.new(
        algorithm, f"blob {len(data)}\0".encode() + data, usedforsecurity=False
    ).hexdigest()
    with patch("modules.backtest.history.read_blobs", return_value=[(oid, data)]):
        assert list(verified_blobs(tmp_path, {oid: len(data)}, 2)) == [(oid, data)]
    with (
        patch("modules.backtest.history.read_blobs", return_value=[(oid, data[::-1])]),
        pytest.raises(RevisionUnavailable, match="inconsistent_git_blob"),
    ):
        list(verified_blobs(tmp_path, {oid: len(data)}, 2))
    with (
        patch("modules.backtest.history.read_blobs", return_value=[]),
        pytest.raises(RevisionUnavailable, match="git_blob_unavailable"),
    ):
        list(verified_blobs(tmp_path, {oid: len(data)}, 2))
    with pytest.raises(RevisionUnavailable, match="invalid_blob_id"):
        object_sizes(tmp_path, {"not-an-id"}, 2)
