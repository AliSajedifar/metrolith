"""Exercise the actual Git, Run, CLI, export and standalone reader boundaries."""

import csv
import json
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pytest

import pipeline
from examples.evolution_demo import create_history
from modules.cli import evolution_command
from modules.config import AnalysisConfig
from modules.evolution import (
    EvolutionInvariantError,
    canonical_json,
    render_markdown,
    render_text,
    validate_document,
)
from modules.revision_source import RevisionUnavailable, first_parent_revisions, resolve_revision_pair
from modules.standalone_contracts import validate_standalone_document
from tests.test_changed_code import SyntheticRepository


def _call(*arguments):
    parser = pipeline.build_cli()
    args = parser.parse_args(["evolution", *map(str, arguments)])
    output, errors = StringIO(), StringIO()
    config = None if args.from_json else AnalysisConfig.from_env(workspace=Path(args.workspace))
    with redirect_stdout(output), redirect_stderr(errors):
        code = evolution_command.handle(args, config)
    return code, output.getvalue(), errors.getvalue()


MULTILINGUAL = {
    "Bill.java": (
        "class Bill {\n"
        "  int before(int x) { return x * 2; }\n"
        "  int before(String x) { return x.length(); }\n}\n"
    ),
    "app.js": "const before = x => x * 2;\n",
    "net.go": "package net\nfunc before(x int) int { return x * 2 }\n",
    "types.ts": "function before(x: number) { return x * 2; }\n",
}
STEADY = "def steady(x):\n    return x * 10\n"
SIMPLE = "def recalc(x):\n    return x * 5\n"
ESTIMATE = "def estimate(x):\n    if x:\n        return x * 3\n    return 0\n"


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    root = tmp_path_factory.mktemp("evolution")
    repo = SyntheticRepository(root)
    repo.write("stats.py", SIMPLE.replace("return x * 5", "if x: return x * 5\n    return 0")
               + "def estimate(x):\n    return x * 3\n" + STEADY)
    repo.write("stable.py", STEADY)
    for path, text in MULTILINGUAL.items():
        repo.write(path, text)
    sequence = [repo.commit("Initial measurements")]
    repo.write("stats.py", SIMPLE + ESTIMATE + STEADY)
    repo.remove("stable.py")
    repo.write("relocated.py", STEADY)
    for path, text in MULTILINGUAL.items():
        repo.write(path, text.replace("before", "after"))
    sequence.append(repo.commit("Offset one new decision and rename several declarations"))
    repo.write("notes.md", "No functions here.\n")
    sequence.append(repo.commit("Documentation only"))
    repo.write("stats.py", SIMPLE + STEADY)
    forecast = ESTIMATE.replace("estimate", "calculate")
    repo.write("forecast.py", forecast)
    sequence.append(repo.commit("Move and rename estimate"))
    repo.write("forecast.py", forecast.replace("if x:", "if x and x > 2:"))
    sequence.append(repo.commit("Temporarily add a Boolean operator"))
    repo.write("forecast.py", forecast)
    sequence.append(repo.commit("Revert the extra condition"))
    # Neither the working file, a staged file nor an untracked file supplies input.
    repo.write("forecast.py", "def broken(:\n")
    repo.write("staged.py", "raise RuntimeError('not an input')\n")
    repo.git("add", "staged.py")
    repo.write("untracked.py", "def private_data(): pass\n")
    before = repo.git("status", "--porcelain=v1", "-z").stdout
    workspace = root / "runs"
    code, stdout, stderr = _call(
        repo.path, "--base", "HEAD~5", "--head", "HEAD", "--history",
        "--max-steps", 5, "--matching", "similar", "--format", "json",
        "--workspace", workspace, "--timings", "--progress",
    )
    assert code == 0, (stdout[:1000], stderr)
    doc = json.loads(stdout)
    assert stdout == canonical_json(doc)
    assert "measurement_and_matching_seconds=" in stderr
    assert [s.split()[-1] for s in stderr.splitlines() if "Measuring " in s] == sequence
    assert repo.git("status", "--porcelain=v1", "-z").stdout == before
    assert repo.git("rev-parse", "HEAD").stdout.decode().strip() == sequence[-1]
    assert (repo.path / "forecast.py").read_text() == "def broken(:\n"
    assert [r["commit_sha"] for r in doc["revisions"]] == sequence
    manifests = list(workspace.glob("metrolith-output/runs/*/run_manifest.json"))
    assert len(manifests) == len(sequence)
    assert {json.loads(m.read_text(encoding="utf-8"))["command_line_arguments"][-1]
            for m in manifests} == set(sequence)
    assert all(value not in stdout for value in ("staged.py", "private_data", str(root), "timings"))
    return doc


def test_real_history_has_one_snapshot_per_commit_and_one_trajectory_across_a_move(history):
    validate_standalone_document(history)
    assert history["status"] == "complete"
    assert history["summary"]["revision_count"] == 6 and history["summary"]["step_count"] == 5
    assert history["summary"]["increases"] == history["summary"]["decreases"] == 2
    assert history["summary"]["renamed"] == 6
    assert history["git"]["uncommitted_content_excluded"] is True
    initial, notes, move, growth, revert = history["steps"]
    assert notes["files"][0]["head"]["status"] == "excluded"
    assert not notes["matches"] and not notes["unresolved"]
    bases = {(m["head"]["language"], m["basis"]) for m in initial["matches"]}
    assert {("Python", "symbol"), ("Python", "exact_file_rename"), ("Java", "exact_body"),
            ("Go", "exact_body"), ("JavaScript", "exact_body"), ("TypeScript", "exact_body")} == bases
    java = [p for p in initial["matches"] if p["base"]["language"] == "Java"]
    assert {p["head"]["signature_discriminator"] for p in java} == {"(int)", "(String)"}
    track, = [t for t in history["trajectories"] if t["points"][-1]["qualified_name"] == "calculate"]
    assert [reference["step"] for reference in track["links"]] == [0, 2, 3, 4]
    assert [p["cyclomatic_complexity"] for p in track["points"]] == [1, 2, 2, 2, 3, 2]
    assert track["peak"] == {"cyclomatic_complexity": 3, "cognitive_complexity": 2}
    assert track["net_delta"] == {"cyclomatic_complexity": 1, "cognitive_complexity": 1}
    pair, = [m for m in move["matches"] if "moved" in m["changes"]]
    assert pair["basis"] == "exact_body" and pair["changes"] == ["moved", "renamed"]
    assert pair["base"]["callable_row_id"] != pair["head"]["callable_row_id"]
    assert growth["matches"][0]["delta"]["boolean_operator_count"] == 1
    assert revert["matches"][0]["delta"]["boolean_operator_count"] == -1


def test_cancellation_residuals_and_missing_populations_are_not_zero_imputed(history):
    first, _, move, growth, _ = history["steps"]
    stats, = [f for f in first["files"] if f["base"]["path"] == "stats.py"]
    assert stats["base"]["cyclomatic_complexity"] == stats["head"]["cyclomatic_complexity"] == {
        "total": 4, "max": 2, "median": 1,
    }
    assert stats["increase_with_nonrising_total"] is stats["increase_with_nonrising_max"] is True
    assert stats["persistence_bounds"]["minimum_increases"] == 0
    assert stats["cyclomatic_accounting"] == {
        "within_file_pairs": 3, "increases": 1, "decreases": 1,
        "increase_sum": 1, "decrease_magnitude": 1, "base_residual": 0, "head_residual": 0,
    }
    origin, destination = move["files"]
    assert origin["cyclomatic_accounting"]["base_residual"] == 2
    assert origin["bounds_unavailable_reason"] == "different_population_sizes"
    assert origin["persistence_bounds"] is None
    assert destination["comparison_unavailable_reason"] == "base_absent"
    assert destination["delta"] is destination["base"] is destination["cyclomatic_accounting"] is None
    assert growth["files"][0]["persistence_bounds"]["minimum_increases"] == 1
    for step in history["steps"]:
        for file in step["files"]:
            accounting = file["cyclomatic_accounting"]
            if accounting:
                assert file["delta"]["cyclomatic_complexity"]["total"] == (
                    accounting["increase_sum"] - accounting["decrease_magnitude"]
                    + accounting["head_residual"] - accounting["base_residual"]
                )


def test_review_filters_follow_a_track_without_changing_full_evidence(history):
    original = deepcopy(history)
    text = render_text(history, function="estimate", path="stats.py")
    assert "forecast.py / calculate" in text and "peak 3/2" in text
    assert "Bill.java" not in text and "recalc" not in text
    assert "stable.py" in render_text(history)
    assert "stats.py / steady" not in render_text(history)
    assert "stats.py / steady" in render_text(history, show_unchanged=True)
    assert "No callable observations" in render_markdown(history, function="not_in_this_repo")
    assert "Bill.after(int)" in render_markdown(history, function="Bill.before(int)")
    assert "README.md" not in render_text(history, path="notes.md")
    assert "outside_metric_scope" in render_text(history, path="notes.md")
    assert "--all-files" in render_text(history, function="absent")
    assert original == history


@pytest.mark.parametrize("route,invalid", [
    (("matching_contract_version",), "0.9.9"),
    (("git", "uncommitted_content_excluded"), False),
    (("git", "ancestry"), "not_ancestor"),
    (("request", "scope"), "unrecognized"),
    (("request", "scope"), "all"),
    (("revisions", 2, "analysis_scope_hash"), "bogus"),
    (("revisions", 2, "tree_sha"), None),
    (("summary", "matched_pairs"), -1),
    (("summary", "masked_by_total"), True),
    (("revisions", 0, "commit_sha"), "a" * 40),
    (("steps", 0, "matches", 0, "basis"), "similar_body"),
    (("steps", 0, "matches", 0, "base", "ordinal"), 1),
    (("steps", 0, "matches", 0, "head", "metrics", "cyclomatic_complexity"), True),
    (("steps", 0, "matches", 0, "delta", "cognitive_complexity"), 42),
    (("steps", 0, "files", 0, "cyclomatic_accounting", "within_file_pairs"), 400),
    (("steps", 3, "files", 0, "persistence_bounds", "minimum_increases"), 0),
    (("steps", 4, "summary", "decreases"), 0),
    (("trajectories", 0, "links", 0, "match"), 8888),
    (("trajectories", 0, "points", 0, "revision"), True),
])
def test_standalone_replay_rejects_tampering(history, route, invalid):
    data = deepcopy(history)
    parent = data
    for key in route[:-1]:
        parent = parent[key]
    parent[route[-1]] = invalid
    with pytest.raises(EvolutionInvariantError):
        validate_document(data)


def test_saved_json_can_be_reviewed_offline_and_cannot_overwrite_its_input(history, tmp_path):
    file, report = tmp_path / "pairs.json", tmp_path / "review.md"
    original = canonical_json(history)
    file.write_text(original, encoding="utf-8")
    args = ["--from-json", file, "--format", "markdown", "--function", "calculate"]
    with patch.object(evolution_command, "analyze", side_effect=AssertionError("unexpected analysis")):
        code, stdout, stderr = _call(*args, "--output", report)
        assert (code, stdout, stderr) == (0, "", "")
        assert report.read_text(encoding="utf-8") == render_markdown(history, function="calculate")
        assert _call(*args, "--output", report)[0] == 2
        assert _call(*args, "--output", report, "--overwrite")[0] == 0
        assert _call(*args, "--output", file, "--overwrite")[0] == 2
        assert file.read_text(encoding="utf-8") == original
        assert _call("--from-json", file, "--format", "json")[1] == original
        # An oversized export must not leave evidence that replay cannot read.
        small = replace(evolution_command.EVIDENCE_JSON_LIMITS, max_bytes=1024)
        refused = tmp_path / "oversized.json"
        with patch("modules.evolution.render.EVIDENCE_JSON_LIMITS", small):
            code, out, error = _call("--from-json", file, "--format", "json", "--output", refused)
        assert code == 1 and not out and "artifact_too_large" in error and not refused.exists()
        assert _call("--from-json", file, "--history")[0] == 2
        assert _call("--from-json", file, "--all-files")[0] == 2
        assert _call("--from-json", file, "--function", "calculate", "--format", "json")[0] == 2
        assert _call("--from-json", file, "--show-unchanged", "--format", "csv")[0] == 2
        file.write_text('{"format":"metrolith-evolution","format":"forged"}', encoding="utf-8")
        code, stdout, stderr = _call(*args)
        assert code == 1 and not stdout and "Cannot read" in stderr


def test_first_parent_merges_and_history_limit_never_substitute_a_range(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("a.py", STEADY)
    base = repo.commit("root")
    branch = repo.git("branch", "--show-current").stdout.strip().decode()
    repo.git("checkout", "-q", "-b", "side")
    repo.write("side.py", SIMPLE)
    second_parent = repo.commit("side")
    repo.git("checkout", "-q", branch)
    repo.write("first.py", SIMPLE)
    first_parent = repo.commit("main")
    repo.git("merge", "--no-ff", "-m", "merge", "side")
    pair = resolve_revision_pair(repo.path, base, "HEAD")
    assert [r.sha for r in first_parent_revisions(pair, max_steps=2)] == [
        base, first_parent, pair.head.sha,
    ]
    with pytest.raises(RevisionUnavailable, match="base_not_on_first_parent_chain"):
        first_parent_revisions(resolve_revision_pair(repo.path, second_parent, "HEAD"), max_steps=3)
    same = resolve_revision_pair(repo.path, "HEAD", pair.head.sha)
    assert first_parent_revisions(same, max_steps=1) == (same.base,)
    args = [repo.path, "--workspace", tmp_path / "ws", "--head", "HEAD", "--format", "json"]
    with patch("modules.evolution.analysis.analyze_evolution_revisions") as measure:
        for start, expected in ((base, "history_limit_exceeded"), ("absent", "base_revision_unavailable")):
            code, out, _ = _call(*args, "--base", start, "--history", "--max-steps", 1)
            doc = json.loads(out)
            validate_document(doc)
            assert code == 3 and doc["status"] == "unavailable" and doc["reasons"] == [expected]
            assert doc["summary"] is None and not doc["steps"]
        for bad in (["--max-steps", 2], ["--history", "--max-steps", 0], ["--overwrite"],
                    ["--function", "x"], ["--path", "a.py"], ["--show-unchanged"]):
            assert _call(*args, "--base", base, *bad)[0] == 2
        assert _call(*args)[0] == 2
        assert _call(*args, "--base", base, "--output", repo.path / "a.py", "--overwrite")[0] == 2
        assert _call(*args, "--base", base, "--output", repo.path / ".git" / "new.json")[0] == 2
        measure.assert_not_called()


def test_shallow_history_missing_base_is_explicit(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("a.py", SIMPLE)
    base = repo.commit("base")
    repo.write("a.py", STEADY)
    repo.commit("head")
    shallow = tmp_path / "short"
    subprocess.run(["git", "clone", "-q", "--depth", "1", repo.path.as_uri(), str(shallow)], check=True)
    code, out, _ = _call(shallow, "--workspace", tmp_path / "ws", "--history", "--base", base,
                         "--head", "HEAD", "--format", "json")
    assert code == 3
    assert json.loads(out)["reasons"] == ["base_revision_missing_in_shallow_clone"]


def test_direct_comparison_in_a_bare_clone_preserves_partial_coverage(tmp_path):
    repo = SyntheticRepository(tmp_path)
    sample = (
        "def compute(values):\n"
        "    if values is None:\n        return -1\n"
        "    total = 0\n"
        "    for x in values:\n"
        "        if x > 0 and x % 2 == 0:\n            total += x * 2\n"
        "    return total\n"
    )
    repo.write("process.py", sample)
    repo.write("broken.py", SIMPLE)
    repo.write("multiple.py", "def f(): return 1\ndef f(): return 2\n")
    base = repo.commit("before")
    repo.write("process.py", sample.replace("compute", "sum_even").replace("x * 2", "x * 3"))
    repo.write("broken.py", "def foo(:\n")
    repo.write("multiple.py", "def f(): return 3\n")
    head = repo.commit("rename, edit, and fail to parse a separate path")
    bare = tmp_path / "objects.git"
    subprocess.run(["git", "clone", "-q", "--bare", "--no-hardlinks", str(repo.path), str(bare)], check=True)
    code, stdout, errors = _call(
        bare, "--base", base, "--head", head, "--workspace", tmp_path / "workspace",
        "--matching", "similar", "--format", "json",
    )
    assert code == 0, (stdout[:1000], errors)
    doc = json.loads(stdout)
    validate_standalone_document(doc)
    assert doc["request"]["mode"] == "direct" and doc["status"] == "partial"
    assert doc["summary"]["base_ambiguous"] == 2 and doc["summary"]["head_ambiguous"] == 1
    assert doc["summary"]["base_unavailable"] == 1
    link, = doc["steps"][0]["matches"]
    assert link["basis"] == "similar_body" and link["similarity_bps"] >= 7500
    assert link["head"]["name"] == "sum_even"
    assert "head_file_evidence_unavailable" in doc["reasons"]
    assert not (bare / "index").exists()


def test_missing_commit_and_runtime_failure_have_separate_codes_and_outputs(tmp_path):
    args = [tmp_path, "--base", "a", "--head", "b", "--workspace", tmp_path / "ws", "--format", "json"]
    code, stdout, _ = _call(*args)
    assert code == 3 and json.loads(stdout)["reasons"] == ["source_not_git_repository"]
    from modules.revision_source import RevisionAnalysisFailed
    with patch.object(evolution_command, "analyze", side_effect=RevisionAnalysisFailed("head_revision_mismatch")):
        code, stdout, _ = _call(*args)
        assert code == 1 and json.loads(stdout)["reasons"] == ["head_revision_mismatch"]


def test_failed_measurement_identifies_local_run_only_on_progress_stderr(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("fees.py", SIMPLE)
    sha = repo.commit("Source")
    args = [repo.path, "--base", sha, "--head", sha, "--workspace", tmp_path / "ws", "--format", "json"]
    directory = tmp_path / "private-failed-run"
    summary = {"status": "failed", "run_directory": str(directory)}
    with patch("modules.benchmark_runner.run_benchmark", return_value=summary):
        code, stdout, stderr = _call(*args, "--progress")
        quiet_code, quiet, silent = _call(*args)
    assert code == quiet_code == 1
    assert quiet == stdout and directory.name not in stdout and directory.name not in silent
    assert directory.name in stderr and "run_status.json" in stderr
    assert json.loads(stdout)["reasons"] == ["base_analysis_failed"]


@pytest.mark.parametrize("first", [
    subprocess.TimeoutExpired(["git", "--version"], 10),
    OSError("Temporary process failure"),
    subprocess.CompletedProcess(["git", "--version"], 0, stdout="  "),
])
def test_transient_git_version_failure_retries_only_the_version_probe(first):
    from modules.preflight import _git_check

    command = ["git", "--version"]
    success = subprocess.CompletedProcess(command, 0, stdout="git version 2.45.0\n")
    with patch("modules.preflight.subprocess.run", side_effect=[first, success]) as run:
        check = _git_check(required=True, required_by=("offline",))
        assert not check.refuses and check.evidence == "git version 2.45.0"
        assert [c.args for c in run.call_args_list] == [(command,), (command,)]
        assert [c.kwargs["timeout"] for c in run.call_args_list] == [10, 30]


def test_missing_or_persistently_unavailable_git_never_fabricates_metadata():
    from modules.preflight import _git_check

    with patch("modules.preflight.subprocess.run", side_effect=FileNotFoundError) as run:
        assert _git_check(required=True, required_by=("offline",)).refuses and run.call_count == 1
    with patch("modules.preflight.subprocess.run", side_effect=OSError) as run:
        assert _git_check(required=True, required_by=("offline",)).refuses and run.call_count == 2


@pytest.mark.parametrize("permanent", [False, True])
def test_git_version_preflight_supplies_manifest_or_refuses_before_measurement(tmp_path, permanent):
    repo = SyntheticRepository(tmp_path)
    repo.write("fees.py", SIMPLE)
    sha = repo.commit("Source")
    workspace = tmp_path / "workspace"
    actual_run = subprocess.run
    probes = []

    def run(command, *args, **kwargs):
        if command == ["git", "--version"]:
            probes.append(kwargs["timeout"])
            if permanent or len(probes) == 1:
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])
            return subprocess.CompletedProcess(command, 0, stdout="git version 2.45.0\n")
        return actual_run(command, *args, **kwargs)

    with patch("modules.preflight.subprocess.run", new=run):
        code, stdout, stderr = _call(
            repo.path, "--base", sha, "--head", sha, "--workspace", workspace,
            "--format", "json", "--progress",
        )
    doc = json.loads(stdout)
    assert probes == [10, 30]
    manifests = list(workspace.glob("metrolith-output/runs/*/run_manifest.json"))
    if permanent:
        assert code == 1 and not manifests
        assert doc["reasons"] == ["git_version_unavailable"] and "git_version_unavailable" in stderr
    else:
        assert code == 0 and doc["status"] == "complete", (doc["reasons"], stderr)
        path, = manifests
        manifest = json.loads(path.read_bytes())
        assert manifest["git_version"] == manifest["benchmark_environment"]["git_version"] == "git version 2.45.0"


@pytest.mark.parametrize("kind", ["json", "text", "markdown", "html", "csv"])
def test_own_derived_reports_can_be_replaced_without_relaxing_source_protection(tmp_path, history, kind):
    from modules.cli.export_output import ExportOutputError, admit

    original = tmp_path / "input.json"
    original.write_text(canonical_json(history), encoding="utf-8")
    result = tmp_path / "any.out"
    code, _, _ = _call("--from-json", original, "--format", kind, "--output", result)
    assert code == 0
    admit(result, sources=[tmp_path], kind="evolution", overwrite=True)
    source = tmp_path / "source.py"
    source.write_bytes(result.read_bytes())
    with pytest.raises(ExportOutputError):
        admit(source, sources=[tmp_path], kind="evolution", overwrite=True)
    result.write_text("# Metrolith function evolution\n\nJust project notes.\n", encoding="utf-8")
    with pytest.raises(ExportOutputError):
        admit(result, sources=[tmp_path], kind="evolution", overwrite=True)


def test_six_commit_guide_preserves_stable_measurements_in_all_files_scope(tmp_path, monkeypatch):
    repo = tmp_path / "demo-shop"
    create_history(repo)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    original = git("rev-parse", "HEAD")
    with pytest.raises(FileExistsError):
        create_history(repo)
    assert git("rev-list", "--count", "HEAD") == "6"
    # Git replacements are local aliases, not part of the committed history.
    # Preserve the caller's replacement and never read its alternate bytes.
    git("replace", "HEAD", "HEAD~1")
    with monkeypatch.context() as environment:
        environment.setenv("GIT_DIR", str(tmp_path / "unrelated" / ".git"))
        environment.setenv("GIT_WORK_TREE", str(tmp_path / "unrelated"))
        code, stdout, stderr = _call(
            repo, "--base", "HEAD~5", "--head", "HEAD", "--history", "--all-files",
            "--workspace", tmp_path / "output", "--format", "json",
        )
    assert code == 0, (stdout[:1000], stderr)
    assert git("replace", "-l") == original
    doc = json.loads(stdout)
    validate_standalone_document(doc)
    assert doc["request"]["scope"] == "all"
    assert doc["summary"]["changed_files"] == doc["summary"]["unchanged_files"] == 7
    assert doc["summary"]["matched_pairs"] == 28
    assert doc["summary"]["increases"] == doc["summary"]["decreases"] == 2
    assert doc["summary"]["base_ambiguous"] == doc["summary"]["head_ambiguous"] == 2
    assert doc["revisions"][-1]["commit_sha"] == original
    labels = {t["points"][0]["qualified_name"]: t for t in doc["trajectories"]}
    assert [p["cyclomatic_complexity"] for p in labels["apply_discount"]["points"]] == [3] * 6
    assert [p["cyclomatic_complexity"] for p in labels["estimate_fee"]["points"]] == [1, 2, 2, 2, 5, 2]
    restored = doc["steps"][-1]["matches"][0]
    assert restored["head"]["name"] == "handling_fee" and restored["delta"]["cyclomatic_complexity"] == -3
    doc["request"]["scope"] = "changed"
    with pytest.raises(EvolutionInvariantError, match="Unexpected unchanged file"):
        validate_document(doc)


def test_csv_replay_follows_an_old_name_and_deduplicates_shared_revisions(history, tmp_path):
    file = tmp_path / "history.json"
    file.write_text(canonical_json(history), encoding="utf-8")
    args = ["--from-json", file, "--format", "csv"]
    code, stdout, stderr = _call(*args, "--function", "estimate", "--path", "stats.py")
    assert code == 0 and not stderr
    points = list(csv.DictReader(StringIO(stdout)))
    assert len({r["track_id"] for r in points}) == 1
    assert [r["commit_sha"] for r in points] == [r["commit_sha"] for r in history["revisions"]]
    assert [r["observation_status"] for r in points] == [
        "initial", "paired", "untouched", "paired", "paired", "paired",
    ]
    assert [r["delta_cyclomatic_complexity"] for r in points] == ["", "1", "", "0", "1", "-1"]
    assert points[3]["basis"] == "exact_body" and points[3]["changes"] == "moved|renamed"
    assert points[-1]["qualified_name"] == "calculate"
    assert len(_call(*args, "--function", "not_found")[1].splitlines()) == 1
