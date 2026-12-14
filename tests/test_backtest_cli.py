"""Backtest CLI, replay, protective publication and standalone renderers."""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import re
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pytest

import pipeline
from modules import backtest, evolution, sensitivity
from modules.backtest.render import FORMATS
from modules.backtest.table import HEADERS
from modules.cli import backtest_command
from modules.cli.export_output import _derived
from modules.config import AnalysisConfig
from modules.revision_source import RevisionUnavailable
from tests.test_backtest_contract import CUT, FIRST, NEXT, STUDY, history


def invoke(*arguments):
    args = pipeline.build_cli().parse_args(["backtest", *map(str, arguments)])
    config = AnalysisConfig.from_env(workspace=Path(args.workspace)) if args.workspace else None
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        result = backtest_command.handle(args, config)
    return result, stdout.getvalue(), stderr.getvalue()


@pytest.fixture
def saved(tmp_path):
    doc = backtest.analyze(history(FIRST, CUT, NEXT, CUT), STUDY)
    path = tmp_path / "study.json"
    path.write_text(backtest.canonical_json(doc), encoding="utf-8", newline="\n")
    return path


def test_replay_preserves_settings_and_measurements_until_explicitly_replaced(saved):
    args = ("--from-json", saved, "--format", "json")
    previous = json.loads(saved.read_bytes())
    with patch("modules.backtest.measure") as measure:
        assert invoke(*args) == (0, saved.read_bytes().decode(), "")
        code, result, err = invoke(
            *args,
            "--language",
            "python",
            "--metrics",
            "cc,past-edits",
            "--metrics",
            "cognitive",
            "--budgets",
            "3,20%",
            "--top-k",
            "1,2",
            "--count-weight",
            "75,25",
            "--packing",
            "skip",
            "--draws",
            "9",
            "--seed",
            "42",
            "--progress",
            "--timings",
            "--unit",
            "days",
            "--follow-matching",
            "symbol",
        )
        assert code == 0 and "Evaluating cutoff" in err
        assert (
            "reading_seconds=" in err
            and "evaluation_seconds=" in err
            and "measurement_seconds=" not in err
        )
        doc = json.loads(result)
        assert doc["source_sha256"] == previous["source_sha256"]
        assert doc["settings"] == {
            **previous["settings"],
            "language": "Python",
            "grouping": "language",
            "metrics": ["cc", "past-edits", "cognitive"],
            "top_k": [1, 2, 3],
            "percentages": [20],
            "count_weights": [25, 75],
            "packing": "skip",
            "seed": 42,
            "draws": 9,
            "unit": "days",
            "follow_matching": "symbol",
        }
        assert [b["count_weight"] for b in doc["budgets"]] == [100, 100, 100, 0, 25, 75, 100]
        code, result, err = invoke(
            *args, "--cohort", "snapshot", "--by-language", "--budgets", "10%"
        )
        doc = json.loads(result)
        assert code == 0 and not err
        assert doc["settings"]["metrics"] == ["cognitive", "cc", "shortest", "random"]
        assert doc["summary"]["groups"][0]["language"] == "Python"
        measure.assert_not_called()


@pytest.mark.parametrize("wrapper", [evolution, sensitivity])
def test_imports_existing_history_and_never_uses_git_for_replay(tmp_path, wrapper):
    source = history(FIRST, CUT, NEXT, CUT)
    path = tmp_path / "history.json"
    data = sensitivity.analyze(source) if wrapper == sensitivity else source
    path.write_text(wrapper.canonical_json(data), encoding="utf-8")
    with patch("subprocess.run", side_effect=AssertionError("unexpected Git call")):
        code, output, err = invoke(
            "--from-json",
            path,
            "--lookback",
            "1",
            "--horizon",
            "2",
            "--metrics",
            "cc,cognitive",
            "--top-k",
            "1",
            "--format",
            "json",
        )
    doc = json.loads(output)
    assert code == 0 and not err and doc["summary"]["coverage"]["edited"] == 1
    assert (
        doc["source"]["origin_sha256"] == backtest.analyze(source, STUDY)["source"]["origin_sha256"]
    )
    assert len(doc["budgets"]) == 1


@pytest.mark.parametrize("fmt", FORMATS)
def test_atomic_outputs_have_distinct_signatures_and_protect_input(saved, tmp_path, fmt):
    original = saved.read_bytes()
    target = tmp_path / f"results-{fmt}.out"
    args = ["--from-json", saved, "--format", fmt, "--output", target]
    assert invoke(*args) == (0, "", "")
    data = target.read_bytes()
    assert data.endswith(b"\n") and b"\r\n" not in data and _derived(target, "backtest")
    assert not _derived(target, "sensitivity") and not _derived(target, "evolution")
    assert invoke(*args)[0] == 2 and target.read_bytes() == data
    assert invoke(*args, "--overwrite") == (0, "", "")
    assert target.read_bytes() == data
    assert invoke("--from-json", saved, "--overwrite", "--output", saved)[0] == 2
    assert saved.read_bytes() == original


@pytest.mark.parametrize(
    "flags",
    [
        (),
        ("--from-json", "missing", "."),
        ("--from-json", "x", "--workspace", "irrelevant"),
        ("--from-json", "x", "--head", "abc"),
        ("--from-json", "x", "--include", "src"),
        (".", "--head", " "),
        (".", "--max-steps", "0"),
        (".", "--max-steps", "10001"),
        (".", "--include", "../lib"),
        (".", "--exclude", "/root"),
        (".", "--include", "a\\b"),
        (".", "--lookback", "0"),
        (".", "--stride", "-1"),
        (".", "--horizon", "0"),
        (".", "--overwrite"),
        (".", "--function", ""),
        (".", "--format", "html", "--limit", "3"),
        (".", "--limit", "0"),
        (".", "--format", "json", "--function", "x"),
        (".", "--format", "summary-csv", "--path", "x"),
        (".", "--format", "pairs-csv", "--path", "x"),
        (".", "--language", "unknown"),
        (".", "--metrics", "cc,cc"),
        (".", "--metrics", "cc,unknown"),
        (".", "--cohort", "snapshot", "--metrics", "cc,recency"),
        (".", "--budgets", "0%"),
        (".", "--budgets", "1.5%"),
        (".", "--budgets", "1,,2"),
        (".", "--budgets", "1,101%"),
        (".", "--top-k", "2", "--budgets", "2"),
        (".", "--cost-model", "count", "--count-weight", "20"),
        (".", "--top-k", "1", "--count-weight", "20"),
        (".", "--count-weight", "100"),
        (".", "--seed", "-1"),
        (".", "--draws", "4097"),
    ],
)
def test_invalid_flags_are_usage_errors_before_measurement(flags):
    with patch("modules.backtest.measure") as measure:
        status, out, err = invoke(*flags)
        assert status == 2 and not out and "[ERROR]" in err
        measure.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        b"broken",
        b"[]",
        b"{}",
        b'{"a":1,"a":2}',
        b'{"format":"metrolith-backtest"}',
        b'{"format":"metrolith-evolution","n":NaN}',
        b'{"format":"metrolith-evolution"}',
        b'{"format":"metrolith-sensitivity"}',
        b'{"format":"metrolith-backtest","settings":[]}',
    ],
)
def test_invalid_evidence_never_truncates_an_existing_export(payload, tmp_path):
    src, out = tmp_path / "bad.json", tmp_path / "keep.out"
    src.write_bytes(payload)
    out.write_bytes(b"previous")
    code, stdout, stderr = invoke("--from-json", src, "--output", out, "--overwrite")
    assert code == 1 and not stdout and "[ERROR]" in stderr and "Traceback" not in stderr
    assert out.read_bytes() == b"previous"


def test_overwrite_in_a_source_tree_requires_reconciled_backtest_json(saved):
    from modules.cli.export_output import ExportOutputError, admit

    original = saved.read_bytes()
    doc = json.loads(original)
    doc["windows"][0]["decision_sha256"] = "b" * 64
    for candidate in ({"format": "metrolith-backtest"}, doc):
        stored = json.dumps(candidate).encode()
        saved.write_bytes(stored)
        assert not _derived(saved, "backtest")
        with pytest.raises(ExportOutputError):
            admit(saved, sources=[saved.parent], overwrite=True, kind="backtest")
        assert saved.read_bytes() == stored
    saved.write_bytes(original)
    assert _derived(saved, "backtest")
    assert admit(saved, sources=[saved.parent], overwrite=True, kind="backtest") is not None


def test_replay_checks_original_before_replacing_study_settings(saved):
    doc = json.loads(saved.read_bytes())
    doc["windows"][0]["results"][0]["policies"]["cc"]["hits_low"] = 100
    saved.write_text(json.dumps(doc), encoding="utf-8")
    code, out, err = invoke("--from-json", saved, "--metrics", "random")
    assert code == 1 and not out and "reconcile" in err


def test_unavailable_history_is_replayable_and_exit_status_is_preserved(saved):
    with patch("modules.backtest.measure", side_effect=RevisionUnavailable("missing_revision")):
        code, out, err = invoke(".", "--format", "json")
    assert code == 3 and "missing revision" in err
    saved.write_text(out, encoding="utf-8")
    assert invoke("--from-json", saved, "--format", "json") == (code, out, err)
    doc = json.loads(out)
    assert not doc["windows"] and doc["summary"] is None
    assert backtest.render_csv(doc, fmt="summary-csv").splitlines() == [
        ",".join(HEADERS["summary-csv"])
    ]
    assert "missing revision" in backtest.render_text(doc)
    assert "missing revision" in backtest.render_html(doc)
    with patch("modules.backtest.measure", side_effect=OSError("read error")):
        code, out, err = invoke(".")
        assert code == 1 and not out and "read error" in err


def test_insufficient_range_can_be_rewindowed_from_cli(saved):
    code, out, err = invoke("--from-json", saved, "--lookback", "20", "--format", "json")
    assert code == 3 and "insufficient history" in err
    saved.write_text(out, encoding="utf-8")
    code, out, err = invoke(
        "--from-json", saved, "--lookback", "1", "--horizon", "1", "--format", "json"
    )
    assert code == 0 and not err and json.loads(out)["summary"]["cutoffs"] == 2


def csv_rows(doc, fmt, **kwargs):
    reader = csv.DictReader(StringIO(backtest.render_csv(doc, fmt=fmt, **kwargs)))
    assert tuple(reader.fieldnames) == HEADERS[fmt]
    return list(reader)


def test_csv_reconstructs_budget_results_and_detail_filters_do_not_rerank():
    fresh = ("new", 1, 1, 345, 3)
    doc = backtest.analyze(history(FIRST, [*CUT, fresh], NEXT, CUT), STUDY)
    entries = csv_rows(doc, "observations-csv")
    long = csv_rows(doc, "csv")
    means = csv_rows(doc, "summary-csv")
    pairs = csv_rows(doc, "pairs-csv")
    assert len(entries) == 4 and len(long) == 3 * len(STUDY.metrics) * len(STUDY.budgets) + 1
    assert entries[-1]["eligible"] == "0" and not entries[-1]["outcome"]
    assert long[-1]["qualified_name"] == "new" and not long[-1]["budget"]
    assert len(means) == 2 * len(STUDY.metrics) * len(STUDY.budgets)
    assert len(pairs) == 2 * 21 * len(STUDY.budgets)
    assert pairs[0]["verdict"] == "left" and pairs[-1]["scope"] == "mean"
    assert csv_rows(doc, "csv", function="a", path="app.py") == [
        r for r in long if r["qualified_name"] == "a"
    ]
    assert not csv_rows(doc, "observations-csv", path="other.py")
    for row in means:
        if row["scope"] != "window":
            continue
        selected = [
            r for r in long if r["policy"] == row["policy"] and r["budget"] == row["budget"]
        ]
        expected = sum(
            int(r["numerator"]) / int(r["denominator"])
            for r in selected
            if r["outcome"] == "edited"
        )
        assert float(row["hits_low"]) == pytest.approx(expected, abs=1e-8)
    with pytest.raises(ValueError):
        backtest.render_csv(doc, fmt="pairs-csv", path="app.py")
    with pytest.raises(ValueError):
        backtest.render_csv(doc, fmt="unknown")


def test_offline_review_escapes_names_preserves_original_probabilities_and_authenticates_assets():
    dangerous = "=calc</script><script>alert(7)</script>"
    raw = [(dangerous, 1, 2, 1, 1), *CUT[1:]]
    doc = backtest.analyze(history(raw, raw, raw, raw), STUDY)
    report = backtest.render_html(doc, function=dangerous)
    assert dangerous not in report and "<script>alert(7)" not in report
    assert "Content-Security-Policy" in report and "default-src 'none'" in report
    for tag in ("style", "script"):
        asset = re.search(rf"<{tag}>(.*?)</{tag}>", report, re.S)[1]
        assert (
            "sha256-" + base64.b64encode(hashlib.sha256(asset.encode()).digest()).decode() in report
        )
    data = json.loads(
        re.search(r'<script id="evidence" type="application/json">(.*?)</script>', report, re.S)[1]
    )
    window = data["windows"][0]
    assert data["filtered"] and window["coverage"]["eligible"] == 3 and len(window["rows"]) == 1
    assert window["rows"][0]["name"] == dangerous
    for j, r in enumerate(window["results"]):
        policy = r["policies"]["cc"]
        complete = doc["windows"][0]["results"][j]["policies"]["cc"]
        assert policy["hits_low"] == complete["hits_low"]
        assert len(policy["counts"]) == 1
    assert csv_rows(doc, "observations-csv", function=dangerous)[0]["qualified_name"].startswith(
        "'="
    )
    assert "No matching function observations." in backtest.render_markdown(doc, path="missing.py")
