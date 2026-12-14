"""Measure the effect of metric choice on a fixed review population."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from time import perf_counter

from archlens_json import EVIDENCE_JSON_LIMITS, StrictJsonError, load_file
from modules import evolution, sensitivity
from modules.cli.evolution_command import add_git_options, measure_evolution
from modules.cli.export_output import ExportOutputError, admit
from modules.config import SUPPORTED_LANGUAGES
from modules.revision_source import RevisionAnalysisFailed, RevisionUnavailable
from modules.sensitivity.settings import FIELDS, metric_name
from modules.summary import visible_text

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_UNAVAILABLE = 3


def add_parser(subparsers):
    parser = subparsers.add_parser(
        "sensitivity",
        prog="metrolith sensitivity",
        usage=(
            "%(prog)s SOURCE [--revision REF | --tracked-only] [options]\n"
            "       %(prog)s SOURCE --base REF --head REF [--history] [options]\n"
            "       %(prog)s --run DIR [--subject-key KEY] [options]\n"
            "       %(prog)s --from-json FILE [options]"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        help="See which functions change review priority when the metric changes",
        description=(
            "Compare rankings and review decisions on the same functions. In Git mode\n"
            "also compare the directions and sizes of changes in each revision pair.\n"
            "Saved Runs and JSON are read offline without creating new analysis Runs.\n\n"
            "Exit codes\n"
            "  0 = completed, including partial or empty coverage\n"
            "  1 = analysis, evidence or rendering failure\n"
            "  2 = invalid usage or output refusal\n"
            "  3 = source, revision or range unavailable"
        ),
        epilog=(
            "Examples\n"
            "  metrolith sensitivity . --metrics cc,cognitive,nesting --top-k 5,10\n"
            "  metrolith sensitivity . --base HEAD~1 --head HEAD --format json --output study.json\n"
            "  metrolith sensitivity --from-json study.json --format html --output review.html"
        ),
    )
    parser.add_argument("source", type=Path, nargs="?", help="Local directory or Git repository")
    offline = parser.add_mutually_exclusive_group()
    offline.add_argument("--run", metavar="DIR", type=Path, help="Read one finalized Run as a snapshot")
    offline.add_argument(
        "--from-json", type=Path, metavar="FILE",
        help="Read evolution or sensitivity JSON. Saved settings apply unless overridden.",
    )
    parser.add_argument("--subject-key", metavar="KEY", help="Select one repository in a cohort Run")
    snapshot = parser.add_mutually_exclusive_group()
    snapshot.add_argument("--revision", metavar="REF", help="Measure the exact tree of one commit")
    snapshot.add_argument("--tracked-only", action="store_true", help="Limit the local worktree to tracked files")
    add_git_options(parser)
    decisions = parser.add_argument_group("Comparison settings")
    decisions.add_argument(
        "--metrics", action="append", metavar="LIST",
        help=f"Comma-separated metrics (default cc,cognitive). Choose from {', '.join(FIELDS)}.",
    )
    decisions.add_argument(
        "--top-k", action="append", metavar="K[,K...]",
        help="One or more review budgets per group (default 1,5,10,20). Ties produce exact bounds.",
    )
    thresholds = decisions.add_mutually_exclusive_group()
    thresholds.add_argument(
        "--threshold", action="append", metavar="METRIC=N",
        help="Flag values strictly above N. Repeat to set several limits. Replaces saved limits.",
    )
    thresholds.add_argument("--no-thresholds", action="store_true", help="Clear all saved limits")
    groups = decisions.add_mutually_exclusive_group()
    groups.add_argument("--by-language", action="store_true", help="Rank separately within each language")
    groups.add_argument("--pooled", action="store_true", help="Rank all languages together per step (default)")
    groups.add_argument("--language", metavar="NAME", help="Restrict the population to one supported language")
    view = parser.add_argument_group("Output and detail filters")
    view.add_argument(
        "--format", choices=("text", "markdown", "html", "json", "csv", "summary-csv"), default="text",
        help="Review, replayable JSON, long-form CSV, or one CSV row per group, pair and budget",
    )
    view.add_argument("--function", metavar="NAME", help="Show details for a simple or qualified function name")
    view.add_argument("--path", metavar="FILE", help="Show details for an exact repository-relative path")
    view.add_argument("--limit", type=int, metavar="N", help="Text and Markdown details per pair (default 10)")
    view.add_argument("--output", type=Path, help="Write the selected format atomically to a file")
    view.add_argument("--overwrite", action="store_true", help="Replace an eligible output file")
    view.add_argument("--timings", action="store_true", help="Print execution times on stderr")
    view.add_argument("--progress", action="store_true", help="Print live measurement progress on stderr")
    return parser


def _check_input(args):
    if sum(v is not None for v in (args.source, args.run, args.from_json)) != 1:
        raise ValueError("Provide exactly one of SOURCE, --run DIR or --from-json FILE")
    options = (
        args.base, args.head, args.revision, args.workspace, args.cache_root, args.output_root,
        args.temp_dir, args.max_source_file_size, args.git_timeout,
    )
    if args.source is None and (args.tracked_only or args.progress or any(x is not None for x in options)):
        raise ValueError("Offline inputs cannot use measurement or workspace options")
    if args.subject_key is not None and (args.run is None or not args.subject_key.strip()):
        raise ValueError("--subject-key requires --run and a nonempty key")


def _check_revisions(args):
    if args.base is not None or args.head is not None:
        if not (args.base or "").strip() or not (args.head or "").strip():
            raise ValueError("Provide both --base and --head")
        if args.revision is not None or args.tracked_only:
            raise ValueError("--revision and --tracked-only are for a single snapshot")
    elif args.history or args.all_files or args.matching is not None or args.max_steps is not None:
        raise ValueError("Git comparison options require SOURCE --base REF --head REF")
    if args.max_steps is not None and (not args.history or args.max_steps < 1):
        raise ValueError("--max-steps must be positive and requires --history")
    if args.revision is not None and not args.revision.strip():
        raise ValueError("--revision requires a nonempty ref")


def _check_view(args):
    if args.overwrite and not args.output:
        raise ValueError("--overwrite requires --output")
    if args.function == "" or args.path == "":
        raise ValueError("--function and --path require nonempty values")
    if args.format in ("json", "summary-csv") and (args.function or args.path):
        raise ValueError("JSON and summary CSV always include complete groups. Omit detail filters.")
    if args.limit is not None and (args.limit < 1 or args.format not in ("text", "markdown")):
        raise ValueError("--limit requires a positive integer and the text or markdown format")


def _list(values):
    if values is None:
        return None
    return [s.strip() for raw in values for s in raw.split(",")]


def _integer(raw: str) -> int:
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 10:
        raise ValueError("Budgets and thresholds require nonnegative decimal integers")
    return int(raw)


def _settings(args, previous):
    limits = {} if args.no_thresholds or args.threshold else None
    for part in _list(args.threshold) or ():
        key, sep, raw = part.partition("=")
        if not sep or not raw.strip():
            raise ValueError("Use --threshold METRIC=N")
        name = metric_name(key)
        if name in limits:
            raise ValueError(f"Duplicate threshold for {name}")
        limits[name] = _integer(raw.strip())
    grouping = "by_language" if args.by_language else "pooled" if args.pooled else None
    language = None
    if args.language is not None:
        languages = {lang.lower(): lang for lang in SUPPORTED_LANGUAGES}
        language = languages.get(args.language.strip().lower())
        if not language:
            raise ValueError(f"Choose a language from {', '.join(SUPPORTED_LANGUAGES)}")
    budgets = _list(args.top_k)
    return sensitivity.options(
        metrics=_list(args.metrics), top_k=None if budgets is None else list(map(_integer, budgets)),
        thresholds=limits, grouping=grouping, language=language, previous=previous,
    )


def _read(path):
    data = load_file(path, source="sensitivity input", limits=EVIDENCE_JSON_LIMITS)
    if not isinstance(data, dict) or data.get("format") not in (evolution.FORMAT, sensitivity.FORMAT):
        raise ValueError("Expected evolution or sensitivity JSON")
    previous = None
    if data["format"] == sensitivity.FORMAT:
        previous = sensitivity.Settings.from_dict(data.get("settings"))
    return data, previous


def _measure(args, config, timings, runs):
    if args.run is not None:
        return sensitivity.read_snapshot(args.run, subject_key=args.subject_key)
    if args.base is not None:
        return measure_evolution(args, config, timings, runs)

    def report(message):
        print(visible_text(message), file=sys.stderr, flush=True)

    return sensitivity.measure_snapshot(
        args.source, config=config, revision=args.revision, tracked_only=args.tracked_only,
        run_directories=runs, progress=report if args.progress else None,
    )


def _render(args, doc):
    if args.format == "json":
        return sensitivity.canonical_json(doc)
    filters = {"function": args.function, "path": args.path}
    if args.format in ("csv", "summary-csv"):
        if doc["summary"] is None:
            print(f"[ERROR] {doc['status']} ({visible_text(doc['reasons'][0])})", file=sys.stderr)
        return sensitivity.render_csv(doc, **filters, summary=args.format == "summary-csv")
    if args.format == "html":
        return sensitivity.render_html(doc, **filters)
    renderer = sensitivity.render_markdown if args.format == "markdown" else sensitivity.render_text
    return renderer(doc, **filters, limit=args.limit or 10)


def _error(message, code):
    print(f"[ERROR] {visible_text(message)}", file=sys.stderr)
    return code


def handle(args, config) -> int:
    timings, runs = {}, []
    try:
        _check_input(args)
        _check_revisions(args)
        _check_view(args)
        destination = admit(
            args.output, overwrite=args.overwrite, runs=[args.run], sources=[args.source],
            files=[args.from_json], kind="sensitivity",
        )
    except (ValueError, ExportOutputError) as exc:
        return _error(exc, EXIT_USAGE)

    source = previous = None
    if args.from_json is not None:
        start = perf_counter()
        try:
            source, previous = _read(args.from_json)
        except (OSError, ValueError, TypeError) as exc:
            return _error(f"Cannot read sensitivity input ({exc})", EXIT_FAILED)
        timings["reading_seconds"] = perf_counter() - start
    try:
        settings = _settings(args, previous)
    except ValueError as exc:
        return _error(exc, EXIT_USAGE)

    try:
        if source is None:
            start = perf_counter()
            source = _measure(args, config, timings, runs)
            timings["acquisition_seconds"] = perf_counter() - start
        start = perf_counter()
        doc = sensitivity.analyze(source, settings)
        timings["comparison_seconds"] = perf_counter() - start
        start = perf_counter()
        payload = _render(args, doc)
        if args.output is None:
            sys.stdout.write(payload)
        else:
            destination.protect_runs(runs)
            destination.write(payload)
        timings["rendering_and_writing_seconds"] = perf_counter() - start
    except ExportOutputError as exc:
        return _error(exc, EXIT_USAGE)
    except RevisionUnavailable as exc:
        return _error(exc.reason, EXIT_UNAVAILABLE)
    except RevisionAnalysisFailed as exc:
        where = f". Check run_status.json in {exc.run_directory}" if exc.run_directory else ""
        return _error(exc.reason + where, EXIT_FAILED)
    except StrictJsonError as exc:
        return _error(f"Cannot export this study ({exc}). Try a shorter history or fewer metrics.", EXIT_FAILED)
    except (OSError, ValueError, TypeError) as exc:
        return _error(f"Cannot complete sensitivity analysis ({exc})", EXIT_FAILED)
    if args.timings:
        for name, elapsed in timings.items():
            print(f"{name}={elapsed:.6f}", file=sys.stderr)
    return {"failed": EXIT_FAILED, "unavailable": EXIT_UNAVAILABLE}.get(doc["status"], EXIT_OK)
