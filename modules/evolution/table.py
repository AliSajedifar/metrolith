"""Long-form research export of trajectory points and unpaired observations."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator, Mapping
from typing import Any

from modules.summary import visible_text

from .comparison import track_points
from .evidence import METRICS
from .review import Review, select
from .validation import validate_document

_IDENTITY = (
    "path", "language", "callable_kind", "qualified_name", "signature_discriminator",
    "callable_row_id", "start_line", "end_line", "location_maps_to_original_source",
)
COLUMNS = (
    "metrolith_evolution_format_version", "matching_contract_version", "program_version",
    "subject_key", "mode", "scope", "matching", "document_status",
    "track_id", "revision", "commit_sha", "committed_at_unix", "analysis_status",
    "observation_status", "step", "side", "reason", "basis", "similarity_bps", "changes",
    *_IDENTITY, *METRICS, *("delta_" + key for key in METRICS),
)


def spreadsheet_cell(value: Any) -> Any:
    """Keep numeric cells numeric and escape formula-like repository labels."""
    if not isinstance(value, str):
        return value
    # Hashes, repeated paths and IDs dominate large exports. Printable strings
    # contain none of the control or format characters escaped by visible_text.
    if not value.isprintable():
        value = visible_text(value)
    # Protect spreadsheet readers from repository-controlled formula labels.
    # Leave numeric columns, including negative deltas, genuinely numeric.
    if value.lstrip().startswith(("=", "+", "-", "@", "'")):
        return "'" + value
    return value


def _point(doc, revision, row):
    meta = doc["revisions"][revision]
    return {
        "revision": revision, "commit_sha": meta["commit_sha"],
        "committed_at_unix": meta["committed_at_unix"], "analysis_status": meta["analysis_status"],
        **{key: row[key] for key in _IDENTITY},
        **row["metrics"],
    }


def _rows(doc: Mapping, review: Review) -> Iterator[dict[str, Any]]:
    for track in review.tracks:
        for point in track_points(doc["steps"], track):
            record = _point(doc, point.revision, point.row)
            record.update(track_id=track["id"], observation_status=point.status)
            if point.incoming is not None:
                link = point.incoming
                record.update(
                    step=point.revision - 1, side="head", basis=link["basis"],
                    similarity_bps=link["similarity_bps"], changes="|".join(link["changes"]),
                )
                record.update({"delta_" + key: link["delta"][key] for key in METRICS})
            yield record
    # An unpaired observation concerns a specific transition. It can also
    # start or end a track on another transition. Never invent an identity.
    for index, unresolved in enumerate(review.unresolved):
        for item in unresolved:
            revision = index + (item["side"] == "head")
            yield {
                **_point(doc, revision, item["observation"]),
                "observation_status": item["status"], "step": index, "side": item["side"],
                "reason": item["reason"],
            }


def render_csv(
    document: Mapping[str, Any], *, function: str | None = None, path: str | None = None,
) -> str:
    """Export all selected observations. Only paired arrivals carry a delta."""
    validate_document(document)
    review = select(document, show_unchanged=True, function=function, path=path)
    shared = {
        "metrolith_evolution_format_version": document["format_version"],
        "matching_contract_version": document["matching_contract_version"],
        "program_version": document["program_version"],
        "subject_key": document["subject_key"], "document_status": document["status"],
        **{key: document["request"][key] for key in ("mode", "scope", "matching")},
    }
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for item in _rows(document, review):
        writer.writerow({k: spreadsheet_cell(v) for k, v in (shared | item).items()})
    return out.getvalue()
