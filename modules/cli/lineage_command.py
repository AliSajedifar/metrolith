"""Inspect redistribution at explicit first-parent refactoring events."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from archlens_json import EVIDENCE_JSON_LIMITS, StrictJsonError, load_file
from modules import lineage
from modules.backtest.history import valid_path
from modules.backtest.settings import DEFAULT_MAX_STEPS, MAX_STEPS
from modules.cli.backtest_command import _error, _integer, _list, _paths
from modules.cli.export_output import ExportOutputError, admit
from modules.lineage.events import ADAPTERS, check_repository
from modules.lineage.measurement import BRIDGES
from modules.lineage.render import FORMATS, render_prepared
from modules.lineage.table import HEADERS, chunks
from modules.revision_source import RevisionUnavailable
from modules.sensitivity.settings import FIELDS, metric_name
from modules.summary import visible_text


def add_parser(subparsers):
    parser = subparsers.add_parser(
        "lineage",
        prog="metrolith lineage",
        usage="%(prog)s SOURCE --events FILE [options]\n       %(prog)s --from-json FILE [options]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        help="Trace complexity redistribution across Python Extract and Inline Method events",
        description=(
            "Compare callers, helpers, decision sites and review costs across one or more\n"
            "same-file Python refactorings. Read local Git objects and explicit mappings.\n"
            "Replay a complete Lineage study offline without a detector or repository.\n\n"
            "Exit codes\n"
            "  0 = completed, including partial coverage or no matching events\n"
            "  1 = invalid evidence, measurement or rendering failure\n"
            "  2 = invalid usage or output refusal\n"
            "  3 = source or revision unavailable"
        ),
        epilog=(
            "Examples\n"
            "  metrolith lineage . --base HEAD~1 --head HEAD --events reviewed.json\n"
            "  metrolith lineage . --base v1 --head v2 --events rm.json --horizon 10\n"
            "  metrolith lineage --from-json study.json --format html --output review.html"
        ),
    )
    parser.add_argument(
        "source", type=Path, nargs="?", help="Local Git repository root or bare mirror"
    )
    parser.add_argument(
        "--from-json",
        type=Path,
        metavar="FILE",
        help="Replay Lineage JSON, or with SOURCE bind saved historical evidence",
    )
    data = parser.add_argument_group("Event evidence")
    data.add_argument(
        "--events",
        type=Path,
        action="append",
        metavar="FILE",
        help="Reviewed events, RefactoringMiner JSON or Python benchmark. Repeat to combine.",
    )
    data.add_argument(
        "--events-format", choices=("auto", *ADAPTERS), help="Input adapter (default auto per file)"
    )
    data.add_argument(
        "--tool-version", metavar="BUILD", help="Detector build or benchmark revision"
    )
    data.add_argument(
        "--repository", metavar="OWNER/NAME", help="Add pinned GitHub links to the offline report"
    )
    git = parser.add_argument_group("First-parent Git history")
    git.add_argument(
        "--history-json",
        type=Path,
        metavar="FILE",
        help="Verify an Evolution, historical Sensitivity or Backtest study against SOURCE",
    )
    git.add_argument("--base", metavar="REF", help="Oldest snapshot, inclusive")
    git.add_argument(
        "--head", metavar="REF", help="Final snapshot including any follow-up (default HEAD)"
    )
    git.add_argument(
        "--max-steps",
        type=int,
        metavar="N",
        help=f"Latest transitions (default 1) or explicit range limit (default {DEFAULT_MAX_STEPS}, max {MAX_STEPS})",
    )
    for flag in ("--include", "--exclude"):
        git.add_argument(
            flag,
            action="append",
            metavar="ROOT",
            help="Repository-relative file or subtree. Repeat to combine roots.",
        )
    policy = parser.add_argument_group("Review and follow-up")
    policy.add_argument(
        "--cohort",
        choices=("snapshot", "established"),
        help="Eligible review initiators at the child (default snapshot)",
    )
    policy.add_argument(
        "--lookback",
        type=int,
        metavar="N",
        help="Prior first-parent transitions for continuous identity (default 1)",
    )
    policy.add_argument(
        "--horizon",
        type=int,
        metavar="N",
        help="Observe this many later transitions, starting after the event (default off)",
    )
    policy.add_argument(
        "--follow-matching",
        choices=("exact", "symbol"),
        help="Change only future matching (default exact)",
    )
    policy.add_argument(
        "--metrics",
        action="append",
        metavar="LIST",
        help=f"Comma-separated rankings from {', '.join(FIELDS)} (default cc,cognitive,nloc)",
    )
    policy.add_argument(
        "--top-k", action="append", metavar="LIST", help="Fixed counts (default 5,10,20)"
    )
    policy.add_argument(
        "--budgets",
        action="append",
        metavar="LIST",
        help="Counts or whole percentages, e.g. 10,20%%. Percentages alone keep Top K.",
    )
    policy.add_argument(
        "--cost-model",
        choices=("count", "nloc", "hybrid", "all"),
        help="Cost for percentage budgets (default all)",
    )
    policy.add_argument(
        "--count-weight",
        action="append",
        metavar="LIST",
        help="Hybrid percentage assigned to count, from 1 to 99 (default 50)",
    )
    policy.add_argument(
        "--packing",
        choices=("prefix", "skip"),
        help="Stop at an oversized item or skip it (default prefix)",
    )
    policy.add_argument("--seed", type=int, help="Common tie order for realized lists (default 0)")
    view = parser.add_argument_group("Report")
    view.add_argument("--format", choices=FORMATS, default="text", help="Report or evidence format")
    view.add_argument(
        "--function", metavar="NAME", help="Show groups containing this simple or qualified name"
    )
    view.add_argument("--path", metavar="FILE", help="Show groups containing this exact path")
    view.add_argument(
        "--limit", type=int, metavar="N", help="Text or Markdown group limit (default 10)"
    )
    view.add_argument("--output", type=Path, help="Write an atomic UTF-8 export instead of stdout")
    view.add_argument("--overwrite", action="store_true", help="Replace an eligible derived output")
    view.add_argument("--progress", action="store_true", help="Show progress on stderr")
    view.add_argument("--timings", action="store_true", help="Show phase timings on stderr")
    return parser


def _check(args):
    if args.from_json and args.history_json:
        raise ValueError("Provide only one saved evidence file")
    local = (
        args.base,
        args.head,
        args.max_steps,
        args.include,
        args.exclude,
    )
    if args.source is None:
        if not args.from_json:
            raise ValueError(
                "Provide SOURCE with --events or use --from-json for offline Lineage replay"
            )
        if any(
            x is not None
            for x in (
                *local,
                args.history_json,
                args.events,
                args.events_format,
                args.repository,
                args.tool_version,
                args.workspace,
                args.cache_root,
                args.output_root,
                args.temp_dir,
                args.max_source_file_size,
                args.git_timeout,
            )
        ):
            raise ValueError(
                "Offline replay cannot change the measured history, mappings or workspace"
            )
    elif not args.events:
        raise ValueError(
            "Provide --events FILE for site measurement against a local Git repository"
        )
    elif (args.from_json or args.history_json) and any(x is not None for x in local):
        raise ValueError("Saved history already fixes the revision range and path scope")
    check_repository(args.repository)
    if any(
        v is not None and not v.strip()
        for v in (args.base, args.head, args.function, args.path, args.tool_version)
    ):
        raise ValueError("References, tool build and detail filters must be nonempty")
    if args.max_steps is not None and not 1 <= args.max_steps <= MAX_STEPS:
        raise ValueError(f"--max-steps must be between 1 and {MAX_STEPS}")
    if not all(valid_path(p) for p in _paths(args.include) + _paths(args.exclude)):
        raise ValueError("Use repository-relative files or directories with forward slashes")
    if args.overwrite and not args.output:
        raise ValueError("--overwrite requires --output")
    if args.format in ("json", "decisions-csv", "selections-csv", "agreement-csv") and (
        args.function or args.path
    ):
        raise ValueError(
            "JSON and cutoff-wide decisions require full populations. Omit detail filters."
        )
    if args.limit is not None and (args.limit < 1 or args.format not in ("text", "markdown")):
        raise ValueError("--limit requires a positive integer and the text or markdown format")


def _settings(args, saved):
    previous = saved or lineage.Settings()
    opts = {
        key: getattr(args, key)
        for key in (
            "lookback",
            "horizon",
            "follow_matching",
            "cohort",
            "cost_model",
            "packing",
            "seed",
        )
        if getattr(args, key) is not None
    }
    if args.metrics:
        opts["metrics"] = tuple(metric_name(x) for x in _list(args.metrics))
    if args.budgets or args.top_k:
        counts = [_integer(x) for x in _list(args.top_k)]
        fractions = []
        for raw in _list(args.budgets):
            if raw.endswith("%"):
                fractions.append(_integer(raw[:-1]))
            else:
                counts.append(_integer(raw))
        opts.update(
            top_k=tuple(sorted(counts)) or previous.top_k, percentages=tuple(sorted(fractions))
        )
    if args.count_weight:
        opts["count_weights"] = tuple(sorted(map(_integer, _list(args.count_weight))))
    settings = replace(previous, **opts)
    if args.count_weight and (
        not settings.percentages or settings.cost_model not in ("hybrid", "all")
    ):
        raise ValueError("--count-weight requires a hybrid percentage budget")
    return settings


def handle(args, config):
    def report(message):
        print(visible_text(message), file=sys.stderr, flush=True)

    def done(name, start):
        if args.timings:
            report(f"{name}_seconds={perf_counter() - start:.6f}")

    progress = report if args.progress else None
    saved_path = args.from_json or args.history_json
    try:
        _check(args)
        destination = admit(
            args.output,
            overwrite=args.overwrite,
            sources=[args.source],
            files=[saved_path, *(args.events or [])],
            kind="lineage",
        )
    except (ValueError, ExportOutputError) as exc:
        return _error(exc, 2)
    saved = previous = None
    if saved_path:
        start = perf_counter()
        try:
            saved = load_file(saved_path, source="lineage input", limits=EVIDENCE_JSON_LIMITS)
            if args.source is None:
                if saved.get("format") in BRIDGES:
                    return _error(
                        "Initial site measurement requires matching local Git objects and --events",
                        2,
                    )
                if saved.get("format") != lineage.FORMAT:
                    raise ValueError("Expected a complete Lineage study for offline replay")
                previous = lineage.Settings.from_dict(saved.get("settings"))
            elif saved.get("format") not in BRIDGES:
                raise ValueError(
                    "Use Evolution, historical Sensitivity or Backtest JSON with SOURCE"
                )
        except (OSError, ValueError, TypeError) as exc:
            return _error(f"Cannot read lineage input ({exc})", 1)
        done("reading", start)
    try:
        settings = _settings(args, previous)
    except ValueError as exc:
        return _error(exc, 2)
    try:
        source = saved
        if args.source is not None:
            start = perf_counter()
            try:
                source = lineage.measure(
                    args.source,
                    config=config,
                    events=args.events,
                    adapter=args.events_format or "auto",
                    tool_version=args.tool_version,
                    repository=args.repository,
                    history_document=saved,
                    base=args.base,
                    head=args.head,
                    max_steps=args.max_steps,
                    include=_paths(args.include),
                    exclude=_paths(args.exclude),
                    progress=progress,
                )
            except RevisionUnavailable as exc:
                source = lineage.diagnostic(exc.reason, base=args.base, head=args.head or "HEAD")
            done("measurement", start)
        start = perf_counter()
        doc = lineage.analyze(source, settings, progress=progress)
        done("evaluation", start)
        if not doc["summary"]:
            report("[ERROR] " + doc["reasons"][0].replace("_", " "))
        start = perf_counter()
        if args.format in HEADERS:
            parts = chunks(doc, args.format, args.function, args.path)
        else:
            parts = (
                render_prepared(
                    doc, args.format, function=args.function, path=args.path, limit=args.limit or 10
                ),
            )
        if args.output is None:
            for part in parts:
                sys.stdout.write(part)
        else:
            destination.write_chunks(parts)
        done("rendering_and_writing", start)
    except ExportOutputError as exc:
        return _error(exc, 2)
    except StrictJsonError as exc:
        return _error(f"Cannot read or export lineage ({exc})", 1)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        return _error(f"Cannot complete lineage ({exc})", 1)
    return {"failed": 1, "unavailable": 3}.get(doc["status"], 0)
