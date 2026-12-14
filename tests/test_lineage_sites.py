"""Independent checks against the production Python complexity visitor."""

import ast
from collections import Counter

import pytest

from modules.callable_analysis.python import measure_python
from modules.lineage import sites

CONTROL = """async def compute(items):
    def ignored():
        if items or more:
            return 7
    class AlsoIgnored:
        def method(self):
            if a and b: return 1
    test = lambda: a or b
    with lock():
        if a and b and c or d:
            for x in items:
                while x:
                    x -= 1
        elif ok:
            return 3 if a else 5
    async for element in items:
        try:
            values = [x for x in items if x or y for y in items if y]
        except ValueError:
            continue
        except:
            return 1
    match element:
        case 0 if accept and permitted:
            return 2
        case _:
            return 3
"""


def extract(source):
    fn = ast.parse(source).body[0]
    metrics = measure_python(fn)
    row = {
        "qualified_name": fn.name,
        "metrics": {
            "decision_point_count": metrics.decision_point_count,
            "boolean_operator_count": metrics.boolean_operator_count,
            "cyclomatic_complexity": 1
            + metrics.decision_point_count
            + metrics.boolean_operator_count,
        },
    }
    result = sites._function(fn, 0, row)
    assert result["reason"] is None
    return result["sites"]


def test_all_kinds_match_canonical_increments_without_nested_scope_leakage():
    rows = extract(CONTROL)
    expected = {kind: 1 for kind in sites.KINDS}
    expected.update(If=2, comp_for=2, comp_if=2, bool_And=3, bool_Or=2)
    expected["except"] = 2
    assert Counter(row["kind"] for row in rows) == expected
    assert all(9 <= row["span"][0] <= 24 for row in rows)
    # A chained Boolean node contributes one record per adjacent pair.
    assert len({r["sha256"] for r in rows if r["kind"] == "bool_And"}) == 3


@pytest.mark.parametrize(
    "snippet",
    [
        "if a and b: return 1",
        "if x: return 1\n    else:\n        if y: return 0",
        "try:\n        compute(x)\n    except* ValueError:\n        handle(x)",
        "return [v for v in rows if v and ok(v)]",
        "return (i async for i in rows if i or not present)",
        "match x:\n        case _ if ok(x): return 1\n        case _: return 2",
        "match y:\n        case [a, b]: return a if b else 2",
        "assert (x or y) and z",
        "while a and b:\n        break",
        "def f(arg=x or y):\n        if arg: return 1",
        "with one() as x, two() as y:\n        return x if ok else y",
        "try: return 1\n    except (x or y): return 2",
        "return (lambda x: x if x or y else 0)(y)",
    ],
)
def test_structural_site_rule_matches_the_metric_visitor(snippet):
    extract("async def f(x):\n    " + snippet + "\n")


def test_syntax_is_position_and_trivia_independent_but_expression_sensitive():
    a, b = extract("def f():\n    if left and right: return 1")
    x, y = extract("def h():\n    # moved\n    if (left  and right): return 2")
    m, n = extract("def h():\n    if right and left: return 1")
    assert a["sha256"] == x["sha256"] != m["sha256"]
    assert b["sha256"] == y["sha256"] != n["sha256"]
    assert a["span"] != x["span"] and b["span"] != y["span"]


def test_location_is_a_utf8_span_and_boolean_anchor_is_the_following_operand():
    source = "def check():\n    if café and allowed:\n        return 1\n"
    condition, op = extract(source)
    raw = source.splitlines()[1].encode("utf-8")
    assert raw[slice(condition["span"][1], condition["span"][3])].decode() == "café and allowed"
    assert raw[slice(op["span"][1], op["span"][3])] == b"allowed"


def test_reconciliation_failure_does_not_publish_a_partial_decomposition():
    fn = ast.parse("def f():\n    if x: return 1").body[0]
    result = sites._function(
        fn,
        0,
        {
            "qualified_name": "f",
            "metrics": {
                "decision_point_count": 1,
                "boolean_operator_count": 1,
                "cyclomatic_complexity": 3,
            },
        },
    )
    assert result["reason"] == "component_mismatch" and not result["sites"]
