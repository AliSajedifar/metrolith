"""Exact declaration inputs, distinct adapters and coverage-preserving failures."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from examples import lineage_replication
from modules.lineage.events import check_repository, parse_events, validate_imports
from tests.lineage_support import CHILD, PARENT, exported, mapping, relation


def test_packaged_texar_example_and_schema_agree_with_runtime():
    root = Path(__file__).resolve().parents[1] / "examples"
    schema = json.loads((root / "lineage-events.schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    raw = (root / "lineage-texar.json").read_bytes()
    validator.validate(json.loads(raw))
    validator.validate(mapping(relation(), {**relation(action="inline"), "id": "second"}))
    assert not validator.is_valid(mapping({**relation(), "parent": "HEAD~1"}))
    assert parse_events(raw, set())["events"][0]["helper"]["qualified_name"] == "get_class"


def test_detector_records_named_evidence_and_explicit_empty_commit_coverage():
    data = exported(relation())
    data["commits"][0]["refactorings"][0]["id"] = "record-42"
    data["commits"].append({"sha1": PARENT, "refactorings": []})
    result = parse_events(json.dumps(data).encode(), {PARENT, CHILD})
    assert result["reported_children"] == [PARENT, CHILD]
    assert result["events"][0]["id"] == "record-42"


def test_replication_freezes_anchors_and_checks_raw_benchmark_before_writing(tmp_path):
    cases = lineage_replication.cases()
    assert len({c["child"] for c in cases}) == len(cases) == 27
    assert {c["repository"] for c in cases} == set(lineage_replication.PROJECTS)
    assert sum(bool(c["follow_to"]) for c in cases) == 11
    for row in cases:
        assert all(
            len(value) == 40 and int(value, 16)
            for key, value in row.items()
            if key != "repository" and value
        )
    labels = tmp_path / "labels.json"
    labels.write_bytes(b"[]")
    target = tmp_path / "no-partial-study"
    with pytest.raises(ValueError, match="pinned"):
        lineage_replication.reproduce(target, mirrors=tmp_path, labels=labels)
    assert not target.exists()
    with pytest.raises(ValueError, match="both mirrors and benchmark"):
        lineage_replication.reproduce(target, labels=labels)


def parse(data, **kwargs):
    return parse_events(json.dumps(data).encode(), {CHILD}, **kwargs)


def test_reviewed_defaults_byte_digest_and_utf8_names():
    event = relation()
    event["caller_after"]["qualified_name"] = "Example.café"
    data = mapping(event)
    raw = json.dumps(data, ensure_ascii=False).encode()
    a = parse_events(raw, {CHILD})
    b = parse_events(raw + b" \n", {CHILD}, adapter="reviewed")
    assert a["sha256"] == hashlib.sha256(raw).hexdigest() != b["sha256"]
    assert a["adapter"] == "reviewed" and a["events"] == b["events"]
    assert a["events"] == [{**event, "issue": None, "review": "accepted"}]


@pytest.mark.parametrize("kind", ["extract", "inline"])
def test_location_exports_bind_by_declaration_description_and_strip_code(kind):
    reference = relation(action=kind)
    data = exported(reference)
    result = parse(data, tool_version="frozen-build")
    (event,) = result["events"]
    assert result["adapter"] == "refactoringminer" and result["version"] == "frozen-build"
    assert event["parent"] is None and event["review"] == "imported"
    for actor in ("caller_before", "caller_after", "helper"):
        assert event[actor] == reference[actor]
    assert event["action"] == kind and event["id"] == CHILD + ":0:0"
    assert all(
        s not in json.dumps(result)
        for s in ("private_input", "source_must_not_leak", "file://secret")
    )


@pytest.mark.parametrize("copies,issue", [(0, "missing_declaration"), (2, "ambiguous_declaration")])
def test_location_adapter_abstains_instead_of_guessing(copies, issue):
    data = exported(relation())
    locs = data["commits"][0]["refactorings"][0]["rightSideLocations"]
    locs[1:2] = [locs[1]] * copies
    (event,) = parse(data)["events"]
    assert event["issue"] == issue
    assert event["helper"] is event["caller_after"] is event["caller_before"] is None


def test_separate_text_adapter_handles_module_class_and_ignored_operations():
    labels = [
        {
            "type": "Extract Method",
            "validation": "TP",
            "description": "Extract Method public tax(total) extracted from public compute(x) in class src.money.__module__",
        },
        {
            "type": "Inline Method",
            "validation": "TP",
            "description": "Inline Method private tax(total) inlined to protected compute(x) in class finance.Quote",
        },
        {"type": "Extract Method", "description": "unvalidated", "validation": "FP"},
        {"type": "Rename Method", "validation": "TP"},
        {"type": "Inline Method", "description": "malformed label", "validation": "TP"},
    ]
    data = [{"sha1": CHILD, "refactorings": labels}, {"sha1": PARENT, "refactorings": labels[:1]}]
    imported = parse(data)
    assert imported["adapter"] == "benchmark"
    assert imported["ignored"] == {"outside_history": 1, "other_operation": 1, "unvalidated": 1}
    extract, inline, invalid = imported["events"]
    assert extract["helper"] == {
        "path": "src/money.py",
        "qualified_name": "tax",
        "start_line": None,
        "end_line": None,
    }
    assert inline["caller_before"]["qualified_name"] == "Quote.compute"
    assert inline["caller_after"]["path"] == "finance.py"
    assert invalid["issue"] == "unreadable_description"
    with pytest.raises(ValueError):
        parse(data, adapter="refactoringminer")


@pytest.mark.parametrize(
    "field,value",
    [
        ("action", "move"),
        ("id", ""),
        ("id", "line\nbreak"),
        ("review", "verified"),
        ("parent", "HEAD~1"),
        ("child", "a" * 7),
        ("child", PARENT),
        ("parent", "0" * 40),
        ("parent", "1" * 64),
        ("child", "A" * 40),
        ("extra", True),
    ],
)
def test_reject_invalid_reviewed_claim(field, value):
    with pytest.raises(ValueError):
        parse(mapping({**relation(), field: value}))


@pytest.mark.parametrize(
    "field,value",
    [
        ("start_line", False),
        ("start_line", 0),
        ("end_line", 4),
        ("end_line", 8.0),
        ("qualified_name", None),
        ("path", "C:/code.py"),
        ("path", "/file.py"),
        ("path", "../file.py"),
        ("path", "a\\b.py"),
        ("path", "a//b.py"),
    ],
)
def test_bad_locations_cannot_change_the_measured_scope(field, value):
    event = relation()
    event["helper"][field] = value
    with pytest.raises(ValueError):
        parse(mapping(event))


def test_file_identity_versions_and_duplicate_rules():
    event = relation("1" * 64, "2" * 64)
    assert parse(mapping(event))["events"][0]["parent"] == "1" * 64
    for data in (
        mapping(),
        mapping(event, event),
        {**mapping(event), "format_version": "1.1.0"},
        {"events": [event]},
        {"commits": [None]},
        [{"sha1": CHILD, "refactorings": [None]}],
    ):
        with pytest.raises(ValueError):
            parse(data)
    doc = parse(mapping(event))
    with pytest.raises(ValueError, match="duplicate"):
        validate_imports([doc, deepcopy(doc)], {CHILD})
    with pytest.raises(ValueError):
        parse_events(b'{"events":[],"events":[]}', {CHILD})
    with pytest.raises(ValueError):
        parse_events(b'{"count":NaN}', {CHILD})
    with pytest.raises(ValueError, match="Conflicting"):
        parse({**exported(relation()), "version": "2"}, tool_version="3")


@pytest.mark.parametrize(
    "slug",
    ["org/..", "org/.", "org/owner/repo", "file:///private", "org/repo#tag", "//bad", "org/<>"],
)
def test_reject_invalid_repository_label(slug):
    with pytest.raises(ValueError):
        check_repository(slug)
