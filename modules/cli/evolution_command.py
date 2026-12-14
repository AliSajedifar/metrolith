"""Compare function complexity in two Git trees or along first-parent history."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from time import perf_counter

from archlens_json import EVIDENCE_JSON_LIMITS, StrictJsonError, load_file
from modules.cli.export_output import ExportOutputError, admit
from modules.evolution import (
    DEFAULT_MAX_STEPS,
    STRATEGIES,
    analyze,
    canonical_json,
    diagnostic_document,
    render_csv,
    render_html,
    render_markdown,
    render_text,
    validate_document,
)
from modules.git_change_extractor import GitExtractionFailed
from modules.revision_source import RevisionAnalysisFailed, RevisionUnavailable
from modules.summary import visible_text

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_UNAVAILABLE = 3


def add_parser(subparsers):
    parser = subparsers.add_parser(
        "evolution",
        prog="metrolith evolution",
        usage="%(prog)s SOURCE --base REF --head REF [options]\n       %(prog)s --from-json FILE [options]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        help="Trace changes in function complexity across committed Git revisions",
        description=(
            "Compare cyclomatic and cognitive complexity across committed Git trees.\n"
            "The default compares the endpoints in changed files. --history follows\n"
            "each first-parent step. Each distinct commit produces one analysis Run.\n"
            "Use --from-json to review saved evidence without new analysis.\n\n"
            "Exit codes\n"
            "  0 = completed, including partial coverage\n"
            "  1 = analysis, evidence or rendering failure\n"
            "  2 = invalid usage or output refusal\n"
            "  3 = source, revision or range unavailable"
        ),
        epilog=(
            "Examples\n"
            "  metrolith evolution . --base HEAD~1 --head HEAD --function calculate\n"
            "  metrolith evolution . --base HEAD~5 --head HEAD --history --progress\n"
            "  metrolith evolution --from-json history.json --format html --output review.html"
        ),
    )
    parser.add_argument("source", type=Path, nargs="?", help="Local Git repository")
    add_git_options(parser)
    parser.add_argument(
        "--from-json", metavar="FILE", type=Path,
        help="Validate and review a saved evolution document without Git or new measurements",
    )
    parser.add_argument(
        "--format", choices=("text", "markdown", "html", "json", "csv"), default="text",
        help="Review as text, Markdown or interactive HTML, or export full JSON or long-form CSV",
    )
    parser.add_argument(
        "--function", metavar="NAME",
        help="Show tracks containing this simple or qualified function name (except JSON)",
    )
    parser.add_argument(
        "--path", metavar="FILE",
        help="Show tracks touching this exact repository-relative Git path (except JSON)",
    )
    parser.add_argument(
        "--show-unchanged", action="store_true",
        help="Include stable pairs in the initial review. JSON and CSV always include them.",
    )
    parser.add_argument("--output", type=Path, help="Write the selected format atomically to a file")
    parser.add_argument("--overwrite", action="store_true", help="Replace an eligible output file")
    parser.add_argument("--timings", action="store_true", help="Print execution times on stderr")
    parser.add_argument(
        "--progress", action="store_true",
        help="Print each commit and the location of any failed Run on stderr",
    )
    return parser


def add_git_options(parser):
    """Keep the same Git population and identity rules across consumers."""
    parser.add_argument("--base", help="Starting commit or ref, inclusive")
    parser.add_argument("--head", help="Ending commit or ref, inclusive")
    parser.add_argument(
        "--history", action="store_true",
        help="Walk the first-parent chain from base to head. Default compares the endpoints.",
    )
    parser.add_argument(
        "--all-files", action="store_true",
        help="Also compare untouched measured files at every step, including stable functions",
    )
    parser.add_argument(
        "--max-steps", type=int, metavar="N",
        help=f"Refuse a longer history before measuring (default {DEFAULT_MAX_STEPS} transitions)",
    )
    parser.add_argument(
        "--matching", choices=STRATEGIES,
        help="Use symbols only, add exact renames and bodies (default), or also try similar bodies",
    )


def _usage(message: str) -> int:
    print(f"[ERROR] {message}", file=sys.stderr)
    return EXIT_USAGE


def _validate_options(args) -> str | None:
    if args.from_json is not None:
        if args.history or args.progress or args.all_files or any(value is not None for value in (
            args.source, args.base, args.head, args.max_steps, args.matching,
            args.workspace, args.cache_root, args.output_root, args.temp_dir,
            args.max_source_file_size, args.git_timeout,
        )):
            return "--from-json cannot be combined with a Git source, measurement or workspace options"
    elif not args.source or not (args.base or "").strip() or not (args.head or "").strip():
        return "provide SOURCE --base REF --head REF or --from-json FILE"
    if args.overwrite and not args.output:
        return "--overwrite requires --output"
    if args.max_steps is not None and (not args.history or args.max_steps < 1):
        return "--max-steps must be positive and requires --history"
    if args.function == "" or args.path == "":
        return "--function and --path require nonempty values"
    if args.format == "json" and (args.function or args.path or args.show_unchanged):
        return "JSON always contains all evidence. Select another format for filtered results."
    if args.format == "csv" and args.show_unchanged:
        return "CSV always includes stable pairs. Omit --show-unchanged."
    return None


def measure_evolution(args, config, timings, runs):
    request = {
        "base": args.base, "head": args.head, "matching": args.matching or "exact",
        "history": args.history, "all_files": args.all_files,
    }

    def progress(index, count, sha):
        print(f"[{index}/{count}] Measuring {sha}", file=sys.stderr, flush=True)

    try:
        return analyze(
            args.source, config=config, **request, max_steps=args.max_steps or DEFAULT_MAX_STEPS,
            timings=timings, run_directories=runs, progress=progress if args.progress else None,
        )
    except RevisionUnavailable as exc:
        return diagnostic_document(**request, status="unavailable", reason=exc.reason)
    except (GitExtractionFailed, RevisionAnalysisFailed) as exc:
        message = f"[ERROR] {exc.reason}"
        if isinstance(exc, RevisionAnalysisFailed) and exc.run_directory is not None:
            runs.append(exc.run_directory)
            location = visible_text(str(exc.run_directory))
            message += f". Check run_status.json and logs in {location}"
        if args.progress:
            print(message, file=sys.stderr)
        return diagnostic_document(**request, status="failed", reason=exc.reason)
    except Exception as exc:
        print(f"[ERROR] Function evolution failed ({type(exc).__name__})", file=sys.stderr)
        return diagnostic_document(**request, status="failed", reason="evolution_analysis_failed")


def handle(args, config) -> int:
    error = _validate_options(args)
    if error:
        return _usage(error)
    try:
        destination = admit(
            args.output, overwrite=args.overwrite, sources=[args.source],
            files=[args.from_json], kind="evolution",
        )
    except ExportOutputError as exc:
        return _usage(str(exc))

    timings, runs = {}, []
    if args.from_json is not None:
        start = perf_counter()
        try:
            doc = load_file(args.from_json, source="evolution", limits=EVIDENCE_JSON_LIMITS)
            validate_document(doc)
        except (OSError, ValueError) as exc:
            print(f"[ERROR] Cannot read evolution evidence ({exc})", file=sys.stderr)
            return EXIT_FAILED
        timings["read_and_validate_seconds"] = perf_counter() - start
    else:
        doc = measure_evolution(args, config, timings, runs)
    start = perf_counter()
    try:
        if args.format == "json":
            payload = canonical_json(doc)
        elif args.format == "csv":
            payload = render_csv(doc, function=args.function, path=args.path)
            if doc["summary"] is None:
                print(f"[ERROR] {doc['status']} ({visible_text(doc['reasons'][0])})", file=sys.stderr)
        else:
            renderer = {"markdown": render_markdown, "text": render_text, "html": render_html}[args.format]
            payload = renderer(
                doc, show_unchanged=args.show_unchanged, function=args.function, path=args.path,
            )
        if args.output is None:
            sys.stdout.write(payload)
        else:
            destination.protect_runs(runs)
            destination.write(payload)
    except ExportOutputError as exc:
        return _usage(str(exc))
    except StrictJsonError as exc:
        hint = " Try a shorter history or omit --all-files." if exc.code in {
            "artifact_too_large", "json_item_count_exceeded", "json_collection_size_exceeded",
        } else ""
        print(f"[ERROR] Cannot export evolution evidence ({visible_text(exc)}).{hint}", file=sys.stderr)
        return EXIT_FAILED
    except (OSError, ValueError) as exc:
        print(f"[ERROR] Cannot write evolution results ({type(exc).__name__})", file=sys.stderr)
        return EXIT_FAILED
    timings["rendering_and_writing_seconds"] = perf_counter() - start
    if args.timings:
        for name, elapsed in timings.items():
            print(f"{name}={elapsed:.6f}", file=sys.stderr)
    return {"failed": EXIT_FAILED, "unavailable": EXIT_UNAVAILABLE}.get(doc["status"], EXIT_OK)
