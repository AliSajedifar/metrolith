"""Evidence validation and the offline bridge from complete Evolution histories."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import PurePosixPath

from modules import evolution
from modules.config import (
    COMPLEXITY_CONTRACT_VERSION,
    METRIC_CONTRACT_VERSION,
    SUPPORTED_EXTENSIONS,
)
from modules.evolution.evidence import CONTRACTS
from modules.evolution.validation import validate_observation
from modules.sensitivity.analysis import evidence_hash

from .history import (
    CONFIG,
    MAX_ENTRIES,
    PARSER_PACKAGES,
    selected,
    valid_path,
)
from .settings import MAX_STEPS


def _check(test, reason):
    if not test:
        raise ValueError(reason)


def _keys(data, fields):
    _check(isinstance(data, dict) and set(data) == set(fields.split()), f"Expected fields {fields}")


def _text(x):
    return isinstance(x, str) and bool(x.strip())


def _sha(value, width=64):
    return (
        _text(value)
        and len(value) == width
        and value != "0" * width
        and re.fullmatch("[0-9a-f]+", value)
    )


def _paths(data):
    return isinstance(data, list) and all(valid_path(p) for p in data) and sorted(set(data)) == data


def _file(file, source, width):
    _keys(
        file,
        "path language file_kind git_object_id typed_javascript status reason content_sha256 rows",
    )
    p, status, rows = file["path"], file["status"], file["rows"]
    git = source["kind"] == "git_blobs"
    _check(
        valid_path(p)
        and selected(p, source["include"], source["exclude"])
        and _sha(file["git_object_id"], width),
        "Invalid file provenance",
    )
    _check(
        isinstance(rows, list) and type(file["typed_javascript"]) is bool, "Invalid file evidence"
    )
    if git:
        _check(
            file["file_kind"] in ("file", "symlink", "submodule")
            and (file["file_kind"] == "file" or status == "excluded"),
            "Invalid source kind",
        )
        if file["file_kind"] != "file":
            expected = "git_" + file["file_kind"]
            _check(
                file["reason"] == expected and file["content_sha256"] is None,
                "Invalid non-file exclusion",
            )
    else:
        _check(
            file["file_kind"] is None and not file["typed_javascript"], "Invalid imported file kind"
        )
    language = SUPPORTED_EXTENSIONS.get(PurePosixPath(p).suffix.lower())
    _check(
        (language is not None and file["language"] == language)
        or (not git and status != "complete" and file["language"] is None),
        "File language does not match the source extension",
    )
    sha = file["content_sha256"]
    _check(not file["typed_javascript"] or language == "JavaScript", "Invalid dialect marker")
    if status != "complete":
        _check(
            status in ("excluded", "unavailable")
            and not rows
            and _text(file["reason"])
            and (sha is None or _sha(sha)),
            "Invalid excluded or unavailable file",
        )
        return
    _check(_sha(sha) and file["reason"] is None and language is not None, "Missing measured bytes")
    previous = ""
    for row in rows:
        validate_observation(row, file, "exact")
        _check(
            row["path"] == p and row["callable_row_id"] > previous,
            "Duplicate, unordered or detached observation",
        )
        previous = row["callable_row_id"]


def _revisions(source, width, git):
    previous, seen, active, encountered = None, set(), {}, set()
    files = source["files"]
    # Track dialect counts incrementally, including commits with no source changes.
    javascript = [0, 0]

    def update(index, delta):
        if index is not None and files[index]["language"] == "JavaScript":
            javascript[int(files[index]["typed_javascript"])] += delta

    for rev in source["revisions"]:
        _keys(
            rev,
            "commit_sha tree_sha first_parent_sha committed_at_unix changed removed dialect_paths "
            "scope_entries scope_exits",
        )
        sha, parent, stamp = rev["commit_sha"], rev["first_parent_sha"], rev["committed_at_unix"]
        _check(
            _sha(sha, width)
            and sha not in seen
            and _sha(rev["tree_sha"], width)
            and (parent is None or _sha(parent, width))
            and sha != parent
            and (previous is None or parent == previous)
            and (stamp is None or (type(stamp) is int and stamp >= 0)),
            "Invalid first-parent revision evidence",
        )
        previous = sha
        seen.add(sha)
        changed, removed, context = rev["changed"], rev["removed"], rev["dialect_paths"]
        entering, leaving = rev["scope_entries"], rev["scope_exits"]
        _check(
            _paths(removed)
            and _paths(context)
            and isinstance(changed, list)
            and (git or not context)
            and all(PurePosixPath(p).name.lower() in CONFIG for p in context),
            "Invalid snapshot delta",
        )
        _check(
            _paths(entering)
            and _paths(leaving)
            and set(leaving) <= set(removed)
            and (
                not (entering or leaving)
                or (len(seen) > 1 and (source["include"] or source["exclude"]))
            ),
            "Invalid scope crossing",
        )
        for p in removed:
            _check(p in active, "Removed path was absent")
            update(active.pop(p), -1)
        last = ""
        deleted = set(removed)
        added = set()
        for i in changed:
            _check(type(i) is int and 0 <= i < len(files), "Invalid file version index")
            p = files[i]["path"]
            _check(last < p and p not in deleted and active.get(p) != i, "Conflicting file version")
            if i not in encountered:
                _check(i == len(encountered), "File versions must follow first appearance")
                encountered.add(i)
            if p not in active:
                added.add(p)
            update(active.get(p), -1)
            update(i, 1)
            last, active[p] = p, i
        _check(set(entering) <= added, "Scope entry must be a file addition")
        _check(
            javascript[int(not context)] == 0,
            "JavaScript dialect context changed without remeasurement",
        )
    _check(source["revisions"][0]["first_parent_sha"] not in seen, "Cyclic first-parent chain")
    _check(len(encountered) == len(files), "Unreferenced file versions")


def validate_source(source):
    """Check internal provenance and accounting. Git authenticity needs the objects."""
    _keys(
        source,
        "kind origin_sha256 program_version python_version parser_versions base head shallow include exclude "
        "max_source_bytes contracts revisions files upstream_partial",
    )
    git = source["kind"] == "git_blobs"
    _check(
        (git or source["kind"] == "evolution")
        and _text(source["program_version"])
        and type(source["upstream_partial"]) is bool,
        "Invalid history origin",
    )
    if git:
        parsers = source["parser_versions"]
        _check(
            isinstance(parsers, dict)
            and set(parsers) == set(PARSER_PACKAGES)
            and all(v is None or _text(v) for v in parsers.values()),
            "Invalid parser metadata",
        )
        _check(
            source["origin_sha256"] is None
            and _text(source["python_version"])
            and type(source["max_source_bytes"]) is int
            and source["max_source_bytes"] > 0
            and not source["upstream_partial"],
            "Invalid Git measurement metadata",
        )
    else:
        _check(
            _sha(source["origin_sha256"])
            and source["python_version"] is None
            and source["parser_versions"] is None
            and source["max_source_bytes"] is None
            and not source["include"]
            and not source["exclude"],
            "Invalid imported history origin",
        )
    _check(
        _text(source["head"])
        and (source["base"] is None or _text(source["base"]))
        and type(source["shallow"]) is bool
        and _paths(source["include"])
        and _paths(source["exclude"]),
        "Invalid history parameters",
    )
    contracts = source["contracts"]
    _keys(contracts, " ".join(CONTRACTS))
    _check(
        contracts["complexity_contract_version"] == COMPLEXITY_CONTRACT_VERSION
        and contracts["metric_contract_version"] == METRIC_CONTRACT_VERSION
        and _text(contracts["exclusion_policy_version"])
        and _sha(contracts["exclusion_policy_sha256"]),
        "Incompatible metric or exclusion contracts",
    )
    revs, files = source["revisions"], source["files"]
    _check(
        isinstance(revs, list)
        and 1 <= len(revs) <= MAX_STEPS + 1
        and isinstance(files, list)
        and len(files) <= MAX_ENTRIES,
        "Invalid history length or file catalog",
    )
    width = len(revs[0]["commit_sha"])
    _check(width in (40, 64), "Expected SHA-1 or SHA-256 object IDs")
    versions, content = set(), {}
    for file in files:
        _file(file, source, width)
        if git:
            oid, sha = file["git_object_id"], file["content_sha256"]
            key = file["path"], file["file_kind"], oid, file["typed_javascript"]
            _check(key not in versions, "Duplicate file version")
            versions.add(key)
            if sha is not None:
                _check(content.setdefault(oid, sha) == sha, "Inconsistent blob content hash")
    _revisions(source, width, git)


def _side(step, side):
    rows = defaultdict(list)
    for link in step["matches"]:
        row = link[side]
        rows[row["path"]].append(row)
    for entry in step["unresolved"]:
        if entry["side"] == side:
            row = entry["observation"]
            rows[row["path"]].append(row)
    for unit in step["files"]:
        file = unit[side]
        if file is None or PurePosixPath(file["path"]).suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        yield {
            **{
                k: file[k]
                for k in ("path", "language", "git_object_id", "content_sha256", "status", "reason")
            },
            "file_kind": None,
            "typed_javascript": False,
            "rows": sorted(rows[file["path"]], key=lambda r: r["callable_row_id"]),
        }


def from_evolution(doc):
    """Rebuild the eligible universe, including unmatched sides of additions and deletions."""
    evolution.validate_document(doc)
    request = doc["request"]
    if (
        request["mode"] != "first_parent"
        or request["scope"] != "all"
        or request["matching"] == "symbol"
        or not doc["steps"]
    ):
        raise ValueError(
            "Supply evolution --history --all-files with body evidence (exact or similar)"
        )
    contracts = {k: doc["revisions"][0][k] for k in CONTRACTS}
    files, revisions, lookup, previous = [], [], {}, {}
    for i, rev in enumerate(doc["revisions"]):
        _check(
            all(rev[k] == v for k, v in contracts.items()),
            "Incompatible contracts across revisions",
        )
        current = {}
        edge = doc["steps"][max(i - 1, 0)]
        items = _side(edge, "head" if i else "base")
        for file in sorted(items, key=lambda x: x["path"]):
            digest = evidence_hash(file)
            if digest not in lookup:
                lookup[digest] = len(files)
                files.append(file)
            current[file["path"]] = lookup[digest]
        revisions.append(
            {
                **{
                    k: rev[k]
                    for k in ("commit_sha", "tree_sha", "first_parent_sha", "committed_at_unix")
                },
                "changed": [v for p, v in current.items() if previous.get(p) != v],
                "removed": sorted(previous.keys() - current.keys()),
                "dialect_paths": [],
                "scope_entries": [],
                "scope_exits": [],
            }
        )
        previous = current
    return {
        "kind": "evolution",
        "origin_sha256": evidence_hash(doc),
        "program_version": doc["program_version"],
        "python_version": None,
        "parser_versions": None,
        "upstream_partial": doc["status"] == "partial",
        "base": request["base"],
        "head": request["head"],
        "shallow": doc["git"]["shallow_repository"],
        "include": [],
        "exclude": [],
        "max_source_bytes": None,
        "contracts": contracts,
        "revisions": revisions,
        "files": files,
    }
