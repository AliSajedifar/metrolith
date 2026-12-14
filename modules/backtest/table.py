"""Stable CSV projections for function-level evidence, decisions and paired effects."""

from __future__ import annotations

import csv
import io

from modules.evolution.table import spreadsheet_cell
from modules.sensitivity.statistics import ranking, ranks

from .analysis import COUNT_FIELDS, POLICY_FIELDS
from .budgets import rounded

SHARED = (
    "metrolith_backtest_format_version",
    "backtest_contract_version",
    "program_version",
    "status",
    "source_sha256",
    "scope",
    "group_language",
    "cohort",
    "matching",
    "follow_matching",
    "unit",
    "lookback",
    "horizon",
    "stride",
    "packing",
    "draws",
    "seed",
    "cut",
    "start_sha",
    "cutoff_sha",
    "end_sha",
    "cutoff_unix",
    "decision_sha256",
)
BUDGET = ("budget", "model", "k", "percentage", "count_weight")
IDENTITY = (
    "path",
    "language",
    "callable_kind",
    "qualified_name",
    "signature_discriminator",
    "start_line",
    "end_line",
    "callable_row_id",
)
OBSERVATIONS = (
    *SHARED,
    *IDENTITY,
    "eligible",
    "reason",
    "evidence_sha",
    "evidence_offset",
    "cc",
    "cognitive",
    "nloc",
    "prior_gap",
    "prior_gap_sha",
    "past_edits",
    "cc_delta",
    "cognitive_delta",
    "recency",
    "prior_relinks",
    "outcome",
    "last_basis",
    "future_relinks",
    "last_path",
    "last_name",
)
COLUMNS = (
    *OBSERVATIONS,
    *BUDGET,
    "policy",
    "score",
    "rank_first",
    "rank_last",
    "method",
    "numerator",
    "denominator",
    "inclusion_probability",
)
TOTALS = (*SHARED, "windows", "scored_windows", *COUNT_FIELDS, *BUDGET)
SUMMARY = (
    *TOTALS,
    "policy",
    "method",
    "sampled_windows",
    "precision_windows",
    "recall_windows",
    *POLICY_FIELDS,
    "hits_mcse",
)
PAIRS = (
    *TOTALS,
    "left",
    "right",
    "difference",
    "low",
    "high",
    "difference_mcse",
    "verdict",
    "wins",
    "losses",
    "ties",
    "unresolved",
)
HEADERS = {
    "csv": COLUMNS,
    "observations-csv": OBSERVATIONS,
    "summary-csv": SUMMARY,
    "pairs-csv": PAIRS,
}


def observation(doc, ref):
    return doc["source"]["files"][ref[0]]["rows"][ref[1]]


def accepts(row, function, path):
    return (path is None or row["path"] == path) and (
        function is None
        or function
        in (
            row["qualified_name"],
            row["name"],
            row["qualified_name"] + (row["signature_discriminator"] or ""),
        )
    )


def _shared(doc, view):
    s = doc["settings"]
    row = {
        "metrolith_backtest_format_version": doc["format_version"],
        **{
            k: doc[k]
            for k in ("backtest_contract_version", "program_version", "status", "source_sha256")
        },
        **{
            k: s[k]
            for k in (
                "cohort",
                "matching",
                "unit",
                "lookback",
                "horizon",
                "packing",
                "draws",
                "seed",
            )
        },
        "follow_matching": s["follow_matching"] or s["matching"],
        "stride": s["stride"] or s["horizon"],
        "scope": "window" if "cut" in view else "mean",
        "group_language": view["language"],
    }
    if "cut" in view:
        rev = doc["source"]["revisions"]
        row.update(
            cut=view["cut"],
            decision_sha256=view["decision_sha256"],
            start_sha=rev[view["start"]]["commit_sha"],
            cutoff_sha=rev[view["cut"]]["commit_sha"],
            end_sha=rev[view["end"]]["commit_sha"],
            cutoff_unix=rev[view["cut"]]["committed_at_unix"],
        )
    return row


def _budget(b):
    return {"budget": b["label"], **{k: b[k] for k in BUDGET[1:]}}


def _entry(doc, win, entry):
    row = observation(doc, entry["ref"])
    outcome = entry.get("outcome")
    terminal = outcome or entry
    step = terminal["revision"]
    target = observation(doc, outcome["ref"]) if outcome and outcome["ref"] else None
    prior = entry.get("prior")
    gap = entry.get("history_gap")
    return {
        **{k: row[k] for k in IDENTITY},
        "eligible": int(outcome is not None),
        "reason": terminal["reason"],
        "evidence_sha": doc["source"]["revisions"][step]["commit_sha"],
        "evidence_offset": step - win["cut"],
        "cc": row["metrics"]["cyclomatic_complexity"],
        "cognitive": row["metrics"]["cognitive_complexity"],
        "nloc": row["metrics"]["nloc"],
        "prior_gap": gap["reason"] if gap else None,
        "prior_gap_sha": doc["source"]["revisions"][gap["revision"]]["commit_sha"] if gap else None,
        **{
            k.replace("-", "_"): prior[k] if prior else None
            for k in ("past-edits", "cc-delta", "cognitive-delta", "recency")
        },
        "prior_relinks": len(prior["moves"]) if prior else None,
        "outcome": outcome["state"] if outcome else None,
        "last_basis": outcome["basis"] if outcome else None,
        "future_relinks": len(outcome["moves"]) if outcome else None,
        "last_path": target["path"] if target else None,
        "last_name": target["qualified_name"] if target else None,
    }


def _detail(doc, function, path, decisions):
    for win in doc["windows"]:
        shared = _shared(doc, win)
        rows = win["observations"]
        bands = (
            {
                m: ranks(ranking({i: e["scores"][m] for i, e in enumerate(rows)}))
                for m in doc["settings"]["metrics"]
            }
            if decisions
            else {}
        )
        for i, entry in enumerate(rows):
            if not accepts(observation(doc, entry["ref"]), function, path):
                continue
            fields = shared | _entry(doc, win, entry)
            if not decisions:
                yield fields
                continue
            for b, result in zip(doc["budgets"], win["results"], strict=True):
                base = fields | _budget(b)
                for m in doc["settings"]["metrics"]:
                    policy = result["policies"][m]
                    a, d = policy["counts"][i], policy["denominator"]
                    first, last = bands[m][i]
                    yield {
                        **base,
                        "policy": m,
                        "score": entry["scores"][m],
                        "rank_first": first,
                        "rank_last": last,
                        "method": policy["method"],
                        "numerator": a,
                        "denominator": d,
                        "inclusion_probability": rounded(a / d),
                    }
        for item in win["excluded"]:
            if accepts(observation(doc, item["ref"]), function, path):
                yield shared | _entry(doc, win, item)


def _aggregate(doc, pairs):
    if not doc["summary"]:
        return
    for view in (*doc["windows"], *doc["summary"]["groups"]):
        shared = _shared(doc, view) | view["coverage"]
        shared.update(
            windows=view.get("windows", 1),
            scored_windows=view.get(
                "scored_windows", int(bool(view["observations"])) if "cut" in view else 0
            ),
        )
        if not view["results"]:
            yield shared
            continue
        for b, result in zip(doc["budgets"], view["results"], strict=True):
            base = shared | _budget(b)
            if pairs:
                for pair in result["pairs"]:
                    yield base | pair
            else:
                for m in doc["settings"]["metrics"]:
                    policy = result["policies"][m]
                    yield {
                        **base,
                        "policy": m,
                        **{k: policy[k] for k in policy if k not in ("counts", "denominator")},
                    }


def chunks(document, fmt, function=None, path=None):
    """Bound intermediate buffers even when exporting every ranking and budget."""
    if fmt in ("summary-csv", "pairs-csv"):
        if function is not None or path is not None:
            raise ValueError("An aggregate CSV always represents complete populations")
        rows = _aggregate(document, fmt == "pairs-csv")
    else:
        rows = _detail(document, function, path, fmt == "csv")
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=HEADERS[fmt], lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: spreadsheet_cell(v) for k, v in row.items()})
        if stream.tell() >= 256 * 1024:
            yield stream.getvalue()
            stream.seek(0)
            stream.truncate()
    yield stream.getvalue()
