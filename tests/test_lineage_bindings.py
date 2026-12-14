"""Coverage, disagreements and identity safeguards for explicit relationships."""

import json
from copy import deepcopy

import pytest

from modules import lineage
from modules.config import AnalysisConfig
from tests.lineage_support import coordinates, exported, make_study, mapping, relation, save
from tests.test_changed_code import SyntheticRepository
from tests.test_lineage_git import AFTER, BEFORE, history


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return make_study(tmp_path_factory.mktemp("lineage_bindings"))


def test_review_and_detector_provenance_are_retained_without_duplicate_charges(demo, tmp_path):
    repo, file, cfg, baseline = demo
    events = json.loads(file.read_bytes())["events"]
    rm = save(tmp_path / "rm.json", exported(*events))
    both = lineage.measure(
        repo, events=[file, rm], config=cfg, base="HEAD~6", tool_version="build-1"
    )
    doc = lineage.analyze(both, lineage.Settings.from_dict(baseline["settings"]))
    assert [s["adapter"] for s in both["inputs"]] == ["reviewed", "refactoringminer"]
    assert doc["summary"]["attempts"] == 8 and doc["summary"]["relations"] == 4
    assert doc["windows"] == baseline["windows"]
    for a, b in zip(baseline["groups"], doc["groups"], strict=True):
        assert a["id"] == b["id"] and a["effects"] == b["effects"] and a["sites"] == b["sites"]
        assert all(len(e["attempts"]) == 2 for e in b["relations"])
    assert "private_input" not in lineage.canonical_json(doc)
    counts = doc["summary"]["agreement"]
    assert counts["positive_pairs"] == 4 and counts["negative_pairs"] == 0
    assert all(c["precision"] is None for c in counts["comparisons"])
    assert counts["comparisons"][-1]["recall"] == [1, 1]


def test_comparison_distinguishes_detector_negatives_from_unreported_commits(demo, tmp_path):
    repo, file, cfg, _ = demo
    events = json.loads(file.read_bytes())["events"]
    positive = events[0]
    negative = {**events[1], "review": "rejected"}
    # Deliberately inject a conflicting reference label into this synthetic
    # test. Agreement must describe the labels supplied by the researcher.
    refs = save(tmp_path / "references.json", mapping(positive, negative, events[3]))
    detector = save(tmp_path / "detector.json", exported(positive, negative))
    missing = save(tmp_path / "missing.json", {"commits": []})
    empty = save(
        tmp_path / "empty.json", {"commits": [{"sha1": positive["child"], "refactorings": []}]}
    )
    raw = lineage.measure(
        repo,
        events=[refs, detector, missing, empty],
        config=cfg,
        base="HEAD~6",
        tool_version="fixed",
    )
    doc = lineage.analyze(raw)
    comparison = doc["summary"]["agreement"]
    assert comparison["positive_pairs"] == 2 and comparison["negative_pairs"] == 1
    direct, syntax, proposals, not_reported, reported = comparison["comparisons"]
    assert direct["tp"] == 2 and direct["fp"] == 1 and direct["precision"] == [2, 3]
    assert syntax["recall"] == [1, 1]
    assert proposals["precision"] == [1, 2] and proposals["abstained"] == 1
    assert not_reported["coverage"] == [0, 1] and not_reported["abstained"] == 3
    assert reported["tn"] == reported["fn"] == reported["abstained"] == 1
    assert reported["recall"] == [0, 1] and reported["precision"] is None
    assert "disagreement" in doc["summary"]["problems"]
    assert lineage.canonical_json(doc)


@pytest.mark.parametrize("review", ["uncertain", "rejected"])
def test_human_disagreement_with_a_detector_cannot_silently_create_a_group(demo, tmp_path, review):
    repo, file, cfg, _ = demo
    event = json.loads(file.read_bytes())["events"][0]
    rm = save(tmp_path / "rm.json", exported(event))
    review_file = save(tmp_path / "review.json", mapping({**event, "review": review}))
    doc = lineage.analyze(
        lineage.measure(repo, config=cfg, events=[rm, review_file], base="HEAD~6")
    )
    assert [a["review"] for a in doc["attempts"]] == ["imported", review]
    assert all("disagreement" in a["problems"] for a in doc["attempts"])
    assert doc["attempts"][0]["status"] == "withheld"
    assert not doc["windows"] and not doc["groups"]
    assert "withheld_relations" in doc["reasons"]


def test_wrong_sibling_span_withholds_the_connected_component_only(demo, tmp_path):
    repo, file, cfg, _ = demo
    raw = json.loads(file.read_bytes())
    raw["events"][1]["helper"]["end_line"] += 1
    doc = lineage.analyze(
        lineage.measure(repo, config=cfg, events=save(tmp_path / "spans.json", raw), base="HEAD~6")
    )
    assert "helper.span_mismatch" in doc["attempts"][1]["problems"]
    assert doc["attempts"][0]["status"] == "withheld"
    # The other caller shares the named shipping helper. No unsupported
    # partial component may yield a deceptively complete total.
    assert len(doc["groups"]) == 2 and not doc["groups"][0]["effects"]
    assert doc["attempts"][2]["status"] == "withheld"
    assert doc["groups"][-1]["action"] == "inline" and doc["groups"][-1]["effects"]


def test_human_and_benchmark_adapters_use_different_path_rules(tmp_path):
    repo, _, base, child, cfg = history(tmp_path)
    description = (
        "Extract Method public tax(x) extracted from public compute(x) in class subject.__module__"
    )
    bench = save(
        tmp_path / "bench.json",
        [
            {
                "sha1": child,
                "refactorings": [
                    {"type": "Extract Method", "description": description, "validation": "TP"}
                ],
            }
        ],
    )
    direct = lineage.analyze(
        lineage.measure(repo.path, config=cfg, events=bench, tool_version="frozen")
    )
    assert direct["groups"][0]["effects"]["group"]["delta"]["excess"] == 0
    assert direct["groups"][0]["site_counts"]["before"]["cross_boundary"] == 2
    repo.write("src/subject.py", AFTER)
    second = repo.commit("Add an identical suffix in another source root")
    records = json.loads(bench.read_bytes())
    records[0]["sha1"] = second
    save(bench, records)
    ambiguous = lineage.analyze(lineage.measure(repo.path, config=cfg, events=bench, base=base))
    assert "helper.ambiguous_path" in ambiguous["summary"]["problems"]
    assert not ambiguous["windows"]


def test_alias_moving_across_files_reused_helper_and_non_python_inputs_are_not_new_helpers(
    tmp_path,
):
    repo = SyntheticRepository(tmp_path)
    repo.write("subject.py", BEFORE)
    repo.write("other.py", "def existing(x):\n    return x * 19\n")
    repo.write("src.js", "function f(x) { return x; }\n")
    parent = repo.commit("Initial")
    repo.write("subject.py", AFTER + "\n\ndef existing(x):\n    return x * 19\n")
    repo.write("other.py", "def distinct(x):\n    return x / 7\n")
    child = repo.commit("Extract and move")
    moved = relation(parent, child)
    moved["helper"] = coordinates((repo.path / "subject.py").read_text(), "existing")
    split = {
        **deepcopy(moved),
        "id": "cross",
        "helper": coordinates("def distinct(x):\n    return x / 7\n", "distinct", "other.py"),
    }
    js = {**deepcopy(moved), "id": "js", "helper": {**moved["helper"], "path": "src.js"}}
    wrong = {**deepcopy(moved), "id": "wrong", "caller_after": moved["helper"]}
    data = save(tmp_path / "events.json", mapping(moved, split, js, wrong))
    doc = lineage.analyze(lineage.measure(repo.path, config=AnalysisConfig.from_env(), events=data))
    assert doc["attempts"][0]["helper_basis"] == "exact_body"
    assert "helper_has_counterpart" in doc["attempts"][0]["problems"]
    assert "cross_file" in doc["attempts"][1]["problems"]
    assert "helper.unsupported_language" in doc["attempts"][2]["problems"]
    assert "caller_identity_conflict" in doc["attempts"][3]["problems"]
    assert doc["status"] == "partial" and not doc["windows"]


def test_nested_overload_constructor_tests_positional_and_parser_failures_remain_visible(tmp_path):
    repo = SyntheticRepository(tmp_path)
    repo.write("subject.py", BEFORE)
    repo.write("test_orders.py", BEFORE)
    repo.write("bad.py", "def compute(:\n")
    parent = repo.commit("Initial")
    code = (
        AFTER
        + """

def nest():
    def inner():
        return 2
    return inner()


class A:
    def __init__(self):
        pass


@overload
def signature(x):
    ...


def repeat():
    return 7


def repeat():
    return 8
"""
    )
    repo.write("subject.py", code)
    repo.write("test_orders.py", AFTER)
    repo.write("bad.py", AFTER)
    child = repo.commit("Add unsupported mappings")
    spec = relation(parent, child)
    labels = [
        {**spec, "id": name, "helper": coordinates(code, name)}
        for name in ("nest.inner", "A.__init__", "signature")
    ]
    lines = code.splitlines()
    start = lines.index("def repeat():") + 1
    labels.append(
        {
            **spec,
            "id": "duplicate",
            "helper": {
                "path": "subject.py",
                "qualified_name": "repeat",
                "start_line": start,
                "end_line": start + 1,
            },
        }
    )
    for path in ("test_orders.py", "bad.py"):
        labels.append(
            {
                **spec,
                "id": path,
                **{
                    k: {**spec[k], "path": path}
                    for k in ("caller_before", "caller_after", "helper")
                },
            }
        )
    data = save(tmp_path / "events.json", mapping(*labels))
    doc = lineage.analyze(lineage.measure(repo.path, events=data, config=AnalysisConfig.from_env()))
    problems = doc["summary"]["problems"]
    assert set(problems) >= {
        "helper.nested_declaration",
        "helper.constructor",
        "helper.signature_only",
        "helper.duplicate_symbol",
        "helper.excluded_test",
        "caller_before.unavailable_syntax_failed",
    }
    assert not doc["windows"]
    assert lineage.canonical_json(doc)


def test_coedit_separates_added_removed_and_repeated_predicates_and_preserves_no_call_evidence(
    tmp_path,
):
    repo = SyntheticRepository(tmp_path)
    repo.write("subject.py", BEFORE)
    parent = repo.commit("Before")
    changed = AFTER.replace("return tax(x)", "return callback(x)").replace("x < 20", "x < 40")
    repo.write("subject.py", changed)
    child = repo.commit("After")
    data = save(tmp_path / "events.json", mapping(relation(parent, child)))
    doc = lineage.analyze(lineage.measure(repo.path, config=AnalysisConfig.from_env(), events=data))
    (group,) = doc["groups"]
    assert group["status"] == "measured" and group["effects"]["group"]["delta"]["excess"] == 0
    assert (
        group["site_counts"]["before"]["pre_only"]
        == group["site_counts"]["after"]["post_only"]
        == 2
    )
    assert (
        not group["relations"][0]["direct_call_lines"]
        and not group["relations"][0]["call_and_syntax"]
    )
    assert doc["summary"]["unique_transfers"] == 0


def test_one_transition_with_both_directions_forms_one_paid_component(tmp_path):
    repo = SyntheticRepository(tmp_path)
    before = """def compute(x):
    if x < 0:
        return 2
    return cap(x)


def cap(x):
    if x > 10:
        return 10
    return x
"""
    after = """def compute(x):
    if negative(x):
        return 2
    if x > 10:
        return 10
    return x


def negative(x):
    if x < 0:
        return True
    return False
"""
    repo.write("subject.py", before)
    parent = repo.commit("Delegate the upper bound")
    repo.write("subject.py", after)
    child = repo.commit("Inline upper bound and extract lower bound")
    common = dict(
        parent=parent,
        child=child,
        caller_before=coordinates(before, "compute"),
        caller_after=coordinates(after, "compute"),
    )
    labels = mapping(
        dict(**common, id="inline", action="inline", helper=coordinates(before, "cap")),
        dict(**common, id="extract", action="extract", helper=coordinates(after, "negative")),
    )
    doc = lineage.analyze(
        lineage.measure(
            repo.path,
            config=AnalysisConfig.from_env(),
            events=save(tmp_path / "events.json", labels),
        )
    )
    (g,) = doc["groups"]
    assert g["action"] == "mixed" and len(g["relations"]) == 2
    assert g["site_counts"]["before"]["cross_boundary"] == 2
    assert g["site_counts"]["after"]["post_only"] == 1
    assert g["effects"]["group"]["delta"]["excess"] == 1
    d = doc["windows"][0]["decision"]
    assert len(d["groups"]) == 1 and d["choices"][0]["complete_group"]["count"] == 2


def test_decorated_method_accepts_detector_def_line_but_reviewed_spans_are_exact(tmp_path):
    repo = SyntheticRepository(tmp_path)
    before = "class Quote:\n    @classmethod\n    def compute(cls, x):\n        if x: return 1\n        return 2\n"
    after = (
        "class Quote:\n    @classmethod\n    def compute(cls, x):\n        return cls.tax(x)\n"
        "    @classmethod\n    def tax(cls, x):\n        if x: return 1\n        return 2\n"
    )
    repo.write("subject.py", before)
    parent = repo.commit("Class method")
    repo.write("subject.py", after)
    child = repo.commit("Class helper")
    event = dict(
        id="method",
        action="extract",
        parent=parent,
        child=child,
        caller_before=coordinates(before, "Quote.compute"),
        caller_after=coordinates(after, "Quote.compute"),
        helper=coordinates(after, "Quote.tax"),
    )
    for role in ("caller_before", "caller_after", "helper"):
        event[role]["start_line"] += 1
    path = tmp_path / "input.json"
    cfg = AnalysisConfig.from_env()
    doc = lineage.analyze(
        lineage.measure(repo.path, events=save(path, exported(event)), config=cfg)
    )
    assert doc["summary"]["measured"] == doc["summary"]["call_and_syntax"] == 1
    assert doc["attempts"][0]["direct_call_lines"] == [4]
    assert doc["reasons"] == ["detector_version_unrecorded"]
    exact = lineage.analyze(
        lineage.measure(repo.path, events=save(path, mapping(event)), config=cfg)
    )
    assert (
        exact["summary"]["measured"] == 0 and "helper.span_mismatch" in exact["summary"]["problems"]
    )


def test_no_matching_detector_children_are_reported_without_empty_review_claims(tmp_path):
    repo, _, _, child, cfg = history(tmp_path)
    data = {"commits": [{"sha1": child, "refactorings": [{"type": "Rename Method"}]}]}
    source = lineage.measure(
        repo.path, events=save(tmp_path / "empty.json", data), config=cfg, tool_version="build"
    )
    doc = lineage.analyze(source)
    assert doc["status"] == "partial" and doc["reasons"] == ["no_matching_events"]
    assert not doc["groups"] and not doc["windows"]
    assert source["inputs"][0]["ignored"]["other_operation"] == 1
    assert "No matching event groups" in lineage.render_text(doc)
    assert "No matching events" in lineage.render_html(doc)
