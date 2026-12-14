"""Observed side of the optional per-file LOC and entity comparisons."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any


class FileObservations:
    """Prefer the measurements in the Run. Label a pre-ledger replay explicitly."""

    def __init__(self, run_dir: Path, repository: dict[str, Any]) -> None:
        self.run_dir = run_dir
        records = repository["metrics"].get("file_contributions")
        self.recorded = records is not None
        self.rows = {row["relative_path"]: row for row in records or ()}
        if self.recorded and len(self.rows) != len(records):
            raise ValueError("Duplicate relative path in recorded file contributions")
        self._legacy = None

    def read(self, record: dict[str, Any], source: bytes) -> dict[str, Any]:
        path = record["relative_path"]
        digest = hashlib.sha256(source).hexdigest()
        if record.get("content_hash") and record["content_hash"] != digest:
            raise ValueError(f"{path}: source differs from the inventoried bytes")
        if self.recorded:
            row = self.rows.get(path)
            if row is None:
                raise ValueError(f"{path}: missing recorded file contribution")
            if row.get("content_sha256") and row["content_sha256"] != digest:
                raise ValueError(f"{path}: source differs from the recorded contribution")
            return {
                "observation": "recorded",
                "lines_of_code": row["lines_of_code"],
                "classes_structs": row["classes_structs"],
                "methods_functions": row["methods_functions"],
                "status": row.get("parse_status") or row.get("read_status"),
                "error": record.get("parse_error") or row.get("error_reference"),
            }

        # Historical Runs have no per-file observations. Decode their actual
        # bytes through the current inventory, including Python coding cookies.
        from modules.config import AnalysisConfig
        from modules.core_metrics import (
            ParserRegistry, _analyze_file, derive_classes_structs,
            derive_lines_of_code, derive_methods_functions,
        )
        from modules.inventory import GitBlobInventory

        if self._legacy is None:
            self._legacy = GitBlobInventory(self.run_dir, AnalysisConfig()), ParserRegistry()
        inventory, parsers = self._legacy
        file = inventory.classify(Path(path), source)
        if file.detected_language != record["detected_language"] or file.oversized:
            raise ValueError(f"{path}: historical source cannot be measured under the current configuration")
        file.typed_javascript_dialect_evidence = record.get("typed_javascript_dialect_evidence") or []
        observed = _analyze_file(file, source, parsers, inventory)
        entities = observed.entities
        return {
            "observation": "legacy_remeasurement",
            "lines_of_code": derive_lines_of_code(observed.loc) if observed.loc is not None else None,
            "classes_structs": derive_classes_structs(entities) if entities is not None else None,
            "methods_functions": derive_methods_functions(entities) if entities is not None else None,
            "status": observed.status,
            "error": observed.error,
        }
