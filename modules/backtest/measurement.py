"""Build a compact, replayable history using Metrolith's existing file metrics."""

from __future__ import annotations

import hashlib
import sys
import warnings
from collections import defaultdict
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path, PurePosixPath

from modules.config import (
    COMPLEXITY_CONTRACT_VERSION,
    PROGRAM_VERSION,
    SUPPORTED_EXTENSIONS,
)
from modules.core_metrics import _analyze_file, _callable_rows
from modules.evolution.evidence import (
    FileEvidence,
    Observation,
    _bind_bodies,
    measurement_record,
    symbol_of,
)
from modules.evolution.matching import Candidate
from modules.inventory import GitBlobInventory, _pruned_directory_reason
from modules.source_frontend import ParserRegistry

from .history import (
    CONFIG,
    MAX_ENTRIES,
    PARSER_PACKAGES,
    object_sizes,
    selected,
    timeline,
    valid_path,
    verified_blobs,
)
from .settings import DEFAULT_MAX_STEPS


def _parser_versions():
    versions = {}
    for package in PARSER_PACKAGES:
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = None
    return versions


def _pruned(path, policy):
    for parent in reversed(path.parents):
        if parent.name:
            reason = _pruned_directory_reason(parent, policy)
            if reason:
                return reason
    return None


def _signals(repo, inventory, objects, sizes, timeout):
    """Only explicit in-tree JavaScript configuration can enable the TSX fallback."""
    by_id = defaultdict(set)
    for path, oid in objects:
        if path.name.lower() in CONFIG and (
            path.name.lower() == ".flowconfig" or sizes[oid] <= 1024 * 1024
        ):
            by_id[oid].add(path)
    result = {}
    for oid, data in verified_blobs(
        repo, {i: sizes[i] for i in by_id if sizes[i] <= 1024 * 1024}, timeout
    ):
        for path in by_id[oid]:
            evidence = inventory.dialect_signals(Path(path), data)
            if evidence:
                result[path.as_posix(), oid] = evidence
    for oid, paths in by_id.items():
        if sizes[oid] > 1024 * 1024:
            for path in paths:
                if path.name.lower() == ".flowconfig":
                    result[path.as_posix(), oid] = inventory.dialect_signals(Path(path), b"")
    return result


def _catalog(commits, changes, include, exclude, signals):
    """Intern versions in first-appearance order. Never use a future ID to rank."""
    index, active = {}, {}
    observations = []
    context, javascript = {}, set()
    cells = 0
    for commit, patch in zip(commits, changes, strict=True):
        had_dialect = bool(context)
        changed, removed = set(), []
        for name, entry in patch.items():
            context.pop(name, None)
            if entry is None:
                if name in active:
                    del active[name]
                    javascript.discard(name)
                    removed.append(name)
                continue
            kind, oid = entry
            if kind == "file" and (name, oid) in signals:
                context[name] = signals[name, oid]
            language = SUPPORTED_EXTENSIONS.get(PurePosixPath(name).suffix.lower())
            if language is not None and selected(name, include, exclude):
                active[name] = kind, oid, language
                changed.add(name)
                if language == "JavaScript":
                    javascript.add(name)
        if had_dialect != bool(context):
            changed.update(javascript)
        cells += len(changed) + len(removed) + len(context)
        if cells > MAX_ENTRIES:
            raise ValueError(
                "Too many file or dialect changes. Narrow --include or shorten history."
            )
        dialect = (
            [item for name in sorted(context) for item in context[name]]
            if changed & javascript
            else []
        )
        current = []
        for path in sorted(changed):
            kind, oid, language = active[path]
            js = language == "JavaScript" and bool(dialect)
            key = path, kind, oid, js
            if key not in index:
                index[key] = len(index)
                observations.append((key, dialect if js else []))
            current.append(index[key])
        commit.update(changed=current, removed=sorted(removed), dialect_paths=sorted(context))
    return observations


def _file_record(key):
    path, kind, oid, js = key
    return {
        "path": path,
        "language": SUPPORTED_EXTENSIONS[PurePosixPath(path).suffix.lower()],
        "file_kind": kind,
        "git_object_id": oid,
        "typed_javascript": js,
        "status": "complete",
        "reason": None,
        "content_sha256": None,
        "rows": [],
    }


def _measure(file, data, dialect, inventory, parser):
    path = file["path"]
    file["content_sha256"] = hashlib.sha256(data).hexdigest()
    try:
        with warnings.catch_warnings(action="ignore", category=SyntaxWarning):
            record = inventory.classify(Path(path), data)
            if not record.included_in_metrics:
                file.update(
                    status="excluded", reason=record.exclusion_reason or "outside_metric_scope"
                )
                return
            record.typed_javascript_dialect_evidence = dialect
            analysis = _analyze_file(record, data, parser, inventory, retain_syntax=True)
    except (UnicodeError, RecursionError, OverflowError, LookupError) as exc:
        file.update(status="unavailable", reason="source_" + type(exc).__name__)
        return
    if analysis.structural_complexity_status != "complete":
        file.update(
            status="unavailable",
            reason=analysis.error_category or "structural_measurement_unavailable",
        )
        return
    projected = [measurement_record(r, "exact") for r in _callable_rows(record, analysis)]
    rows = [Observation(row, Candidate(symbol_of(row))) for row in projected]
    evidence = FileEvidence(path, file["language"], file["content_sha256"], "complete", None, rows)
    _bind_bodies(evidence, data, parser, "exact", syntax=analysis.syntax)
    file["rows"] = sorted(projected, key=lambda row: row["callable_row_id"])


def measure(
    source,
    *,
    config,
    base=None,
    head="HEAD",
    max_steps=DEFAULT_MAX_STEPS,
    include=(),
    exclude=(),
    progress=None,
):
    """Read pinned commits. No worktree, remote access or persisted Runs are needed."""
    repo = Path(source).expanduser().resolve()
    timeout = config.git_timeout_seconds
    include, exclude = sorted(set(include)), sorted(set(exclude))
    if not all(valid_path(p) for p in (*include, *exclude)):
        raise ValueError(
            "Include and exclude roots must be repository-relative paths with forward slashes"
        )
    if progress:
        progress("Resolving first-parent history")
    commits, changes, shallow = timeline(repo, base, head, max_steps, include, exclude, timeout)
    policy = config.exclusion_policy
    inventory = GitBlobInventory(repo, config)
    pruned = {p: _pruned(Path(p), policy) for patch in changes for p in patch}
    objects = {
        (PurePosixPath(p), entry[1])
        for patch in changes
        for p, entry in patch.items()
        if entry is not None and entry[0] == "file" and not pruned[p]
    }
    sizes = object_sizes(repo, {oid for _, oid in objects}, timeout)
    signals = _signals(repo, inventory, objects, sizes, timeout)
    catalog = _catalog(commits, changes, include, exclude, signals)
    files = [_file_record(key) for key, _ in catalog]
    by_id = defaultdict(list)
    for i, file in enumerate(files):
        kind, oid = file["file_kind"], file["git_object_id"]
        if kind != "file":
            file.update(status="excluded", reason=f"git_{kind}")
        elif pruned[file["path"]]:
            file.update(status="excluded", reason=pruned[file["path"]])
        elif sizes[oid] > config.max_source_file_size_bytes:
            file.update(status="unavailable", reason="source_size_limit")
        else:
            by_id[oid].append(i)
    parser = ParserRegistry()
    if progress:
        progress(f"{len(commits)} commits, {len(files)} file versions, {len(by_id)} source blobs")
    required = {oid: sizes[oid] for oid in by_id}
    for n, (oid, data) in enumerate(verified_blobs(repo, required, timeout), 1):
        for i in by_id[oid]:
            _measure(files[i], data, catalog[i][1], inventory, parser)
        if progress and (n == 1 or n % 50 == 0 or n == len(by_id)):
            progress(f"Measured {n}/{len(by_id)} source blobs")
    return {
        "kind": "git_blobs",
        "origin_sha256": None,
        "upstream_partial": False,
        "program_version": PROGRAM_VERSION,
        "python_version": sys.version.split()[0],
        "parser_versions": _parser_versions(),
        "base": base,
        "head": head,
        "shallow": shallow,
        "include": list(include),
        "exclude": list(exclude),
        "max_source_bytes": config.max_source_file_size_bytes,
        "contracts": {
            "metric_contract_version": config.metric_contract_version,
            "complexity_contract_version": COMPLEXITY_CONTRACT_VERSION,
            "exclusion_policy_version": config.exclusion_policy_version,
            "exclusion_policy_sha256": config.exclusion_policy_sha256,
        },
        "revisions": commits,
        "files": files,
    }
