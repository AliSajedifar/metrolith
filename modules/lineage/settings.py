"""Replayable review choices for a fixed set of adjacent Python events."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields

from modules.backtest.settings import MAX_STEPS
from modules.backtest.settings import Settings as Policy
from modules.sensitivity.settings import FIELDS

DEFAULT_METRICS = ("cc", "cognitive", "nloc")
DEFAULT_TOP_K = (5, 10, 20)
MAX_EVENTS = 10_000
MAX_INPUTS = 32
MAX_MEMBERS = 512
MAX_SITES = 200_000
MAX_WORK = 6_000_000


@dataclass(frozen=True, slots=True)
class Settings:
    metrics: tuple[str, ...] = DEFAULT_METRICS
    top_k: tuple[int, ...] = DEFAULT_TOP_K
    percentages: tuple[int, ...] = ()
    cost_model: str = "all"
    count_weights: tuple[int, ...] = (50,)
    packing: str = "prefix"
    seed: int = 0
    cohort: str = "snapshot"
    lookback: int = 1
    horizon: int | None = None
    follow_matching: str = "exact"

    def __post_init__(self):
        # Share the same integer cost and budget contract as temporal backtesting.
        self.policy()
        if not self.top_k:
            raise ValueError("Provide at least one Top K for the fixed-competitor comparison")
        if any(m not in FIELDS for m in self.metrics):
            raise ValueError("Use snapshot measurements for the two-sided rank comparison")
        if self.cohort not in ("snapshot", "established"):
            raise ValueError("Choose snapshot or established for the review cohort")
        if self.follow_matching not in ("exact", "symbol"):
            raise ValueError("Choose exact or symbol for follow-up matching")
        if self.lookback > MAX_STEPS or (
            self.horizon is not None
            and (type(self.horizon) is not int or not 1 <= self.horizon <= MAX_STEPS)
        ):
            raise ValueError(f"Lookback and horizon must be between 1 and {MAX_STEPS} commits")

    def policy(self, *, snapshot=False):
        return Policy(
            metrics=self.metrics,
            top_k=self.top_k,
            percentages=self.percentages,
            cost_model=self.cost_model,
            count_weights=self.count_weights,
            packing=self.packing,
            seed=self.seed,
            cohort="snapshot" if snapshot else self.cohort,
            lookback=self.lookback,
            horizon=self.horizon if self.horizon is not None else 1,
            follow_matching=self.follow_matching,
            language="Python",
            grouping="language",
        )

    def as_dict(self):
        return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items()}

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or set(data) != {f.name for f in fields(cls)}:
            raise ValueError("Invalid lineage settings")
        values = data.copy()
        for name in ("metrics", "top_k", "percentages", "count_weights"):
            if not isinstance(data[name], list):
                raise ValueError(f"Expected a list for {name}")
            values[name] = tuple(data[name])
        return cls(**values)
