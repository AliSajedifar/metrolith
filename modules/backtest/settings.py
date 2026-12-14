"""Versioned study choices. Costs and horizons are part of the question."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields

from modules.config import SUPPORTED_LANGUAGES
from modules.sensitivity.settings import FIELDS, MAX_VALUE, metric_name

HISTORY_METRICS = ("past-edits", "cc-delta", "cognitive-delta", "recency")
METRICS = (*FIELDS, *HISTORY_METRICS, "shortest", "random")
DEFAULT_METRICS = ("cc", "cognitive", "nloc", "past-edits", "cc-delta", "shortest", "random")
DEFAULT_TOP_K = (5, 10, 20)
DEFAULT_PERCENTAGES = (5, 10, 20)
MAX_STEPS = 10_000
DEFAULT_MAX_STEPS = 350
MAX_BUDGETS = 32
MAX_DRAWS = 4096


def policy_name(raw: str) -> str:
    name = raw.strip().lower()
    if name in METRICS:
        return name
    try:
        return metric_name(name)
    except ValueError:
        raise ValueError(f"Unknown ranking. Choose from {', '.join(METRICS)}") from None


def _positive(value, ceiling=MAX_VALUE):
    return type(value) is int and 1 <= value <= ceiling


def _series(values, ceiling):
    return (
        isinstance(values, tuple)
        and len(values) <= MAX_BUDGETS
        and all(_positive(x, ceiling) for x in values)
        and tuple(sorted(set(values))) == values
    )


@dataclass(frozen=True, slots=True)
class Budget:
    """A fixed count or the share of two normalized costs assigned to count."""

    k: int | None
    percentage: int | None
    count_weight: int

    @property
    def model(self):
        if self.k is not None:
            return "top_k"
        return {0: "nloc", 100: "count"}.get(self.count_weight, "hybrid")

    @property
    def label(self):
        if self.k is not None:
            return f"Top {self.k}"
        unit = {0: "NLOC", 100: "count"}.get(
            self.count_weight, f"blend ({self.count_weight}% count)"
        )
        return f"{self.percentage}% {unit}"

    def as_dict(self):
        return {**asdict(self), "model": self.model, "label": self.label}


@dataclass(frozen=True, slots=True)
class Settings:
    lookback: int = 50
    horizon: int = 50
    stride: int | None = None
    unit: str = "commits"
    matching: str = "exact"
    follow_matching: str | None = None
    cohort: str = "established"
    grouping: str = "pooled"
    language: str | None = None
    metrics: tuple[str, ...] = DEFAULT_METRICS
    top_k: tuple[int, ...] = DEFAULT_TOP_K
    percentages: tuple[int, ...] = DEFAULT_PERCENTAGES
    cost_model: str = "all"
    count_weights: tuple[int, ...] = (50,)
    packing: str = "prefix"
    draws: int = 512
    seed: int = 0

    def __post_init__(self):
        if not _positive(self.lookback) or not _positive(self.horizon):
            raise ValueError("Lookback and horizon must be positive integers")
        if self.stride is not None and not _positive(self.stride):
            raise ValueError("Stride must be a positive integer")
        if self.unit not in ("commits", "days"):
            raise ValueError("Choose commits or days as the time unit")
        if self.matching not in ("exact", "symbol") or self.follow_matching not in (
            None,
            "exact",
            "symbol",
        ):
            raise ValueError("Choose exact or symbol matching")
        if self.cohort not in ("established", "snapshot", "entrants"):
            raise ValueError("Choose an established, snapshot or entrants cohort")
        if self.grouping not in ("pooled", "by_language", "language"):
            raise ValueError("Unsupported population grouping")
        if self.grouping == "language":
            if self.language not in SUPPORTED_LANGUAGES:
                raise ValueError("Choose one supported language")
        elif self.language is not None:
            raise ValueError("A language requires single-language grouping")
        if (
            not isinstance(self.metrics, tuple)
            or not 1 <= len(self.metrics) <= len(METRICS)
            or any(m not in METRICS for m in self.metrics)
            or len(set(self.metrics)) != len(self.metrics)
        ):
            raise ValueError("Provide one or more distinct supported rankings")
        if self.cohort != "established" and any(m in HISTORY_METRICS for m in self.metrics):
            raise ValueError(
                "Only established cohorts can use rankings that require a continuous lookback"
            )
        if not _series(self.top_k, MAX_VALUE) or not _series(self.percentages, 100):
            raise ValueError(
                "Use distinct increasing positive list sizes and percentages from 1 to 100"
            )
        if not self.count_weights or not _series(self.count_weights, 99):
            raise ValueError("Use distinct hybrid count weights from 1 to 99")
        if self.cost_model not in ("count", "nloc", "hybrid", "all"):
            raise ValueError("Choose count, nloc, hybrid or all as the cost model")
        if self.packing not in ("prefix", "skip"):
            raise ValueError("Choose prefix or skip packing")
        if not 1 <= len(self.budgets) <= MAX_BUDGETS:
            raise ValueError(f"Select between 1 and {MAX_BUDGETS} distinct budget settings")
        if (
            not _positive(self.draws, MAX_DRAWS)
            or type(self.seed) is not int
            or not 0 <= self.seed <= MAX_VALUE
        ):
            raise ValueError(
                f"Draws must be between 1 and {MAX_DRAWS} and seed between 0 and {MAX_VALUE}"
            )

    @property
    def budgets(self) -> tuple[Budget, ...]:
        weights = {
            "count": (100,),
            "nloc": (0,),
            "hybrid": self.count_weights,
            "all": (0, *self.count_weights, 100),
        }[self.cost_model]
        return (
            *(Budget(k, None, 100) for k in self.top_k),
            *(Budget(None, p, w) for p in self.percentages for w in weights),
        )

    def as_dict(self) -> dict:
        return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items()}

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or set(data) != {f.name for f in fields(cls)}:
            raise ValueError("Invalid backtest settings")
        values = data.copy()
        for name in ("metrics", "top_k", "percentages", "count_weights"):
            if not isinstance(data[name], list):
                raise ValueError(f"Expected a list for {name}")
            values[name] = tuple(data[name])
        return cls(**values)
