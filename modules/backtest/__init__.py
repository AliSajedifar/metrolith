"""Budget-aware temporal backtesting for function-level review policies."""

from modules.standalone_contracts import BACKTEST_CONTRACT_VERSION as CONTRACT_VERSION
from modules.standalone_contracts import BACKTEST_FORMAT as FORMAT
from modules.standalone_contracts import BACKTEST_FORMAT_VERSION as FORMAT_VERSION

from .analysis import (
    BacktestError,
    analyze,
    canonical_json,
    diagnostic,
    validate_document,
)
from .measurement import measure
from .render import render_csv, render_html, render_markdown, render_text
from .settings import Settings

__all__ = [
    "CONTRACT_VERSION",
    "FORMAT",
    "FORMAT_VERSION",
    "BacktestError",
    "Settings",
    "analyze",
    "canonical_json",
    "diagnostic",
    "measure",
    "render_csv",
    "render_html",
    "render_markdown",
    "render_text",
    "validate_document",
]
