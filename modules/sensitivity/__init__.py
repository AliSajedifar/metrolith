"""Metric sensitivity on fixed, validated callable populations."""

from modules.standalone_contracts import (
    SENSITIVITY_CONTRACT_VERSION as CONTRACT_VERSION,
)
from modules.standalone_contracts import (
    SENSITIVITY_FORMAT as FORMAT,
)
from modules.standalone_contracts import (
    SENSITIVITY_FORMAT_VERSION as FORMAT_VERSION,
)

from .analysis import SensitivityError, analyze, canonical_json, validate_document
from .html import render_html
from .render import render_markdown, render_text
from .settings import Settings, options
from .snapshot import SnapshotError, measure_snapshot, read_snapshot
from .table import render_csv

__all__ = [
    "CONTRACT_VERSION", "FORMAT", "FORMAT_VERSION", "SensitivityError", "Settings", "SnapshotError",
    "analyze", "canonical_json", "measure_snapshot", "options", "read_snapshot",
    "render_csv", "render_html", "render_markdown", "render_text", "validate_document",
]
