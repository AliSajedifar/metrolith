#!/usr/bin/env python3
"""Stratified, independently counted entity samples for the eight pilot repositories."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Iterable

if __package__:
    from .independent_inventory_check import BatchReader, cache_for, tree_entries
else:
    from independent_inventory_check import BatchReader, cache_for, tree_entries

from modules.source_frontend import ParserRegistry
from validation.artifact_io.names import artifact_slug
from validation.scripts.observed_file_metrics import FileObservations


def iter_nodes(node: Any) -> Iterable[Any]:
    yield node
    for child in node.named_children:
        yield from iter_nodes(child)


def has_ancestor(node: Any, kinds: set[str]) -> bool:
    current = node.parent
    while current is not None:
        if current.type in kinds:
            return True
        current = current.parent
    return False


def at_module_scope(node: Any) -> bool:
    current = node.parent
    blockers = {
        "function_declaration", "function_expression", "arrow_function",
        "generator_function", "generator_function_declaration", "method_definition",
        "class_body", "object",
    }
    while current is not None:
        if current.type in blockers:
            return False
        if current.type in {"program", "source_file"}:
            return True
        current = current.parent
    return False


def node_text(node: Any, source: bytes) -> str:
    return source[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def expected_python(source: bytes) -> tuple[int, int, dict[str, int], bool]:
    tree = ast.parse(source)
    secondary = Counter()

    def visit_body(body: list[ast.stmt], scope: str) -> tuple[int, int]:
        classes = methods = 0
        for item in body:
            if isinstance(item, ast.ClassDef):
                classes += 1
                class_classes, class_methods = visit_class(item)
                classes += class_classes
                methods += class_methods
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if scope == "module":
                    methods += 1
                    secondary["module_functions"] += 1
                elif scope == "class":
                    if item.name in {"__init__", "__new__"}:
                        secondary["constructors"] += 1
                    else:
                        methods += 1
                        secondary["class_methods"] += 1
                else:
                    secondary["nested_functions"] += 1
                for nested in ast.walk(item):
                    if isinstance(nested, ast.Lambda):
                        secondary["lambdas"] += 1
                    elif nested is not item and isinstance(nested, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        secondary["nested_functions"] += 1
            elif scope == "module":
                # Classes/functions guarded by module-level control flow remain module definitions.
                for child in ast.iter_child_nodes(item):
                    if isinstance(child, ast.stmt):
                        c, m = visit_body([child], scope)
                        classes += c
                        methods += m
        return classes, methods

    def visit_class(node: ast.ClassDef) -> tuple[int, int]:
        nested_classes = methods = 0
        for child in node.body:
            if isinstance(child, ast.ClassDef):
                nested_classes += 1
                c, m = visit_class(child)
                nested_classes += c
                methods += m
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if child.name in {"__init__", "__new__"}:
                    secondary["constructors"] += 1
                else:
                    methods += 1
                    secondary["class_methods"] += 1
                for nested in ast.walk(child):
                    if isinstance(nested, ast.Lambda):
                        secondary["lambdas"] += 1
                    elif nested is not child and isinstance(nested, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        secondary["nested_functions"] += 1
        return nested_classes, methods

    classes, methods = visit_body(tree.body, "module")
    return classes, methods, dict(secondary), False


def expected_tree(language: str, extension: str, source: bytes) -> tuple[int, int, dict[str, int], bool]:
    root = ParserRegistry().get(language, extension).parse(source).root_node
    secondary = Counter()
    classes = methods = 0
    if language == "Java":
        for node in iter_nodes(root):
            if node.type in {"class_declaration", "record_declaration"}:
                classes += 1
            elif node.type == "method_declaration":
                if node.child_by_field_name("body") is None:
                    secondary["signature_only_methods"] += 1
                else:
                    methods += 1
            elif node.type == "constructor_declaration":
                secondary["constructors"] += 1
            elif node.type in {"interface_declaration", "enum_declaration", "annotation_type_declaration"}:
                secondary[node.type] += 1
            elif node.type == "object_creation_expression" and any(child.type == "class_body" for child in node.named_children):
                secondary["anonymous_classes"] += 1
    elif language == "Go":
        for node in iter_nodes(root):
            if node.type == "type_spec":
                declared = node.child_by_field_name("type")
                if declared is not None and declared.type == "struct_type":
                    classes += 1
                elif declared is not None and declared.type == "interface_type":
                    secondary["interfaces"] += 1
            elif node.type in {"function_declaration", "method_declaration"}:
                methods += 1
            elif node.type == "func_literal":
                secondary["anonymous_functions"] += 1
    else:
        callable_kinds = {
            "function_declaration", "function_expression", "arrow_function",
            "generator_function", "generator_function_declaration", "method_definition",
        }
        for node in iter_nodes(root):
            if node.type in {"class_declaration", "abstract_class_declaration"}:
                classes += 1
            elif node.type == "class":
                secondary["anonymous_classes"] += 1
            elif node.type in {"interface_declaration", "enum_declaration", "type_alias_declaration"}:
                secondary[node.type] += 1
            elif node.type in {"function_signature", "method_signature", "abstract_method_signature"}:
                secondary["signature_only_methods"] += 1
            elif node.type in {"function_declaration", "generator_function_declaration"}:
                if has_ancestor(node, callable_kinds):
                    secondary["nested_functions"] += 1
                elif at_module_scope(node):
                    methods += 1
            elif node.type in {"function_expression", "arrow_function", "generator_function"}:
                parent = node.parent
                stable_variable = bool(
                    parent is not None and parent.type == "variable_declarator"
                    and parent.child_by_field_name("value") == node
                    and parent.child_by_field_name("name") is not None
                    and at_module_scope(parent)
                )
                if stable_variable:
                    methods += 1
                elif has_ancestor(node, callable_kinds):
                    secondary["nested_functions"] += 1
                else:
                    secondary["anonymous_functions"] += 1
            elif node.type == "method_definition":
                name = node.child_by_field_name("name")
                body = node.child_by_field_name("body")
                if name is not None and node_text(name, source) == "constructor":
                    secondary["constructors"] += 1
                elif body is None:
                    secondary["signature_only_methods"] += 1
                elif node.parent is not None and node.parent.type == "class_body":
                    methods += 1
                elif node.parent is not None and node.parent.type == "object":
                    obj = node.parent
                    declaration = obj.parent
                    if declaration is not None and declaration.type == "variable_declarator" and at_module_scope(declaration):
                        methods += 1
    return classes, methods, dict(secondary), bool(root.has_error)


def independent_expected(language: str, extension: str, source: bytes):
    if language == "Python":
        return expected_python(source)
    return expected_tree(language, extension, source)


def choose_samples(
    records: list[dict[str, Any]], read: Callable[[str], bytes], primary: str,
) -> list[tuple[str, str]]:
    included = [
        item for item in records if item["included_in_metrics"]
        and not item.get("oversized") and item["detected_language"] == primary
    ]
    excluded = [item for item in records if item["is_source"] and not item["included_in_metrics"] and item["detected_language"] == primary]
    chosen: list[tuple[str, str]] = []

    def add(record, reason):
        if record and all(record["relative_path"] != path for path, _ in chosen):
            chosen.append((record["relative_path"], reason))

    nonempty = [item for item in included if (item.get("size_bytes") or 0) > 0]
    add(min(nonempty, key=lambda item: item["size_bytes"], default=None), "small included file")
    add(max(included, key=lambda item: item.get("size_bytes") or 0, default=None), "large included file")
    framework = re.compile(rb"(?i)(controller|router|route|endpoint|fastapi|flask|django|spring|react|component|handler)")
    constructs = re.compile(rb"(?i)(class\s+|struct\s*\{|interface\s+|constructor\s*\(|__init__|=>|func\s+\(|lambda)")
    framework_file = construct_file = None
    for item in included:
        content = read(item["relative_path"])
        if not framework_file and framework.search(content):
            framework_file = item
        if not construct_file and constructs.search(content):
            construct_file = item
        if framework_file and construct_file:
            break
    add(framework_file, "framework-heavy construct")
    add(construct_file, "entity/callable edge constructs")
    add(next((item for item in included if item.get("parse_status") in {"partial", "failed"}), None), "parser-error file")
    if len(included) >= 3:
        ordered = sorted(included, key=lambda item: (item.get("size_bytes") or 0, item["relative_path"]))
        for fraction, label in ((0.25, "lower-size quartile"), (0.5, "median-size file"), (0.75, "upper-size quartile")):
            add(ordered[min(int((len(ordered) - 1) * fraction), len(ordered) - 1)], label)
    add(next((item for item in excluded if item["exclusion_reason"] == "test"), None), "excluded test-looking file")
    add(next((item for item in excluded if item["exclusion_reason"] in {"generated", "build_output"}), None), "excluded generated/build file")
    add(next((item for item in excluded if item["exclusion_reason"] in {"vendor", "dependency"}), None), "excluded vendor/dependency file")
    return chosen[:8]


def _sample_sources(cache, sha, records, primary):
    """Inspect one blob at a time, keeping only the selected paths."""
    objects = {entry["path"]: entry for entry in tree_entries(cache, sha)}
    by_path = {item["relative_path"]: item for item in records}
    with closing(BatchReader(cache)) as batch:
        def read(path):
            entry = objects.get(path)
            if not entry or entry["kind"] != "blob" or entry["mode"] == "120000":
                raise ValueError(f"{path}: expected an ordinary Git blob at {sha}")
            return batch.read(entry["object_id"])

        samples = choose_samples(records, read, primary)
        parser_error = next((
            item for item in records if item["included_in_metrics"] and not item.get("oversized")
            and item.get("parse_status") in {"partial", "failed"}
        ), None)
        if parser_error and all(parser_error["relative_path"] != path for path, _ in samples):
            samples.append((parser_error["relative_path"], "secondary-language parser-error file"))
        for path, reason in samples:
            record = by_path[path]
            yield record, reason, read(path) if record["included_in_metrics"] else None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("cache_root", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    run_dir = args.run_dir.resolve()
    analysis = json.loads((run_dir / "analysis.json").read_text(encoding="utf-8"))
    comparisons = []
    for result in analysis:
        url = result["repository_url"]
        sha = result["acquisition"]["analyzed_commit_sha"]
        primary = result["metrics"]["primary_language_name"]
        slug = artifact_slug(result)
        inventory = json.loads((run_dir / "file_inventory" / f"{slug}.json").read_text(encoding="utf-8"))
        records = inventory["files"]
        cache = cache_for(args.cache_root.resolve(), url)
        observations = FileObservations(run_dir, result)
        for record, selection_reason, source in _sample_sources(cache, sha, records, primary):
            path = record["relative_path"]
            if not record["included_in_metrics"]:
                expected_classes = expected_methods = actual_classes = actual_methods = 0
                expected_secondary = {}
                expected_has_error = False
                observation = "excluded"
                actual_status = "not_applicable_excluded"
                actual_error = None
            else:
                try:
                    expected_classes, expected_methods, expected_secondary, expected_has_error = independent_expected(
                        record["detected_language"], record["extension"], source
                    )
                except (SyntaxError, ValueError):
                    expected_classes = expected_methods = None
                    expected_secondary = {}
                    expected_has_error = True
                observed = observations.read(record, source)
                actual_classes = observed["classes_structs"]
                actual_methods = observed["methods_functions"]
                actual_status = observed["status"]
                actual_error = observed["error"]
                observation = observed["observation"]
            agreement = (
                expected_classes is not None and expected_methods is not None
                and expected_classes == actual_classes and expected_methods == actual_methods
            )
            comparisons.append({
                "repository_url": url,
                "commit_sha": sha,
                "sample_path": path,
                "observation": observation,
                "selection_reason": selection_reason,
                "language": record["detected_language"],
                "included_in_metrics": record["included_in_metrics"],
                "exclusion_reason": record["exclusion_reason"],
                "content_sha256": hashlib.sha256(source).hexdigest() if source is not None else record.get("content_hash"),
                "expected_classes_structs": expected_classes,
                "actual_classes_structs": actual_classes,
                "expected_methods_functions": expected_methods,
                "actual_methods_functions": actual_methods,
                "expected_secondary": expected_secondary,
                "expected_tree_has_error": expected_has_error,
                "actual_status": actual_status,
                "actual_error": actual_error,
                "agreement": agreement,
                "disagreement_category": None if agreement else ("parser_limitation" if expected_has_error or actual_status != "complete" else "entity_extraction_disagreement"),
            })
    payload = {
        "method": "Stratified independent AST traversal compared with recorded contributions or labeled legacy remeasurement",
        "sample_count": len(comparisons),
        "agreement_count": sum(item["agreement"] for item in comparisons),
        "disagreement_count": sum(not item["agreement"] for item in comparisons),
        "samples": comparisons,
    }
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")


if __name__ == "__main__":
    main()
