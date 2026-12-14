"""Evaluate function rankings using committed history or replayable evidence."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from archlens_json import EVIDENCE_JSON_LIMITS, StrictJsonError, load_file
from modules import backtest, evolution, sensitivity
from modules.backtest.history import valid_path
from modules.backtest.render import FORMATS, render_prepared
from modules.backtest.settings import (
    DEFAULT_MAX_STEPS,
    HISTORY_METRICS,
    MAX_STEPS,
    METRICS,
    policy_name,
)
from modules.backtest.table import HEADERS, chunks
from modules.cli.export_output import ExportOutputError, admit
from modules.config import SUPPORTED_LANGUAGES
from modules.revision_source import RevisionUnavailable
from modules.summary import visible_text


def add_parser(subparsers):
    parser = subparsers.add_parser(
        "backtest",
        prog="metrolith backtest",
        usage="%(prog)s SOURCE [--base REF] [--head REF] [options]\n       %(prog)s --from-json FILE [options]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        help="Evaluate function rankings against later body edits under review budgets",
        description=(
            "Freeze review decisions at historical cutoffs, then follow each eligible\n"
            "function for an observed body edit. Read local Git objects or saved evidence.\n"
            "No checkout, new analysis Runs, network requests or dependency installation.\n\n"
            "Exit codes\n"
            "  0 = completed, including partial coverage and empty cohorts\n"
            "  1 = evidence, scoring or rendering failure\n"
            "  2 = invalid usage or output refusal\n"
            "  3 = source, revision or full time window unavailable"
        ),
        epilog=(
            "Examples\n"
            "  metrolith backtest . --lookback 10 --horizon 10 --budgets 10,20%\n"
            "  metrolith backtest . --base HEAD~100 --head HEAD --format json --output study.json\n"
            "  metrolith backtest --from-json study.json --format html --output report.html"
        ),
    )
    parser.add_argument(
        "source", type=Path, nargs="?", help="Local Git repository root or bare repository"
    )
    parser.add_argument(
        "--from-json",
        type=Path,
        metavar="FILE",
        help="Replay a backtest or import full-history, all-files Evolution evidence",
    )
    git = parser.add_argument_group("Local history")
    git.add_argument(
        "--base", metavar="REF", help="Oldest snapshot. Must be on the first-parent chain"
    )
    git.add_argument("--head", metavar="REF", help="Newest snapshot (default HEAD)")
    git.add_argument(
        "--max-steps",
        type=int,
        metavar="N",
        help=f"Latest transitions or explicit range limit (default {DEFAULT_MAX_STEPS}, max {MAX_STEPS})",
    )
    for flag, verb in (("--include", "Include"), ("--exclude", "Exclude")):
        git.add_argument(
            flag,
            action="append",
            metavar="ROOT",
            help=f"{verb} a repository-relative file or subtree. Repeat to combine roots.",
        )
    time = parser.add_argument_group("Study design")
    time.add_argument(
        "--lookback", type=int, metavar="N", help="History before each cutoff (default 50)"
    )
    time.add_argument(
        "--horizon", type=int, metavar="N", help="Observation period after the cutoff (default 50)"
    )
    time.add_argument(
        "--stride", type=int, metavar="N", help="Spacing between cutoffs (default horizon)"
    )
    time.add_argument("--unit", choices=("commits", "days"), help="Window unit (default commits)")
    time.add_argument(
        "--matching", choices=("exact", "symbol"), help="Function linkage (default exact)"
    )
    time.add_argument(
        "--follow-matching",
        choices=("exact", "symbol", "same"),
        help="Override only follow-up linkage, retaining the original cohort",
    )
    time.add_argument(
        "--cohort",
        choices=("established", "snapshot", "entrants"),
        help="Require complete history (default), rank the current snapshot or isolate recent entrants",
    )
    group = time.add_mutually_exclusive_group()
    group.add_argument("--language", metavar="NAME", help="Evaluate one supported language")
    group.add_argument(
        "--by-language", action="store_true", help="Rank separately within each language"
    )
    group.add_argument("--pooled", action="store_true", help="Rank languages together (default)")
    ranks = parser.add_argument_group("Rankings and costs")
    ranks.add_argument(
        "--metrics",
        action="append",
        metavar="LIST",
        help=f"Comma-separated rankings. Choose from {', '.join(METRICS)}.",
    )
    ranks.add_argument(
        "--budgets",
        action="append",
        metavar="LIST",
        help="List sizes or whole percentages of total cost (default 5,10,20,5%%,10%%,20%%)",
    )
    ranks.add_argument(
        "--top-k",
        action="append",
        metavar="LIST",
        help="Fixed function counts, combined with explicit --budgets",
    )
    ranks.add_argument(
        "--cost-model",
        choices=("count", "nloc", "hybrid", "all"),
        help="Unit for percentage budgets (default all). Integers always count functions.",
    )
    ranks.add_argument(
        "--count-weight",
        action="append",
        metavar="LIST",
        help="Hybrid share of cost for opening functions, 1 to 99 (default 50)",
    )
    ranks.add_argument(
        "--packing",
        choices=("prefix", "skip"),
        help="Stop at the first oversized function (default) or skip it and continue",
    )
    ranks.add_argument(
        "--draws",
        type=int,
        metavar="N",
        help="Seeded tie permutations for size budgets (default 512)",
    )
    ranks.add_argument("--seed", type=int, metavar="N", help="Tie simulation seed (default 0)")
    view = parser.add_argument_group("Report")
    view.add_argument("--format", choices=FORMATS, default="text", help="Report or replay format")
    view.add_argument(
        "--function",
        metavar="NAME",
        help="Filter details by simple name, qualified name or signature",
    )
    view.add_argument("--path", metavar="FILE", help="Filter details by exact path at the cutoff")
    view.add_argument(
        "--limit", type=int, metavar="N", help="Text or Markdown function details (default 10)"
    )
    view.add_argument("--output", type=Path, help="Atomically write a UTF-8 file instead of stdout")
    view.add_argument("--overwrite", action="store_true", help="Replace an eligible output file")
    view.add_argument("--progress", action="store_true", help="Report progress on stderr")
    view.add_argument("--timings", action="store_true", help="Report phase timings on stderr")
    return parser


def _list(values):
    return [v.strip() for group in values or () for v in group.split(",")]


def _integer(raw):
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 10:
        raise ValueError("Use positive integers for counts and whole percentages for shares")
    return int(raw)


def _paths(roots):
    return [p.removesuffix("/") for p in roots or ()]


def _check(args):
    if (args.source is None) == (args.from_json is None):
        raise ValueError("Provide exactly one of SOURCE or --from-json FILE")
    local = (
        args.base,
        args.head,
        args.max_steps,
        args.include,
        args.exclude,
        args.workspace,
        args.cache_root,
        args.output_root,
        args.temp_dir,
        args.max_source_file_size,
        args.git_timeout,
    )
    if args.from_json is not None and any(x is not None for x in local):
        raise ValueError("Offline replay cannot change the measured history or workspace")
    if any(
        v is not None and not v.strip() for v in (args.base, args.head, args.path, args.function)
    ):
        raise ValueError("Git references and detail filters must be nonempty")
    if args.max_steps is not None and not 1 <= args.max_steps <= MAX_STEPS:
        raise ValueError(f"--max-steps must be between 1 and {MAX_STEPS}")
    if not all(valid_path(p) for p in _paths(args.include) + _paths(args.exclude)):
        raise ValueError("Use repository-relative files or directories with forward slashes")
    if args.overwrite and not args.output:
        raise ValueError("--overwrite requires --output")
    if args.format in ("json", "summary-csv", "pairs-csv") and (args.function or args.path):
        raise ValueError(
            "JSON and aggregate CSV formats require complete populations. Omit detail filters."
        )
    if args.limit is not None and (args.limit < 1 or args.format not in ("text", "markdown")):
        raise ValueError("--limit requires a positive integer and the text or markdown format")


def _settings(args, saved):
    previous = saved or backtest.Settings()
    opts = {
        key: getattr(args, key)
        for key in (
            "lookback",
            "horizon",
            "stride",
            "unit",
            "matching",
            "cohort",
            "cost_model",
            "packing",
            "draws",
            "seed",
        )
        if getattr(args, key) is not None
    }
    if args.follow_matching is not None:
        opts["follow_matching"] = None if args.follow_matching == "same" else args.follow_matching
    if args.metrics:
        opts["metrics"] = tuple(policy_name(x) for x in _list(args.metrics))
    elif args.cohort in ("snapshot", "entrants"):
        opts["metrics"] = tuple(m for m in previous.metrics if m not in HISTORY_METRICS)
    if args.language is not None:
        names = {name.lower(): name for name in SUPPORTED_LANGUAGES}
        opts.update(grouping="language", language=names.get(args.language.strip().lower()))
    elif args.pooled or args.by_language:
        opts.update(grouping="by_language" if args.by_language else "pooled", language=None)
    if args.budgets or args.top_k:
        counts = [_integer(x) for x in _list(args.top_k)]
        fractions = []
        for raw in _list(args.budgets):
            if raw.endswith("%"):
                fractions.append(_integer(raw[:-1]))
            else:
                counts.append(_integer(raw))
        opts.update(top_k=tuple(sorted(counts)), percentages=tuple(sorted(fractions)))
    if args.count_weight:
        opts["count_weights"] = tuple(sorted(map(_integer, _list(args.count_weight))))
    result = replace(previous, **opts)
    if args.count_weight and (not result.percentages or result.cost_model not in ("all", "hybrid")):
        raise ValueError("--count-weight requires a hybrid percentage budget")
    return result


def _error(reason, code):
    print(f"[ERROR] {visible_text(str(reason))}", file=sys.stderr)
    return code


def handle(args, config):
    def report(message):
        print(visible_text(message), file=sys.stderr, flush=True)

    def done(name, start):
        if args.timings:
            print(f"{name}_seconds={perf_counter() - start:.6f}", file=sys.stderr)

    progress = report if args.progress else None
    try:
        _check(args)
        destination = admit(
            args.output,
            overwrite=args.overwrite,
            sources=[args.source],
            files=[args.from_json],
            kind="backtest",
        )
    except (ValueError, ExportOutputError) as exc:
        return _error(exc, 2)
    source = saved = None
    if args.from_json is not None:
        start = perf_counter()
        try:
            source = load_file(args.from_json, source="backtest input", limits=EVIDENCE_JSON_LIMITS)
            if not isinstance(source, dict) or source.get("format") not in (
                backtest.FORMAT,
                evolution.FORMAT,
                sensitivity.FORMAT,
            ):
                raise ValueError("Expected backtest or full-history Evolution evidence")
            if source["format"] == backtest.FORMAT:
                saved = backtest.Settings.from_dict(source.get("settings"))
        except (OSError, ValueError, TypeError) as exc:
            return _error(f"Cannot read backtest input ({exc})", 1)
        done("reading", start)
    try:
        settings = _settings(args, saved)
    except ValueError as exc:
        return _error(exc, 2)
    try:
        if source is None:
            start = perf_counter()
            try:
                source = backtest.measure(
                    args.source,
                    config=config,
                    base=args.base,
                    head=args.head or "HEAD",
                    max_steps=args.max_steps or DEFAULT_MAX_STEPS,
                    include=_paths(args.include),
                    exclude=_paths(args.exclude),
                    progress=progress,
                )
            except RevisionUnavailable as exc:
                source = backtest.diagnostic(exc.reason, base=args.base, head=args.head or "HEAD")
            done("measurement", start)
        start = perf_counter()
        doc = backtest.analyze(source, settings, progress=progress)
        done("evaluation", start)
        if doc["summary"] is None:
            _error(doc["reasons"][0].replace("_", " "), 3)
        start = perf_counter()
        if args.format in HEADERS:
            parts = chunks(doc, args.format, args.function, args.path)
        else:
            parts = (
                render_prepared(
                    doc,
                    args.format,
                    function=args.function,
                    path=args.path,
                    limit=args.limit or 10,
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
        return _error(f"Cannot export backtest ({exc}). Try a shorter history or fewer budgets.", 1)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        return _error(f"Cannot complete backtest ({exc})", 1)
    return {"failed": 1, "unavailable": 3}.get(doc["status"], 0)
