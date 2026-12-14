"""A portable, offline review with a static fallback and no remote resources."""

from __future__ import annotations

import json
from html import escape
from importlib.resources import files

from modules.sensitivity.html import _digest
from modules.summary import visible_text

from .table import accepts, observation


def _text(value):
    return escape(visible_text(value))


def _projection(doc, function, path):
    if not doc["summary"]:
        return None
    source = doc["source"]
    windows = []
    for w in doc["windows"]:
        rows = []
        keep = []
        for items in (w["observations"], w["excluded"]):
            for index, entry in enumerate(items):
                row = observation(doc, entry["ref"])
                if not accepts(row, function, path):
                    continue
                outcome = entry.get("outcome")
                if outcome:
                    keep.append(index)
                terminal = outcome or entry
                prior = entry.get("prior")
                moves = [*(prior["moves"] if prior else []), *terminal.get("moves", [])]
                rows.append(
                    {
                        "name": visible_text(row["qualified_name"]),
                        "signature": visible_text(row["signature_discriminator"] or ""),
                        "language": row["language"],
                        "path": visible_text(row["path"]),
                        "line": row["start_line"],
                        "id": row["callable_row_id"],
                        "nloc": row["metrics"]["nloc"],
                        "scores": entry.get("scores"),
                        "state": terminal.get("state", "excluded"),
                        "reason": terminal["reason"],
                        "step": terminal["revision"],
                        "gap": entry.get("history_gap"),
                        "basis": terminal.get("basis"),
                        "moves": [
                            {
                                "step": event["revision"],
                                "basis": event["basis"],
                                **{
                                    k: visible_text(observation(doc, event[k])["path"])
                                    + " · "
                                    + visible_text(observation(doc, event[k])["qualified_name"])
                                    for k in ("from", "to")
                                },
                            }
                            for event in moves
                        ],
                    }
                )
        # Keep the original population scores. Detail filtering changes only the
        # projections and the positions of their inclusion weights in this view.
        results = []
        for result in w["results"]:
            policies = {
                name: {**p, "counts": [p["counts"][i] for i in keep]}
                for name, p in result["policies"].items()
            }
            results.append({"policies": policies, "pairs": result["pairs"]})
        windows.append(
            {
                **{
                    k: w[k]
                    for k in (
                        "start",
                        "cut",
                        "end",
                        "coverage",
                        "decision_sha256",
                        "language",
                        "total_nloc",
                    )
                },
                "rows": rows,
                "results": results,
            }
        )
    return {
        "summary": doc["summary"],
        "settings": doc["settings"],
        "budgets": doc["budgets"],
        "commits": [[r["commit_sha"], r["committed_at_unix"]] for r in source["revisions"]],
        "windows": windows,
        "filtered": bool(function or path),
    }


def _static(doc):
    parts = ['<section id="fallback" class="panel"><h2>Mean results by budget</h2>']
    for group in doc["summary"]["groups"]:
        parts.append(
            f"<h3>{_text(group['language'] or 'Pooled')} · {group['scored_windows']} scored windows</h3>"
        )
        if not group["results"]:
            parts.append("<p>No eligible functions.</p>")
            continue
        parts.append(
            '<div class="scroll"><table><thead><tr><th>Budget</th><th>Ranking</th>'
            "<th>Functions</th><th>NLOC</th><th>Hits · lower</th><th>Hits · upper</th>"
            "</tr></thead><tbody>"
        )
        for budget, result in zip(doc["budgets"], group["results"], strict=True):
            for name in doc["settings"]["metrics"]:
                p = result["policies"][name]
                parts.append(
                    f"<tr><td>{_text(budget['label'])}</td><td>{_text(name)}</td>"
                    f"<td>{p['selected']:.2f}</td><td>{p['nloc']:.2f}</td>"
                    f"<td>{p['hits_low']:.2f}</td><td>{p['hits_high']:.2f}</td></tr>"
                )
        parts.append("</tbody></table></div>")
    return "".join(parts) + "</section>"


def _body(doc):
    summary = doc["summary"]
    if not summary:
        extra = (
            "Choose a wider first-parent range or a shorter lookback and horizon."
            if doc["reasons"] == ["insufficient_history"]
            else "Check the local Git source and revisions."
        )
        return f'<section class="panel"><h2>No full study available</h2><p>{extra}</p></section>'
    c = summary["coverage"]
    return f"""
<div class="stats">
<div><small>Cutoffs</small><strong>{summary["cutoffs"]:,}</strong><span>{summary["commits"]:,} commits</span></div>
<div><small>Eligible observations</small><strong>{c["eligible"]:,}</strong><span>{c["excluded"]:,} excluded</span></div>
<div><small>Observed edits</small><strong>{c["edited"]:,}</strong><span>{c["stable"]:,} stable</span></div>
<div><small>Unknown outcomes</small><strong>{c["unknown"]:,}</strong><span>Identity or body lost</span></div>
</div>
{_static(doc)}
<div hidden id="explorer">
<section class="panel comparison">
<div class="panelhead"><div><p class="eyebrow">01 / Review budgets</p><h2 id="comparison-title">Compare rankings</h2></div>
<div class="controls"><label id="group-label">Population<select id="group"></select></label>
<label>Ranking A<select id="left"></select></label><label id="right-label">Ranking B<select id="right"></select></label></div></div>
<p class="hint" id="compare-hint"></p>
<div class="split">
<div><div class="axis" id="axis"></div><div id="chart" role="group" aria-label="Select a review budget"></div>
<p class="caption" id="chart-key"></p></div>
<aside aria-live="polite">
<p class="eyebrow">Selected budget</p><h3 id="focus-label"></h3>
<div id="focus-value"></div><p id="focus-note"></p><div id="focus-facts"></div>
</aside>
</div>
</section>
<section class="panel">
<div class="panelhead"><div><p class="eyebrow">02 / Performance</p><h2>All rankings</h2></div>
<label>Budget<select id="budget"></select></label></div>
<p class="hint" id="policy-note"></p>
<div class="scroll" tabindex="0" role="region" aria-label="Ranking performance">
<table><thead><tr><th>Ranking</th><th>Functions</th><th>NLOC</th><th>Cost used</th><th>Expected hits</th>
<th>Precision</th><th>Observed recall</th></tr></thead><tbody id="rankings"></tbody></table></div>
</section>
<section class="panel">
<div class="panelhead"><div><p class="eyebrow">03 / Evidence</p><h2>Trace a decision</h2></div>
<label>Cutoff<select id="cutoff"></select></label></div>
<div id="timeline" class="timeline" role="group" aria-label="Choose a cutoff"></div>
<div class="trace" id="period"></div><p id="window-note" class="hint"></p>
<div class="controls filters"><label class="search">Find a function or path<input type="search" id="search" placeholder="Search at the cutoff" autocomplete="off"></label>
<label>Outcome<select id="state"><option value="">All outcomes</option><option value="edited">Edited</option>
<option value="stable">Stable</option><option value="unknown">Unknown</option><option value="excluded">Excluded</option></select></label>
<label>Selection<select id="membership"><option value="">All functions</option><option value="different">Different weights</option>
<option value="either">Selected by either</option><option value="a">Selected by A</option><option value="b">Selected by B</option></select></label></div>
<div class="scroll" role="region" aria-label="Function evidence" tabindex="0">
<table><thead><tr><th>Function at cutoff</th><th>NLOC</th><th id="a-column">Ranking A</th><th id="b-column">Ranking B</th>
<th>Outcome</th><th>Evidence</th></tr></thead><tbody id="functions"></tbody></table></div>
<div class="pager"><span id="page-info" role="status"></span>
<button id="prev" type="button">Previous</button><button id="next" type="button">Next</button></div>
<details><summary>Decision fingerprint</summary><code id="decision"></code></details>
</section>
</div>"""


def _provenance(doc):
    source, s = doc["source"], doc["settings"]
    if "revisions" not in source:
        return ""
    revisions = source["revisions"]
    facts = [
        ("Evidence", source["kind"].replace("_", " ")),
        ("Oldest commit", revisions[0]["commit_sha"]),
        ("Newest commit", revisions[-1]["commit_sha"]),
        (
            "Window design",
            f"{s['lookback']} before · {s['horizon']} after · stride {s['stride'] or s['horizon']} {s['unit']}",
        ),
        ("Linkage", f"{s['matching']} before · {s['follow_matching'] or s['matching']} after"),
        ("Cohort", s["cohort"]),
        ("Packing", s["packing"]),
        ("Simulation", f"{s['draws']} draws · seed {s['seed']}"),
        ("Included roots", ", ".join(source["include"]) or "All supported sources"),
        ("Excluded roots", ", ".join(source["exclude"]) or "Default inventory rules"),
        ("Shallow repository", "Yes" if source["shallow"] else "No"),
        ("Metric contract", source["contracts"]["metric_contract_version"]),
        ("Complexity contract", source["contracts"]["complexity_contract_version"]),
    ]
    if source["parser_versions"]:
        facts.append(
            (
                "Parsers",
                " · ".join(
                    [
                        "Python " + source["python_version"],
                        *(
                            f"{name} {version or 'unavailable'}"
                            for name, version in sorted(source["parser_versions"].items())
                        ),
                    ]
                ),
            )
        )
    if doc["summary"]:
        for kind in ("excluded_reasons", "unknown_reasons", "file_reasons"):
            counts = doc["summary"][kind]
            if counts:
                facts.append(
                    (
                        kind.replace("_", " ").capitalize(),
                        " · ".join(
                            f"{reason.replace('_', ' ')} ({count})"
                            for reason, count in counts.items()
                        ),
                    )
                )
    return (
        '<details class="panel"><summary>Study design and coverage</summary><dl>'
        + "".join(f"<dt>{_text(k)}</dt><dd>{_text(v)}</dd>" for k, v in facts)
        + "</dl></details>"
    )


def report(doc, function, path):
    bundle = files(__package__)
    style = bundle.joinpath("review.css").read_text(encoding="utf-8")
    script = bundle.joinpath("review.js").read_text(encoding="utf-8")
    evidence = (
        json.dumps(
            _projection(doc, function, path),
            sort_keys=True,
            ensure_ascii=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    policy = (
        f"default-src 'none'; script-src 'sha256-{_digest(script)}'; style-src 'sha256-{_digest(style)}'; "
        "base-uri 'none'; form-action 'none'"
    )
    s = doc["settings"]
    reasons = " · ".join(_text(x.replace("_", " ")) for x in doc["reasons"])
    notice = f'<p class="notice">{reasons}</p>' if reasons else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="generator" content="metrolith-backtest {doc["format_version"]}">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Temporal backtest · Metrolith</title>
<style>{style}</style>
</head>
<body>
<header><div class="wrap bar">
<svg viewBox="0 0 32 32" width="30" height="30" aria-hidden="true">
<path d="M3 26V15M11 26V5M19 26V12M27 26V8" fill="none" stroke="currentColor" stroke-width="5"/>
</svg><strong>Metrolith</strong><span>Function research</span><small>Offline report</small></div></header>
<main class="wrap">
<div class="intro"><h1>Temporal backtest</h1><span class="badge {doc["status"]}">{doc["status"]}</span></div>
<p class="subtitle">Which ranking found more functions whose bodies changed later?</p>
<p class="meta">First-parent history · {s["lookback"]} {s["unit"]} of history · {s["horizon"]} {s["unit"]} of follow-up · {_text(s["cohort"])} cohort</p>
{notice}
{_body(doc)}
{_provenance(doc)}
<details class="panel"><summary>How to read this report</summary>
<p>Each cutoff freezes the eligible functions and scores before follow-up. A hit means at least one
observed body edit during follow-up, including a change later reverted. Each function can contribute
one hit per cutoff. Functions can recur across cutoffs.</p>
<p>Each nonempty window gets equal weight. Count ties use exact probabilities. For costs involving
size, tied orders are sampled with a shared seed. NLOC is a measure of code volume. The hybrid
adds a fixed cost per function to a line-based charge. A 50% blend allocates half of total modeled
cost to opening functions. Human effort and defect rates were not measured.</p>
<p>Bounds vary missing outcomes. Paired bounds cancel shared exposure and do not represent statistical
confidence. Precision divides hits by the expected number of selected functions. Observed recall
divides observed hits by all observed edits. Means exclude undefined ratios.</p>
<p>In the evidence table, the score appears first and the selection probability below it.
Expand a function for identity and move evidence. Times are UTC.</p></details>
<footer>Metrolith {_text(doc["program_version"])} · metrolith-backtest {doc["format_version"]}
 · Backtest contract {doc["backtest_contract_version"]}
<br>Source SHA-256 <code>{doc["source_sha256"]}</code></footer>
</main>
<script id="evidence" type="application/json">{evidence}</script>
<script>{script}</script>
</body>
</html>
"""
