"""Boundary checks for large or malformed CSV, JSON Lines and JSON artifacts."""

import csv
import hashlib
import json
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from archlens_json import (
    ARTIFACT_JSON_LIMITS,
    StrictJsonError,
    loads_bytes,
    validate_json_value,
)
from validation.artifact_io.errors import ArtifactStructureError, StructuralErrorCode as Code
from validation.artifact_io.strict_csv import CellType, ColumnSpec, TableContract, iter_rows
from validation.artifact_io.strict_json import iter_json_lines


def test_nested_json_counts_keys_and_revisits_shared_values_without_following_cycles():
    limits = replace(ARTIFACT_JSON_LIMITS, max_total_items=7, max_depth=3, max_string_bytes=2)
    shared = {"k": "\u00e9"}
    value = [shared, shared]
    assert validate_json_value(value, source="input", limits=limits) is value
    for invalid, code, location in (
        ([shared, shared, 1], "json_item_count_exceeded", "$[2]"),
        ([{"k": "\ud800"}], "invalid_utf8", "$[0].k"),
        ([{"\u20ac": 1}], "json_item_too_large", "$[0].<key>"),
        ([{"k": [float("inf")]}], "json_non_standard_number", "$[0].k[0]"),
        ([{2: "x"}], "json_object_key_type_invalid", "$[0]"),
    ):
        with pytest.raises(StrictJsonError) as fault:
            validate_json_value(invalid, source="input", limits=limits)
        assert (fault.value.code, fault.value.location) == (code, location)
    shared["k"] = value
    with pytest.raises(StrictJsonError, match="json_circular_reference") as cycle:
        validate_json_value(value, source="input", limits=limits)
    assert cycle.value.location == "$[0].k"


def test_depth_preflight_ignores_escaped_quotes_and_reports_the_first_real_excess():
    limits = replace(ARTIFACT_JSON_LIMITS, max_depth=2)
    text = json.dumps({"a": ['\\"[{}]' * 150, "\\\\", "[[["]})
    assert loads_bytes(text.encode(), source="test", limits=limits) == json.loads(text)
    deep = text[:-2] + ",[]]}"
    with patch("archlens_json.json.loads", side_effect=AssertionError), pytest.raises(
        StrictJsonError, match="json_depth_exceeded"
    ) as fault:
        loads_bytes(deep.encode(), source="test", limits=limits)
    assert fault.value.location == f"character offset {deep.rindex('[')}"


def test_json_lines_preserves_unicode_and_reports_physical_line_numbers(tmp_path):
    path = tmp_path / "events.jsonl"
    event = {"message": "a\u0085b\u2028c\u2029d"}
    data = ("\r\n" + json.dumps(event, ensure_ascii=False) + '\r\n \n{"n":1}').encode()
    path.write_bytes(data)
    assert list(iter_json_lines(path, path.name, max_bytes=len(data))) == [(2, event), (4, {"n": 1})]
    with pytest.raises(ArtifactStructureError) as rows:
        list(iter_json_lines(path, path.name, max_rows=1))
    assert (rows.value.code, rows.value.error.location) == (Code.ROW_COUNT_EXCEEDED, "line 4")
    path.write_bytes(data + b'\n{"a":1,"a":2}')
    with pytest.raises(ArtifactStructureError) as duplicate:
        list(iter_json_lines(path, path.name))
    assert duplicate.value.code == Code.JSON_DUPLICATE_KEY
    assert duplicate.value.error.detail["line"] == 5


def test_csv_stream_preserves_multiline_text_and_checks_growth(tmp_path):
    path = tmp_path / "ledger.csv"
    contract = TableContract("ledger", (ColumnSpec("value"),))
    text = "a" * 8190 + "\u20ac\r\nnext\rthird\nlast"
    with path.open("w", encoding="utf-8", newline="") as out:
        csv.writer(out).writerows([["value"], [text]])
    size = path.stat().st_size
    assert list(iter_rows(path, path.name, contract, max_bytes=size)) == [{"value": text}]
    initial = path.stat()
    with path.open("ab") as out:
        out.write(b"more\n")
    with patch.object(Path, "stat", return_value=initial), pytest.raises(ArtifactStructureError) as exc:
        list(iter_rows(path, path.name, contract, max_bytes=size))
    assert exc.value.code == Code.ARTIFACT_TOO_LARGE


def test_record_limit_stops_before_a_late_decoding_error_and_closes_the_file(tmp_path):
    path = tmp_path / "ledger.csv"
    contract = TableContract("ledger", (ColumnSpec("value"),))
    data = b"value\nfirst\nsecond\n" + b"a\n" * 100_000
    path.write_bytes(data + b"\xff")
    stream = iter_rows(path, path.name, contract, max_rows=1)
    assert next(stream) == {"value": "first"}
    with pytest.raises(ArtifactStructureError) as exc:
        next(stream)
    assert exc.value.code == Code.ROW_COUNT_EXCEEDED
    with pytest.raises(ArtifactStructureError) as encoding:
        list(iter_rows(path, path.name, contract))
    assert encoding.value.code == Code.INVALID_UTF8
    assert encoding.value.error.detail["byte_offset"] == len(data)
    path.rename(tmp_path / "closed.csv")


def test_csv_rejects_bad_quoting_numbers_and_non_portable_json_cells(tmp_path):
    path = tmp_path / "cells.csv"
    cases = [
        (CellType.STRING, b'"unterminated', Code.CSV_RAGGED_ROW),
        (CellType.NUMBER, b"1e500", Code.CSV_CELL_TYPE_INVALID),
        (CellType.JSON, b'[NaN]', Code.CSV_JSON_CELL_MALFORMED),
        (CellType.JSON, b'"{""k"":1,""k"":2}"', Code.CSV_JSON_CELL_MALFORMED),
    ]
    if 0 < (limit := sys.get_int_max_str_digits()) < 100_000:
        digits = b"1" * (limit + 1)
        cases.append((CellType.INTEGER, digits, Code.CSV_CELL_TYPE_INVALID))
        with pytest.raises(StrictJsonError, match="json_malformed"):
            loads_bytes(b'{"n":' + digits + b"}", source="test", limits=ARTIFACT_JSON_LIMITS)
    for kind, raw, expected in cases:
        contract = TableContract("cells", (ColumnSpec("value", kind),))
        path.write_bytes(b"value\n" + raw + b"\n")
        with pytest.raises(ArtifactStructureError) as exc:
            list(iter_rows(path, path.name, contract))
        assert exc.value.code == expected, raw[:50]


def test_atomic_csv_failure_mid_stream_preserves_previous_file(tmp_path):
    from modules.run_artifacts import atomic_write_csv

    path = tmp_path / "rows.csv"
    path.write_bytes(b"previous\n")

    def rows():
        yield {"id": 0}
        yield {"other": True}
        pytest.fail("the writer consumed rows beyond the first invalid record")

    with pytest.raises(ValueError, match="row 2"):
        atomic_write_csv(path, ["id"], rows(), required_fields=["id"])
    assert path.read_bytes() == b"previous\n"
    assert list(tmp_path.iterdir()) == [path]


@pytest.fixture(scope="module")
def partitioned_run(tmp_path_factory):
    from modules import callable_ledger, contribution_ledger
    from modules.benchmark_runner import run_benchmark
    from modules.config import AnalysisConfig
    from modules.repository_input import RepositorySpec

    tmp_path = tmp_path_factory.mktemp("two-subjects")
    specs = []
    for key in ("z", "a"):
        root = tmp_path / key / "Shared package"
        root.mkdir(parents=True)
        (root / "app.py").write_bytes(f"def f_{key}(x):\n    return x + 1\n".encode())
        specs.append(RepositorySpec(url="", architecture_type="unknown", subject_key=key,
                                    local_path=str(root)))
    with (
        patch.object(contribution_ledger, "SINGLE_FILE_ROW_THRESHOLD", 1),
        patch.object(callable_ledger, "SINGLE_FILE_ROW_THRESHOLD", 1),
    ):
        summary = run_benchmark(
            repository_specs=[*specs, specs[0]], acquisition_mode="offline",
            config=AnalysisConfig.from_env(workspace=tmp_path, workers=2),
        )
    assert summary["repository_count"] == 2
    return Path(summary["run_directory"])


def test_local_partition_roundtrip_counts_and_checksums(tmp_path, partitioned_run):
    from modules import contribution_ledger
    from validation.artifact_io.reader import open_run

    run = shutil.copytree(partitioned_run, tmp_path / "run")
    view = open_run(run)
    assert view.succeeded, view.status
    assert [r["artifact_name_index"] for r in view.repositories] == [1, 2]
    assert {r["repository_name"] for r in view.repositories} == {"Shared package"}
    assert set(view.inventories) == {
        "file_inventory/local__Shared_package~1.json",
        "file_inventory/local__Shared_package~2.json",
    }
    assert not view.check_repository_projection()
    rows = list(view.stream_contributions())
    assert [row["subject_key"] for row in rows] == ["a", "z"]
    assert [row["subject_key"] for row in view.stream_callables()] == ["a", "z"]
    report = contribution_ledger.reconcile_run(view.repositories, rows)
    assert report["reconciled"] and set(report["per_repository"]) == {"a", "z"}
    assert contribution_ledger.join_to_inventory(rows, view.inventories, results=view.repositories) == []
    for container in (view.contribution_container, view.callable_container):
        assert [p["row_count"] for p in container["partitions"]] == [1, 1]
        assert all(p["repository_url"] is None for p in container["partitions"])

    from modules.cli.report_command import render_report

    with patch.object(view, "stream_callables", wraps=view.stream_callables) as stream:
        report_html = render_report(view)
        stream.assert_called_once_with()
    assert "Highest-value callables" in report_html
    assert "Exact value frequencies" in report_html
    assert report_html.count("Cognitive complexity by language") == 2

    descriptor = run / "contributions" / "container.json"
    data = json.loads(descriptor.read_bytes())
    first, second = data["partitions"]
    first["sha256"] = hashlib.sha256((run / first["path"]).read_bytes()).hexdigest()

    def read(parts):
        descriptor.write_text(json.dumps(dict(data, partitions=parts)), encoding="utf-8")
        return list(open_run(run).stream_contributions())

    assert read([first, second]) == rows
    for parts in (
        [first, first], [None, second], [dict(first, path="callables/00000.csv"), second],
        [dict(first, sha256="0" * 64), second], [dict(first, row_count=0), second],
        [dict(first, row_count=2), dict(second, row_count=0)],
        [dict(first, row_count=0), dict(second, row_count=2)],
    ):
        with pytest.raises(ArtifactStructureError):
            read(parts)
    descriptor.write_text(json.dumps(data), encoding="utf-8")
    (run / second["path"]).rename(tmp_path / "outside.csv")
    with pytest.raises(ArtifactStructureError) as missing:
        _ = open_run(run).has_contribution_ledger
    assert missing.value.code == Code.ARTIFACT_MISSING


def test_validation_reconciles_subjects_and_ledger_values(tmp_path, partitioned_run):
    from validation.scripts.validate_outputs import semantic_payload, validate_run

    run = shutil.copytree(partitioned_run, tmp_path / "run")
    log = run / "logs/run.jsonl"
    events = [json.loads(line) for line in log.read_bytes().splitlines() if line]

    def write_events():
        log.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in events),
                       encoding="utf-8", newline="\n")

    # U+2028 is content inside a JSON string, not a physical record separator.
    events.append(dict(events[0], message="first\u2028second"))
    write_events()
    result = validate_run(run)
    assert result["passed"], result["failures"]
    assert [row["subject_key"] for row in result["repository_durations"]] == ["a", "z"]
    payload = json.dumps(semantic_payload(run), sort_keys=True, separators=(",", ":"))
    assert result["semantic_sha256"] == hashlib.sha256(payload.encode()).hexdigest()

    for stem, column in (("contributions", "lines_of_code"), ("callables", "cognitive_complexity")):
        container = json.loads((run / stem / "container.json").read_bytes())
        part = run / container["partitions"][0]["path"]
        original = part.read_bytes()
        with part.open(encoding="utf-8", newline="") as stream:
            header, row = csv.reader(stream)
        row[header.index(column)] = "87"
        with part.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows((header, row))
        failure = validate_run(run)
        assert not failure["passed"] and column in " ".join(failure["failures"])
        part.write_bytes(original)

    for event in events:
        event.pop("subject_key", None)
    write_events()
    failure = validate_run(run)
    assert not failure["passed"] and "ambiguous" in " ".join(failure["failures"])
    assert not failure["repository_durations"]
