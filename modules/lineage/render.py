"""English reports over a verified study. Filters never alter the candidate pool."""

from __future__ import annotations

from modules.changed_code import _code_span
from modules.summary import visible_text

from .accounting import SIDES, STATES
from .analysis import _serialize, validate_document
from .table import HEADERS, accepts, chunks, commit, event_index, observation

FORMATS = ("text", "markdown", "html", "json", *HEADERS)


def probability(pair):
    if pair is None:
        return "n/a"
    return str(pair[0]) if pair[1] == 1 else f"{pair[0]}/{pair[1]}"


def _comparison(group, markdown):
    if markdown:
        yield "| Ranking | Members | Other functions | Pool | Top K | Caller | Helper | Any | All |"
        yield "|---|---|---|---:|---:|---:|---:|---:|---:|"
    else:
        yield "Ranking          Members  Other functions    Pool   Top K   Caller   Helper   Any   All"
    for r in group["rankings"]:
        for b in r["budgets"]:
            values = [probability(b[k]) for k in ("caller", "helper", "any", "all")]
            if markdown:
                yield (
                    f"| {r['metric']} | {r['side']} | {r['competitors']} | {r['population']} "
                    f"| {b['k']} | " + " | ".join(values) + " |"
                )
            else:
                yield (
                    f"{r['metric']:<16} {r['side']:<8} {r['competitors']:<16} {r['population']:>6} "
                    f"{b['k']:>7}   " + "   ".join(values)
                )


def _decisions(window, safe):
    decision, followup = window["decision"], window["followup"]
    yield (
        f"- Eligible {decision['eligible']} functions, {decision['eligible_nloc']} NLOC. "
        f"Follow-up {followup['status'].replace('_', ' ')}."
    )
    if decision["reason"]:
        yield f"- {decision['reason'].replace('_', ' ').capitalize()}."
    for j, choice in enumerate(decision["choices"]):
        a, b = choice["individual"], choice["complete_group"]
        row = (
            f"- {choice['metric']} · {choice['budget']['label']} · individual {a['count']} functions "
            f"({a['nloc']} NLOC), indirect {len(choice['indirect'])}, "
            f"complete groups {b['count']} functions ({b['nloc']} NLOC)"
        )
        if followup["evaluations"]:
            result = followup["evaluations"][j]
            delta = result["complete_minus_individual"]
            row += (
                f". Edited {result['individual']['edited']} direct, {result['indirect']['edited']} indirect, "
                f"{result['complete_group']['edited']} with full review. "
                f"Paired difference [{delta['low']}, {delta['high']}]"
            )
        yield row
    yield f"- Decision SHA-256 {safe(window['decision_sha256'])}"


def _details(doc, group, window, safe, markdown):
    prefix = "## " if markdown else ""
    yield f"{prefix}{group['action'].capitalize()} · {group['id'][:12]}"
    yield ""
    for i in group["attempts"]:
        item = doc["attempts"][i]
        yield f"- Event {safe(item['event_id'])} · {item['review']} · {item['status']}"
        for issue in item["problems"]:
            yield f"- {safe(issue.replace('_', ' '))}"
    if not group["effects"]:
        yield "No joint accounting for this component."
        return
    followup, decision = window["followup"], window["decision"]
    results = {
        tuple(o["ref"]): x
        for o, x in zip(decision["observations"], followup["observations"], strict=False)
    }
    for side in SIDES:
        sha = commit(doc, group["cut"] - int(side == "before"))
        yield f"- {side.capitalize()} {safe(sha)}"
        for m in group["members"][side]:
            row = observation(doc, m["ref"])
            label = f"{row['path']}#L{row['start_line']}-L{row['end_line']}"
            values = row["metrics"]
            line = (
                f"  - {m['role'].capitalize()} {safe(row['qualified_name'])} at {safe(label)} · "
                f"CC {values['cyclomatic_complexity']}, cognitive {values['cognitive_complexity']}, "
                f"NLOC {values['nloc']}"
            )
            if side == "after" and (end := results.get(tuple(m["ref"]))):
                line += (
                    f" · {end['state']} at +{end['step']} "
                    f"({safe(end['reason'].replace('_', ' '))}, {commit(doc, end['revision'])[:12]})"
                )
            yield line
    for relation in group["relations"]:
        yield (
            f"- Caller match {relation['caller_basis']}, helper {relation['helper_basis']}, "
            f"{len(relation['direct_call_lines'])} matching calls, {relation['unique_transfers']} unique crossings"
        )
    # Saved JSON can have any object-key order. Present both paths identically.
    for scope in ("callers", "group"):
        changes = group["effects"][scope]
        yield (
            "- "
            + scope.capitalize()
            + " · "
            + ", ".join(
                f"{k.replace('_', ' ')} {changes['before'][k]} → {changes['after'][k]}"
                for k in (
                    "cc_sum",
                    "peak_cc",
                    "decisions",
                    "booleans",
                    "excess",
                    "cognitive_sum",
                    "peak_cognitive",
                    "nloc",
                )
            )
        )
    for side in SIDES:
        counts = group["site_counts"][side]
        yield f"- Sites {side} · " + ", ".join(
            f"{key.replace('_', ' ')} {counts[key]}" for key in STATES
        )
    yield ""
    yield "Top K probabilities under uniform boundary ties"
    yield ""
    yield from _comparison(group, markdown)


def _lines(doc, markdown, function, path, limit):
    def safe(value):
        return _code_span(value, table_cell=False) if markdown else visible_text(value)

    title = "Metrolith complexity redistribution"
    yield f"# {title}" if markdown else f"{title} {doc['format_version']}"
    yield ""
    yield f"Format {safe(doc['format'])} {doc['format_version']}, produced by Metrolith {safe(doc['program_version'])}."
    yield ""
    yield f"- Status {doc['status']}"
    for reason in doc["reasons"]:
        yield f"- Reason {safe(reason.replace('_', ' '))}"
    s = doc["summary"]
    if not s:
        return
    settings = doc["settings"]
    yield f"- Python · {s['revisions']} first-parent snapshots · {s['measured']} of {s['groups']} groups measured"
    yield f"- {s['attempts']} attempts, {s['relations']} distinct measured relations, {s['unique_transfers']} unique site crossings"
    yield (
        f"- Cohort {settings['cohort']}, lookback {settings['lookback']}, "
        f"follow-up {settings['horizon'] or 'off'}, matching {settings['follow_matching']}, "
        f"packing {settings['packing']}, seed {settings['seed']}"
    )
    for source in doc["source"]["inputs"]:
        yield (
            f"- {safe(source['tool'])} · {safe(source['version'] or 'unrecorded build')} · "
            f"{len(source['events'])} labels · SHA-256 {safe(source['sha256'])}"
        )
    agreement = s["agreement"]
    if agreement["reviewed_attempts"]:
        yield (
            f"- Reviewed sample · {agreement['positive_pairs']} positive, "
            f"{agreement['negative_pairs']} negative, {agreement['uncertain_pairs']} uncertain, "
            f"{agreement['conflicting_pairs']} conflicting pairs, "
            f"{agreement['unresolved_attempts']} unresolved attempts"
        )
        for row in agreement["comparisons"]:
            method = row["method"].replace("_", " ")
            label = method if row["source"] is None else f"{method} input {row['source'] + 1}"
            yield (
                f"- {label} · coverage {probability(row['coverage'])}, "
                f"sample precision {probability(row['precision'])}, "
                f"recall {probability(row['recall'])}, abstained {row['abstained']}"
            )
    for a in doc["attempts"]:
        if not a["group"]:
            yield f"- {safe(a['event_id'])} · {a['status']} · {safe(', '.join(a['problems']) or a['review'])}"
    events = event_index(doc)
    groups = [g for g in doc["groups"] if accepts(doc, g, function, path, events)]
    if not groups:
        yield "No matching event groups."
    if len(groups) > limit:
        yield f"Showing {limit} of {len(groups)} matching groups. Use --limit for more."
    windows = {w["cut"]: w for w in doc["windows"]}
    shown = set()
    for group in groups[:limit]:
        yield ""
        yield from _details(doc, group, windows.get(group["cut"]), safe, markdown)
        if group["effects"]:
            shown.add(group["cut"])
    for cut in sorted(shown):
        yield ""
        yield ("## " if markdown else "") + f"Review at {commit(doc, cut)[:12]}"
        yield ""
        yield from _decisions(windows[cut], safe)
    yield ""
    yield "Excess is the sum of CC minus one per function. Matching syntax alone cannot establish provenance."
    yield "Only direct inspections are charged. Indirect exposure lists uninspected members separately."
    yield "An edit is a body change after the event. Unknown outcomes widen the paired bounds."
    yield ""
    yield f"Source SHA-256 {safe(doc['source_sha256'])}"


def render_prepared(doc, fmt, *, function=None, path=None, limit=10):
    if fmt == "json":
        return _serialize(doc)
    if fmt == "html":
        from .html import report

        return report(doc, function, path)
    if fmt in HEADERS:
        return "".join(chunks(doc, fmt, function, path))
    if fmt not in ("text", "markdown") or type(limit) is not int or limit < 1:
        raise ValueError("Invalid report format or group limit")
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
