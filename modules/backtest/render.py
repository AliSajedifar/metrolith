"""Human-readable study reports. Filters select detail rows only."""

from __future__ import annotations

from modules.changed_code import _code_span
from modules.summary import visible_text

from .analysis import _serialize, validate_document
from .table import HEADERS, accepts, chunks, observation

FORMATS = ("text", "markdown", "html", "json", *HEADERS)


def _interval(low, high):
    if low == high:
        return f"{low:.2f}"
    return f"{low:.2f} to {high:.2f}"


def _error(value):
    return f"{value:.4f}" if value is not None else "n/a"


def _comparison(doc, group, markdown):
    metrics = doc["settings"]["metrics"]
    heading = "## " if markdown else ""
    label = group["language"] or "Pooled"
    yield f"{heading}{label} results ({group['scored_windows']}/{group['windows']} windows scored)"
    if not group["results"]:
        yield "No eligible functions in this group."
        return
    yield ""
    if markdown:
        yield "| Budget | Ranking | Functions | NLOC | Expected hits | Unknown selected | MCSE |"
        yield "|---|---|---:|---:|---:|---:|---:|"
    else:
        yield f"{'Budget':<24} {'Ranking':<17} {'Functions':>10} {'NLOC':>11}   Expected hits     Unknown selected     MCSE"
    for b, result in zip(doc["budgets"], group["results"], strict=True):
        for m in metrics:
            r = result["policies"][m]
            hits = _interval(r["hits_low"], r["hits_high"])
            qty = f"{r['selected']:.2f}"
            nloc = f"{r['nloc']:.2f}"
            missing = f"{r['unknown_selected']:.2f}"
            error = _error(r["hits_mcse"])
            if markdown:
                yield f"| {b['label']} | {m} | {qty} | {nloc} | {hits} | {missing} | {error} |"
            else:
                yield f"{b['label']:<24} {m:<17} {qty:>10} {nloc:>11}   {hits:<16} {missing:>16}   {error:>6}"
    if len(metrics) == 1:
        return
    pair = (
        ("cognitive", "past-edits") if {"cognitive", "past-edits"} <= set(metrics) else metrics[:2]
    )
    yield ""
    yield f"{heading}Paired hits ({pair[0]} minus {pair[1]})"
    yield ""
    for b, result in zip(doc["budgets"], group["results"], strict=True):
        r = next(x for x in result["pairs"] if {x["left"], x["right"]} == set(pair))
        same = pair[0] == r["left"]
        bounds = _interval(r["low"], r["high"]) if same else _interval(-r["high"], -r["low"])
        wins, losses = (r["wins"], r["losses"]) if same else (r["losses"], r["wins"])
        observed = r["difference"] if same else -r["difference"]
        yield (
            f"- {b['label']}   {observed:+.2f}   bounds {bounds}   MCSE {_error(r['difference_mcse'])}   "
            f"({wins} wins, {losses} losses, "
            f"{r['ties']} ties, {r['unresolved']} unresolved)"
        )


def _lines(doc, markdown, function, path, limit):
    def safe(value):
        return _code_span(value, table_cell=False) if markdown else visible_text(value)

    heading = "## " if markdown else ""
    title = "Metrolith temporal backtest"
    yield f"# {title}" if markdown else f"{title} {doc['format_version']}"
    yield ""
    yield (
        f"Format {safe(doc['format'])} {doc['format_version']}, "
        f"produced by Metrolith {safe(doc['program_version'])}."
    )
    yield ""
    yield f"- Status {doc['status']}"
    for reason in doc["reasons"]:
        yield f"- Reason {safe(reason.replace('_', ' '))}"
    s = doc["settings"]
    yield (
        f"- {s['lookback']} {s['unit']} before each cutoff, {s['horizon']} after, "
        f"stride {s['stride'] or s['horizon']}"
    )
    yield (
        f"- Cohort {s['cohort']}, past matching {s['matching']}, "
        f"follow-up {s['follow_matching'] or s['matching']}, packing {s['packing']}"
    )
    summary = doc["summary"]
    if not summary:
        if "insufficient_history" in doc["reasons"]:
            yield "Use a wider first-parent range or a shorter lookback and horizon."
        return
    coverage = summary["coverage"]
    revs = doc["source"]["revisions"]
    yield (
        f"- First-parent history {revs[0]['commit_sha'][:12]} to {revs[-1]['commit_sha'][:12]} "
        f"({len(revs)} commits, {summary['cutoffs']} cutoffs)"
    )
    yield (
        f"- Eligible {coverage['eligible']} of {coverage['functions']} function-cutoff observations "
        f"({coverage['excluded']} excluded)"
    )
    yield f"- Edited {coverage['edited']}, stable {coverage['stable']}, unknown {coverage['unknown']}"
    for kind in ("excluded_reasons", "unknown_reasons", "file_reasons"):
        for reason, count in summary[kind].items():
            yield f"- {kind.split('_')[0].capitalize()} · {safe(reason.replace('_', ' '))} ({count})"
    yield ""
    yield (
        "A hit is a selected function with an observed body edit. Means weight nonempty windows equally. "
        "Bounds vary unknown outcomes and do not measure statistical confidence."
    )
    yield (
        f"Count ties use exact inclusion probabilities. Size budgets with ties use up to {s['draws']} "
        f"shared permutations at seed {s['seed']}. Callable NLOC approximates code volume."
    )
    yield "MCSE measures Monte Carlo error in observed hits or paired gaps from tie sampling alone."
    for group in summary["groups"]:
        yield ""
        yield from _comparison(doc, group, markdown)
    yield ""
    yield f"{heading}Cutoffs"
    yield ""
    for w in doc["windows"]:
        c = w["coverage"]
        yield (
            f"- {revs[w['cut']]['commit_sha'][:12]}  {w['language'] or 'Pooled'}  "
            f"{c['eligible']} eligible, {c['edited']} edited, {c['stable']} stable, {c['unknown']} unknown"
        )
    yield ""
    yield f"{heading}Function evidence"
    yield ""
    shown = count = 0
    for win in doc["windows"]:
        for records in (win["observations"], win["excluded"]):
            for entry in records:
                row = observation(doc, entry["ref"])
                if not accepts(row, function, path):
                    continue
                count += 1
                if shown >= limit:
                    continue
                shown += 1
                outcome = entry.get("outcome", entry)
                status = outcome.get("state", "excluded")
                place = f"{row['path']}:{row['start_line']}"
                scores = ", ".join(
                    f"{m}={entry['scores'][m]}" for m in s["metrics"] if "scores" in entry
                )
                yield (
                    f"- {revs[win['cut']]['commit_sha'][:12]}  {safe(row['qualified_name'])} "
                    f"at {safe(place)}  {status} ({outcome['reason'].replace('_', ' ')}) "
                    f"at {revs[outcome['revision']]['commit_sha'][:12]}  {scores}"
                ).rstrip()
    if not count:
        yield "No matching function observations."
    if count > shown:
        yield f"Showing {shown} of {count}. Use --limit, --function or --path to inspect other rows."
    yield ""
    yield f"Source SHA-256 {safe(doc['source_sha256'])}"


def render_prepared(doc, fmt, *, function=None, path=None, limit=10):
    """CLI dispatch after analysis or full evidence validation."""
    if fmt == "json":
        return _serialize(doc)
    if fmt == "html":
        from .html import report

        return report(doc, function, path)
    if fmt in HEADERS:
        return "".join(chunks(doc, fmt, function, path))
    if fmt not in ("text", "markdown") or type(limit) is not int or limit < 1:
        raise ValueError("Invalid report format or row limit")
    return "\n".join(_lines(doc, fmt == "markdown", function, path, limit)) + "\n"


def render_text(document, *, function=None, path=None, limit=10):
    validate_document(document)
    return render_prepared(document, "text", function=function, path=path, limit=limit)


def render_markdown(document, *, function=None, path=None, limit=10):
    validate_document(document)
    return render_prepared(document, "markdown", function=function, path=path, limit=limit)


def render_csv(document, *, function=None, path=None, fmt="csv"):
    if fmt not in HEADERS:
        raise ValueError("Choose a supported CSV format")
    validate_document(document)
    return render_prepared(document, fmt, function=function, path=path)


def render_html(document, *, function=None, path=None):
    validate_document(document)
    return render_prepared(document, "html", function=function, path=path)
