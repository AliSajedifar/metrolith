"""Reconcile accepted inputs with the manifest and recorded results."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .reader import ImmutableRunView


def _unattempted(row) -> bool:
    return (
        row.get("resolved_sha") is None
        and row.get("analyzed_sha") is None
        and row.get("commit_verification_state") == "not_evaluable"
        and row.get("acquisition_outcome") == "not_attempted"
        and row.get("measured_scope_inclusion") is False
    )


def input_disagreement(view: ImmutableRunView) -> str | None:
    """Identify the first contradiction before validating or replaying a Run.

    Input rows cover the entire accepted population. A fail-fast Run can have
    fewer results than planned, but no result may come from a skipped row.
    Before Artifact 1.7 the only available identity was the canonical URL.
    """
    rows = view.normalized_input
    version = view.compatibility.parsed
    if not version or version < (1, 5, 0):
        return None
    if rows is None:
        return "normalized_input.csv is missing"
    current_outcomes = version >= (1, 13, 0)
    key = "subject_key" if version >= (1, 7, 0) else "canonical_url"
    accepted = {}
    planned = {}
    duplicates = disabled = 0
    representatives = set()
    for row in rows:
        index = row.get("original_row_index")
        if type(index) is not int or not 0 <= index < len(rows) or index in accepted:
            return f"normalized_input.csv has an invalid or repeated original_row_index {index!r}"
        accepted[index] = row
        enabled = row.get("normalized_enabled")
        kind = row.get("duplicate_classification")
        subject = row.get(key)
        if not subject or type(enabled) is not bool:
            return f"normalized_input.csv row {index} lacks {key} or normalized_enabled"
        if current_outcomes and row.get("original_enabled") != ("TRUE" if enabled else "FALSE"):
            return f"normalized_input.csv row {index} has contradictory enabled flags"
        if not enabled:
            disabled += 1
        if kind == "identical_duplicate":
            duplicates += 1
            continue
        if row.get("duplicate_representative_source_row") is not None:
            return f"normalized_input.csv row {index} unexpectedly references another row"
        if kind == "duplicate_representative":
            representatives.add(index)
        elif kind != "unique":
            return f"normalized_input.csv row {index} has an invalid duplicate classification"
        if enabled:
            if subject in planned:
                return f"normalized_input.csv repeats the enabled subject {subject!r}"
            planned[subject] = row

    counts = {
        "input_row_count": len(rows),
        "skipped_disabled_count": disabled,
        "duplicate_rows_dropped": duplicates,
        "planned_repository_count": len(planned),
    }
    for field, expected in counts.items():
        declared = view.manifest.get(field)
        if type(declared) is not int or declared != expected:
            return f"normalized_input.csv implies {field}={expected}, manifest records {declared!r}"

    referenced = set()
    for index, row in accepted.items():
        kind = row["duplicate_classification"]
        if kind == "identical_duplicate":
            first = row.get("duplicate_representative_source_row")
            if (
                first not in representatives or first >= index
                or any(accepted[first].get(name) != row.get(name) for name in (
                    key, "canonical_url", "normalized_enabled", "expected_language",
                    "architecture_metadata", "requested_sha",
                ))
            ):
                return f"normalized_input.csv row {index} has an inconsistent duplicate representative"
            referenced.add(first)
            expected = "skipped_duplicate"
        elif not row["normalized_enabled"]:
            expected = "skipped_disabled"
        else:
            continue
        if (
            row.get("execution_disposition") != expected or row.get("measured_scope_inclusion")
            or (current_outcomes and not _unattempted(row))
        ):
            return f"normalized_input.csv row {index} contradicts its skipped status"
    if referenced != representatives:
        return "normalized_input.csv contains a duplicate representative with no matching duplicate"

    for result in view.repositories:
        subject = result.get("subject_key" if key == "subject_key" else "repository_url")
        row = planned.pop(subject, None)
        if row is None:
            return f"normalized_input.csv has no distinct enabled row for {subject!r}"
        # A local repository may discover its origin only after input parsing.
        if (
            row.get("canonical_url") or result.get("source_mode") == "remote_git_revision"
        ) and row.get("canonical_url") != result.get("repository_url"):
            return f"normalized_input.csv canonical_url differs from the result for {subject!r}"
        acquired = result.get("acquisition") or {}
        measured = acquired.get("analyzed_commit_sha") or None
        for field, recorded in (
            ("analyzed_sha", measured),
            ("requested_sha", result.get("requested_commit_sha") or acquired.get("requested_commit_sha")),
            ("expected_language", result.get("expected_language")),
            ("architecture_metadata", result.get("architecture_type")),
        ):
            if row.get(field) != recorded and (row.get(field) or current_outcomes):
                return f"normalized_input.csv {field} differs from the result for {subject!r}"
        # Older writers could leave outcome fields blank on successful
        # local snapshots. Do not invent missing observations for those runs.
        if current_outcomes:
            failed = result.get("analysis_status") == "failed" and not measured
            verification = acquired.get("commit_verification_status")
            if verification not in ("verified", "unverified", "mismatch", "not_applicable"):
                verification = "not_evaluable"
            for field, expected in (
                ("resolved_sha", acquired.get("resolved_commit_sha") or measured),
                ("commit_verification_state", verification),
                ("acquisition_outcome", "failed" if failed else "succeeded"),
                ("execution_disposition", "failed_acquisition" if failed else "executed"),
                ("measured_scope_inclusion", not failed),
            ):
                if row.get(field) != expected:
                    return f"normalized_input.csv {field} differs from the result for {subject!r}"
            requested = row.get("requested_sha")
            if verification == "verified" and requested and not (measured or "").startswith(requested):
                return f"normalized_input.csv requested_sha does not match the verified SHA for {subject!r}"
    if any(
        row.get("execution_disposition") != "not_attempted"
        or (current_outcomes and not _unattempted(row)) for row in planned.values()
    ):
        return "normalized_input.csv claims execution without a matching result"
    return None
