"""A single-file review with hashed resources and a readable static fallback."""

from __future__ import annotations

import json
from html import escape
from importlib.resources import files

from modules.sensitivity.html import _digest
from modules.summary import visible_text

from .accounting import SIDES
from .events import ACTORS, IGNORED
from .render import probability, render_prepared
from .table import accepts, commit, event_index, observation, url


def _text(value):
    return escape(visible_text(value))


def _projection(doc, function, path):
    events = event_index(doc)
    groups = [g for g in doc["groups"] if accepts(doc, g, function, path, events)]
    cuts = {g["cut"] for g in groups if g["effects"]}
    windows = []
    for w in doc["windows"]:
        if w["cut"] not in cuts:
            continue
        d = w["decision"]
        names = []
        for entry in d["observations"]:
            r = observation(doc, entry["ref"])
            names.append(
                {
                    "name": visible_text(r["qualified_name"]),
                    "path": visible_text(r["path"]),
                    "line": r["start_line"],
                    "end": r["end_line"],
                    "url": url(doc, d["commit"], r),
                }
            )
        windows.append(
            {
                **w,
                "names": names,
                "decision": {k: v for k, v in d.items() if k != "excluded"},
            }
        )
    selected = []
    for group in groups:
        members = {}
        for side in SIDES:
            members[side] = []
            for item in group["members"][side]:
                row = observation(doc, item["ref"])
                sha = commit(doc, group["cut"] - int(side == "before"))
                members[side].append(
                    {
                        **item,
                        "name": visible_text(row["qualified_name"]),
                        "path": visible_text(row["path"]),
                        "line": row["start_line"],
                        "end": row["end_line"],
                        "url": url(doc, sha, row),
                        "id": row["callable_row_id"],
                        "body": row["body_sha256"],
                        **row["metrics"],
                    }
                )
        # Keep exact fractions as text. JavaScript numbers cannot represent
        # large numerator and denominator integers without rounding.
        rankings = []
        for ranking in group["rankings"]:
            budgets = []
            for budget in ranking["budgets"]:
                budgets.append(
                    {
                        **budget,
                        **{
                            k: [str(x) for x in budget[k]] if budget[k] else None
                            for k in ("caller", "helper", "any", "all")
                        },
                    }
                )
            rankings.append({**ranking, "budgets": budgets})
        selected.append({**group, "members": members, "rankings": rankings})
    attempts = []
    for item in doc["attempts"]:
        e = events[item["source"], item["event_id"]]
        attempts.append(
            {
                **item,
                "child": e["child"],
                "labels": [e[k]["qualified_name"] or e[k]["path"] for k in ACTORS if e[k]],
            }
        )
    return {
        "settings": doc["settings"],
        "groups": selected,
        "windows": windows,
        "attempts": attempts,
        "commits": [r["commit_sha"] for r in doc["source"]["history"]["revisions"]],
    }


def _design(doc):
    s, data = doc["settings"], doc["source"]
    facts = [
        (
            "Candidate scope",
            "Python · positive NLOC · identifiable bodies · shared metric coverage",
        ),
        ("First-parent history", commit(doc, 0) + " to " + commit(doc, -1)),
        (
            "Review cohort",
            f"{s['cohort']} · {s['lookback']} prior transitions · {s['packing']} packing",
        ),
        (
            "Follow-up",
            f"{s['horizon']} later transitions · {s['follow_matching']} matching"
            if s["horizon"]
            else "Off",
        ),
        (
            "Tie handling",
            f"Exact marginal and joint Top K probabilities · realized lists use seed {s['seed']}",
        ),
        ("Inputs", ", ".join(data["history"]["include"]) or "All measured roots"),
        ("Omitted roots", ", ".join(data["history"]["exclude"]) or "None specified"),
        ("Python", data["history"]["python_version"]),
    ]
    if data["upstream"]:
        facts.append(
            ("Historical evidence", data["upstream"]["format"] + " · " + data["upstream"]["sha256"])
        )
    coverage = doc["summary"]["python_file_versions"]
    facts.append(
        (
            "Python file versions",
            " · ".join(f"{n} {state}" for state, n in sorted(coverage.items())) or "None",
        )
    )
    facts.append(("Unknown observations", str(doc["summary"]["unknown_observations"])))
    agreement = doc["summary"]["agreement"]
    if agreement["reviewed_attempts"]:
        facts.append(
            (
                "Reviewed pairs",
                f"{agreement['positive_pairs']} positive · {agreement['negative_pairs']} negative · "
                f"{agreement['uncertain_pairs']} uncertain · {agreement['conflicting_pairs']} conflicting · "
                f"{agreement['unresolved_attempts']} unresolved attempts",
            )
        )
        for row in agreement["comparisons"]:
            suffix = "" if row["source"] is None else f" · input {row['source'] + 1}"
            facts.append(
                (
                    row["method"].replace("_", " ").capitalize() + suffix,
                    f"Coverage {probability(row['coverage'])} · sample precision {probability(row['precision'])} · "
                    f"recall {probability(row['recall'])} · {row['abstained']} abstentions",
                )
            )
        facts.append(
            (
                "Sample limits",
                "Only the resolved reviewed pairs enter this comparison. "
                "Precision requires a scored negative and at least one predicted positive.",
            )
        )
    for i, source in enumerate(data["inputs"], 1):
        ignored = source["ignored"]
        skipped = ", ".join(f"{ignored[k]} {k.replace('_', ' ')}" for k in IGNORED if ignored[k])
        facts.append(
            (
                f"Input {i} · {source['adapter']}",
                " · ".join(
                    [
                        source["tool"],
                        source["version"] or "Build unrecorded",
                        source["sha256"],
                        f"{len(source['events'])} labels",
                        skipped or "No filtered records",
                    ]
                ),
            )
        )
    return "".join(f"<dt>{_text(k)}</dt><dd>{_text(v)}</dd>" for k, v in facts)


def _body(doc, function, path):
    s = doc["summary"]
    if not s:
        return '<section class="panel"><h2>Study unavailable</h2><p>No measurements or decisions were created.</p></section>'
    stats = (
        ("Measured groups", f"{s['measured']} / {s['groups']}"),
        ("Distinct relations", s["relations"]),
        ("Unique crossings", s["unique_transfers"]),
        ("Followed groups", s["observed_groups"]),
    )
    tiles = "".join(f"<div><span>{k}</span><strong>{v}</strong></div>" for k, v in stats)
    static = render_prepared(doc, "text", function=function, path=path, limit=max(1, s["groups"]))
    return f"""
<section class="stats" aria-label="Full study totals">{tiles}</section>
<div id="explorer" hidden>
<section class="chooser" aria-label="Choose a relationship">
<label>Event group<select id="group"></select></label>
<div class="steps"><button id="prev" aria-label="Previous group">←</button><button id="next" aria-label="Next group">→</button></div>
<span id="position" aria-live="polite"></span>
</section>
<section id="overview" aria-label="Event overview"></section>
<nav aria-label="Evidence views" id="views">
<button data-view="sites" aria-pressed="true">Decision sites</button>
<button data-view="rank" aria-pressed="false">Top K</button>
<button data-view="review" aria-pressed="false">Review costs</button>
<button data-view="future" aria-pressed="false">Follow-up</button>
<button data-view="evidence" aria-pressed="false">Evidence</button>
</nav>
<section id="details" class="panel" aria-label="Selected evidence">
<div class="toolbar">
<label id="metric-label">Ranking<select id="metric"></select></label>
<label id="budget-label">Budget<select id="budget"></select></label>
<label id="state-label">Correspondence<select id="state"></select></label>
<label id="scope-label">Show<select id="scope"></select></label>
<label id="search-label">Find a function<input id="search" type="search" placeholder="Name or path" autocomplete="off"></label>
</div>
<div id="detail"></div>
<div class="pagination" id="paging" hidden>
<span id="page-info" role="status"></span>
<button id="earlier">Previous</button><button id="later">Next</button></div>
</section>
</div>
<details id="fallback" open class="panel"><summary>Text report</summary><pre>{_text(static)}</pre></details>
<details class="panel"><summary>Study design and inputs</summary><dl>{_design(doc)}</dl></details>
<details class="panel"><summary>Interpretation and limits</summary>
<p>Each measured group connects explicit caller and helper mappings for one parent and child.
Excess counts decisions and Boolean operators, subtracting one base point per function from summed CC.
A unique match is a shared syntax fingerprint. It cannot prove a move or behavior preservation.</p>
<p>The two live snapshots include other edits. Fixed competitors replace only the chosen group.
The Top K table integrates uniform boundary ties. Review costs show one reproducible order.</p>
<p>Indirect exposure means a related function could be affected without being inspected.
Full review pays for every distinct member, including new helpers outside the established ranking.
NLOC measures source volume. Budgets model effort and carry no empirical time calibration.</p>
<p>Follow-up starts after the event. An edited body may reflect a feature, a repair or other work.
Unknown outcomes widen the paired bounds. These bounds describe missing information, not statistical precision.</p>
</details>"""


def report(doc, function, path):
    bundle = files(__package__)
    style = bundle.joinpath("review.css").read_text(encoding="utf-8")
    script = bundle.joinpath("review.js").read_text(encoding="utf-8")
    evidence = (
        json.dumps(
            _projection(doc, function, path) if doc["summary"] else None,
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
    reasons = " · ".join(_text(x.replace("_", " ")) for x in doc["reasons"])
    notice = f'<p class="notice">{reasons}</p>' if reasons else ""
    subject = doc["source"].get("repository") or "Local Git history"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="generator" content="metrolith-lineage {doc["format_version"]}">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Complexity redistribution · Metrolith</title>
<style>{style}</style>
</head>
<body>
<header><div class="wrap bar">
<svg viewBox="0 0 32 32" width="30" height="30" aria-hidden="true">
<path d="M3 26V15M11 26V5M19 26V12M27 26V8" fill="none" stroke="currentColor" stroke-width="5"/>
</svg><strong>Metrolith</strong><span>Function research</span><small>Offline report</small></div></header>
<main class="wrap">
<p class="eyebrow">{_text(subject)} · Python lineage</p>
<div class="title"><h1>Complexity redistribution</h1><span class="badge {doc["status"]}">{doc["status"]}</span></div>
<p class="subtitle">Where did the decisions go when the function boundaries changed?</p>
{notice}
{_body(doc, function, path)}
<footer>Metrolith {_text(doc["program_version"])} · {doc["format"]} {doc["format_version"]}
 · Lineage contract {doc["lineage_contract_version"]}<br>Source SHA-256 <code>{doc["source_sha256"]}</code></footer>
</main>
<script id="data" type="application/json">{evidence}</script>
<script>{script}</script>
</body>
</html>
"""
