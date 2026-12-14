"""Build a standalone function-evolution document from immutable Git objects."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from time import perf_counter
from typing import Any

from modules.config import PROGRAM_VERSION, SUPPORTED_EXTENSIONS, AnalysisConfig
from modules.git_change_extractor import GitExtractionFailed, GitFileChange, extract_file_changes
from modules.local_source import LocalSourceError, _git_entries
from modules.revision_source import (
    ResolvedRevision,
    ResolvedRevisionPair,
    RevisionAnalysisFailed,
    RevisionUnavailable,
    analyze_evolution_revisions,
    first_parent_revisions,
    resolve_revision_pair,
    revision_metadata,
)
from modules.standalone_contracts import (
    EVOLUTION_FORMAT,
    EVOLUTION_FORMAT_VERSION,
    EVOLUTION_MATCHING_VERSION,
)

from .comparison import compare, overall_reasons, overall_summary, trace
from .evidence import load_snapshot
from .matching import STRATEGIES

DEFAULT_MAX_STEPS = 100


def _envelope(base: str, head: str, history: bool, matching: str, all_files: bool) -> dict[str, Any]:
    return {
        "format": EVOLUTION_FORMAT,
        "format_version": EVOLUTION_FORMAT_VERSION,
        "matching_contract_version": EVOLUTION_MATCHING_VERSION,
        "program_version": PROGRAM_VERSION,
        "request": {
            "base": base, "head": head, "matching": matching,
            "mode": "first_parent" if history else "direct",
            "scope": "all" if all_files else "changed",
        },
    }


def diagnostic_document(
    *, base: str, head: str, history: bool, matching: str, status: str, reason: str,
    all_files: bool = False,
) -> dict[str, Any]:
    """A refused question has no measurements, even if some Runs succeeded."""
    return {
        **_envelope(base, head, history, matching, all_files),
        "status": status, "reasons": [reason], "subject_key": None, "git": None,
        "revisions": [], "steps": [], "trajectories": [], "summary": None,
    }


def _initial_sources(pair: ResolvedRevisionPair, timeout: int) -> dict[str, tuple[str, str]]:
    try:
        entries = _git_entries(pair.source, pair.base.sha, timeout=timeout)
    except LocalSourceError as exc:
        raise GitExtractionFailed("source_tree_enumeration_failed") from exc
    return {path: value for path, value in entries.items()
            if Path(path).suffix.lower() in SUPPORTED_EXTENSIONS}


def _include_unchanged(
    files: tuple[GitFileChange, ...], sources: dict[str, tuple[str, str]],
) -> tuple[GitFileChange, ...]:
    """Advance the tracked source inventory using the same immutable tree diff.

    The remaining entries have the same object and mode on both sides. They
    still need two independent ledger reads. Attributes and project settings
    elsewhere in the tree can affect inclusion or measurement.
    """
    for file in files:
        if file.base_path is not None:
            sources.pop(file.base_path, None)
    stable = tuple(
        GitFileChange(path, path, "unchanged", mode, mode, oid, oid)
        for path, (mode, oid) in sorted(sources.items())
    )
    for file in files:
        if file.head_path is not None and Path(file.head_path).suffix.lower() in SUPPORTED_EXTENSIONS:
            sources[file.head_path] = file.new_mode, file.new_object
    return files + stable


def _plan(
    pair: ResolvedRevisionPair, revisions: tuple[ResolvedRevision, ...], timeout: int, all_files: bool,
):
    # One snapshot may participate in two edges. Retain the union of their
    # changed paths, but compare only this edge's population at each step.
    paths: list[dict[str, str]] = [{} for _ in revisions]
    changes = []
    sources = _initial_sources(pair, timeout) if all_files and len(revisions) > 1 else None
    for i, (left, right) in enumerate(pairwise(revisions)):
        edge = replace(pair, base=left, head=right)
        files = extract_file_changes(edge, timeout=timeout)
        if sources is not None:
            files = _include_unchanged(files, sources)
        changes.append(files)
        for file in files:
            for index, path, oid in (
                (i, file.base_path, file.old_object),
                (i + 1, file.head_path, file.new_object),
            ):
                if path is not None and paths[index].setdefault(path, oid) != oid:
                    raise GitExtractionFailed("inconsistent_tree_object")
    return changes, paths


def _measure(
    pair: ResolvedRevisionPair, revisions: tuple[ResolvedRevision, ...], config: AnalysisConfig,
    matching: str, changes, paths, commits, run_directories, progress,
):
    steps, metadata = [], []
    previous = subject = None
    measured = analyze_evolution_revisions(pair, revisions, config)
    for i, revision in enumerate(revisions):
        if progress is not None:
            progress(i + 1, len(revisions), revision.sha)
        side = next(measured, None)
        if side is None or side.revision.sha != revision.sha:
            raise RevisionAnalysisFailed("unexpected_revision")
        if run_directories is not None:
            run_directories.append(side.run_directory)
        subject = side.subject_key
        current = load_snapshot(
            side, paths[i], source=pair.source, strategy=matching, timeout=config.git_timeout_seconds,
        )
        metadata.append({**current.metadata, **commits[side.revision.sha]})
        if previous is not None:
            steps.append(compare(previous, current, changes[i - 1], matching))
        previous = current
    if next(measured, None) is not None:
        raise RevisionAnalysisFailed("unexpected_revision")
    return steps, metadata, subject


def analyze(
    source: str | Path, *, base: str, head: str, config: AnalysisConfig,
    history: bool = False, max_steps: int = DEFAULT_MAX_STEPS, matching: str = "exact",
    all_files: bool = False,
    timings: dict[str, float] | None = None,
    run_directories: list[Path] | None = None,
    progress: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Resolve once and measure each distinct commit once, oldest side first.

    The returned JSON data contains no timing or Run-directory information.
    Pass empty containers for these optional local diagnostics. Missing Git
    objects and analysis failures raise the same exceptions as Changed.
    """
    from .validation import validate_document

    if matching not in STRATEGIES:
        raise ValueError(f"Unknown matching strategy {matching!r}")
    if not base.strip() or not head.strip():
        raise ValueError("Both --base and --head require a revision")
    clock = timings if timings is not None else {}
    start = perf_counter()
    timeout = config.git_timeout_seconds
    pair = resolve_revision_pair(source, base, head, timeout=timeout, inspect_worktree=False)
    if history:
        revisions = first_parent_revisions(pair, max_steps=max_steps, timeout=timeout)
    elif pair.base.sha == pair.head.sha:
        revisions = (pair.base,)
    else:
        revisions = (pair.base, pair.head)
    commits = revision_metadata(pair.source, revisions, timeout=timeout)
    if history and any(commits[b.sha]["first_parent_sha"] != a.sha
                       for a, b in pairwise(revisions)):
        raise RevisionUnavailable("first_parent_chain_inconsistent")
    clock["resolution_seconds"] = perf_counter() - start

    start = perf_counter()
    changes, paths = _plan(pair, revisions, timeout, all_files)
    clock["tree_diffs_seconds"] = perf_counter() - start

    start = perf_counter()
    steps, metadata, subject = _measure(
        pair, revisions, config, matching, changes, paths, commits, run_directories, progress,
    )
    clock["measurement_and_matching_seconds"] = perf_counter() - start

    start = perf_counter()
    tracks = trace(steps)
    reasons = overall_reasons(metadata, steps)
    document = {
        **_envelope(base, head, history, matching, all_files),
        "status": "partial" if reasons else "complete",
        "reasons": reasons, "subject_key": subject,
        "git": {
            "base_sha": pair.base.sha, "head_sha": pair.head.sha,
            "ancestry": pair.ancestry, "shallow_repository": pair.shallow_repository,
            "uncommitted_content_excluded": True,
        },
        "revisions": metadata, "steps": steps, "trajectories": tracks,
        "summary": overall_summary(steps, tracks),
    }
    validate_document(document)
    clock["trajectories_and_validation_seconds"] = perf_counter() - start
    return document
