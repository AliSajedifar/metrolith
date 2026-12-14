"""Read the same canonical callable measurements as Evolution for one snapshot."""

from __future__ import annotations

import contextlib
import os
import re
from collections import defaultdict
from collections.abc import Callable, Mapping
from pathlib import Path

from modules.config import (
    COMPLEXITY_CONTRACT_VERSION,
    METRIC_CONTRACT_VERSION,
    SUPPORTED_LANGUAGES,
    AnalysisConfig,
)
from modules.evolution.evidence import CONTRACTS, callable_evidence_error, measurement_record
from modules.evolution.validation import same_json, validate_observation
from modules.repository_input import RepositorySpec
from modules.revision_source import RevisionAnalysisFailed, RevisionUnavailable, resolve_revision_pair
from modules.subject import subject_key_of
from modules.vocabularies import SourceMode

# This projection is internal to the sensitivity contract. It has no separate
# publication lifecycle and never pretends that a snapshot is a Git transition.
SNAPSHOT = "callable_snapshot"


class SnapshotError(ValueError):
    """The selected Run cannot supply trustworthy callable evidence."""


def _require(condition, message: str) -> None:
    if not condition:
        raise SnapshotError(message)


def _unique(rows, key):
    items = {}
    for row in rows:
        identity = row[key]
        _require(identity not in items, f"Duplicate {key} in Run")
        items[identity] = row
    return items


def _ledger(stream, stored, subject, key, revision):
    """Bind the CSV to the selected repository's independent JSON projection."""
    current = _unique((r for r in stream if subject_key_of(r) == subject), key)
    expected = _unique(stored, key)
    _require(current.keys() == expected.keys(), f"Ledger population mismatch for {key}")
    for identity, original in expected.items():
        row = current[identity]
        _require((row.get("analyzed_sha") or None) == revision, "Ledger revision mismatch")
        _require(all(k in row and same_json(row[k], v) for k, v in original.items()),
                 f"Run ledger disagrees with analysis.json for {key}")
    return current


def _files(view, repo, subject):
    metrics = repo["metrics"]
    revision = repo["acquisition"].get("analyzed_commit_sha") or None
    files = _ledger(view.stream_contributions(), metrics["file_contributions"],
                    subject, "relative_path", revision)
    rows = _ledger(view.stream_callables(), metrics["callable_records"],
                   subject, "callable_row_id", revision)
    grouped = defaultdict(list)
    for record in rows.values():
        grouped[record["relative_path"]].append(record)
    inventory = _unique(repo["included_source_manifest"], "relative_path")
    active = {p for p, f in files.items() if f["source_files_contribution"] == 1}
    _require(set(grouped) <= active == inventory.keys(), "Source manifest and measured files differ")
    _require(len(active) == metrics["aggregate"]["source_files"], "Source file count mismatch")
    result = []
    for path in sorted(active):
        file, members = files[path], grouped[path]
        language = file["detected_language"]
        _require(file["content_sha256"] == inventory[path].get("content_hash")
                 and language == inventory[path]["detected_language"], "File identity mismatch")
        complete = file["structural_complexity_status"] == "complete"
        count = file["callable_count"]
        if complete:
            _require(view.has_callable_artifact or count == 0, "Missing callable ledger")
            _require(count == file["methods_functions"] == len(members), "Callable population mismatch")
            _require(not callable_evidence_error(file, members), "Inconsistent measured callable")
        elif count is not None:
            _require(count == len(members), "Partial callable population mismatch")
        result.append({
            "path": path, "language": language, "content_sha256": file["content_sha256"],
            "status": "complete" if complete else "unavailable",
            "structural_status": file["structural_complexity_status"],
            "reported_count": count,
            "rows": [measurement_record(row) for row in sorted(
                members, key=lambda x: (x["start_line"], x["callable_row_id"])
            )] if complete else [],
        })
    return result


def _read(view, subject: str | None) -> dict:
    _require(view.compatibility.readable and view.finalized and view.succeeded and not view.structural_errors,
             "Provide a readable, successfully finalized Run")
    repos = _unique(view.repositories, "subject_key")
    if subject is None:
        _require(len(repos) == 1, "Use --subject-key to select one repository from a cohort Run")
        subject = next(iter(repos))
    _require(subject in repos, "Unknown Run subject key")
    repo = repos[subject]
    _require(repo.get("analysis_status") in ("complete", "partial"), "Subject has no usable analysis")
    manifest = view.manifest
    _require(manifest.get("metric_contract_version") == METRIC_CONTRACT_VERSION
             and manifest.get("complexity_contract_version") == COMPLEXITY_CONTRACT_VERSION,
             "The Run must contain the current metric and complexity contracts")
    _require(all(repo.get(k) == manifest[k] for k in (
        "artifact_schema_version", "program_version", "metric_contract_version",
        "complexity_contract_version", "exclusion_policy_version",
    )), "Repository and manifest identities differ")
    _require(view.has_contribution_ledger, "Missing file-contribution ledger")
    files = _files(view, repo, subject)
    _require(not view.structural_errors, "Structural errors in the Run")
    mode = SourceMode(repo["source_mode"])
    return {
        "format": SNAPSHOT, "subject_key": subject, "analysis_status": repo["analysis_status"],
        "source_mode": mode.value, "analysis_scope_hash": repo["analysis_scope_hash"],
        # The HEAD of a worktree is not the identity of the measured bytes.
        "commit_sha": repo["acquisition"]["analyzed_commit_sha"] if mode.is_exact_revision else None,
        **{k: manifest[k] for k in (*CONTRACTS, "program_version", "artifact_schema_version")},
        "files": files,
    }


def read_snapshot(run_directory: str | Path, *, subject_key: str | None = None) -> dict:
    """Open one finalized Run without running Git, parsers or measurement."""
    from validation.artifact_io.reader import open_run

    try:
        snapshot = _read(open_run(Path(run_directory).expanduser()), subject_key)
        validate_snapshot(snapshot)
        return snapshot
    except SnapshotError:
        raise
    except Exception as exc:
        raise SnapshotError(f"Cannot read the Run's callable evidence ({type(exc).__name__})") from exc


def _validate_snapshot_file(file: Mapping, previous: str, seen: set[str]) -> str:
    """Check a single file and record its globally unique callable IDs."""
    _require(isinstance(file, Mapping) and set(file) == {
        "path", "language", "content_sha256", "status", "structural_status", "reported_count", "rows",
    }, "Invalid snapshot file")
    path, digest, count, rows = file["path"], file["content_sha256"], file["reported_count"], file["rows"]
    _require(isinstance(path, str) and path > previous and file["language"] in SUPPORTED_LANGUAGES
             and (digest is None or re.fullmatch("[0-9a-f]{64}", digest))
             and isinstance(rows, list) and (count is None or (type(count) is int and count >= 0)),
             "Invalid or duplicate snapshot file")
    if file["status"] == "unavailable":
        _require(not rows and file["structural_status"] in ("failed", "partial", "not_applicable"),
                 "Unexpected unavailable file evidence")
        return path
    _require(file["status"] == file["structural_status"] == "complete" and digest and count == len(rows),
             "Missing snapshot measurements")
    for row in rows:
        validate_observation(row, file)
        _require(row["path"] == path and row["callable_row_id"] not in seen,
                 "Duplicate or misplaced snapshot observation")
        seen.add(row["callable_row_id"])
    return path


def validate_snapshot(data: Mapping) -> None:
    """Validate the portable projection without assuming access to the Run."""
    expected = {
        "format", "subject_key", "analysis_status", "source_mode", "analysis_scope_hash",
        "commit_sha", "program_version", "artifact_schema_version", "files", *CONTRACTS,
    }
    _require(set(data) == expected and data["format"] == SNAPSHOT, "Invalid snapshot fields")
    _require(all(isinstance(data[k], str) and data[k] for k in expected - {"commit_sha", "files"}),
             "Invalid snapshot provenance")
    _require(data["analysis_status"] in ("complete", "partial")
             and data["complexity_contract_version"] == COMPLEXITY_CONTRACT_VERSION
             and data["metric_contract_version"] == METRIC_CONTRACT_VERSION
             and re.fullmatch(r"sha256:[0-9a-f]{64}", data["analysis_scope_hash"])
             and re.fullmatch("[0-9a-f]{64}", data["exclusion_policy_sha256"]),
             "Incompatible snapshot measurement")
    mode = SourceMode(data["source_mode"])
    sha = data["commit_sha"]
    if mode.is_exact_revision:
        _require(isinstance(sha, str) and re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", sha),
                 "Invalid snapshot revision")
    else:
        _require(sha is None, "A worktree or directory cannot claim an exact revision")
    _require(isinstance(data["files"], list), "Missing snapshot files")
    previous = ""
    seen = set()
    for file in data["files"]:
        previous = _validate_snapshot_file(file, previous, seen)


def measure_snapshot(
    source: str | Path, *, config: AnalysisConfig, revision: str | None = None,
    tracked_only: bool = False, run_directories: list[Path] | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict:
    """Produce one ordinary analysis Run through Metrolith's offline pipeline."""
    from modules.benchmark_runner import run_benchmark
    from modules.preflight import PreflightRefused

    source = Path(source).expanduser().resolve()
    if not source.is_dir():
        raise RevisionUnavailable("source_directory_missing")
    if revision is not None:
        if tracked_only:
            raise ValueError("--revision and --tracked-only are mutually exclusive")
        revision = resolve_revision_pair(source, revision, revision, timeout=config.git_timeout_seconds).base.sha
    if progress:
        progress("Measuring " + (revision or "local snapshot"))
    args = ["analyze", str(source)]
    if revision:
        args += ["--revision", revision]
    if tracked_only:
        args.append("--tracked-only")
    spec = RepositorySpec(
        url="", architecture_type="unknown", local_path=str(source), revision=revision,
        tracked_only=tracked_only,
    )
    try:
        with (open(os.devnull, "w", encoding="utf-8") as sink,
              contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink)):
            summary = run_benchmark(
                repository_specs=[spec], config=config, acquisition_mode="offline", execution_mode="metrics",
                command_line_arguments=args, single_repository=True,
            )
    except PreflightRefused as exc:
        raise RevisionAnalysisFailed("snapshot_preflight_refused", exc.report.summary()) from exc
    except Exception as exc:
        raise RevisionAnalysisFailed("snapshot_analysis_failed", type(exc).__name__) from exc
    path = Path(summary["run_directory"])
    if run_directories is not None:
        run_directories.append(path)
    if progress:
        progress(f"Run {path}")
    if summary["status"] == "failed":
        raise RevisionAnalysisFailed("snapshot_analysis_failed", run_directory=path)
    data = read_snapshot(path)
    if revision and data["commit_sha"] != revision:
        raise RevisionAnalysisFailed("snapshot_revision_mismatch", run_directory=path)
    return data
