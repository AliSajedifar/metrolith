"""Two CSV projections. One preserves individual metrics, one preserves decisions."""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping

from modules.evolution.table import spreadsheet_cell

from .analysis import validate_document
from .review import reviews, revisions, source_mode, source_scope
from .settings import value
from .statistics import DIRECTIONS, THRESHOLD_DECISIONS

SHARED = (
    "metrolith_sensitivity_format_version", "sensitivity_contract_version", "program_version",
    "source_sha256", "subject_key", "status", "mode", "scope", "matching", "grouping",
    "group_language", "step", "base_sha", "head_sha", "analysis_scope_hash",
    "candidates", "compared", "missing_measurement", "unpaired_base", "unpaired_head",
    "ambiguous", "unavailable_file_sides",
)
IDENTITY = (
    "path", "qualified_name", "signature_discriminator", "callable_row_id",
    "start_line", "end_line", "location_maps_to_original_source",
)
COLUMNS = (
    *SHARED, "observation_status", "reason", "side", "index", "track_id", "basis", "similarity_bps",
    "language", "callable_kind", *(f"{s}_{k}" for s in ("base", "head") for k in IDENTITY),
    "metric", "base_value", "head_value", "delta", "direction",
    "level_rank_first", "level_rank_last", "change_rank_first", "change_rank_last",
    "threshold", "above", "crossing", "level_by_budget", "increase_by_budget",
)
TABLE = ("both", "left_only", "right_only", "neither", "jaccard")
AGREEMENT = (
    "spearman", "kendall_tau_b", "undefined_reason", "concordant", "discordant",
    "tied_left_only", "tied_right_only", "tied_both",
)
SUMMARY_COLUMNS = (
    *SHARED, "left", "right", "left_threshold", "right_threshold", "k",
    *(f"{side}_{key}" for side in ("left", "right") for key in
      (*THRESHOLD_DECISIONS, "lowest_limit", "highest_limit", "lower_affected", "higher_affected")),
    *(f"{side}_{key}" for side in ("level", "change") for key in AGREEMENT),
    *(f"{a}_{b}" for a in DIRECTIONS for b in DIRECTIONS),
    "opposite", "different", "one_flat", "increase_disagreements",
    *(f"{view}_{side}_{key}" for view in ("level", "increase") for side in ("left", "right")
      for key in ("selected", "required", "optional", "including_ties")),
    *(f"{view}_{key}" for view in ("level", "increase") for key in
      ("min_overlap", "max_overlap", "min_changed_memberships", "max_changed_memberships")),
    *(f"{view}_with_ties_{key}" for view in ("level", "increase") for key in TABLE),
    *(f"{case}_{key}" for case in THRESHOLD_DECISIONS for key in TABLE),
)


def _shared(document, group):
    source = document["source"]
    base, head = revisions(source, group["step"])
    return {
        "metrolith_sensitivity_format_version": document["format_version"],
        "sensitivity_contract_version": document["sensitivity_contract_version"],
        "program_version": document["program_version"],
        "source_sha256": document["source_sha256"], "subject_key": source["subject_key"],
        "status": document["status"], "mode": source_mode(source), "scope": source_scope(source),
        "matching": source.get("request", {}).get("matching"), "grouping": document["settings"]["grouping"],
        "group_language": group["language"], "step": group["step"],
        "base_sha": base, "head_sha": head, "analysis_scope_hash": source.get("analysis_scope_hash"),
        **group["coverage"],
    }


def _identity(side, row):
    return {f"{side}_{k}": row[k] for k in IDENTITY} if row is not None else {}


def _entry_rows(entry, settings):
    row = entry.candidate
    measured = not entry.missing
    identity = {
        "index": row.index, "track_id": row.track, "basis": row.basis, "similarity_bps": row.similarity_bps,
        "observation_status": "compared" if measured else "withheld",
        "reason": "|".join(entry.missing), "language": row.head["language"],
        "callable_kind": row.head["callable_kind"],
        **_identity("base", row.base), **_identity("head", row.head),
    }
    for metric, score in entry.scores.items():
        details = {"metric": metric, "base_value": score.base, "head_value": score.head,
                   "threshold": score.threshold}
        if measured:
            details.update(
                delta=score.delta, direction=score.trend,
                level_rank_first=score.level_rank[0], level_rank_last=score.level_rank[1],
                above=score.above, crossing=score.crossing,
                level_by_budget="|".join(f"{k}={score.selected(k)}" for k in settings["top_k"]),
            )
            if score.change_rank:
                details.update(
                    change_rank_first=score.change_rank[0], change_rank_last=score.change_rank[1],
                    increase_by_budget="|".join(f"{k}={score.selected(k, True)}" for k in settings["top_k"]),
                )
        yield identity | details


def _rows(document, function, path):
    settings = document["settings"]
    for review in reviews(document, function=function, path=path):
        shared = _shared(document, review.group)
        for entry in review.entries:
            for row in _entry_rows(entry, settings):
                yield shared | row
        for item in review.unresolved:
            side, row = item["side"], item["observation"]
            for metric in settings["metrics"]:
                yield {
                    **shared, "observation_status": item["status"], "reason": item["reason"], "side": side,
                    "language": row["language"], "callable_kind": row["callable_kind"], **_identity(side, row),
                    "metric": metric, f"{side}_value": value(row, metric),
                    "threshold": settings["thresholds"].get(metric),
                }
        for item in review.unavailable:
            yield {
                **shared, "observation_status": "unavailable_file", "side": item["side"],
                "reason": item["reason"], "language": item["language"], item["side"] + "_path": item["path"],
            }


def _add(row, prefix, values):
    row.update((prefix + "_" + k, v) for k, v in values.items())


def _threshold_fields(meta, side, ranking):
    _add(meta, side, ranking["threshold_counts"] or {})
    bounds = ranking["threshold_stability"]
    if bounds is None:
        return
    meta[side + "_lowest_limit"] = bounds["lowest"]
    meta[side + "_highest_limit"] = bounds["highest"]
    for direction in ("lower", "higher"):
        if bounds[direction]:
            meta[f"{side}_{direction}_affected"] = bounds[direction]["affected"]


def _pair_fields(pair, rankings, limits):
    """These fields describe the same population at every review budget."""
    meta = {}
    for side in ("left", "right"):
        metric = pair[side]
        meta[side] = metric
        meta[side + "_threshold"] = limits.get(metric)
        _threshold_fields(meta, side, rankings[metric])
    _add(meta, "level", pair["level_agreement"])
    if pair["change_agreement"] is not None:
        _add(meta, "change", pair["change_agreement"])
        for key, values in pair["directions"].items():
            _add(meta, key, values)
        for key in ("opposite", "different", "one_flat", "increase_disagreements"):
            meta[key] = pair["direction_counts"][key]
    for key, values in (pair["thresholds"] or {}).items():
        _add(meta, key, values)
    return meta


def _budget_fields(item):
    row = {"k": item["k"]}
    for view in ("level", "increase"):
        if item[view] is None:
            continue
        for key, result in item[view].items():
            if isinstance(result, dict):
                prefix = "with_ties" if key == "including_ties" else key
                _add(row, view + "_" + prefix, result)
            else:
                row[view + "_" + key] = result
    return row


def _summary_rows(document):
    limits = document["settings"]["thresholds"]
    for group in document["groups"]:
        shared = _shared(document, group)
        for pair in group["pairs"]:
            meta = shared | _pair_fields(pair, group["rankings"], limits)
            for item in pair["budgets"]:
                yield meta | _budget_fields(item)


def render_csv(
    document: Mapping, *, function: str | None = None, path: str | None = None, summary: bool = False,
) -> str:
    """One header even for an empty selection. Missing measurements stay blank."""
    if summary and (function is not None or path is not None):
        raise ValueError("A summary CSV always represents complete comparison groups")
    validate_document(document)
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=SUMMARY_COLUMNS if summary else COLUMNS, lineterminator="\n")
    writer.writeheader()
    rows = _summary_rows(document) if summary else _rows(document, function, path)
    for row in rows:
        writer.writerow({k: spreadsheet_cell(v) for k, v in row.items()})
    return stream.getvalue()
