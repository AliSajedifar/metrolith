"""Versioned function evolution over canonical Metrolith measurements."""

from modules.standalone_contracts import (
    EVOLUTION_FORMAT as FORMAT,
)
from modules.standalone_contracts import (
    EVOLUTION_FORMAT_VERSION as FORMAT_VERSION,
)
from modules.standalone_contracts import (
    EVOLUTION_MATCHING_VERSION as MATCHING_CONTRACT_VERSION,
)

from .analysis import DEFAULT_MAX_STEPS, analyze, diagnostic_document
from .html import render_html
from .matching import STRATEGIES
from .render import canonical_json, render_markdown, render_text
from .table import render_csv
from .validation import EvolutionInvariantError, validate_document

__all__ = [
    "DEFAULT_MAX_STEPS", "FORMAT", "FORMAT_VERSION", "MATCHING_CONTRACT_VERSION", "STRATEGIES",
    "EvolutionInvariantError", "analyze", "canonical_json", "diagnostic_document",
    "render_csv", "render_html", "render_markdown", "render_text", "validate_document",
]
