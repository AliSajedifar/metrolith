#!/usr/bin/env python3
"""Locate per-file ArchLens versus scc physical-LOC differences."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

if not __package__:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from validation.artifact_io.names import artifact_slug
from validation.scripts.observed_file_metrics import FileObservations


def normalize_location(location: str, scope: Path) -> str:
    candidate = Path(location)
    try:
        return candidate.resolve().relative_to(scope.resolve()).as_posix()
    except ValueError:
        normalized = location.replace("\\", "/")
        marker = scope.name + "/"
        return normalized.split(marker, 1)[-1] if marker in normalized else normalized.removeprefix("./")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("loc_dir", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    run_dir = args.run_dir.resolve()
    loc_dir = args.loc_dir.resolve()
    analysis = json.loads((run_dir / "analysis.json").read_text(encoding="utf-8"))
    differences = []
    for result in analysis:
        slug = artifact_slug(result)
        inventory = json.loads((run_dir / "file_inventory" / f"{slug}.json").read_text(encoding="utf-8"))
        scope = loc_dir / "exact_included_scopes" / slug
        raw = json.loads((loc_dir / "raw_scc_json" / f"{slug}.json").read_text(encoding="utf-8"))
        scc_files = {
            normalize_location(item["Location"], scope): item
            for language in raw for item in language.get("Files", [])
        }
        observations = FileObservations(run_dir, result)
        for record in inventory["files"]:
            if not record["included_in_metrics"]:
                continue
            path = record["relative_path"]
            source = (scope / path).resolve(strict=True)
            if not source.is_relative_to(scope.resolve()):
                raise ValueError(f"{path}: included file is outside the recorded scope")
            observed = observations.read(record, source.read_bytes())
            arch_code = observed["lines_of_code"]
            scc_item = scc_files.get(path)
            scc_code = scc_item.get("Code") if scc_item else None
            if arch_code is None or scc_code is None or arch_code != scc_code:
                differences.append({
                    "repository_url": result["repository_url"],
                    "commit_sha": result["acquisition"]["analyzed_commit_sha"],
                    "path": path,
                    "language": record["detected_language"],
                    "archlens_code_lines": arch_code,
                    "scc_code_lines": scc_code,
                    "signed_difference_scc_minus_arch": None if arch_code is None or scc_code is None else scc_code - arch_code,
                    "absolute_difference": None if arch_code is None or scc_code is None else abs(scc_code - arch_code),
                    "observation": observed["observation"],
                    "arch_parser_status": observed["status"],
                    "arch_parser_error": observed["error"],
                })
    differences.sort(key=lambda item: (-(item["absolute_difference"] or -1), item["repository_url"] or "", item["path"]))
    payload = {"difference_file_count": len(differences), "differences": differences}
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")


if __name__ == "__main__":
    main()
