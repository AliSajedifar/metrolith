#!/usr/bin/env python3
"""Compare completed measurements independently of the projection oracle."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

if not __package__:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from validation.artifact_io.names import artifact_slug
from validation.artifact_io.reader import CORE_FIELDS, open_run
from validation.scripts.validate_outputs import _subject_key, normalized_repository


def comparison_issue(result: Mapping[str, Any]) -> str | None:
    """Validate result dimensions used by both comparison modes."""
    key, url = result.get("subject_key"), result.get("repository_url")
    if (
        (key is not None and (not isinstance(key, str) or not key.strip()))
        or (url is not None and not isinstance(url, str))
        or not (key or (url and url.strip()))
    ):
        return "missing subject identity"
    status = result.get("analysis_status")
    if status not in ("complete", "partial", "failed", "interrupted", "not_applicable"):
        return "missing or invalid analysis status"
    metrics = result.get("metrics")
    if not isinstance(metrics, Mapping):
        return "metrics must be an object"
    aggregate = metrics.get("aggregate")
    if aggregate is not None and not isinstance(aggregate, Mapping):
        return "metrics.aggregate must be an object"
    for field in CORE_FIELDS:
        if status == "complete" and field not in (aggregate or {}):
            return f"complete result is missing metrics.aggregate.{field}"
        value = (aggregate or {}).get(field)
        if value is not None and (type(value) is not int or value < 0):
            return f"metrics.aggregate.{field} must be a non-negative integer or null"
    return None


def _ordered_rows(rows: Any, key: str, label: str) -> list[dict[str, Any]]:
    """Traversal and scheduling order are immaterial. Ambiguous identities are not."""
    if not isinstance(rows, list):
        raise ValueError(f"{label} must be an array")
    by_key = {}
    for row in rows:
        identity = row.get(key) if isinstance(row, dict) else None
        if not isinstance(identity, str) or not identity or identity in by_key:
            raise ValueError(f"{label} has a missing or duplicate {key}")
        by_key[identity] = row
    return [by_key[name] for name in sorted(by_key)]


def comparison_payload(run_dir: Path) -> dict[str, Any]:
    """Extend the historical validation payload without changing its digest."""
    view = open_run(run_dir)
    if view.structural_errors:
        raise ValueError(f"{run_dir}: {view.structural_errors[0]}")
    if not view.finalized or not view.succeeded or not view.repositories:
        raise ValueError(f"{run_dir}: comparison requires a completed, readable Run with results")
    for field in ("metric_contract_version", "exclusion_policy_version", "exclusion_policy_sha256"):
        value = view.manifest.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{run_dir}: missing or invalid {field}")
    inventories = view.inventories
    if view.structural_errors:
        raise ValueError(f"{run_dir}: {view.structural_errors[0]}")
    repositories = {}
    for index, result in enumerate(view.repositories):
        prefix = f"{run_dir}/analysis.json[{index}]"
        if issue := comparison_issue(result):
            raise ValueError(f"{prefix}: {issue}")
        subject = _subject_key(result)
        if subject in repositories:
            raise ValueError(f"{prefix}: duplicate subject {subject!r}")
        metrics = result["metrics"]
        inventory = inventories.get(f"file_inventory/{artifact_slug(result)}.json")
        if inventory is not None:
            inventory = dict(inventory)
            inventory["files"] = _ordered_rows(inventory.get("files"), "relative_path", f"{subject} inventory")
        try:
            item = normalized_repository(result, inventory)
        except (KeyError, AttributeError, TypeError) as exc:
            raise ValueError(f"{prefix}: invalid comparison evidence ({exc})") from exc
        item["subject_key"] = subject
        for field in ("source_mode", "analysis_scope_hash", "analysis_scope_hash_version", "working_tree_state"):
            if field in result:
                item[field] = result[field]
        for field in ("complexity", "complexity_unavailable_reason", "callable_records", "file_contributions"):
            if field in metrics:
                item[field] = metrics[field]
        for field, key in (("callable_records", "callable_row_id"), ("file_contributions", "relative_path")):
            if item.get(field) is not None:
                item[field] = _ordered_rows(item[field], key, f"{subject} {field}")
        repositories[subject] = item
    return {
        "contracts": {
            name: view.manifest[name]
            for name in (
                "artifact_schema_version", "metric_contract_version", "complexity_contract_version",
                "inventory_schema_version", "exclusion_policy_version", "exclusion_policy_sha256",
            ) if name in view.manifest
        },
        "repositories": [
            repositories[key] for key in sorted(repositories, key=lambda value: (value.casefold(), value))
        ],
    }


def differences(left, right, path="$"):
    if left is right:
        return []
    found = []
    if type(left) is not type(right):
        return [{"path": path, "left": left, "right": right}]
    if isinstance(left, dict):
        for key in sorted(set(left) | set(right)):
            if key not in left or key not in right:
                found.append({"path": f"{path}.{key}", "left": left.get(key), "right": right.get(key)})
            else:
                found.extend(differences(left[key], right[key], f"{path}.{key}"))
    elif isinstance(left, list):
        if len(left) != len(right):
            found.append({"path": f"{path}.length", "left": len(left), "right": len(right)})
        for index, (lvalue, rvalue) in enumerate(zip(left, right)):
            found.extend(differences(lvalue, rvalue, f"{path}[{index}]"))
    elif left != right:
        found.append({"path": path, "left": left, "right": right})
    return found


def compare_runs(baseline: Path, candidates: list[Path]) -> dict[str, Any]:
    """One baseline, one candidate in memory at a time."""
    baseline = baseline.resolve()
    expected = comparison_payload(baseline)
    comparisons = []
    for path in candidates:
        candidate = path.resolve()
        mismatch = differences(expected, comparison_payload(candidate))
        comparisons.append({
            "baseline": str(baseline),
            "candidate": str(candidate),
            "semantically_equal": not mismatch,
            "difference_count": len(mismatch),
            "differences": mismatch,
        })
    return {
        "all_semantically_equal": all(item["semantically_equal"] for item in comparisons),
        "comparisons": comparisons,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidates", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = compare_runs(args.baseline, args.candidates)
    except (OSError, ValueError) as exc:
        parser.exit(3, f"Comparison failed: {exc}\n")
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    raise SystemExit(0 if report["all_semantically_equal"] else 1)


if __name__ == "__main__":
    main()
