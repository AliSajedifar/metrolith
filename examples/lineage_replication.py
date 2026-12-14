"""Reproduce the exploratory Python labels, or check saved Lineage studies offline."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from collections import Counter
from importlib.resources import files
from pathlib import Path

from archlens_json import EVIDENCE_JSON_LIMITS, load_file
from modules import lineage
from modules.config import AnalysisConfig

VERSION = "830811b773a7dad84e5d1befdee797b04039b964"
DIGEST = "f79b0dbd32bf452323d56f1609fb639165cea316d02d6df699761f98a2dfdb18"
PROJECTS = ("asyml/texar", "dit/dit", "kkroening/ffmpeg-python")


def cases():
    with (
        files("examples")
        .joinpath("lineage-cases.csv")
        .open("r", encoding="utf-8", newline="") as stream
    ):
        return list(csv.DictReader(stream))


def _settings(follow):
    return lineage.Settings(top_k=(10,), percentages=(10,), horizon=50 if follow else None)


def _check(doc, case, follow):
    source = doc["source"]
    history = source["history"]
    revs = history["revisions"]
    (meta,) = source["inputs"]
    if (
        source["repository"] != case["repository"]
        or len(revs) != (52 if follow else 2)
        or revs[0]["commit_sha"] != case["parent"]
        or revs[1]["commit_sha"] != case["child"]
        or revs[-1]["commit_sha"] != (case["follow_to"] if follow else case["child"])
        or any((history["include"], history["exclude"]))
        or doc["settings"] != _settings(follow).as_dict()
        or meta["adapter"] != "benchmark"
        or meta["version"] != VERSION
        or meta["sha256"] != DIGEST
    ):
        raise ValueError(f"Unexpected study design for {case['child']}")


def _one(root, case, follow, mirrors, labels):
    folder = "windows" if follow else "pairs"
    path = root / folder / (case["child"] + ".json")
    if mirrors is None:
        doc = load_file(path, source="lineage study", limits=EVIDENCE_JSON_LIMITS)
        lineage.validate_document(doc)
    else:
        repo = mirrors / (case["repository"].split("/")[1] + ".git")
        source = lineage.measure(
            repo,
            config=AnalysisConfig.from_env(),
            events=labels,
            repository=case["repository"],
            adapter="benchmark",
            tool_version=VERSION,
            base=case["parent"],
            head=case["follow_to"] if follow else case["child"],
        )
        doc = lineage.analyze(source, _settings(follow))
    _check(doc, case, follow)
    if mirrors is not None:
        path.write_text(lineage.canonical_json(doc), encoding="utf-8", newline="\n")
    return doc


def _counts(counter, group):
    kind = group["action"]
    counter["groups"] += 1
    counter["attempts"] += int(group["attempts"])
    counter["measured" if group["coverage"] == "measured" else "outside_coverage"] += 1
    if group["coverage"] != "measured":
        return
    counter[kind + "_groups"] += 1
    counter[kind + "_relations"] += int(group["relations"])
    counter[kind + "_crossings"] += int(group["before_cross_boundary"])
    if kind == "extract" and int(group["callers_cc_sum_delta"]) < 0:
        counter["falling_caller_cc"] += 1
        delta = int(group["group_excess_delta"])
        counter["lower" if delta < 0 else "higher" if delta > 0 else "unchanged"] += 1


def reproduce(root, *, mirrors=None, labels=None):
    """Analyze the first transition of each study, avoiding repeated later labels."""
    if (mirrors is None) != (labels is None):
        raise ValueError("Provide both mirrors and benchmark or neither")
    if mirrors is not None:
        if hashlib.sha256(labels.read_bytes()).hexdigest() != DIGEST:
            raise ValueError("Use the pinned Python benchmark bytes")
        root.mkdir()
        (root / "pairs").mkdir()
        (root / "windows").mkdir()
    rows, counts = [], {p: Counter() for p in PROJECTS}
    for case in cases():
        slug = case["repository"]
        c = counts[slug]
        print(slug, case["child"][:12], flush=True)
        pair = _one(root, case, False, mirrors, labels)
        c["transitions"] += 1
        observed = {}
        if case["follow_to"]:
            study = _one(root, case, True, mirrors, labels)
            (first,) = [w for w in study["windows"] if w["cut"] == 1]
            if first["decision_sha256"] != pair["windows"][0]["decision_sha256"]:
                raise ValueError("Adding the suffix changed an earlier decision")
            observed = {r["id"]: r for r in first["followup"]["groups"]}
            c["followup_histories"] += 1
        for group in csv.DictReader(io.StringIO(lineage.render_csv(pair))):
            _counts(c, group)
            outcome = observed.get(group["group_id"]) if group["action"] == "extract" else None
            if outcome:
                c["followed_" + outcome["any"]] += 1
            rows.append(
                {
                    **group,
                    "follow_to": case["follow_to"] if outcome else "",
                    "outcome_50": outcome["any"] if outcome else "",
                    "pattern_50": outcome["pattern"] if outcome else "",
                }
            )
    totals = sum(counts.values(), Counter())
    summary = {"benchmark_sha256": DIGEST, "by_repository": counts, "all": totals}
    table = io.StringIO(newline="")
    writer = csv.DictWriter(table, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    for name, value in (
        ("results.csv", table.getvalue()),
        ("summary.json", json.dumps(summary, sort_keys=True, indent=2) + "\n"),
    ):
        path = root / name
        if mirrors is not None:
            path.write_text(value, encoding="utf-8", newline="\n")
        elif path.read_bytes() != value.encode():
            raise ValueError(f"Saved results disagree with replay at {name}")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory",
        type=Path,
        help="New results folder or existing replication for offline verification",
    )
    parser.add_argument(
        "--mirrors", type=Path, help="Folder containing texar.git, dit.git and ffmpeg-python.git"
    )
    parser.add_argument("--benchmark", type=Path, help="Pinned Python data.json")
    args = parser.parse_args()
    try:
        result = reproduce(args.directory, mirrors=args.mirrors, labels=args.benchmark)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result["all"], indent=2, sort_keys=True))
