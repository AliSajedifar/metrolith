"""An offline, self-contained decision review with a static summary."""

from __future__ import annotations

import base64
import hashlib
import html
import json
from collections.abc import Mapping
from importlib.resources import files

from modules.evolution.review import label, name, span
from modules.summary import visible_text

from .analysis import validate_document
from .review import group_label, reviews, source_label
from .settings import LABELS


def _text(value):
    return html.escape(visible_text(value))


def _digest(content):
    return base64.b64encode(hashlib.sha256(content.encode("utf-8")).digest()).decode("ascii")


def _identity(row):
    metrics = row["metrics"]
    return {
        "name": visible_text(name(row)), "path": visible_text(row["path"]), "span": span(row),
        "decisions": metrics["decision_point_count"], "booleans": metrics["boolean_operator_count"],
    }


def _row(entry):
    c = entry.candidate
    return {
        "index": c.index, "language": c.head["language"],
        "track": c.track, "basis": c.basis, "similarity": c.similarity_bps,
        "head": _identity(c.head), "base": _identity(c.base) if c.base else None,
        "scores": {m: {"before": v.base, "value": v.head, "delta": v.delta, "trend": v.trend,
                       "level": v.level_rank, "increase": v.change_rank, "above": v.above,
                       "crossing": v.crossing} for m, v in entry.scores.items()},
    }


def _exclusions(view):
    for entry in view.entries:
        if entry.missing:
            yield [visible_text(label(entry.candidate.head)), "Missing " + ", ".join(entry.missing)]
    for item in view.unresolved:
        yield [visible_text(label(item["observation"])), visible_text(f"{item['side']} / {item['reason']}")]
    for item in view.unavailable:
        yield [visible_text(item["path"]), visible_text(f"{item['side']} / {item['reason']}")]


def _projection(document, function, path):
    groups = []
    for view in reviews(document, function=function, path=path):
        group = view.group
        groups.append({
            "label": group_label(document["source"], group), "coverage": group["coverage"],
            "pairs": group["pairs"], "rows": [_row(e) for e in view.entries if not e.missing],
            "excluded": list(_exclusions(view)),
            "flags": {m: values["threshold_counts"] for m, values in group["rankings"].items()},
            "stability": {m: values["threshold_stability"] for m, values in group["rankings"].items()},
        })
    return {
        "labels": dict(LABELS), "settings": document["settings"], "groups": groups,
        "transition": bool(document["summary"] and document["summary"]["step_count"] is not None),
    }


def _fallback(summary, settings):
    counts = summary["coverage"]
    rows = []
    directions = []
    for pair in summary["pairs"]:
        d = pair["direction_counts"]
        if d is not None:
            directions.append(
                f"<tr><td>{pair['left']} / {pair['right']}</td><td>{d['opposite']}</td>"
                f"<td>{d['one_flat']}</td><td>{d['both_flat']}</td>"
                f"<td>{d['increase_disagreements']}</td></tr>"
            )
        for item in pair["budgets"]:
            for key, title in (("level", "Highest"), ("increase", "Increases")):
                data = item[key]
                if not data:
                    continue
                ties = data["including_ties"]
                low, high = data["min_changed_memberships"], data["max_changed_memberships"]
                changed = str(low) if low == high else f"{low}&ndash;{high}"
                rows.append(
                    f"<tr><td>{pair['left']} / {pair['right']}</td><td>{title}</td><td>{item['k']}</td>"
                    f"<td>{changed}</td><td>{ties['both']}</td><td>{ties['left_only']}</td>"
                    f"<td>{ties['right_only']}</td></tr>"
                )
    grouping = settings["language"] or settings["grouping"].replace("_", " ")
    groups = "group" if summary["group_count"] == 1 else "groups"
    changes = ""
    if directions:
        changes = f"""<div class="scroll"><table><thead><tr><th>Left / right</th>
<th>Opposite</th><th>Flat on one side</th><th>Both flat</th><th>Only one increase</th></tr></thead>
<tbody>{''.join(directions)}</tbody></table></div>"""
    return f"""<details class="panel overall" id="overall" open>
<summary>All metric pairs · {summary['group_count']:,} {groups} · {counts['compared']:,} compared</summary>
<p>Population · {_text(grouping)}. Each group has its own budget. Totals count a function again
when it appears in another Git step. Shared and exclusive counts include all boundary ties.</p>
{changes}
<div class="scroll"><table><thead><tr><th>Left / right</th><th>Queue</th><th>K</th>
<th>Changed memberships</th><th>Shared</th><th>Left only</th><th>Right only</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div></details>"""


def _interactive():
    return """<div id="explorer" hidden>
<section class="controls" aria-label="Comparison settings">
<label>Comparison group<select id="group"></select></label>
<label>Metric pair<select id="pair"></select></label>
<label>Budget<select id="budget"></select></label>
</section>
<section class="cards" id="stats" aria-label="Group results" aria-live="polite"></section>
<div class="panels">
<section class="panel" id="priorities">
<div class="section-top"><h2>Review priorities</h2>
<div class="switch" id="queues" role="group" aria-label="Review queue">
<button id="level" type="button" aria-pressed="true">Highest scores</button>
<button id="increase" type="button" aria-pressed="false">Increases</button></div></div>
<div id="choices"></div>
</section>
<section class="panel" id="comparison"></section>
</div>
<section class="panel" id="thresholds" hidden></section>
<section class="panel records" aria-label="Function details">
<div class="section-top"><h2>Functions</h2>
<div class="filters"><label>Filter<select id="filter"></select></label>
<label>Find<input id="search" type="search" placeholder="Name, path or track"></label></div></div>
<div class="section-top"><p id="showing" aria-live="polite"></p>
<button type="button" id="clear" class="link">Reset filters</button></div>
<div id="rows"></div>
<nav id="pages" aria-label="Function pages"><button id="prev" type="button">Previous</button>
<span id="page"></span><button id="next" type="button">Next</button></nav>
</section>
<details id="excluded" class="panel"><summary id="excluded-title"></summary>
<p id="coverage"></p><div id="exclusions"></div></details>
</div>"""


def _content(document, function, path):
    summary = document["summary"]
    if summary is None:
        return '<section class="panel"><h2>No comparison is available</h2></section>'
    if not document["groups"]:
        return '<section class="panel"><h2>No comparison groups in this selection</h2></section>'
    focus = " · ".join(_text(x) for x in (function, path) if x)
    detail = (f'<p class="notice">Details limited to {focus}. Ranks and totals use each full group.</p>'
              if focus else "")
    return (
        detail + _interactive()
        + "<noscript><p>Enable JavaScript for individual comparisons and function details.</p></noscript>"
        + _fallback(summary, document["settings"])
    )


def _notice(document):
    summary = document["summary"]
    details = []
    if summary:
        c = summary["coverage"]
        unavailable = c["unavailable_file_sides"]
        missing = c["missing_measurement"]
        if unavailable:
            kind = "files" if summary["step_count"] is None else "file sides"
            details.append(f"Unavailable {kind} in this selection · {unavailable:,}")
        if missing:
            details.append(f"Candidates with missing measurements · {missing:,}")
    if document["reasons"]:
        reasons = " · ".join(_text(x.replace("_", " ")) for x in document["reasons"])
        if not details:
            details.append(reasons)
        else:
            details.append(f"<details><summary>Analysis reasons</summary>{reasons}</details>")
    return '<div class="notice">' + "".join(f"<div>{x}</div>" for x in details) + "</div>" if details else ""


def render_html(
    document: Mapping, *, function: str | None = None, path: str | None = None,
) -> str:
    """Only summary information and escaped display projections reach the DOM."""
    validate_document(document)
    bundle = files(__package__)
    style = bundle.joinpath("review.css").read_text(encoding="utf-8")
    script = bundle.joinpath("review.js").read_text(encoding="utf-8")
    data = json.dumps(
        _projection(document, function, path), sort_keys=True, ensure_ascii=True,
        separators=(",", ":"), allow_nan=False,
    ).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    policy = (
        f"default-src 'none'; script-src 'sha256-{_digest(script)}'; style-src 'sha256-{_digest(style)}'; "
        "base-uri 'none'; form-action 'none'"
    )
    status = document["status"]
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="generator" content="metrolith-sensitivity {document['format_version']}">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Metric sensitivity · Metrolith</title>
<style>{style}</style>
</head>
<body>
<header><div class="wrap bar">
<svg viewBox="0 0 32 32" width="31" height="31" aria-hidden="true">
<path d="M3 26V15M11 26V5M19 26V12M27 26V8" fill="none" stroke="currentColor" stroke-width="5"/>
</svg><strong>Metrolith</strong><span>Software analysis</span><small>Offline report</small></div></header>
<main class="wrap">
<div class="intro"><h1>Metric sensitivity</h1><span class="badge {status}">{status}</span></div>
<p class="subtitle">Which functions change review priority when the metric changes?</p>
<p class="origin">{_text(source_label(document['source']))}</p>
{_notice(document)}
{_content(document, function, path)}
<details class="guide panel"><summary>How to read this report</summary>
<p>Rank 1 is the highest score. Rank intervals preserve every tie. A fixed budget takes
up to K functions. The bounds allow each metric to fill its final tie independently.
A single replacement changes two memberships. Including ties admits the whole boundary.</p>
<p>Highest scores use the snapshot or head. Changes use head minus base.
Only positive changes enter the increases queue. Rank correlations for changes include
all signed differences, even zeros. A dash means unavailable or undefined.</p>
<p>Each group uses the same complete observations for all selected metrics.
Strict thresholds use the supplied limits. Equality stays within the limit.
Cyclomatic complexity is 1 + decision points + Boolean operators. The alternative
cc-no-boolean includes the initial 1 and decision points only.</p>
<p>These comparisons describe the consequences of a choice. They cannot establish
which metric predicts defects or the cost of a refactoring.</p>
</details>
<footer>Metrolith {_text(document['program_version'])} · metrolith-sensitivity {document['format_version']}
 · Sensitivity contract {document['sensitivity_contract_version']}
<br>Source SHA-256 <code>{document['source_sha256']}</code></footer>
</main>
<script id="evidence" type="application/json">{data}</script>
<script>{script}</script>
</body>
</html>
"""
