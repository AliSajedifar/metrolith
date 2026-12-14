"""Check internal consistency without loading the repository or trusting Git refs.

The exact tiers are replayable from the document. Checking the syntax hashes,
the optional shingle scores or the actual Git ancestry requires source objects.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from modules.callable_analysis.model import (
    BASIS_POSITIONAL,
    BASIS_QUALIFIED,
    BASIS_QUALIFIED_WITH_SIGNATURE,
    CALLABLE_KINDS,
    CallableRecord,
    compute_row_id,
)
from modules.config import SUPPORTED_LANGUAGES
from modules.standalone_contracts import (
    EVOLUTION_FORMAT,
    EVOLUTION_FORMAT_VERSION,
    EVOLUTION_MATCHING_VERSION,
)
from modules.vocabularies import KNOWN_ANALYSIS_STATUSES

from .comparison import (
    AMBIGUOUS,
    changes,
    contract_errors,
    deltas,
    edge_reasons,
    file_comparison_reason,
    file_reports,
    overall_reasons,
    overall_summary,
    summarize,
    trace,
)
from .evidence import CC, CONTRACTS, METRICS, symbol_of
from .matching import (
    MAX_SHINGLES,
    MIN_MARGIN,
    MIN_SHINGLES,
    MIN_SIMILARITY,
    STRATEGIES,
    Body,
    Candidate,
    dice_bps,
    match,
)


class EvolutionInvariantError(ValueError):
    """A document violates the evolution format or its accounting rules."""


def _check(condition: Any, message: str) -> None:
    if not condition:
        raise EvolutionInvariantError(message)


def _keys(value: Any, expected: str) -> None:
    _check(isinstance(value, Mapping) and set(value) == set(expected.split()),
           f"Expected fields {expected}")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _digest(value: Any, length: int = 64) -> bool:
    return _text(value) and len(value) == length and bool(re.fullmatch("[0-9a-f]+", value))


def same_json(left: Any, right: Any) -> bool:
    """JSON equality with actual integer counts, excluding booleans and floats."""
    if isinstance(right, dict):
        return (isinstance(left, Mapping) and left.keys() == right.keys()
                and all(same_json(left[k], v) for k, v in right.items()))
    if isinstance(right, list):
        return (isinstance(left, list) and len(left) == len(right)
                and all(same_json(a, b) for a, b in zip(left, right, strict=True)))
    return type(left) is type(right) and left == right


def _row_identity(row: Mapping) -> None:
    sig, ordinal = row["signature_discriminator"], row["ordinal"]
    _check(_text(row["name"]) and _text(row["qualified_name"])
           and row["callable_kind"] in CALLABLE_KINDS and (sig is None or _text(sig)),
           "Invalid callable identity")
    basis = BASIS_QUALIFIED_WITH_SIGNATURE if sig else BASIS_QUALIFIED
    if ordinal is not None:
        _check(type(ordinal) is int and ordinal >= 0, "Invalid positional ordinal")
        basis = BASIS_POSITIONAL
    identity = CallableRecord(row["name"], row["qualified_name"], row["callable_kind"], sig, ordinal)
    _check(row["row_id_basis"] == basis
           and row["callable_row_id"] == compute_row_id(identity, row["path"], row["language"]),
           "Invalid side-local row identity")


def _location_and_body(row: Mapping, strategy: str) -> None:
    start, end = row["start_line"], row["end_line"]
    a, b = row["body_start_line"], row["body_end_line"]
    _check(type(start) is int and type(end) is int and 1 <= start <= end
           and type(row["location_maps_to_original_source"]) is bool
           and ((a is None and b is None) or
                (type(a) is int and type(b) is int and start <= a <= b <= end)),
           "Invalid callable span")
    status = row["body_status"]
    _check((strategy == "symbol" and status == "not_requested") or
           (strategy != "symbol" and status in {
               "available", "blob_mismatch", "unmapped", "no_unique_syntax", "unavailable",
           }), "Body status inconsistent with strategy")
    if status == "available":
        _check(row["location_maps_to_original_source"] and a and _digest(row["body_sha256"]),
               "Invalid syntax fingerprint")
    else:
        _check(row["body_sha256"] is None, "A body without evidence has a digest")


def validate_observation(row: Mapping, file: Mapping, strategy: str = "symbol") -> None:
    """Check a single callable and its structural measurements within a file."""
    _keys(row, "path language callable_row_id row_id_basis callable_kind name qualified_name "
          "signature_discriminator ordinal start_line end_line body_start_line body_end_line "
          "location_maps_to_original_source metrics body_status body_sha256")
    _check(file["status"] == "complete" and row["language"] == file["language"],
           "Observation outside the measured population")
    _row_identity(row)
    _location_and_body(row, strategy)
    metrics = row["metrics"]
    _keys(metrics, " ".join(METRICS))
    for key, value in metrics.items():
        if key in ("nloc", "formal_parameter_count") and value is None:
            continue
        _check(type(value) is int and value >= 0, f"Invalid measurement {key}")
    _check(metrics[CC] == 1 + metrics["decision_point_count"] + metrics["boolean_operator_count"],
           "Cyclomatic decomposition does not reconcile")


def _file_identity(value, inventory, width):
    path, status = value["path"], value["status"]
    _check(_text(path) and path not in inventory and _digest(value["git_object_id"], width)
           and value["git_object_id"] != "0" * width, "Missing, duplicate or unbound Git file")
    _check(status in ("complete", "excluded", "unavailable")
           and (value["content_sha256"] is None or _digest(value["content_sha256"])),
           "Invalid file evidence")
    if status == "complete":
        _check(value["reason"] is None and value["language"] in SUPPORTED_LANGUAGES
               and value["content_sha256"], "Incomplete measured file")
    else:
        _check(_text(value["reason"]), "Missing exclusion or failure reason")
    inventory[path] = value
    return {k: value[k] for k in (
        "path", "status", "reason", "content_sha256", "language", "git_object_id",
    )}


def _file_kind(kind: str, a: Mapping | None, b: Mapping | None) -> None:
    if kind in ("added", "deleted"):
        _check((a is None) == (kind == "added") and (b is None) == (kind == "deleted"),
               "Invalid file addition or deletion")
    elif kind == "renamed_exact":
        _check(a and b and a["path"] != b["path"] and a["git_object_id"] == b["git_object_id"],
               "Invalid exact rename")
    elif kind == "unchanged":
        _check(a and b and a["path"] == b["path"] and a["git_object_id"] == b["git_object_id"]
               and not (a["status"] == b["status"] == "excluded"), "Invalid unchanged source")
    else:
        _check(kind in ("modified", "type_changed") and a and b and a["path"] == b["path"],
               "Invalid file modification")


def _units(files: list, blocked: bool, width: int):
    units, renames = [], {}
    inventories = {"base": {}, "head": {}}
    unavailable = {"base": {}, "head": {}}
    for file in files:
        kind = file["change_kind"]
        unit = {"change_kind": kind}
        for side in inventories:
            value = file[side]
            unit[side] = None if value is None else _file_identity(value, inventories[side], width)
        a, b = unit["base"], unit["head"]
        _file_kind(kind, a, b)
        reason = file_comparison_reason(a, b, blocked)
        if reason and (blocked or (a and b)):
            for side in inventories:
                if unit[side]:
                    unavailable[side][unit[side]["path"]] = reason
        if kind == "renamed_exact" and not reason:
            renames[a["path"]] = b["path"]
        unit["comparison_unavailable_reason"] = reason
        units.append(unit)
    return units, inventories, unavailable, renames


def _similarity(link: Mapping) -> None:
    evidence = link["similarity_evidence"]
    _keys(evidence, "base_triples head_triples shared_triples base_runner_up_bps head_runner_up_bps")
    x, y = evidence["base_triples"], evidence["head_triples"]
    shared = evidence["shared_triples"]
    score = link["similarity_bps"]
    _check(all(type(count) is int and MIN_SHINGLES <= count <= MAX_SHINGLES for count in (x, y))
           and type(shared) is int and 0 <= shared <= min(x, y), "Invalid syntax triple counts")
    _check(type(score) is int and score >= MIN_SIMILARITY and score == dice_bps(shared, x, y),
           "Invalid similarity score")
    for key in ("base_runner_up_bps", "head_runner_up_bps"):
        runner = evidence[key]
        _check(runner is None or (type(runner) is int and 0 <= runner <= score - MIN_MARGIN),
               "Insufficient similarity margin")


def _observations(links, unresolved, inventories, unavailable, strategy):
    rows = {"base": {}, "head": {}}
    pending = {"base": [], "head": []}
    groups = defaultdict(list)

    def observe(side, row):
        path, key = row["path"], row["callable_row_id"]
        _check(side in rows and path in inventories[side] and key not in rows[side],
               "Duplicate observation or missing file")
        validate_observation(row, inventories[side][path], strategy)
        rows[side][key] = row
        groups[side, symbol_of(row).key()].append(row["ordinal"])
        if path not in unavailable[side]:
            pending[side].append(row)

    for link in links:
        extra = " similarity_evidence" if link["basis"] == "similar_body" else ""
        _keys(link, "base head basis similarity_bps changes delta" + extra)
        old, new = link["base"], link["head"]
        for side in rows:
            observe(side, link[side])
            _check(link[side]["path"] not in unavailable[side], "Ineligible match")
        _check(same_json(link["delta"], deltas(old, new)) and link["changes"] == changes(old, new),
               "Incorrect per-function delta or change flags")
    for item in unresolved:
        _keys(item, "side observation reason status")
        observe(item["side"], item["observation"])
    for ordinals in groups.values():
        _check(ordinals == [None] or (len(ordinals) > 1 and set(ordinals) == set(range(len(ordinals)))),
               "Invalid symbol collision group")

    return rows, pending


def _replay_links(links, pending, renames, strategy):
    def candidates(side):
        return [Candidate(symbol_of(row), Body(row["body_sha256"]) if row["body_sha256"] else None)
                for row in pending[side]]

    # Matched observations were inserted in parallel at the front of each
    # side. Replaying all deterministic tiers must yield exactly those pairs.
    pairing = match(candidates("base"), candidates("head"), renames=renames,
                    strategy="symbol" if strategy == "symbol" else "exact")
    expected = {(p.base, p.head): p.basis for p in pairing.links}
    reserved = pairing.base_reasons, pairing.head_reasons
    for index, link in enumerate(links):
        score = link["similarity_bps"]
        if link["basis"] == "similar_body":
            a, b = link["base"], link["head"]
            _check(strategy == "similar"
                   and all(index not in reasons for reasons in reserved)
                   and a["body_sha256"] and b["body_sha256"]
                   and a["language"] == b["language"] and a["callable_kind"] == b["callable_kind"],
                   "Invalid similarity evidence")
            _similarity(link)
        else:
            _check(score is None and expected.pop((index, index), None) == link["basis"]
                   and _text(link["basis"]), "Match contradicts deterministic tiers")
    _check(not expected, "Missing or reassigned deterministic links")
    return {"base": pairing.base_reasons, "head": pairing.head_reasons}


def _abstentions(unresolved, unavailable, strategy, reserved, link_count):
    offsets = dict.fromkeys(reserved, link_count)
    for item in unresolved:
        side, reason = item["side"], item["reason"]
        required = unavailable[side].get(item["observation"]["path"])
        if required:
            status = "unavailable"
        else:
            required = reserved[side].get(offsets[side])
            offsets[side] += 1
            if not required:
                allowed = {"no_unique_counterpart"}
                if strategy == "similar" and item["observation"]["body_sha256"]:
                    allowed.update(("competing_bodies", "similarity_budget_exceeded"))
                _check(reason in allowed, "Unexplained abstention")
                required = reason
            status = "ambiguous" if required in AMBIGUOUS else (
                "unavailable" if required == "similarity_budget_exceeded" else "unmatched"
            )
        _check(reason == required and item["status"] == status, "Inconsistent abstention")


def _step(edge, base, head, request):
    strategy = request["matching"]
    _keys(edge, "base_sha head_sha status reasons summary files matches unresolved")
    _check(edge["base_sha"] == base["commit_sha"] and edge["head_sha"] == head["commit_sha"],
           "Step does not connect successive revisions")
    files, links, unresolved = edge["files"], edge["matches"], edge["unresolved"]
    _check(all(isinstance(x, list) for x in (files, links, unresolved)), "Malformed step")
    if request["scope"] == "changed":
        _check(all(f["change_kind"] != "unchanged" for f in files), "Unexpected unchanged file")
    if base["tree_sha"] == head["tree_sha"]:
        _check(all(f["change_kind"] == "unchanged" for f in files), "Changes between identical trees")
    units, inventories, unavailable, renames = _units(
        files, bool(contract_errors(base, head)), len(base["commit_sha"]),
    )
    rows, pending = _observations(links, unresolved, inventories, unavailable, strategy)
    reserved = _replay_links(links, pending, renames, strategy)
    _abstentions(unresolved, unavailable, strategy, reserved, len(links))
    _check(same_json(files, file_reports(units, links, unresolved)), "File accounting does not reconcile")
    _check(same_json(edge["summary"], summarize(files, links, unresolved)), "Incorrect step counts")
    reasons = edge_reasons(base, head, files, unresolved)
    _check(edge["reasons"] == reasons and edge["status"] == ("partial" if reasons else "complete"),
           "Incorrect step status")
    return inventories, rows


def _header(doc: Mapping[str, Any]) -> None:
    _keys(doc, "format format_version matching_contract_version program_version request subject_key "
          "git revisions steps trajectories summary status reasons")
    _check(doc["format"] == EVOLUTION_FORMAT and doc["format_version"] == EVOLUTION_FORMAT_VERSION
           and doc["matching_contract_version"] == EVOLUTION_MATCHING_VERSION
           and _text(doc["program_version"]), "Unsupported evolution identity")
    request = doc["request"]
    _keys(request, "base head mode matching scope")
    _check(_text(request["base"]) and _text(request["head"]) and request["matching"] in STRATEGIES
           and request["mode"] in ("direct", "first_parent") and request["scope"] in ("changed", "all"),
           "Invalid comparison request")
    _check(all(isinstance(doc[k], list) for k in ("revisions", "steps", "trajectories", "reasons")),
           "Malformed document")


def _revision(rev: Mapping, width: int) -> None:
    _keys(rev, "commit_sha tree_sha first_parent_sha committed_at_unix "
          "analysis_status analysis_scope_hash " + " ".join(CONTRACTS))
    parent, stamp = rev["first_parent_sha"], rev["committed_at_unix"]
    _check(_digest(rev["tree_sha"], width) and (parent is None or _digest(parent, width))
           and parent != rev["commit_sha"]
           and (stamp is None or (type(stamp) is int and stamp >= 0)), "Invalid Git metadata")
    scope = rev["analysis_scope_hash"]
    _check(_digest(rev["commit_sha"], width) and rev["analysis_status"] in KNOWN_ANALYSIS_STATUSES
           and _text(scope) and scope.startswith("sha256:") and _digest(scope[7:])
           and all(_text(rev[k]) for k in CONTRACTS)
           and _digest(rev["exclusion_policy_sha256"]), "Invalid revision evidence")


def _range(doc: Mapping) -> None:
    revisions, steps, request, git = doc["revisions"], doc["steps"], doc["request"], doc["git"]
    _keys(git, "base_sha head_sha ancestry shallow_repository uncommitted_content_excluded")
    _check(_text(doc["subject_key"]) and git["uncommitted_content_excluded"] is True
           and type(git["shallow_repository"]) is bool
           and git["ancestry"] in ("ancestor", "not_ancestor", "unknown"), "Invalid Git evidence")
    width = len(git["base_sha"])
    _check(width in (40, 64) and len(revisions) == len(steps) + 1
           and (request["mode"] != "direct" or len(steps) <= 1), "Incorrect range length")
    if request["mode"] == "first_parent" or not steps or revisions[-1]["first_parent_sha"] == git["base_sha"]:
        _check(git["ancestry"] != "not_ancestor", "Inconsistent ancestry")
    for index, rev in enumerate(revisions):
        _revision(rev, width)
        if index and request["mode"] == "first_parent":
            _check(rev["first_parent_sha"] == revisions[index - 1]["commit_sha"],
                   "Invalid first-parent chain")
    _check(git["base_sha"] == revisions[0]["commit_sha"] and git["head_sha"] == revisions[-1]["commit_sha"]
           and len({r["commit_sha"] for r in revisions}) == len(revisions), "Invalid revision chain")


def _shared_snapshot(previous_files, previous_rows, files, rows, scope):
    if scope == "all":
        for earlier, later in ((previous_files, files), (files, previous_files)):
            _check(all(path in later or value["status"] == "excluded"
                       for path, value in earlier.items()), "Missing shared file in all-files scope")
    for path in previous_files.keys() & files.keys():
        _check(same_json(previous_files[path], files[path]), "Inconsistent shared file")
    for key, row in previous_rows.items():
        if row["path"] in files:
            _check(key in rows and same_json(row, rows[key]), "Inconsistent shared observation")


def _validate(doc: Mapping[str, Any]) -> None:
    _header(doc)
    revisions, steps, request = doc["revisions"], doc["steps"], doc["request"]
    if doc["status"] in ("failed", "unavailable"):
        _check(not revisions and not steps and not doc["trajectories"] and doc["summary"] is None
               and doc["git"] is None and doc["subject_key"] is None
               and len(doc["reasons"]) == 1 and _text(doc["reasons"][0]), "Invalid diagnostic")
        return
    _range(doc)
    previous_files, previous_rows = {}, {}
    for i, edge in enumerate(steps):
        files, rows = _step(edge, revisions[i], revisions[i + 1], request)
        if i:
            _shared_snapshot(previous_files, previous_rows, files["base"], rows["base"], request["scope"])
        previous_files, previous_rows = files["head"], rows["head"]
    reasons = overall_reasons(revisions, steps)
    _check(doc["reasons"] == reasons and doc["status"] == ("partial" if reasons else "complete"),
           "Incorrect overall status")
    tracks = trace(steps)
    _check(same_json(doc["trajectories"], tracks), "Inconsistent trajectories")
    _check(same_json(doc["summary"], overall_summary(steps, tracks)), "Incorrect overall counts")


def validate_document(document: Mapping[str, Any]) -> None:
    """Raise EvolutionInvariantError for malformed or irreconcilable evidence."""
    try:
        _validate(document)
    except EvolutionInvariantError:
        raise
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, RecursionError) as exc:
        raise EvolutionInvariantError("Malformed evolution evidence") from exc
