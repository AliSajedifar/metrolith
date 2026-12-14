"""Shared storage for file contributions and callable complexity evidence."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from modules.subject import subject_key_of

CONTAINER_SINGLE_CSV = "single_csv"
CONTAINER_PARTITIONED_CSV = "partitioned_csv"


def write_csv_ledger(
    run_dir: Path,
    rows: Sequence[Mapping[str, Any]],
    *,
    stem: str,
    columns: Sequence[str],
    threshold: int,
    row_contract_version: str,
    ordering: str,
    writer,
) -> dict[str, Any]:
    """Pass scalar cells straight to the atomic CSV writer.

    The CSV dialect represents None as an empty cell, and preserves zero and
    False. No second table of rendered strings is needed.
    """
    partitions: list[dict[str, Any]] = []

    def emit(name, group, url):
        writer(run_dir / name, list(columns), group)
        partitions.append({
            "path": name,
            "repository_url": url,
            "row_count": len(group),
            "sha256": None,
        })

    if len(rows) <= threshold:
        container = CONTAINER_SINGLE_CSV
        decision = "row count is within the single-file threshold"
        emit(f"{stem}.csv", rows, None)
    else:
        container = CONTAINER_PARTITIONED_CSV
        decision = "row count exceeds the single-file threshold, partitioned per subject"
        grouped: dict[str, list[Mapping[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(subject_key_of(row), []).append(row)
        for index, key in enumerate(sorted(grouped)):
            group = grouped[key]
            emit(f"{stem}/{index:05d}.csv", group, group[0].get("repository_url"))

    return {
        "container_format": container,
        "row_contract_version": row_contract_version,
        "row_count": len(rows),
        "compression": None,
        "ordering": ordering,
        "partitions": partitions,
        "selection_evidence": {
            "single_file_row_threshold": threshold,
            "observed_row_count": len(rows),
            "decision": decision,
        },
    }
