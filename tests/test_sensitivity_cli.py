"""CLI routes, comparison settings, protected publication and offline replay."""

from __future__ import annotations

import csv
import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pytest

import pipeline
from modules import evolution, sensitivity
from modules.cli import sensitivity_command
from modules.cli.export_output import _derived
from modules.config import AnalysisConfig
from modules.revision_source import RevisionAnalysisFailed, RevisionUnavailable
from tests.test_evolution_contract import _document, _population, _snapshot


def invoke(*arguments):
    args = pipeline.build_cli().parse_args(["sensitivity", *map(str, arguments)])
    config = AnalysisConfig.from_env(workspace=Path(args.workspace)) if args.workspace else None
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        result = sensitivity_command.handle(args, config)
    return result, stdout.getvalue(), stderr.getvalue()


@pytest.fixture
def saved(tmp_path):
    source = _document(
        _population(_snapshot(1), [("f", 4, 3), ("g", 1, 0)]),
        _population(_snapshot(2), [("f", 3, 5), ("g", 1, 0)]),
    )
    path = tmp_path / "source.json"
    path.write_text(evolution.canonical_json(source), encoding="utf-8")
    return path


def test_replay_preserves_canonical_settings_unless_explicitly_replaced(saved, tmp_path):
    output = tmp_path / "study.json"
    with (patch("modules.sensitivity.measure_snapshot") as snapshot,
          patch("modules.cli.sensitivity_command.measure_evolution") as git,
          patch("modules.sensitivity.read_snapshot") as run):
        code, stdout, stderr = invoke(
            "--from-json", saved, "--metrics", "cc,cognitive", "--metrics", "cc-no-boolean",
            "--top-k", "5,2", "--top-k", "1", "--threshold", "cc=3", "--threshold", "cognitive=4",
            "--language", "python", "--format", "json", "--output", output, "--timings",
        )
        assert code == 0 and not stdout and "reading_seconds=" in stderr
        payload = output.read_bytes()
        doc = json.loads(payload)
        assert doc["settings"] == {
            "metrics": ["cc", "cognitive", "cc-no-boolean"], "top_k": [1, 2, 5],
            "thresholds": {"cc": 3, "cognitive": 4}, "grouping": "language", "language": "Python",
        }
        assert invoke("--from-json", output, "--format", "json") == (0, payload.decode(), "")
        code, stdout, stderr = invoke(
            "--from-json", output, "--pooled", "--metrics", "cc,cognitive",
            "--top-k", "3", "--no-thresholds", "--format", "json",
        )
        assert code == 0 and not stderr
        updated = json.loads(stdout)
        assert updated["source_sha256"] == doc["source_sha256"]
        assert updated["settings"] == sensitivity.options(top_k=[3]).as_dict()
        code, stdout, stderr = invoke(
            "--from-json", output, "--by-language", "--format", "summary-csv",
            "--threshold", "cc=5,cognitive=7",
        )
        rows = list(csv.DictReader(StringIO(stdout)))
        assert code == 0 and not stderr and len(rows) == 9
        assert rows[0]["left_threshold"] == "5" and rows[0]["group_language"] == "Python"
        assert not any(mock.called for mock in (snapshot, git, run))


@pytest.mark.parametrize("fmt", ["json", "text", "markdown", "html", "csv", "summary-csv"])
def test_exports_are_recognized_reusable_and_input_preserving(saved, tmp_path, fmt):
    original = saved.read_bytes()
    out = tmp_path / f"results-{fmt}.out"
    args = ["--from-json", saved, "--format", fmt, "--output", out]
    assert invoke(*args) == (0, "", "")
    data = out.read_bytes()
    assert data.endswith(b"\n") and b"\r\n" not in data and _derived(out, "sensitivity")
    assert not _derived(out, "evolution")
    assert invoke(*args)[0] == 2 and out.read_bytes() == data
    assert invoke(*args, "--overwrite") == (0, "", "")
    assert out.read_bytes() == data and saved.read_bytes() == original
    assert invoke("--from-json", saved, "--overwrite", "--output", saved)[0] == 2
    assert saved.read_bytes() == original


@pytest.mark.parametrize("flags", [
    (), ("--from-json", "missing", "."), ("--run", "missing", "--workspace", "irrelevant"),
    ("--run", "x", "--progress"), ("--from-json", "x", "--base", "a", "--head", "b"),
    (".", "--subject-key", "unknown"), (".", "--history"), (".", "--all-files"),
    (".", "--base", "HEAD"), (".", "--head", "HEAD"), (".", "--revision", " "),
    (".", "--base", "x", "--head", "y", "--tracked-only"),
    (".", "--base", "x", "--head", "y", "--revision", "z"),
    (".", "--max-steps", "2"), (".", "--matching", "symbol"), (".", "--overwrite"),
    (".", "--function", ""), (".", "--limit", "0"), (".", "--format", "html", "--limit", "1"),
    (".", "--format", "json", "--function", "x"), (".", "--format", "summary-csv", "--path", "x"),
    (".", "--language", "unknown"), (".", "--metrics", "cc,cc"), (".", "--top-k", "0,1"),
    (".", "--metrics", "cc,unknown"), (".", "--top-k", "1,"), (".", "--top-k", "1.5"),
    (".", "--threshold", "cc"), (".", "--threshold", "nesting=3"),
    (".", "--threshold", "cc=1,cyclomatic_complexity=2"), (".", "--threshold", "cc=-1"),
])
def test_bad_flags_are_usage_errors_before_measurement(flags):
    with patch("modules.cli.sensitivity_command._measure") as measure:
        status, out, err = invoke(*flags)
        assert status == 2 and not out and "[ERROR]" in err
        measure.assert_not_called()


@pytest.mark.parametrize("payload", [
    b"not-json", b"[]", b"{}", b'{"a":1,"a":2}', b'{"format":"metrolith-sensitivity"}',
    b'{"format":"metrolith-evolution","n":NaN}', b'{"format":"metrolith-evolution"}',
    b'{"format":"metrolith-sensitivity","settings":{"metrics":[{},[]],"top_k":[1],'
    b'"grouping":"pooled","language":null,"thresholds":{}}}',
])
def test_invalid_evidence_never_replaces_a_previous_export(payload, tmp_path):
    src, out = tmp_path / "bad.json", tmp_path / "keep.out"
    src.write_bytes(payload)
    out.write_bytes(b"previous")
    code, stdout, stderr = invoke("--from-json", src, "--output", out, "--overwrite")
    assert code == 1 and not stdout and "[ERROR]" in stderr and "Traceback" not in stderr
    assert out.read_bytes() == b"previous"


def test_replay_rejects_stale_study_even_while_changing_settings(saved):
    study = sensitivity.analyze(json.loads(saved.read_bytes()))
    study["summary"]["coverage"]["compared"] += 1
    saved.write_text(json.dumps(study), encoding="utf-8")
    code, stdout, stderr = invoke("--from-json", saved, "--metrics", "cc,nesting")
    assert code == 1 and not stdout and "reconcile" in stderr


def test_git_unavailability_and_failed_snapshot_have_distinct_codes(tmp_path):
    missing = tmp_path / "does-not-exist"
    args = [missing, "--workspace", tmp_path / "ws"]
    code, stdout, stderr = invoke(*args, "--base", "X", "--head", "Y", "--format", "json")
    assert code == 3 and not stderr and json.loads(stdout)["status"] == "unavailable"
    code, stdout, stderr = invoke(*args)
    assert code == 3 and not stdout and "source_directory_missing" in stderr
    with patch("modules.sensitivity.measure_snapshot", side_effect=RevisionUnavailable("revision_missing")):
        assert invoke(*args, "--revision", "missing")[0] == 3
    with patch("modules.sensitivity.measure_snapshot",
               side_effect=RevisionAnalysisFailed("snapshot_analysis_failed", run_directory=missing)):
        code, stdout, stderr = invoke(*args)
        assert code == 1 and not stdout and "run_status.json" in stderr
    code, stdout, stderr = invoke("--run", missing)
    assert code == 1 and not stdout and "[ERROR]" in stderr
