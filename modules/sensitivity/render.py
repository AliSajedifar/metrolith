"""Readable reports. The row limit never changes a comparison population."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from modules.changed_code import _code_span
from modules.evolution.review import label, span
from modules.summary import visible_text

from .analysis import validate_document
from .review import Entry, Score, group_label, priority, reviews, source_label
from .settings import LABELS
from .statistics import THRESHOLD_DECISIONS


def _interval(low: int, high: int) -> str:
    return str(low) if low == high else f"{low}-{high}"


def _coverage(counts: Mapping) -> str:
    return (
        f"{counts['compared']} of {counts['candidates']} candidates compared, "
        f"{counts['missing_measurement']} withheld for missing values, "
        f"{counts['unpaired_base']} unpaired at base and {counts['unpaired_head']} at head "
        f"({counts['ambiguous']} ambiguous), "
        f"{counts['unavailable_file_sides']} unavailable file sides."
    )


def _agreement(title, record):
    if record["undefined_reason"]:
        return f"- {title} agreement is undefined ({record['undefined_reason'].replace('_', ' ')})."
    return (
        f"- {title} agreement has Spearman {record['spearman']:.4f} "
        f"and Kendall tau-b {record['kendall_tau_b']:.4f} "
        f"({record['discordant']} discordant pairs)."
    )


def _budgets(budgets, markdown):
    if markdown:
        yield "| Queue | K | Left / right | Overlap | Changed memberships | Shared / left only / right only with ties |"
        yield "|---|---:|---:|---:|---:|---:|"
    for choice in budgets:
        for key, title in (("level", "Highest"), ("increase", "Increases")):
            item = choice[key]
            if item is None:
                continue
            sizes = f"{item['left']['selected']} / {item['right']['selected']}"
            overlap = _interval(item["min_overlap"], item["max_overlap"])
            changed = _interval(item["min_changed_memberships"], item["max_changed_memberships"])
            ties = item["including_ties"]
            inclusive = f"{ties['both']} / {ties['left_only']} / {ties['right_only']}"
            if markdown:
                yield f"| {title} | {choice['k']} | {sizes} | {overlap} | {changed} | {inclusive} |"
            else:
                yield (
                    f"  {title} K={choice['k']}  selected {sizes}, overlap {overlap}, "
                    f"changed memberships {changed}, with ties (shared / left / right) {inclusive}"
                )


def _decisions(pair):
    if pair["direction_counts"] is not None:
        d = pair["direction_counts"]
        yield (
            f"- Different directions {d['different']} ({d['opposite']} opposite, "
            f"{d['one_flat']} flat on one side). Both flat {d['both_flat']}."
        )
        yield (
            f"- Increases flagged by both {d['both_increase']}, "
            f"left only {d['left_only_increase']}, right only {d['right_only_increase']}."
        )
    flags = pair["thresholds"] or {}
    for key in THRESHOLD_DECISIONS:
        if key not in flags:
            continue
        item = flags[key]
        yield (
            f"- Thresholds ({key}) shared {item['both']}, left only {item['left_only']}, "
            f"right only {item['right_only']}, neither {item['neither']}."
        )


def _stability(bounds):
    interval = (_interval(bounds["lowest"], bounds["highest"])
                if bounds["higher"] else f"{bounds['lowest']} or higher")
    jumps = [
        f"T={item['limit']} affects {item['affected']} " + ("observation" if item["affected"] == 1 else "observations")
        for item in (bounds["lower"], bounds["higher"]) if item is not None
    ]
    return f"Same flags for T={interval}." + (" " + ". ".join(jumps) + "." if jumps else "")


def _score(metric: str, score: Score, k: int) -> str:
    measured = str(score.head)
    if score.delta is not None:
        measured = f"{score.base} -> {score.head} ({score.delta:+d})"
    level = f"rank {_interval(*score.level_rank)} {score.selected(k)}"
    change = ""
    if score.change_rank:
        change = f", change rank {_interval(*score.change_rank)} {score.selected(k, True)}"
    limit = ""
    if score.above is not None:
        limit = ", " + (score.crossing or ("above" if score.above else "within"))
    return f"{metric} {measured} [{level}{change}{limit}]"


def _entry(entry: Entry, a: str, b: str, k: int, code) -> str:
    candidate = entry.candidate
    head = candidate.head
    identity = code(f"{label(head)} {span(head)}")
    if candidate.base and label(candidate.base) != label(head):
        identity = f"{code(label(candidate.base))} -> {identity}"
    if entry.missing:
        return f"- {identity} withheld for {', '.join(entry.missing)}"
    x, y = entry.scores[a], entry.scores[b]
    note = ""
    if (x.delta or 0) * (y.delta or 0) < 0:
        note = "Opposite directions. "
    elif x.trend != y.trend:
        note = "Different directions. "
    elif x.above is not None and y.above is not None and x.above != y.above:
        note = "Threshold disagreement. "
    return f"- {note}{identity} | {_score(a, x, k)} | {_score(b, y, k)}"


@dataclass(frozen=True, slots=True)
class _Presentation:
    markdown: bool
    limit: int

    def code(self, value: Any) -> str:
        clean = visible_text(value)
        return _code_span(clean, table_cell=False) if self.markdown else clean

    def title(self, value: str, level: int = 2) -> str:
        return "#" * level + " " + value if self.markdown else value


def _header(document, style):
    version = document["format_version"]
    program = style.code(document["program_version"])
    title = "Metrolith metric sensitivity"
    yield style.title(title, 1) if style.markdown else f"{title} {version}"
    yield ""
    yield f"Format {style.code(document['format'])} {version}, produced by Metrolith {program}."
    yield ""
    yield "- Status " + document["status"]
    yield "- Source " + style.code(source_label(document["source"]))
    yield "- Source SHA-256 " + style.code(document["source_sha256"])
    if document["reasons"]:
        yield "- Reasons " + ", ".join(map(style.code, document["reasons"]))


def _population_notes(summary, settings, focus):
    yield "- Population " + (settings["language"] or settings["grouping"].replace("_", " "))
    units = "group" if summary["group_count"] == 1 else "groups"
    yield f"- {summary['group_count']} {units}. " + _coverage(summary["coverage"])
    if focus:
        yield f"- Detail filter {focus}. Ranks and counts still use each full group."
    limits = settings["thresholds"]
    if limits:
        yield "- Strict thresholds " + ", ".join(
            f"{name} > {limits[name]}" for name in settings["metrics"] if name in limits
        )
    if "cc-no-boolean" in settings["metrics"]:
        yield "- cc-no-boolean uses 1 + decision points as an alternative to measured CC."
    yield ""


def _totals(summary, style):
    yield ""
    yield style.title("Across groups")
    yield ""
    yield "These totals count observations in each group. A function can recur across steps."
    for pair in summary["pairs"]:
        yield ""
        yield style.title(f"{pair['left']} vs {pair['right']}", 3)
        yield ""
        yield from _decisions(pair)
        for item in pair["budgets"]:
            for key in ("level", "increase"):
                bounds = item[key]
                if bounds is None:
                    continue
                delta = _interval(bounds["min_changed_memberships"], bounds["max_changed_memberships"])
                yield f"- {key.capitalize()} K={item['k']} per group has {delta} changed memberships."


def _thresholds(group, settings):
    for metric in settings["metrics"]:
        ranking = group["rankings"][metric]
        flags = ranking["threshold_counts"]
        if not flags:
            continue
        label_counts = ", ".join(f"{key} {flags[key]}" for key in THRESHOLD_DECISIONS if key in flags)
        bounds = ranking["threshold_stability"]
        note = " " + _stability(bounds) if bounds else ""
        yield f"- {metric} > {settings['thresholds'][metric]} has {label_counts}.{note}"


def _pair_details(pair, entries, style):
    a, b = pair["left"], pair["right"]
    yield ""
    yield style.title(f"{LABELS[a]} ({a}) vs {LABELS[b]} ({b})", 3)
    yield ""
    yield _agreement("Level", pair["level_agreement"])
    if pair["change_agreement"] is not None:
        yield _agreement("Change", pair["change_agreement"])
    yield from _decisions(pair)
    yield ""
    yield from _budgets(pair["budgets"], style.markdown)
    if not entries:
        return
    k = pair["budgets"][0]["k"]
    rows = sorted(entries, key=lambda e: priority(e, a, b, k))[:style.limit]
    yield ""
    yield f"Details for K={k}, showing {len(rows)} of {len(entries)} candidates."
    yield ""
    for entry in rows:
        yield _entry(entry, a, b, k, style.code)


def _excluded(view, style):
    if not view.unresolved and not view.unavailable:
        return
    yield ""
    yield style.title("Excluded evidence", 3)
    yield ""
    for item in view.unresolved[:style.limit]:
        yield f"- {item['side']} {style.code(label(item['observation']))} ({style.code(item['reason'])})"
    for item in view.unavailable[:style.limit]:
        yield f"- {item['side']} {style.code(item['path'])} ({style.code(item['reason'])})"
    if max(len(view.unresolved), len(view.unavailable)) > style.limit:
        yield "- Additional exclusions are available in CSV and JSON."


def _group_details(document, view, style, focus):
    group = view.group
    yield ""
    yield style.title(group_label(document["source"], group))
    yield ""
    yield _coverage(group["coverage"])
    if not group["coverage"]["compared"]:
        yield "No comparable observations."
    if not view.entries and focus:
        yield "No candidates match the detail filter."
    yield from _thresholds(group, document["settings"])
    for pair in group["pairs"]:
        yield from _pair_details(pair, view.entries, style)
    yield from _excluded(view, style)


def _report(document, *, function, path, limit, markdown):
    validate_document(document)
    if type(limit) is not int or limit < 1:
        raise ValueError("The detail limit must be a positive integer")
    style = _Presentation(markdown, limit)
    yield from _header(document, style)
    summary = document["summary"]
    if summary is None:
        yield ""
        yield "No comparison is available."
        return
    focus = ", ".join(style.code(s) for s in (function, path) if s)
    yield from _population_notes(summary, document["settings"], focus)
    if not document["groups"]:
        yield "No comparison groups in this selection."
        return
    yield "Ranks start at 1 for the highest score. Ranges allow all choices within a tie."
    yield "One replacement changes two memberships. The with-ties counts include the entire boundary."
    if summary["step_count"] is not None:
        yield "Change ranks use signed differences. Only positive changes enter the increases queue."
    if summary["group_count"] > 1:
        yield from _totals(summary, style)
    for view in reviews(document, function=function, path=path):
        yield from _group_details(document, view, style, focus)


def render_text(
    document: Mapping, *, function: str | None = None, path: str | None = None, limit: int = 10,
) -> str:
    return "\n".join(_report(document, function=function, path=path, limit=limit, markdown=False)) + "\n"


def render_markdown(
    document: Mapping, *, function: str | None = None, path: str | None = None, limit: int = 10,
) -> str:
    return "\n".join(_report(document, function=function, path=path, limit=limit, markdown=True)) + "\n"
