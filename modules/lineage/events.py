"""Import reviewed relations and two deliberately separate detector formats.

Retain only provenance, revision IDs and declaration locators. In particular,
a detector's codeElement, repository URL and author fields never enter a study.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path

from archlens_json import EVIDENCE_JSON_LIMITS, loads_bytes, read_bounded_bytes
from modules.backtest.history import valid_path

from .settings import MAX_EVENTS, MAX_INPUTS

EVENTS_FORMAT = "metrolith-lineage-events"
EVENTS_VERSION = "1.0.0"
ADAPTERS = ("reviewed", "refactoringminer", "benchmark")
ACTIONS = {"Extract Method": "extract", "Inline Method": "inline"}
ACTORS = ("caller_before", "caller_after", "helper")
IGNORED = ("outside_history", "other_operation", "unvalidated")
ISSUES = ("missing_declaration", "ambiguous_declaration", "unreadable_description")
LIMITS = replace(EVIDENCE_JSON_LIMITS, max_bytes=32 * 1024 * 1024, max_total_items=1_000_000)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def keys(obj, fields, optional=""):
    needed = set(fields.split())
    require(
        isinstance(obj, dict) and needed <= obj.keys() <= needed.union(optional.split()),
        f"Expected fields {fields}" + (f" with optional {optional}" if optional else ""),
    )


def label(value, maximum=256):
    return (
        isinstance(value, str)
        and 0 < len(value) <= maximum
        and value.isprintable()
        and value == value.strip()
    )


def digest(value, sizes=(64,)):
    return (
        isinstance(value, str)
        and len(value) in sizes
        and value != len(value) * "0"
        and re.fullmatch("[0-9a-f]+", value)
    )


def check_repository(name):
    if name is not None:
        require(
            label(name)
            and re.fullmatch(r"[A-Za-z0-9-]+/[\w.-]+", name, re.ASCII)
            and name.split("/")[1] not in (".", ".."),
            "Use a GitHub owner/name for --repository",
        )


def _location(loc, mode):
    keys(loc, "path qualified_name start_line end_line")
    path, name = loc["path"], loc["qualified_name"]
    require(label(path, 4096) and valid_path(path), "Expected a repository-relative event path")
    require(
        (name is None and mode == "refactoringminer") or label(name, 2048),
        "Expected a qualified function name",
    )
    start, end = loc["start_line"], loc["end_line"]
    if mode == "benchmark":
        require(start is end is None, "A text label cannot supply a source span")
    else:
        require(
            type(start) is int and type(end) is int and 1 <= start <= end <= 2**31 - 1,
            "Expected an inclusive, positive declaration span",
        )


def _relation(row, mode):
    keys(row, "id action parent child review issue " + " ".join(ACTORS))
    require(label(row["id"]), "Provide a nonempty event ID")
    require(row["action"] in ("extract", "inline"), "Use extract or inline for action")
    require(digest(row["child"], (40, 64)), "Expected a full lowercase child commit ID")
    if mode == "reviewed":
        require(digest(row["parent"], (len(row["child"]),)), "Expected a full parent commit ID")
        require(row["parent"] != row["child"], "Expected distinct parent and child commits")
        require(
            row["review"] in ("accepted", "rejected", "uncertain"), "Invalid review disposition"
        )
        require(row["issue"] is None, "Invalid reviewed declaration")
    else:
        require(row["parent"] is None and row["review"] == "imported", "Invalid detector metadata")
    if row["issue"] is not None:
        require(
            row["issue"] in ISSUES and all(row[x] is None for x in ACTORS), "Invalid import issue"
        )
        return
    for actor in ACTORS:
        _location(row[actor], mode)


def validate_imports(imports, commits):
    require(
        isinstance(imports, list) and 1 <= len(imports) <= MAX_INPUTS,
        "Provide one or more event sources",
    )
    seen, total = set(), 0
    for source in imports:
        keys(source, "adapter tool version sha256 events ignored reported_children")
        mode = source["adapter"]
        require(mode in ADAPTERS, "Unknown event adapter")
        require(
            label(source["tool"]) and (source["version"] is None or label(source["version"])),
            "Invalid event source metadata",
        )
        require(
            digest(source["sha256"]) and source["sha256"] not in seen,
            "Invalid or duplicate event file digest",
        )
        seen.add(source["sha256"])
        reported = source["reported_children"]
        require(
            isinstance(reported, list)
            and all(sha in commits for sha in reported)
            and reported == sorted(set(reported))
            and (mode == "refactoringminer" or not reported),
            "Invalid detector commit coverage",
        )
        covered = set(reported)
        keys(source["ignored"], " ".join(IGNORED))
        require(
            all(type(n) is int and 0 <= n <= 1_000_000 for n in source["ignored"].values()),
            "Invalid event filter counts",
        )
        require(isinstance(source["events"], list), "Expected normalized events")
        if mode == "reviewed":
            require(
                source["events"] and not any(source["ignored"].values()),
                "Empty or filtered reviewed mapping",
            )
        total += len(source["events"])
        require(total <= MAX_EVENTS, f"Use at most {MAX_EVENTS} mapped relations")
        ids = set()
        for row in source["events"]:
            _relation(row, mode)
            require(row["id"] not in ids, "Duplicate event ID in one source")
            ids.add(row["id"])
            require(mode == "reviewed" or row["child"] in commits, "Detector label outside history")
            require(
                mode != "refactoringminer" or row["child"] in covered, "Missing detector commit"
            )


def _reviewed(data):
    keys(data, "format format_version events", "tool tool_version")
    require(
        data["format"] == EVENTS_FORMAT and data["format_version"] == EVENTS_VERSION,
        "Incompatible reviewed events format or version",
    )
    require(isinstance(data["events"], list), "Expected a list of reviewed events")
    for row in data["events"]:
        keys(row, "id action parent child " + " ".join(ACTORS), "review")
        yield {"review": "accepted", **row, "issue": None}


# Declaration labels, not array positions, distinguish a method from a code fragment.
_DECLARATIONS = {
    "extract": (
        ("left", "source method declaration before extraction"),
        ("right", "source method declaration after extraction"),
        ("right", "extracted method declaration"),
    ),
    "inline": (
        ("left", "target method declaration before inline"),
        ("right", "target method declaration after inline"),
        ("left", "inlined method declaration"),
    ),
}


def _locations(item, action):
    result = {}
    for actor, (side, description) in zip(ACTORS, _DECLARATIONS[action], strict=True):
        locations = item.get(side + "SideLocations", [])
        require(isinstance(locations, list), "Expected detector locations")
        options = [
            loc
            for loc in locations
            if isinstance(loc, dict) and loc.get("description") == description
        ]
        if len(options) != 1:
            return {}, "ambiguous_declaration" if options else "missing_declaration"
        loc = options[0]
        if any(k not in loc for k in ("filePath", "startLine", "endLine")):
            return {}, "missing_declaration"
        element = loc.get("codeElement")
        prefix, opening, _ = element.partition("(") if isinstance(element, str) else ("", "", "")
        match = re.search(r"(\w+)$", prefix.rstrip()[-2048:]) if opening else None
        result[actor] = {
            "path": loc["filePath"],
            "qualified_name": match[1] if match else None,
            "start_line": loc["startLine"],
            "end_line": loc["endLine"],
        }
    return result, None


def _benchmark(item, action):
    description = item.get("description")
    if isinstance(description, str):
        signature, marker, host = description.rpartition(" in class ")
        names = re.findall(r"(?:private|protected|public) (\w+)\(", signature)
        module, dot, owner = host.rpartition(".")
        verb = " extracted from " if action == "extract" else " inlined to "
        if marker and dot and module and owner and len(names) == 2 and verb in signature:

            def locator(name):
                return {
                    "path": module.replace(".", "/") + ".py",
                    "qualified_name": name if owner == "__module__" else owner + "." + name,
                    "start_line": None,
                    "end_line": None,
                }

            return dict(
                caller_before=locator(names[1]),
                caller_after=locator(names[1]),
                helper=locator(names[0]),
            ), None
    return {}, "unreadable_description"


def _detector(data, mode, commits, ignored):
    series = data if mode == "benchmark" else data.get("commits")
    require(isinstance(series, list), "Expected a list of detector commits")
    for i, record in enumerate(series):
        require(
            isinstance(record, dict)
            and digest(record.get("sha1"), (40, 64))
            and isinstance(record.get("refactorings"), list),
            "Invalid detector commit",
        )
        child = record["sha1"]
        for j, item in enumerate(record["refactorings"]):
            require(
                isinstance(item, dict) and isinstance(item.get("type"), str),
                "Invalid detector label",
            )
            if item["type"] not in ACTIONS:
                ignored["other_operation"] += 1
                continue
            if mode == "benchmark" and item.get("validation") != "TP":
                ignored["unvalidated"] += 1
                continue
            if child not in commits:
                ignored["outside_history"] += 1
                continue
            action = ACTIONS[item["type"]]
            decode = _benchmark if mode == "benchmark" else _locations
            locators, issue = decode(item, action)
            identifier = item.get("id")
            if type(identifier) is int:
                identifier = str(identifier)
            yield {
                "id": identifier if label(identifier) else f"{child}:{i}:{j}",
                "action": action,
                "child": child,
                "parent": None,
                "review": "imported",
                "issue": issue,
                **dict.fromkeys(ACTORS),
                **locators,
            }


def parse_events(raw: bytes, commits, *, adapter="auto", tool_version=None):
    """Parse bytes once. The digest covers the original bytes including whitespace."""
    data = loads_bytes(raw, source="lineage events", limits=LIMITS, expect=(dict, list))
    if adapter == "auto":
        adapter = (
            "benchmark"
            if isinstance(data, list)
            else ("refactoringminer" if "commits" in data else "reviewed")
        )
    require(
        adapter in ADAPTERS and (adapter == "benchmark") == isinstance(data, list),
        "Event file does not match the selected adapter",
    )
    ignored = Counter()
    if adapter == "reviewed":
        events = list(_reviewed(data))
        tool, version = data.get("tool", "human"), data.get("tool_version")
    else:
        events = list(_detector(data, adapter, commits, ignored))
        tool = (
            "RefactoringMiner"
            if adapter == "refactoringminer"
            else "RefactoringMiner Python benchmark"
        )
        version = data.get("version") if isinstance(data, dict) else None
        if tool_version is not None:
            require(version in (None, tool_version), "Conflicting detector versions")
            version = tool_version
    result = {
        "adapter": adapter,
        "tool": tool,
        "version": version,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "events": events,
        "ignored": {k: ignored[k] for k in IGNORED},
        "reported_children": sorted({r["sha1"] for r in data["commits"] if r["sha1"] in commits})
        if adapter == "refactoringminer"
        else [],
    }
    validate_imports([result], commits)
    return result


def import_files(paths, commits, **options):
    if isinstance(paths, Path | str):
        paths = [paths]
    require(1 <= len(paths) <= MAX_INPUTS, f"Use between 1 and {MAX_INPUTS} event files")
    result = [
        parse_events(
            read_bounded_bytes(p, source="lineage events", limits=LIMITS), commits, **options
        )
        for p in paths
    ]
    validate_imports(result, commits)
    return result
