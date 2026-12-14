"""Small reproducible inputs shared by the Lineage tests."""

import ast
import json
from pathlib import Path

from examples.lineage_demo import create_history
from modules import lineage
from modules.config import AnalysisConfig

POLICY = lineage.Settings(top_k=(1, 3, 5), percentages=(25, 50, 100), horizon=2)
PARENT = "1" * 40
CHILD = "2" * 40


def make_study(root):
    path = create_history(root / "demo")
    repo = path.parent / "shop"
    cfg = AnalysisConfig.from_env(workspace=root / "workspace")
    source = lineage.measure(repo, events=path, config=cfg, base="HEAD~6", repository="org/store")
    return repo, path, cfg, lineage.analyze(source, POLICY)


def location(name, start, end, path="subject.py"):
    return {"qualified_name": name, "start_line": start, "end_line": end, "path": path}


def relation(parent=PARENT, child=CHILD, action="extract"):
    return {
        "id": "sample",
        "parent": parent,
        "child": child,
        "action": action,
        "caller_before": location("compute", 1, 4),
        "caller_after": location("compute", 1, 2),
        "helper": location("tax", 5, 8),
    }


def coordinates(text, name, path="subject.py"):
    (fn,) = [
        f
        for f in ast.walk(ast.parse(text))
        if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef)
        and f.name == name.rsplit(".", 1)[-1]
    ]
    return location(
        name, min([fn.lineno, *(d.lineno for d in fn.decorator_list)]), fn.end_lineno, path
    )


def mapping(*events):
    return {
        "format": lineage.EVENTS_FORMAT,
        "format_version": lineage.EVENTS_VERSION,
        "events": list(events),
    }


def save(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=True) + "\n", encoding="utf-8", newline="\n")
    return path


def detector(event):
    """Include distractors and reverse the usual location order."""

    def loc(name, actor):
        m = event[actor]
        return {
            "description": name,
            "filePath": m["path"],
            "startLine": m["start_line"],
            "endLine": m["end_line"],
            "codeElementType": "METHOD_DECLARATION",
            "codeElement": "public " + m["qualified_name"].split(".")[-1] + "(private_input)",
        }

    if event["action"] == "extract":
        left = [loc("source method declaration before extraction", "caller_before")]
        right = [
            loc("extracted method declaration", "helper"),
            loc("source method declaration after extraction", "caller_after"),
        ]
        kind = "Extract Method"
    else:
        left = [
            loc("inlined method declaration", "helper"),
            loc("target method declaration before inline", "caller_before"),
        ]
        right = [loc("target method declaration after inline", "caller_after")]
        kind = "Inline Method"
    part = {"description": "extracted code fragment", "codeElement": "source_must_not_leak"}
    return {
        "type": kind,
        "description": "Never parse this description as source",
        "leftSideLocations": [part, *left],
        "rightSideLocations": [part, *right],
    }


def exported(*events):
    return {
        "commits": [
            {"sha1": row["child"], "repository": "file://secret", "refactorings": [detector(row)]}
            for row in events
        ]
    }
