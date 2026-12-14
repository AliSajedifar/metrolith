"""Named, independently scaled measurements and explicit review choices."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from modules.config import SUPPORTED_LANGUAGES

# The only alternative formula is named separately from the contract metric.
FIELDS = MappingProxyType({
    "cc": "cyclomatic_complexity",
    "cognitive": "cognitive_complexity",
    "cc-no-boolean": None,
    "decisions": "decision_point_count",
    "booleans": "boolean_operator_count",
    "nesting": "max_nesting_depth",
    "condition": "max_condition_operator_count",
    "parameters": "formal_parameter_count",
    "nloc": "nloc",
})
LABELS = MappingProxyType({
    "cc": "Cyclomatic",
    "cognitive": "Cognitive",
    "cc-no-boolean": "CC without Boolean increments",
    "decisions": "Decision points",
    "booleans": "Boolean operators",
    "nesting": "Maximum nesting",
    "condition": "Maximum condition operators",
    "parameters": "Formal parameters",
    "nloc": "NLOC",
})
DEFAULT_METRICS = ("cc", "cognitive")
DEFAULT_BUDGETS = (1, 5, 10, 20)
MAX_BUDGETS = 20
MAX_VALUE = 2_147_483_647


def metric_name(value: str) -> str:
    """Accept the short CLI name or the exact callable-ledger column."""
    value = value.strip().lower()
    if value in FIELDS:
        return value
    for name, field in FIELDS.items():
        if field == value:
            return name
    raise ValueError(f"Unknown metric. Choose from {', '.join(FIELDS)}")


def value(row: Mapping, metric: str) -> int | None:
    metrics = row["metrics"]
    if metric == "cc-no-boolean":
        return 1 + metrics["decision_point_count"]
    return metrics[FIELDS[metric]]


@dataclass(frozen=True, slots=True)
class Settings:
    """All choices that change the comparison, independent of presentation."""

    metrics: tuple[str, ...] = DEFAULT_METRICS
    top_k: tuple[int, ...] = DEFAULT_BUDGETS
    thresholds: tuple[tuple[str, int], ...] = ()
    grouping: str = "pooled"
    language: str | None = None

    def __post_init__(self):
        if (not 2 <= len(self.metrics) <= len(FIELDS)
                or any(name not in FIELDS for name in self.metrics)
                or len(set(self.metrics)) != len(self.metrics)):
            raise ValueError("Select at least two distinct supported metrics")
        if (not 1 <= len(self.top_k) <= MAX_BUDGETS
                or any(type(k) is not int or not 1 <= k <= MAX_VALUE for k in self.top_k)
                or tuple(sorted(set(self.top_k))) != self.top_k):
            raise ValueError(f"Provide 1 to {MAX_BUDGETS} distinct increasing budgets from 1 to {MAX_VALUE}")
        if (len(dict(self.thresholds)) != len(self.thresholds)
                or any(name not in self.metrics or type(t) is not int or not 0 <= t <= MAX_VALUE
                       for name, t in self.thresholds)):
            raise ValueError(f"Provide at most one threshold from 0 to {MAX_VALUE} per selected metric")
        if self.grouping not in ("pooled", "by_language", "language"):
            raise ValueError("Unknown population grouping")
        if self.grouping == "language":
            if self.language not in SUPPORTED_LANGUAGES:
                raise ValueError("Choose one supported language")
        elif self.language is not None:
            raise ValueError("A language requires single-language grouping")

    def as_dict(self) -> dict:
        return {
            "metrics": list(self.metrics), "top_k": list(self.top_k),
            "thresholds": dict(self.thresholds), "grouping": self.grouping, "language": self.language,
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> Settings:
        if (not isinstance(data, Mapping)
                or set(data) != {"metrics", "top_k", "thresholds", "grouping", "language"}
                or not isinstance(data["metrics"], list)
                or not isinstance(data["top_k"], list)
                or not isinstance(data["thresholds"], Mapping)):
            raise ValueError("Invalid sensitivity settings")
        return cls(
            tuple(data["metrics"]), tuple(data["top_k"]), tuple(sorted(data["thresholds"].items())),
            data["grouping"], data["language"],
        )


def options(
    *, metrics: Sequence[str] | None = None, top_k: Sequence[int] | None = None,
    thresholds: Mapping[str, int] | None = None, grouping: str | None = None,
    language: str | None = None, previous: Settings | None = None,
) -> Settings:
    """A replay inherits saved settings unless explicitly overridden."""
    old = previous or Settings()
    names = old.metrics if metrics is None else tuple(metric_name(name) for name in metrics)
    limits = tuple(item for item in old.thresholds if item[0] in names)
    if thresholds is not None:
        limits = tuple(sorted((metric_name(key), n) for key, n in thresholds.items()))
    if language is not None and grouping is None:
        grouping = "language"
    if grouping is None:
        grouping, language = old.grouping, old.language
    return Settings(
        names, old.top_k if top_k is None else tuple(sorted(top_k)),
        limits, grouping, language,
    )
