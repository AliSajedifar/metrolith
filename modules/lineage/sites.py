"""Bind Python decision sites to verified Git bytes, without exporting source."""

from __future__ import annotations

import ast
import hashlib
import warnings
from collections import defaultdict

from modules.backtest.history import object_sizes, verified_blobs
from modules.callable_analysis.python import (
    _CONSTRUCTOR_NAMES,
    BOUNDARY_NODES,
    _is_wildcard_pattern,
    _span,
)
from modules.evolution.validation import same_json
from modules.sensitivity.analysis import evidence_hash
from modules.syntax_predicates import python_is_overload

from .events import digest, keys, label, require
from .settings import MAX_SITES

KINDS = (
    "If",
    "While",
    "IfExp",
    "For",
    "AsyncFor",
    "except",
    "comp_for",
    "comp_if",
    "case",
    "guard",
    "bool_And",
    "bool_Or",
)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
OMITTED = ("constructor", "nested_declaration", "signature_only", "outside_population")


def _expression(node):
    return "_" if node is None else ast.dump(node, include_attributes=False)


def _site(kind, start, *parts, end=None):
    """Columns are zero-based UTF-8 byte offsets, with an exclusive end."""
    finish = end or start
    return {
        "kind": kind,
        "span": [start.lineno, start.col_offset, finish.end_lineno, finish.end_col_offset],
        "sha256": evidence_hash({"kind": kind, "syntax": list(parts)}),
    }


def _walk(fn):
    pending = list(reversed(fn.body))
    while pending:
        node = pending.pop()
        if isinstance(node, BOUNDARY_NODES):
            continue
        yield node
        # The structural visitor measures iterable expressions, exception bodies
        # and case guards. Do not descend into an exception type or pattern.
        if isinstance(node, ast.ExceptHandler):
            children = node.body
        elif isinstance(node, ast.match_case):
            children = ([node.guard] if node.guard else []) + node.body
        elif isinstance(node, ast.For | ast.AsyncFor):
            children = [node.iter, *node.body, *node.orelse]
        elif isinstance(node, ast.withitem):
            children = [node.context_expr]
        else:
            children = list(ast.iter_child_nodes(node))
        pending.extend(reversed(children))


def _decisions(node):
    if isinstance(node, ast.If | ast.While | ast.IfExp):
        yield _site(type(node).__name__, node.test, _expression(node.test))
    elif isinstance(node, ast.For | ast.AsyncFor):
        yield _site(
            type(node).__name__,
            node,
            _expression(node.target),
            _expression(node.iter),
            end=node.iter,
        )
    elif isinstance(node, ast.ExceptHandler):
        if node.type:
            yield _site("except", node.type, _expression(node.type))
        else:
            site = _site("except", node, "_")
            site["span"][2:] = [node.lineno, node.col_offset + len("except")]
            yield site
    elif isinstance(node, ast.BoolOp):
        # Python does not give the operator a location. Anchor each increment
        # at the following operand, preserving both adjacent expressions.
        for left, right in zip(node.values, node.values[1:], strict=False):
            yield _site(
                "bool_" + type(node.op).__name__, right, _expression(left), _expression(right)
            )
    elif isinstance(node, ast.comprehension):
        yield _site(
            "comp_for",
            node.target,
            node.is_async,
            _expression(node.target),
            _expression(node.iter),
            end=node.iter,
        )
        for condition in node.ifs:
            yield _site("comp_if", condition, _expression(condition))
    elif isinstance(node, ast.match_case):
        if not _is_wildcard_pattern(node.pattern):
            yield _site("case", node.pattern, _expression(node.pattern))
        if node.guard:
            yield _site("guard", node.guard, _expression(node.guard))


def _call(node, owner):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        if owner and node.value.id in ("self", "cls", owner.rsplit(".", 1)[-1]):
            return owner + "." + node.attr
    return None


def _order(site):
    return site["span"], site["kind"], site["sha256"]


def _reconciles(sites, metrics):
    booleans = sum(x["kind"].startswith("bool_") for x in sites)
    return (
        booleans == metrics["boolean_operator_count"]
        and len(sites) - booleans == metrics["decision_point_count"]
        and len(sites) + 1 == metrics["cyclomatic_complexity"]
    )


def _function(fn, index, row):
    sites, calls = [], set()
    owner = row["qualified_name"].rpartition(".")[0]
    for node in _walk(fn):
        sites.extend(_decisions(node))
        if isinstance(node, ast.Call) and (name := _call(node.func, owner)):
            calls.add((node.lineno, evidence_hash({"target": name})))
    reason = None
    if not _reconciles(sites, row["metrics"]):
        reason = "component_mismatch"
        sites = []
    return {
        "offset": index,
        "def_line": fn.lineno,
        "reason": reason,
        "sites": sorted(sites, key=_order),
        "calls": [list(x) for x in sorted(calls)],
    }


def _declarations(root):
    stack = [(root, (), False)]
    while stack:
        node, names, nested = stack.pop()
        if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            names = (*names, node.name)
            if isinstance(node, FUNCTIONS):
                yield ".".join(names), node, nested
                nested = True
        stack.extend((item, names, nested) for item in ast.iter_child_nodes(node))


def _wanted(name, end, requests):
    return name in requests or end in requests


def _rows(file, requests):
    return {
        (row["qualified_name"], row["start_line"], row["end_line"]): (i, row)
        for i, row in enumerate(file["rows"])
        if _wanted(row["name"], row["end_line"], requests)
    }


def _omission(fn, nested, name):
    if python_is_overload(fn):
        return "signature_only"
    if nested:
        return "nested_declaration"
    if "." in name and fn.name in _CONSTRUCTOR_NAMES:
        return "constructor"
    return "outside_population"


def _catalog_file(file, raw, requests):
    rows = _rows(file, requests)
    functions, omitted = [], []
    with warnings.catch_warnings(action="ignore", category=SyntaxWarning):
        root = ast.parse(raw)
    for name, fn, nested in _declarations(root):
        start, end = _span(fn)
        if _wanted(fn.name, end, requests):
            if (name, start, end) in rows:
                functions.append(_function(fn, *rows.pop((name, start, end))))
            else:
                omitted.append([name, start, end, _omission(fn, nested, name)])
    if rows:
        raise ValueError("unbound_declaration")
    return sorted(functions, key=lambda x: x["offset"]), sorted(omitted)


def capture(repo, history, requests, timeout):
    by_id = defaultdict(list)
    for i in sorted(requests):
        by_id[history["files"][i]["git_object_id"]].append(i)
    sizes = object_sizes(repo, set(by_id), timeout)
    require(all(n <= history["max_source_bytes"] for n in sizes.values()), "Source size changed")
    result, count = {}, 0
    for oid, data in verified_blobs(repo, sizes, timeout):
        for i in by_id[oid]:
            file = history["files"][i]
            require(
                hashlib.sha256(data).hexdigest() == file["content_sha256"],
                "Source blob hash mismatch",
            )
            try:
                functions, omitted = _catalog_file(file, data, requests[i])
                reason = None
            except (
                UnicodeError,
                RecursionError,
                SyntaxError,
                LookupError,
                OverflowError,
                ValueError,
            ):
                functions, omitted, reason = [], [], "syntax_unavailable"
            count += sum(len(x["sites"]) + len(x["calls"]) for x in functions)
            require(count <= MAX_SITES, "Too many sites or calls. Reduce the event set.")
            result[i] = {"file": i, "reason": reason, "functions": functions, "omitted": omitted}
    return [result[i] for i in sorted(result)]


def _check_function(record, row):
    keys(record, "offset def_line reason sites calls")
    low, high = row["start_line"], row["end_line"]
    require(
        type(record["def_line"]) is int and low <= record["def_line"] <= row["body_start_line"],
        "Invalid declaration line",
    )
    sites = record["sites"]
    require(isinstance(sites, list) and isinstance(record["calls"], list), "Invalid syntax catalog")
    if record["reason"] is None:
        require(
            _reconciles(sites, row["metrics"]), "Decision sites disagree with the callable ledger"
        )
    else:
        require(record["reason"] == "component_mismatch" and not sites, "Invalid syntax exclusion")
    previous = None
    for site in sites:
        keys(site, "kind span sha256")
        require(site["kind"] in KINDS and digest(site["sha256"]), "Invalid syntax signature")
        span = site["span"]
        require(
            isinstance(span, list)
            and len(span) == 4
            and all(type(x) is int and x >= 0 for x in span)
            and row["body_start_line"] <= span[0] <= span[2] <= high
            and span[:2] < span[2:],
            "Site outside the bound callable",
        )
        require(previous is None or previous < _order(site), "Duplicate or unordered decision site")
        previous = _order(site)
    previous = None
    for call in record["calls"]:
        require(
            isinstance(call, list)
            and len(call) == 2
            and type(call[0]) is int
            and row["body_start_line"] <= call[0] <= high
            and digest(call[1])
            and (previous is None or call > previous),
            "Invalid or duplicate call evidence",
        )
        previous = call


def check_catalog(history, requests, catalog):
    """Verify coverage and arithmetic independently of group or review decisions."""
    require(
        isinstance(catalog, list) and same_json([x["file"] for x in catalog], sorted(requests)),
        "Syntax catalog does not cover the requested file versions",
    )
    total = 0
    for item in catalog:
        keys(item, "file reason functions omitted")
        file, wanted = history["files"][item["file"]], requests[item["file"]]
        functions, omitted = item["functions"], item["omitted"]
        require(
            isinstance(functions, list) and isinstance(omitted, list), "Invalid declaration catalog"
        )
        if item["reason"] is not None:
            require(
                item["reason"] == "syntax_unavailable" and not functions and not omitted,
                "Unexpected syntax failure record",
            )
            continue
        rows = _rows(file, wanted)
        require(
            same_json([r["offset"] for r in functions], sorted(i for i, _ in rows.values())),
            "Missing, duplicate or unrequested callable syntax",
        )
        for record in functions:
            _check_function(record, file["rows"][record["offset"]])
            total += len(record["sites"]) + len(record["calls"])
            require(total <= MAX_SITES, "Too many sites or calls")
        previous = None
        for other in omitted:
            name, start, end, why = other
            require(
                isinstance(other, list)
                and label(name, 2048)
                and type(start) is int
                and type(end) is int
                and 1 <= start <= end
                and why in OMITTED
                and _wanted(name.rsplit(".", 1)[-1], end, wanted)
                and (name, start, end) not in rows
                and (previous is None or previous < other),
                "Invalid omitted declaration",
            )
            previous = other
