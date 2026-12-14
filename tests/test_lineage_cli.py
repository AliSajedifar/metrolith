"""Lineage command, safe publication, study views and offline reuse."""

import base64
import csv
import hashlib
import json
import re
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pytest

import pipeline
from modules import backtest, lineage
from modules.cli import lineage_command
from modules.cli.export_output import _derived
from modules.config import AnalysisConfig
from modules.lineage.table import HEADERS
from tests.lineage_support import make_study, save


def invoke(*arguments):
    args = pipeline.build_cli().parse_args(["lineage", *map(str, arguments)])
    config = AnalysisConfig.from_env(workspace=Path(args.workspace)) if args.source else None
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        result = lineage_command.handle(args, config)
    return result, stdout.getvalue(), stderr.getvalue()


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("lineage_cli")
    repo, events, cfg, doc = make_study(root)
    path = root / "study.json"
    path.write_text(lineage.canonical_json(doc), encoding="utf-8", newline="\n")
    return repo, events, cfg, doc, path


def test_replay_is_byte_identical_and_can_change_policy_without_changing_the_mapping(demo):
    *_, doc, path = demo
    args = ["--from-json", path, "--format", "json"]
    with patch("modules.lineage.measure", side_effect=AssertionError):
        assert invoke(*args) == (0, path.read_bytes().decode(), "")
        code, result, err = invoke(
            *args,
            "--cohort",
            "established",
            "--metrics",
            "cc,decisions",
            "--budgets",
            "9,40%",
            "--top-k",
            "5",
            "--count-weight",
            "25,75",
            "--seed",
            7,
            "--packing",
            "skip",
            "--follow-matching",
            "symbol",
            "--progress",
            "--timings",
        )
    assert code == 0 and "reading_seconds=" in err and "Freezing" in err
    replayed = json.loads(result)
    assert replayed["source"] == doc["source"]
    assert replayed["settings"] == {
        **doc["settings"],
        "cohort": "established",
        "metrics": ["cc", "decisions"],
        "top_k": [5, 9],
        "percentages": [40],
        "count_weights": [25, 75],
        "seed": 7,
        "packing": "skip",
        "follow_matching": "symbol",
    }
    assert replayed["windows"][0]["decision"]["eligible"] == 5
    lineage.validate_document(replayed)


def test_live_cli_protects_sources_mappings_and_git_administration(demo, tmp_path):
    repo, events, _, doc, _ = demo
    folder = tmp_path / "workspace"
    args = [
        repo,
        "--events",
        events,
        "--events-format",
        "reviewed",
        "--workspace",
        folder,
        "--repository",
        "org/store",
        "--base",
        "HEAD~6",
        "--horizon",
        2,
        "--budgets",
        "1,3,5,25%,50%,100%",
        "--format",
        "json",
    ]
    target = tmp_path / "new" / "report.json"
    code, out, err = invoke(*args, "--progress", "--timings", "--output", target)
    assert code == 0 and not out and "measurement_seconds=" in err
    assert target.read_bytes() == lineage.canonical_json(doc).encode()
    assert not folder.exists()
    for path in (events, repo / "orders.py", repo / ".git" / "HEAD"):
        before = path.read_bytes()
        assert invoke(*args, "--output", path, "--overwrite")[0] == 2
        assert path.read_bytes() == before
    assert invoke(*args, "--output", target)[0] == 2
    assert not list(target.parent.glob(".metrolith-export-*"))


def test_both_saved_history_flags_require_matching_local_objects_and_protect_input(demo, tmp_path):
    repo, events, _, doc, _ = demo
    evidence = backtest.analyze(doc["source"]["history"], backtest.Settings(lookback=1, horizon=1))
    path = save(tmp_path / "backtest.json", evidence)
    code, out, err = invoke("--from-json", path)
    assert code == 2 and not out and "matching local Git" in err
    args = [repo, "--events", events, "--workspace", tmp_path, "--format", "json"]
    for flag in ("--history-json", "--from-json"):
        result, text, _ = invoke(*args, flag, path)
        assert result == 0 and json.loads(text)["source"]["upstream"]["format"] == backtest.FORMAT
        assert invoke(*args, flag, path, "--output", path, "--overwrite")[0] == 2
    assert json.loads(path.read_bytes()) == evidence


@pytest.mark.parametrize("fmt", list(HEADERS))
def test_checked_csv_views_have_stable_keys_complete_records_and_matching_signatures(
    demo, fmt, tmp_path
):
    *_, doc, path = demo
    code, out, err = invoke("--from-json", path, "--format", fmt)
    assert code == 0 and not err
    assert out == lineage.render_csv(doc, fmt=fmt)
    reader = csv.DictReader(StringIO(out))
    assert tuple(reader.fieldnames) == HEADERS[fmt]
    rows = list(reader)
    assert rows and all(
        None not in row and row["source_sha256"] == doc["source_sha256"] for row in rows
    )
    file = tmp_path / fmt
    file.write_bytes(out.encode())
    assert _derived(file, "lineage")
    if fmt == "agreement-csv":
        assert len(rows) == 2 and all(r["precision_numerator"] == "" for r in rows)
    elif fmt in ("csv", "groups-csv"):
        assert [x["group_excess_delta"] for x in rows] == ["-3", "0"]
        assert rows[0]["pattern"] == "helper_only"
    elif fmt == "attempts-csv":
        assert len(rows) == 4 and rows[0]["helper_qualified_name"] == "discount"
    elif fmt == "members-csv":
        assert len(rows) == 9
        assert all(
            r["commit"] in r["url"] and r["url"].startswith("https://github.com/org/store/")
            for r in rows
        )
        assert next(r for r in rows if r["qualified_name"] == "shipping")["outcome"] == "edited"
    elif fmt == "sites-csv":
        assert len(rows) == 17 and sum(x["correspondence"] == "ambiguous" for x in rows) == 9
    elif fmt == "ranks-csv":
        assert len(rows) == 9 * 2 * 3 * 3
    elif fmt == "decisions-csv":
        assert len(rows) == 2 * 3 * 12 * 2
        assert all(int(x["spent"]) <= int(x["cap"]) for x in rows)
    elif fmt == "selections-csv":
        assert len(rows) == (7 + 6) * 3 * 12
        assert all(x["individual"] != "True" or x["indirect"] == "False" for x in rows)


def test_detail_filters_keep_all_members_and_original_denominators(demo):
    *_, doc, path = demo
    filtered = lineage.render_csv(doc, fmt="members-csv", function="shipping", path="orders.py")
    assert len(list(csv.DictReader(StringIO(filtered)))) == 6
    text = lineage.render_text(doc, function="shipping")
    assert "2 of 2 groups" in text and "Inline ·" not in text and "Caller quote" in text
    assert "Showing 1 of 2" in lineage.render_markdown(doc, limit=1)
    assert "No matching event groups" in lineage.render_text(doc, function="absent")
    assert invoke("--from-json", path, "--format", "json", "--function", "shipping")[0] == 2
    assert invoke("--from-json", path, "--format", "selections-csv", "--path", "orders.py")[0] == 2


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--events", "test.json"),
        ("repo",),
        ("--from-json", "x", "--head", "HEAD"),
        ("--from-json", "x", "--workspace", "root"),
        ("--from-json", "x", "--events", "m"),
        ("repo", "--events", "m", "--history-json", "x", "--base", "first"),
        ("repo", "--events", "x", "--max-steps", 0),
        ("repo", "--events", "x", "--include", "../folder"),
        ("repo", "--events", "x", "--repository", "https://not-a-slug"),
        ("repo", "--events", "x", "--limit", 0),
        ("repo", "--events", "x", "--overwrite"),
        ("repo", "--events", "x", "--horizon", 0),
        ("repo", "--events", "x", "--metrics", "past-edits"),
        ("repo", "--events", "x", "--budgets", "3,3"),
        ("repo", "--events", "x", "--budgets", "5.5%"),
        ("repo", "--events", "x", "--top-k", "10%"),
        ("repo", "--events", "x", "--count-weight", 0),
        ("repo", "--events", "x", "--count-weight", 30),
        ("repo", "--events", "x", "--seed", -4),
    ],
)
def test_bad_options_are_usage_errors_before_repository_access(args):
    with patch("modules.lineage.measure", side_effect=AssertionError):
        code, out, err = invoke(*args, "--workspace", ".") if "repo" in args else invoke(*args)
    assert code == 2 and not out and "[ERROR]" in err


def test_saved_input_and_existing_derived_file_must_both_validate(demo, tmp_path):
    *_, doc, path = demo
    options = ["--from-json", path, "--format", "json"]
    assert invoke(*options, "--output", path, "--overwrite")[0] == 2
    alias = tmp_path / "alias"
    alias.hardlink_to(path)
    assert invoke(*options, "--output", alias, "--overwrite")[0] == 2
    damaged = deepcopy(doc)
    damaged["summary"]["measured"] = -1
    bad = save(tmp_path / "forged.json", damaged)
    assert not _derived(bad, "lineage")
    for value in (damaged, {"format": "unknown"}, {"format": lineage.FORMAT, "settings": {}}):
        save(bad, value)
        assert invoke("--from-json", bad, "--format", "html")[0] == 1
    bad.write_text('{"format":"metrolith-lineage","format":"duplicate"}', encoding="utf-8")
    assert invoke("--from-json", bad)[0] == 1
    assert _derived(path, "lineage")


def test_html_and_markdown_are_source_safe_and_have_a_static_review(demo, tmp_path):
    *_, doc, _ = demo
    source = deepcopy(doc["source"])
    malicious = "=</script><img src=x onerror=alert(1)>`|"
    source["inputs"][0]["events"][0]["id"] = malicious
    checked = lineage.analyze(source)
    html = lineage.render_html(checked)
    assert "<img src=x" not in html and "innerHTML" not in html
    assert "Content-Security-Policy" in html and "default-src 'none'" in html
    assert '<details id="fallback" open' in html and "discount" in html
    assert "orders.py#L" in html and "review.js" not in html and "review.css" not in html
    for kind, body in (
        ("script", re.search(r"<script>(.*?)</script>", html, re.S)[1]),
        ("style", re.search(r"<style>(.*?)</style>", html, re.S)[1]),
    ):
        expected = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        assert f"{kind}-src 'sha256-{expected}'" in html
    rows = csv.DictReader(StringIO(lineage.render_csv(checked, fmt="attempts-csv")))
    assert next(rows)["event_id"] == "'" + malicious
    for fmt in ("html", "markdown", "text"):
        out = getattr(lineage, "render_" + fmt)(checked)
        file = tmp_path / ("view." + fmt)
        file.write_bytes(out.encode())
        assert _derived(file, "lineage")
    assert not _derived(save(tmp_path / "unrelated.json", {"format": "unrelated"}), "lineage")


def test_unavailable_git_is_a_replayable_diagnostic_with_exit_three(tmp_path):
    code, text, err = invoke(
        tmp_path, "--workspace", tmp_path, "--events", "events.json", "--format", "json"
    )
    assert code == 3 and "source not git repository" in err
    record = json.loads(text)
    assert record["status"] == "unavailable"
    path = save(tmp_path / "error.json", record)
    assert invoke("--from-json", path, "--format", "html")[0] == 3
    assert "Study unavailable" in lineage.render_html(record)
    assert len(lineage.render_csv(record).splitlines()) == 1
