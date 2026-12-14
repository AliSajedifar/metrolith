"""Read selected file populations from canonical, finalized Runs."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from modules.callable_analysis.model import BASIS_POSITIONAL
from modules.config import COMPLEXITY_CONTRACT_VERSION
from modules.revision_source import AnalyzedRevision, RevisionAnalysisFailed
from modules.source_frontend import ParserRegistry, SelectedSyntax
from modules.subject import subject_key_of

from .bodies import index_bodies, read_blobs
from .matching import Body, Candidate, Symbol

CC = "cyclomatic_complexity"
COGNITIVE = "cognitive_complexity"
REQUIRED_METRICS = (
    CC, COGNITIVE, "decision_point_count", "boolean_operator_count",
    "max_nesting_depth", "max_condition_operator_count",
)
METRICS = (*REQUIRED_METRICS, "formal_parameter_count", "nloc")
CONTRACTS = (
    "metric_contract_version", "complexity_contract_version",
    "exclusion_policy_version", "exclusion_policy_sha256",
)


@dataclass(slots=True)
class Observation:
    record: dict[str, Any]
    candidate: Candidate


@dataclass(slots=True)
class FileEvidence:
    path: str
    language: str | None
    content_sha256: str | None
    status: str
    reason: str | None
    rows: list[Observation]


@dataclass(slots=True)
class Snapshot:
    metadata: dict[str, Any]
    files: dict[str, FileEvidence]


def symbol_of(row: Mapping[str, Any]) -> Symbol:
    return Symbol(
        row["path"], row["language"], row["callable_kind"], row["qualified_name"],
        row["signature_discriminator"], row["row_id_basis"] == BASIS_POSITIONAL,
    )


def measurement_record(row: Mapping[str, Any], strategy: str = "symbol") -> dict[str, Any]:
    """Project a measured ledger row for evolution or a single snapshot."""
    metrics = {name: row.get(name) for name in METRICS}
    if row.get("nloc_status") != "complete":
        metrics["nloc"] = None
    return {
        "path": row["relative_path"],
        "language": row["detected_language"],
        **{key: row.get(key) for key in (
            "callable_row_id", "row_id_basis", "callable_kind", "name", "qualified_name",
            "signature_discriminator", "ordinal", "start_line", "end_line",
            "body_start_line", "body_end_line", "location_maps_to_original_source",
        )},
        "metrics": metrics,
        "body_sha256": None,
        "body_status": "not_requested" if strategy == "symbol" else "unavailable",
    }


def _ledger_error(
    side: AnalyzedRevision, contribution: Mapping, rows: list[Mapping[str, Any]],
) -> str | None:
    if contribution.get("analyzed_sha") != side.revision.sha:
        return "contribution_revision_mismatch"
    status = contribution.get("structural_complexity_status")
    if status != "complete":
        return "structural_measurement_" + str(status or "unavailable")
    if not side.view.has_callable_artifact and contribution.get("callable_count") != 0:
        return "missing_callable_ledger"
    if not contribution.get("content_sha256") or not contribution.get("detected_language"):
        return "file_reconciliation_failed"
    for field in ("callable_count", "methods_functions"):
        if type(contribution.get(field)) is not int or contribution[field] != len(rows):
            return "file_reconciliation_failed"
    return None


def callable_evidence_error(contribution: Mapping, records: list[Mapping[str, Any]]) -> str | None:
    """Reconcile the measurable rows of one file against its contribution."""
    ids = set()
    for row in records:
        row_id = row.get("callable_row_id")
        if (not row_id or row_id in ids or row.get("analyzed_sha") != contribution["analyzed_sha"]
                or row.get("content_sha256") != contribution["content_sha256"]
                or row.get("detected_language") != contribution["detected_language"]
                or row.get("complexity_contract_version") != COMPLEXITY_CONTRACT_VERSION
                or row.get("structural_complexity_status") != "complete"):
            return "callable_evidence_inconsistent"
        ids.add(row_id)
        if (any(type(row.get(field)) is not int or row[field] < 0 for field in REQUIRED_METRICS)
                or row[CC] != 1 + row["decision_point_count"] + row["boolean_operator_count"]):
            return "incomplete_or_inconsistent_measurement"
    return None


def _file(
    path: str,
    side: AnalyzedRevision,
    inventory: Mapping[str, Any] | None,
    contribution: Mapping[str, Any] | None,
    records: list[Mapping[str, Any]],
    strategy: str,
) -> FileEvidence:
    language = (contribution or inventory or {}).get("detected_language")
    digest = (contribution or {}).get("content_sha256")

    def missing(reason: str, status: str = "unavailable") -> FileEvidence:
        return FileEvidence(path, language, digest, status, reason, [])

    if contribution is None:
        if records or (inventory and inventory.get("included_in_metrics")):
            return missing("missing_contribution")
        if not side.view.has_contribution_ledger and not inventory:
            return missing("missing_contribution_ledger")
        return missing((inventory or {}).get("exclusion_reason") or "outside_metric_scope", "excluded")
    error = _ledger_error(side, contribution, records) or callable_evidence_error(contribution, records)
    if error:
        return missing(error)
    measured = (measurement_record(r, strategy) for r in records)
    rows = [Observation(row, Candidate(symbol_of(row))) for row in measured]
    rows.sort(key=lambda r: (
        r.record["qualified_name"], r.record["callable_kind"],
        r.record["signature_discriminator"] or "", r.record["start_line"],
        r.record["callable_row_id"],
    ))
    return FileEvidence(path, language, digest, "complete", None, rows)


def _bind_bodies(
    file: FileEvidence, data: bytes, parser: ParserRegistry, strategy: str, *,
    syntax: SelectedSyntax | None = None,
) -> None:
    if not file.rows:
        return
    if hashlib.sha256(data).hexdigest() != file.content_sha256:
        # Refuse to bind a body if the supplied run measured different bytes.
        for item in file.rows:
            item.record["body_status"] = "blob_mismatch"
        return
    bodies = None
    for item in file.rows:
        row = item.record
        if row["location_maps_to_original_source"] is not True:
            row["body_status"] = "unmapped"
            continue
        if bodies is None:
            bodies = index_bodies(
                data, file.language, file.path, parser, similar=strategy == "similar", syntax=syntax,
            )
        location = (row["name"], row["signature_discriminator"],
                    row["body_start_line"], row["body_end_line"])
        body: Body | None = bodies.get(location)
        if body is not None:
            item.candidate = Candidate(item.candidate.symbol, body)
            row["body_status"] = "available"
            row["body_sha256"] = body.digest
        else:
            row["body_status"] = "no_unique_syntax"


def load_snapshot(
    side: AnalyzedRevision,
    paths: Mapping[str, str],
    *,
    source: Path,
    strategy: str,
    timeout: int,
) -> Snapshot:
    """Keep only files participating in the incoming or outgoing change.

    Each selected file contributes its *entire* population, including functions
    outside diff hunks. The reader handles both single and partitioned ledgers.
    """
    meta = {
        "commit_sha": side.revision.sha,
        "analysis_scope_hash": side.repository.get("analysis_scope_hash"),
        "analysis_status": side.repository.get("analysis_status"),
        **{field: side.view.manifest.get(field) for field in CONTRACTS},
    }
    inventory = {
        row["relative_path"]: row for inv in side.view.inventories.values()
        for row in inv.get("files", ()) if row.get("relative_path") in paths
    }
    contributions = {}
    for row in side.view.stream_contributions():
        path = row.get("relative_path")
        if path in paths and subject_key_of(row) == side.subject_key:
            if path in contributions:
                raise RevisionAnalysisFailed("duplicate_file_contribution")
            contributions[path] = row
    rows: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in side.view.stream_callables():
        path = row.get("relative_path")
        if path in paths and subject_key_of(row) == side.subject_key:
            rows[path].append(row)
    files = {
        path: _file(path, side, inventory.get(path), contributions.get(path), rows[path], strategy)
        for path in sorted(paths)
    }
    if strategy != "symbol":
        objects: dict[str, list[FileEvidence]] = defaultdict(list)
        sizes = {}
        for path, file in files.items():
            if file.rows:
                oid = paths[path]
                objects[oid].append(file)
                sizes[oid] = contributions[path].get("size_bytes") or 0
        registry = ParserRegistry()
        for oid, blob in read_blobs(source, sizes, timeout):
            for file in objects[oid]:
                _bind_bodies(file, blob, registry, strategy)
    return Snapshot(meta, files)
