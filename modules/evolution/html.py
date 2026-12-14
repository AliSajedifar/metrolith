"""Self-contained review report. No external resources or source code snippets."""

from __future__ import annotations

import base64
import hashlib
import html
import json
from collections.abc import Mapping
from importlib.resources import files
from typing import Any

from modules.summary import visible_text

from .comparison import TrackPoint, track_points
from .evidence import CC, COGNITIVE
from .review import Review, date, interesting, label, name, select, span
from .validation import validate_document


def _text(value: Any) -> str:
    return html.escape(visible_text(value))


def _hash(value: str) -> str:
    return base64.b64encode(hashlib.sha256(value.encode("utf-8")).digest()).decode("ascii")


def _change_flags(link: Mapping, masked: set) -> set[str]:
    flags = {"changed"} if interesting(link) else set()
    delta = link["delta"]
    if delta[CC] > 0:
        flags.add("rise")
        if (link["base"]["path"], link["head"]["path"]) in masked:
            flags.add("masked")
    if delta[CC] < 0:
        flags.add("fall")
    if delta[CC] * delta[COGNITIVE] < 0:
        flags.add("opposite")
    if "moved" in link["changes"] or "renamed" in link["changes"]:
        flags.add("moved")
    return flags


def _browser_point(point: TrackPoint, meta: Mapping) -> dict:
    row, link = point.row, point.incoming
    evidence = "initial" if point.status == "initial" else "untouched path"
    if link:
        evidence = link["basis"].replace("_", " ")
        if link["similarity_bps"] is not None:
            evidence += f" {link['similarity_bps'] / 100:.2f}%"
        if link["changes"]:
            evidence += " · " + ", ".join(s.replace("_", " ") for s in link["changes"])
    metrics = row["metrics"]
    return {
        "revision": point.revision, "sha": meta["commit_sha"], "date": date(meta),
        "name": visible_text(name(row)), "path": visible_text(row["path"]),
        "span": span(row), "cc": metrics[CC], "cognitive": metrics[COGNITIVE],
        "decisions": metrics["decision_point_count"], "boolean": metrics["boolean_operator_count"],
        "nesting": metrics["max_nesting_depth"], "evidence": evidence,
    }


def _compact_tracks(doc: Mapping, review: Review) -> list[dict]:
    """Ship only displayed source labels, metrics and evidence in the browser."""
    masked = [
        {(f["base"]["path"], f["head"]["path"]) for f in files
         if f["increase_with_nonrising_total"] or f["increase_with_nonrising_max"]}
        for files in review.files
    ]
    tracks = []
    for track in review.tracks:
        points = []
        flags = set()
        magnitude = 0
        for point in track_points(doc["steps"], track):
            points.append(_browser_point(point, doc["revisions"][point.revision]))
            if point.incoming:
                delta = point.incoming["delta"]
                magnitude = max(magnitude, abs(delta[CC]), abs(delta[COGNITIVE]))
                flags.update(_change_flags(point.incoming, masked[point.revision - 1]))
        if track["peak"][CC] > max(points[0]["cc"], points[-1]["cc"]):
            flags.add("peak")
        tracks.append({
            "id": track["id"], "language": track["points"][0]["language"],
            "points": points, "flags": sorted(flags), "magnitude": magnitude,
        })
    tracks.sort(key=lambda t: (-t["magnitude"], -len(t["points"]), int(t["id"][1:])))
    return tracks


def _rows(items: list[list[str]]) -> str:
    return "".join("<tr>" + "".join(f"<td>{_text(v)}</td>" for v in group) + "</tr>" for group in items)


def _table(title: str, headers: list[str], rows: list[list[str]], key: str) -> str:
    header = "".join(f'<th scope="col">{value}</th>' for value in headers)
    if not rows:
        content = '<p class="note">No entries in this selection.</p>'
    else:
        content = (f'<div class="scroll"><table aria-label="{title}"><thead><tr>{header}</tr></thead>'
                   f'<tbody>{_rows(rows)}</tbody></table></div>')
    return (f'<details class="panel ledger" id="{key}"><summary>{title}'
            f'<span class="count">{len(rows)}</span></summary>{content}</details>')


def _tables(doc: Mapping, review: Review) -> str:
    files, rest = [], []
    for i, units in enumerate(review.files):
        step = f"r{i} → r{i + 1}"
        for unit in units:
            a, b = unit["base"], unit["head"]
            paths = " → ".join(dict.fromkeys(f["path"] for f in (a, b) if f))
            if unit["delta"] is None:
                reason = " · ".join(dict.fromkeys(
                    [unit["comparison_unavailable_reason"]] + [f["reason"] for f in (a, b) if f and f["reason"]]
                ))
                files.append([step, paths, "—", "—", "—", "—", reason.replace("_", " ")])
                continue
            accounting = unit["cyclomatic_accounting"]
            bound = unit["persistence_bounds"]
            masked = [k for k in ("total", "max") if unit["increase_with_nonrising_" + k]]
            note = "Local rise hidden by " + " and ".join(masked) if masked else unit["change_kind"].replace("_", " ")
            files.append([
                step, paths, f"{a[CC]['total']} → {b[CC]['total']}", f"{a[CC]['max']} → {b[CC]['max']}",
                f"{accounting['base_residual']} → {accounting['head_residual']}",
                str(bound["minimum_increases"]) if bound else "—", note,
            ])
        for r in review.unresolved[i]:
            row = r["observation"]
            rest.append([step, r["side"], label(row), span(row), str(row["metrics"][CC]),
                         str(row["metrics"][COGNITIVE]), r["status"] + " · " + r["reason"].replace("_", " ")])
    return (
        _table("File comparisons", ["Step", "Git path", "CC total", "CC max", "Residual", "Minimum", "Evidence"],
               files, "files")
        + _table("Unpaired observations", ["Step", "Side", "Function", "Lines", "CC", "Cognitive", "Evidence"],
                 rest, "unpaired")
        + _table("Revision index", ["Revision", "UTC date", "Commit", "First parent", "Analysis"],
                 [[f"r{i}", date(r), r["commit_sha"], r["first_parent_sha"] or "—", r["analysis_status"]]
                  for i, r in enumerate(doc["revisions"])], "commits")
    )


def _overview(doc: Mapping, function: str | None, path: str | None) -> str:
    request = doc["request"]
    reasons = " · ".join(_text(r.replace("_", " ")) for r in doc["reasons"])
    git = doc["git"]
    start = git["base_sha"][:12] if git else request["base"]
    end = git["head_sha"][:12] if git else request["head"]
    scope = "all measured files" if request["scope"] == "all" else "changed files"
    title = f"""<div class="heading"><div>
    <h1>Function evolution</h1>
    <p class="range"><code>{_text(start)}</code> → <code>{_text(end)}</code>
    <span>{request['mode'].replace('_', '-')} · {request['matching']} matching · {scope}</span></p>
    </div><span class="state {doc['status']}">{doc['status']}</span></div>"""
    if reasons:
        title += f'<p class="warning">{reasons}</p>'
    s = doc["summary"]
    if not s:
        return title + '<p class="note">This request produced no measurements.</p>'
    selection = " / ".join(_text(v) for v in (path, function) if v is not None)
    stats = [
        ("Candidate pairs", s["matched_pairs"], f"Git transitions · {s['step_count']}"),
        ("CC increases", s["increases"], f"Down {s['decreases']} · stable {s['unchanged_cc']}"),
        ("Hidden by file total", s["masked_by_total"], f"Hidden by maximum · {s['masked_by_max']}"),
        ("Unpaired observations", s["base_observations"] + s["head_observations"] - 2 * s["matched_pairs"],
         f"{s['base_ambiguous'] + s['head_ambiguous']} ambiguous"),
    ]
    cells = "".join(f"<section><h2>{key}</h2><strong>{value}</strong><p>{detail}</p></section>"
                    for key, value, detail in stats)
    title += f'<div class="stats panel">{cells}</div>'
    if selection:
        title += f'<p class="note">Showing {selection}. Totals above cover the full comparison.</p>'
    return title


_EXPLORER = """
<section class="explorer panel" aria-label="Function trajectories">
  <aside>
    <div class="filters">
      <label for="query">Find a function</label>
      <input id="query" type="search" autocomplete="off" placeholder="Name, path or commit">
      <select id="filter" aria-label="Filter tracks">
        <option value="changed">Changed functions</option>
        <option value="all">All candidates</option>
        <option value="rise">Cyclomatic increase</option>
        <option value="fall">Cyclomatic decrease</option>
        <option value="masked">Hidden increase</option>
        <option value="peak">Intermediate peak</option>
        <option value="moved">Renamed or moved</option>
        <option value="opposite">Opposite directions</option>
      </select>
    </div>
    <div class="switcher"><span id="results" role="status"></span>
      <button id="prev" aria-label="Previous page">←</button>
      <button id="next" aria-label="Next page">→</button></div>
    <div id="tracks" aria-label="Matching functions"></div>
  </aside>
  <article id="detail" aria-live="polite">
    <noscript>Enable local JavaScript for the trajectory explorer. The evidence tables below remain available.</noscript>
  </article>
</section>
"""


def render_html(
    document: Mapping[str, Any], *, show_unchanged: bool = False,
    function: str | None = None, path: str | None = None,
) -> str:
    """Create one portable report. Search and chart selection run locally."""
    validate_document(document)
    review = select(document, show_unchanged=True, function=function, path=path)
    tracks = _compact_tracks(document, review)
    settings = {
        "tracks": tracks,
        "all": review.focused or show_unchanged or not any("changed" in t["flags"] for t in tracks),
    }
    data = json.dumps(settings, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    resources = files(__package__)
    style = (resources / "review.css").read_text(encoding="utf-8")
    script = (resources / "review.js").read_text(encoding="utf-8")
    policy = (f"default-src 'none'; script-src 'sha256-{_hash(script)}'; "
              f"style-src 'sha256-{_hash(style)}'; base-uri 'none'; form-action 'none'")
    body = _overview(document, function, path)
    if document["summary"] is not None:
        if tracks:
            body += _EXPLORER
        else:
            body += '<p class="note">No candidate tracks in this selection. Check the evidence below.</p>'
        body += _tables(document, review)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="generator" content="metrolith-evolution {document['format_version']}">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Function evolution · Metrolith</title>
<style>{style}</style>
</head>
<body>
<header><div><b>Metrolith</b><span>Git history</span><small>Offline report</small></div></header>
<main>
{body}
<section class="guide"><h2>Reading the evidence</h2>
<p>CC means cyclomatic complexity. Pairs are one-to-one candidates.
Missing or ambiguous matches break a trajectory. A gap can span an untouched path.
Dates use the committer clock in UTC. Git order determines the horizontal axis.</p>
<p>Totals count observations per transition. The hidden counts measure file comparisons
where a function's CC rose while the file total or maximum did not rise.
Residuals include transfers and unpaired functions. The minimum is conditional on
every function persisting in an equal-sized file population. A dash means unavailable.</p>
</section>
<footer>Metrolith {_text(document['program_version'])} · metrolith-evolution {document['format_version']}
 · Matching contract {document['matching_contract_version']}</footer>
</main>
<script id="evidence" type="application/json">{data}</script>
<script>{script}</script>
</body>
</html>
"""
