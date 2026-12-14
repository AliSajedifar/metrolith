"""``metrolith validate --schema-only`` (plan section 7.6).

Structural validation checks shape, types, enums, version, lifecycle variant,
bounds, and encoding. It does **not** check cross-artifact equality, count and
status reconciliation, policy agreement, normalized-input invariants,
contribution sums, the semantic hash, or timing consistency.

The report says so in a dedicated field rather than leaving a reader to infer
that a structural pass means the run is valid. A schema pass is not semantic
validity (plan section 3.2).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# Documents checked when present, with the JSON root type each one declares.
# `analysis.json` is an array of repository results; the rest are objects. A
# missing optional projection degrades to an explicit warning rather than an
# exception (plan section 4.3).
SINGLE_DOCUMENTS = (
    ("run_manifest", "run_manifest.json", True, dict),
    ("run_status", "run_status.json", True, dict),
    ("environment", "environment.json", True, dict),
    ("analysis", "analysis.json", True, list),
)


def schema_only_report(run_directory: Path) -> dict[str, Any]:
    """Structurally validate one run directory and report explicitly."""
    from validation.artifact_io import known_exceptions, schema_store
    from validation.artifact_io.compatibility import (
        check_inventory_pairing,
        classify_artifact_schema,
    )
    from validation.artifact_io.errors import ArtifactStructureError
    from validation.artifact_io.strict_json import load_document

    run = Path(run_directory)
    violations: list[dict[str, Any]] = []
    warnings: list[str] = []
    checked: list[str] = []

    # The manifest is first. It selects the contract for every following
    # document, including its own. Process each document in this call so a
    # large analysis and all of its per-repository copies never coexist here.
    declared: Any = None
    satisfies_current_schema = True
    accepted: list[dict[str, Any]] = []

    def check(logical: str, relative: str, root_type: type = dict) -> None:
        nonlocal declared, satisfies_current_schema
        try:
            document = load_document(run / relative, relative, expect=root_type)
        except ArtifactStructureError as exc:
            violations.append(exc.as_dict())
            satisfies_current_schema = False
            return
        checked.append(relative)
        if logical == "run_manifest":
            declared = document.get("artifact_schema_version")
            pairing = check_inventory_pairing(
                classify_artifact_schema(declared), document.get("inventory_schema_version")
            )
            if pairing:
                warnings.append(pairing)

        # A known 1.5 defect can satisfy 1.6 literally. Always check the
        # declared contract before considering native compatibility separately.
        name = schema_store.schema_name_for(logical, declared)
        found = schema_store.validate_document(name, document, relative)
        if satisfies_current_schema:
            current = found if logical == name else schema_store.validate_document(
                logical, document, relative
            )
            satisfies_current_schema = not current
        if found:
            real, waived = known_exceptions.partition(
                logical, found, document, declared_artifact_schema=declared
            )
            violations.extend(error.as_dict() for error in real)
            accepted.extend(item.as_dict() for item in waived)

    for logical, filename, mandatory, root_type in SINGLE_DOCUMENTS:
        if (run / filename).exists():
            check(logical, filename, root_type)
        elif mandatory:
            satisfies_current_schema = False
            violations.append({
                "code": "artifact_missing",
                "artifact": filename,
                "message": "mandatory artifact is absent",
            })
        else:
            warnings.append(f"optional projection {filename} is absent")

    verdict = classify_artifact_schema(declared)
    for family, logical in (("file_inventory", "file_inventory"),
                            ("repositories", "repository_document")):
        directory = run / family
        if not directory.is_dir():
            warnings.append(f"optional projection directory {family}/ is absent")
            continue
        for path in sorted(directory.glob("*.json")):
            check(logical, f"{family}/{path.name}")

    # Three outcomes, never two. Reporting a waived historical artifact as
    # "schema valid" would launder a known schema defect into a guarantee, so
    # acceptance is a distinct result even though it shares a success exit code.
    if violations:
        result = "invalid"
    elif accepted:
        result = "accepted_under_known_1_5_compatibility_exception"
    else:
        result = "schema_valid"

    return {
        "passed": not violations,
        "result": result,
        # Which contract literal validity was judged against. Always the version
        # the artifact declares.
        "schema_contract_evaluated": declared,
        # A separate compatibility fact, deliberately not folded into `result`:
        # whether the *current* schema would also accept these bytes. False for
        # an older generation is expected, not a defect.
        "satisfies_current_schema": satisfies_current_schema,
        "result_meanings": {
            "schema_valid": "every document satisfied its schema literally",
            "accepted_under_known_1_5_compatibility_exception": (
                "no literal violation remains once documented defects in the "
                "frozen Artifact Schema 1.5.0 are excepted; this is NOT literal "
                "schema validity"
            ),
            "invalid": "at least one violation is not covered by any exception",
        },
        # A waived document is NOT schema-valid. It is accepted under a
        # documented, exactly-scoped exception against a frozen schema that is
        # itself defective, and it is reported separately so no reader can
        # mistake acceptance for conformance.
        "accepted_compatibility_exceptions": accepted,
        "accepted_compatibility_exception_count": len(accepted),
        "compatibility_exception_note": (
            "Entries under accepted_compatibility_exceptions are NOT schema-valid. "
            "They are accepted under known defects in the frozen Artifact Schema "
            "1.5.0, each identified by issue id. See "
            "validation/artifact_io/known_exceptions.py."
        ) if accepted else None,
        "mode": "schema_only",
        "semantic_validity_assessed": False,
        "semantic_validity_note": (
            "Semantic validity was NOT assessed. This report covers structural "
            "conformance only: shape, types, enums, declared version, lifecycle "
            "variant, bounds, and encoding. Cross-artifact equality, count and "
            "status reconciliation, policy agreement, normalized-input invariants, "
            "contribution sums, the semantic hash, and timing consistency were not "
            "checked. Run `metrolith validate` without --schema-only for those."
        ),
        "run_directory": str(run),
        "artifact_schema_compatibility": verdict.as_dict(),
        "documents_checked": sorted(checked),
        "document_count": len(checked),
        "violation_count": len(violations),
        "violations": violations,
        "warnings": warnings,
    }


def render_text(report: dict[str, Any], *, details: bool = False) -> str:
    """Render schema-only and semantic reports with the same human vocabulary."""

    passed = bool(report.get("passed"))
    lines = [
        f"Metrolith validate: {'valid' if passed else 'invalid'}",
        f"Run: {report.get('run_id') or 'not supplied'}",
        f"Status: {report.get('run_status') or report.get('result') or 'not supplied'}",
    ]
    violations = report.get("violations") or []
    failures = report.get("failures") or []
    warnings = report.get("warnings") or []
    if violations:
        lines.append(f"Violations ({len(violations)}):")
        for item in violations:
            if isinstance(item, dict):
                lines.append(
                    f"- {item.get('code') or 'invalid'}: {item.get('message') or item}"
                )
            else:
                lines.append(f"- {item}")
    if failures:
        lines.append(f"Failures ({len(failures)}):")
        lines.extend(f"- {item}" for item in failures)
    if warnings:
        lines.append(f"Warnings ({len(warnings)}):")
        lines.extend(f"- {item}" for item in warnings)
    if passed and not warnings:
        lines.append("No validation violation or warning was found.")
    if details:
        documents = report.get("documents_checked") or []
        if documents:
            lines.append(f"Documents checked ({len(documents)}):")
            lines.extend(f"- {item}" for item in documents)
        if report.get("semantic_validity_note"):
            lines.append(str(report["semantic_validity_note"]))
        if report.get("semantic_sha256"):
            lines.append(f"Semantic SHA-256: {report['semantic_sha256']}")
    lines.append(
        "Next: metrolith report RUN" if passed else "Next: metrolith explain RUN"
    )
    return "\n".join(lines)
