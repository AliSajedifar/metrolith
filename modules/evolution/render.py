"""English review views and a lossless, deterministic interchange rendering."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from archlens_json import EVIDENCE_JSON_LIMITS, dumps_strict
from modules.changed_code import _code_span
from modules.summary import visible_text

from .evidence import CC, COGNITIVE
from .review import date, interesting, select
from .review import label as _label
from .review import span as _span
from .validation import validate_document


def canonical_json(document: Mapping[str, Any]) -> str:
    """Only publish evidence that fits the offline reader's JSON limits."""
    validate_document(document)
    return dumps_strict(
        document, source="evolution", limits=EVIDENCE_JSON_LIMITS,
        sort_keys=True, indent=2, ensure_ascii=True, trailing_newline=True,
    )


def _change(link: Mapping, key: str) -> str:
    a, b = link["base"]["metrics"][key], link["head"]["metrics"][key]
    return f"{a} -> {b} ({b - a:+d})"


def _trajectory(track: Mapping, code) -> str:
    points = track["points"]
    first, last = _label(points[0]), _label(points[-1])
    label = code(first) if first == last else f"{code(first)} -> {code(last)}"
    series = " -> ".join(f"r{p['revision']}={p[CC]}/{p[COGNITIVE]}" for p in points)
    net, peak = track["net_delta"], track["peak"]
    return (f"- {track['id']}  {label}  {series}  "
            f"(net {net[CC]:+d}/{net[COGNITIVE]:+d}, peak {peak[CC]}/{peak[COGNITIVE]})")


def _file(file: Mapping, code) -> list[str]:
    sides = [file[s] for s in ("base", "head") if file[s]]
    label = " -> ".join(code(p) for p in dict.fromkeys(side["path"] for side in sides))
    prefix = f"- {label} ({file['change_kind']})"
    if file["delta"] is None:
        reasons = [file["comparison_unavailable_reason"]]
        reasons.extend(s["reason"] for s in sides if s["reason"])
        return [f"{prefix}  No file delta ({', '.join(code(v) for v in dict.fromkeys(reasons))})"]
    a, b = file["base"][CC], file["head"][CC]
    line = f"{prefix}  CC total {a['total']} -> {b['total']}, max {a['max']} -> {b['max']}, "
    line += f"median {a['median']} -> {b['median']}"
    masked = [k for k in ("total", "max") if file["increase_with_nonrising_" + k]]
    if masked:
        line += ". A function increased while file " + " and ".join(masked) + " did not rise."
    lines = [line]
    counts = file["cyclomatic_accounting"]
    if counts["increases"] or counts["decreases"] or counts["base_residual"] or counts["head_residual"]:
        lines.append(
            f"  - Within-file CC gains {counts['increase_sum']}, losses {counts['decrease_magnitude']}. "
            f"Unpaired or transferred CC {counts['base_residual']} -> {counts['head_residual']}."
        )
    bound = file["persistence_bounds"]
    if bound and (bound["minimum_increases"] or counts["increases"]):
        prefix = f"  - Minimum CC increases if all functions persisted = {bound['minimum_increases']}"
        witness = bound["witness"]
        if witness:
            prefix += (f" ({witness['base_above']} -> {witness['head_above']} "
                       f"above CC {witness['cut']})")
        lines.append(prefix + f". Allowing one replacement gives a minimum of "
                     f"{bound['minimum_increases_with_one_replacement']}.")
    return lines


def _heading_lines(doc: Mapping, markdown: bool, code) -> list[str]:
    title = "Metrolith function evolution"
    version = doc["format_version"]
    lines = [f"# {title}" if markdown else f"{title} {version}", "",
             f"Format {code(doc['format'])} {version}, produced by Metrolith {code(doc['program_version'])}.",
             "", f"- Status {doc['status']}"]
    request = doc["request"]
    if doc["reasons"]:
        lines.append("- Reasons " + ", ".join(code(reason) for reason in doc["reasons"]))
    if doc["summary"] is None:
        lines.append(f"- Requested {code(request['base'])} -> {code(request['head'])}")
        hints = {
            "history_limit_exceeded": "Use a closer base or explicitly raise --max-steps.",
            "base_not_on_first_parent_chain": "Choose a base on the first-parent chain or omit --history.",
            "shallow_history_incomplete": "Use a local repository containing the requested history.",
            "source_not_repository_root": "Pass the root of the local Git repository.",
        }
        if hint := hints.get(doc["reasons"][0]):
            lines.extend(["", hint])
        return lines

    counts, git = doc["summary"], doc["git"]
    scope = "all measured files" if request["scope"] == "all" else "changed files"
    lines += [
        f"- Commits {code(git['base_sha'])} -> {code(git['head_sha'])}",
        f"- Mode {request['mode']}, matching {request['matching']} "
        f"(contract {doc['matching_contract_version']}), steps {counts['step_count']}",
        f"- Scope {scope}. Git file changes {counts['changed_files']}, "
        f"unchanged file comparisons {counts['unchanged_files']}",
        f"- Candidate pairs across all steps {counts['matched_pairs']}",
        f"- Cyclomatic changes   {counts['increases']} up, {counts['decreases']} down, "
        f"{counts['unchanged_cc']} unchanged",
        f"- Cognitive changes   {counts['cognitive_increases']} up, {counts['cognitive_decreases']} down",
        f"- Pairs with opposite directions {counts['opposite_directions']}",
        f"- File comparisons with a hidden rise   {counts['masked_by_total']} by total, "
        f"{counts['masked_by_max']} by maximum",
        f"- Unpaired observations across steps   {counts['base_observations'] - counts['matched_pairs']} "
        f"base, {counts['head_observations'] - counts['matched_pairs']} head",
        "",
        "CC means cyclomatic complexity. Correspondences are candidates. "
        "Measurements use committed trees only.",
    ]
    if not doc["steps"]:
        lines.extend(["", "Both revisions resolve to the same commit."])
    return lines


def _pair_lines(track_id: str, link: Mapping, code) -> list[str]:
    lines = []
    old, new = link["base"], link["head"]
    label = code(_label(old))
    if _label(old) != _label(new):
        label += " -> " + code(_label(new))
    evidence = link["basis"]
    if link["similarity_bps"] is not None:
        evidence += f" {link['similarity_bps'] / 100:.2f}%"
    if link["changes"]:
        evidence += ", " + ", ".join(link["changes"])
    lines.extend([
        f"- {track_id}  {label} ({_span(old)} -> {_span(new)}, {evidence})",
        f"  - CC {_change(link, CC)}, cognitive {_change(link, COGNITIVE)}, "
        f"decisions {link['delta']['decision_point_count']:+d}, "
        f"boolean operators {link['delta']['boolean_operator_count']:+d}.",
    ])
    extra = []
    for metric, title in (("max_nesting_depth", "nesting"), ("max_condition_operator_count", "condition"),
                       ("formal_parameter_count", "parameters"), ("nloc", "NLOC")):
        if link["delta"][metric]:
            extra.append(f"{title} {link['delta'][metric]:+d}")
    if extra:
        lines.append("  - " + ", ".join(extra) + ".")
    return lines


def _step_lines(doc, index, pairs, review, show_unchanged, code, heading) -> list[str]:
    lines = []
    edge, rest = doc["steps"][index], review.unresolved[index]
    lines.extend(["", heading(
        f"r{index} {edge['base_sha'][:12]} ({date(doc['revisions'][index])}) -> "
        f"r{index + 1} {edge['head_sha'][:12]} ({date(doc['revisions'][index + 1])})"
        f" [{edge['status']}]"
    ), ""])
    if not edge["summary"]["changed_files"]:
        lines.append("The two committed trees have no file changes.")
    skipped = 0
    for file in review.files[index]:
        if (not show_unchanged and not review.focused and file["change_kind"] == "unchanged"
                and file["base"]["status"] == file["head"]["status"] == "complete"
                and file["base"]["content_sha256"] == file["head"]["content_sha256"]):
            continue
        if not show_unchanged and not review.focused and all(
            not file[s] or file[s]["status"] == "excluded" for s in ("base", "head")
        ):
            skipped += 1
            continue
        lines.extend(_file(file, code))
    if skipped:
        lines.append(f"- Changed files outside measurement scope {skipped}. See JSON for details.")
    if pairs:
        lines.extend(["", "Candidate pairs", ""])
    for track_id, link in pairs:
        lines.extend(_pair_lines(track_id, link, code))
    if rest:
        lines.extend(["", "Unpaired observations", ""])
        for item in rest:
            row = item["observation"]
            lines.append(f"- {item['side']}  {code(_label(row))} ({_span(row)})  "
                         f"CC {row['metrics'][CC]}, cognitive {row['metrics'][COGNITIVE]}, "
                         f"{item['status']} ({code(item['reason'])})")
    return lines


def _render(
    doc: Mapping[str, Any], *, markdown: bool, show_unchanged: bool,
    function: str | None, path: str | None,
) -> str:
    validate_document(doc)

    def code(value):
        return _code_span(value, table_cell=False) if markdown else visible_text(value)

    def heading(value):
        return "## " + value if markdown else value

    lines = _heading_lines(doc, markdown, code)
    if not doc["steps"]:
        return "\n".join(lines) + "\n"
    counts = doc["summary"]
    review = select(doc, show_unchanged=show_unchanged, function=function, path=path)
    if review.focused:
        focus = ", ".join(code(v) for v in (path, function) if v is not None)
        lines.extend(["", f"Showing tracks that include {focus}. Counts and file aggregates retain full scope."])
    if doc["request"]["mode"] == "first_parent" and review.tracks:
        lines.extend(["", heading("Trajectories"), "",
                      "Each point gives revision=CC/cognitive. Gaps skip steps where the file was untouched.", ""])
        lines.extend(_trajectory(t, code) for t in review.tracks)

    found = False
    shown = 0
    for index, edge in enumerate(doc["steps"]):
        pairs = [(review.track_ids[index, j], m) for j, m in enumerate(edge["matches"])
                 if (index, j) in review.track_ids and (review.focused or show_unchanged or interesting(m))]
        rest = review.unresolved[index]
        if review.focused and not pairs and not rest and not review.files[index]:
            continue
        found = True
        shown += len(pairs)
        lines.extend(_step_lines(doc, index, pairs, review, show_unchanged, code, heading))
    if review.focused and not found:
        lines.extend(["", "No callable observations matched this selection in the measured scope."])
        if doc["request"]["scope"] == "changed":
            lines.append("Untouched files require a new measurement with --all-files.")
    if not review.focused and not show_unchanged and counts["matched_pairs"] > shown:
        lines.extend(["", "Use --show-unchanged to include stable pairs. JSON includes every observation."])
    return "\n".join(lines) + "\n"


def render_text(
    document: Mapping[str, Any], *, show_unchanged: bool = False,
    function: str | None = None, path: str | None = None,
) -> str:
    return _render(document, markdown=False, show_unchanged=show_unchanged, function=function, path=path)


def render_markdown(
    document: Mapping[str, Any], *, show_unchanged: bool = False,
    function: str | None = None, path: str | None = None,
) -> str:
    return _render(document, markdown=True, show_unchanged=show_unchanged, function=function, path=path)
