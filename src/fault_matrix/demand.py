"""Fault-Matrix demand specification and validation."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from fault_matrix.schemas import (
    InputError,
    _format_pydantic_error,
    _read_json,
)

KNOWN_METRICS = (
    "correctness",
    "consistency",
    "violation_rate",
    "calls_per_run",
    "cost_per_run_usd",
    "monthly_cost_usd",
    "latency_mean_s",
    "latency_p95_s",
    "net_value_per_month",
)

KnownMetric = Literal[*KNOWN_METRICS]


class FactMust(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    fact: str = Field(description="Fact name the matrix options declare for this rule")
    in_: list[Any] | None = Field(
        default=None,
        alias="in",
        description="Allowed fact values; exactly one of 'in' or 'not_in' is required",
    )
    not_in: list[Any] | None = Field(
        default=None,
        description="Forbidden fact values; exactly one of 'in' or 'not_in' is required",
    )

    @model_validator(mode="after")
    def _check_in_not_in(self) -> Self:
        has_in = self.in_ is not None
        has_not_in = self.not_in is not None
        if has_in == has_not_in:
            raise ValueError(
                "FactMust must specify exactly one of 'in' or 'not_in'"
            )
        return self


class MetricMust(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    metric: KnownMetric = Field(description="Metric name this must constrains")
    min: float | None = Field(
        default=None,
        description="Smallest acceptable value; the limit of a correctness rate need",
    )
    max: float | None = Field(
        default=None,
        description="Largest acceptable value; the limit of a violation or latency rate need",
    )
    confidence: float | None = Field(
        default=None,
        description="Confidence level of a rate need, between 0 and 1 exclusive",
    )
    # Deciding scope of a rate need (E1). The default "scenario_set" is also what
    # results.json round-trips for every must, so only another value is rejected
    # on the forms that have no bad-event rate.
    scope: Literal["scenario_set", "population"] = Field(
        default="scenario_set",
        description="Deciding scope of a rate need: the scenario set or the task population",
    )

    @model_validator(mode="after")
    def _check_metric(self) -> Self:
        if self.metric == "violation_rate":
            if self.min is not None:
                raise ValueError("violation_rate must takes only max and confidence")
            if self.max is None:
                raise ValueError("violation_rate must needs 'max'")
            if self.max == 0:
                raise ValueError(
                    "zero risk cannot be shown by testing: max violation_rate must be > 0"
                )
            if not (0 < self.max < 1):
                raise ValueError(
                    f"violation_rate max must be between 0 and 1 exclusive, got {self.max}"
                )
            if self.confidence is None:
                raise ValueError("violation_rate must needs 'confidence'")

        if self.min is None and self.max is None:
            raise ValueError(
                "MetricMust must specify at least one of 'min' or 'max'"
            )

        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(
                f"min must be <= max: got min={self.min}, max={self.max}"
            )

        if self.confidence is not None and not (0 < self.confidence < 1):
            raise ValueError(
                f"confidence must be between 0 and 1 exclusive, got {self.confidence}"
            )

        if self.scope != "scenario_set" and not is_rate_need(self):
            raise ValueError(
                "scope population is only allowed on a rate need "
                "(correctness min, violation_rate max, latency_p95_s max), "
                f"got {self.metric}"
            )

        return self


def is_rate_need(m: MetricMust) -> bool:
    """True for the three rate-need forms (E1 D3): a bad-event rate <= limit.

    correctness needs ``min`` (limit 1 - min), violation_rate ``max``, p95
    ``max`` (limit 0.05). Any other form keeps the M2 path, so it is not a
    rate need.
    """
    if m.metric == "correctness":
        return m.min is not None and m.max is None
    if m.metric == "violation_rate":
        return True
    if m.metric == "latency_p95_s":
        return m.max is not None and m.min is None
    return False


class Prefer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    metric: KnownMetric = Field(description="Metric to optimise, in order of preference")
    tie: float | None = Field(
        default=None, ge=0, description="Difference between two values that counts as a tie"
    )


class Money(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    value_per_success_usd: float = Field(
        ge=0, description="Value of one successful run in USD"
    )
    cost_per_failure_usd: float = Field(
        ge=0, description="Cost of one failed run in USD"
    )
    cost_per_violation_usd: float = Field(
        ge=0, description="Cost of one policy violation in USD"
    )


class Demand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    volume_per_month: float = Field(
        gt=0, description="Expected production runs per month, must be > 0"
    )
    must: list[FactMust | MetricMust] = Field(
        default_factory=list, description="Hard fact and metric constraints"
    )
    prefer: list[Prefer] = Field(
        default_factory=list,
        description="Metrics to optimise in priority order, with optional tie tolerances",
    )
    money: Money | None = Field(
        default=None,
        description="Money model behind net_value_per_month; required by that metric",
    )

    @model_validator(mode="after")
    def _check_net_value_money(self) -> Self:
        if self.money is None:
            has_net_value_must = any(
                getattr(m, "metric", None) == "net_value_per_month"
                for m in self.must
            )
            has_net_value_prefer = any(
                getattr(p, "metric", None) == "net_value_per_month"
                for p in self.prefer
            )
            if has_net_value_must or has_net_value_prefer:
                raise ValueError("net_value_per_month needs money in the demand")
        return self


def rule_label(m: FactMust) -> str:
    """Format a FactMust into its canonical rule label."""
    if m.in_ is not None:
        items = ", ".join(str(x) for x in m.in_)
        return f"{m.fact} in [{items}]"
    else:
        items = ", ".join(str(x) for x in m.not_in)  # type: ignore[arg-type]
        return f"{m.fact} not_in [{items}]"


def same_json(left: Any, right: Any) -> bool:
    """JSON equality, recursively and as the browser's sameFact (D4): a boolean is
    never the number it equals in Python, lists compare in order, maps by key."""
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if isinstance(left, str) and isinstance(right, str):
        return left == right
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            same_json(a, b) for a, b in zip(left, right)
        )
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            same_json(left[key], right[key]) for key in left
        )
    return left is None and right is None


def breaks(facts: dict[str, Any], m: FactMust) -> bool:
    """Check if an option's facts break a FactMust rule (fail closed)."""
    if m.fact not in facts:
        # missing key: breaks `in`, passes `not_in` (fail closed)
        return m.in_ is not None

    val = facts[m.fact]
    if m.in_ is not None:
        return not any(same_json(val, option) for option in m.in_)
    else:
        return any(same_json(val, forbidden) for forbidden in m.not_in or [])


def violation_runs_needed(max_rate: float, confidence: float) -> int:
    """Compute minimum clean runs needed to bound violation_rate at confidence level."""
    if max_rate == 0:
        raise InputError(
            "zero risk cannot be shown by testing: max violation_rate must be > 0"
        )
    if not (0 < max_rate < 1):
        raise InputError(
            f"violation_rate max must be between 0 and 1 exclusive, got {max_rate!r}"
        )
    if not (0 < confidence < 1):
        raise InputError(
            f"violation_rate confidence must be between 0 and 1 exclusive, got {confidence!r}"
        )
    if 1.0 - max_rate == 1.0:
        raise InputError(
            f"violation_rate max {max_rate!r} is too small to compute runs needed"
        )
    return math.ceil(math.log(1.0 - confidence) / math.log(1.0 - max_rate))


def load_demand(path: Path) -> Demand:
    """Load and validate demand.json per binding contract."""
    path = Path(path)
    raw = _read_json(path)

    if not isinstance(raw, dict):
        raise InputError(f"{path.name}: top-level JSON must be an object")

    parsed_must: list[FactMust | MetricMust] = []
    if "must" in raw:
        raw_must = raw["must"]
        if not isinstance(raw_must, list):
            raise InputError(f"{path.name}: must: Input should be a valid list")
        for i, item in enumerate(raw_must):
            if not isinstance(item, dict):
                raise InputError(f"{path.name}: must.{i}: item must be a JSON object")
            has_fact = "fact" in item
            has_metric = "metric" in item
            if has_fact and has_metric:
                raise InputError(
                    f"{path.name}: must.{i}: must item cannot have both 'fact' and 'metric'"
                )
            if not has_fact and not has_metric:
                raise InputError(
                    f"{path.name}: must.{i}: must item must have either 'fact' or 'metric'"
                )
            try:
                if has_fact:
                    parsed_must.append(FactMust.model_validate(item))
                else:
                    parsed_must.append(MetricMust.model_validate(item))
            except ValidationError as e:
                loc_str, msg = _format_pydantic_error(e)
                loc_prefix = f".{loc_str}" if loc_str else ""
                raise InputError(f"{path.name}: must.{i}{loc_prefix}: {msg}")

    raw_for_demand = dict(raw)
    raw_for_demand["must"] = parsed_must

    try:
        demand = Demand.model_validate(raw_for_demand)
    except ValidationError as e:
        loc_str, msg = _format_pydantic_error(e)
        loc_prefix = f"{loc_str}: " if loc_str else ""
        raise InputError(f"{path.name}: {loc_prefix}{msg}")

    for m in demand.must:
        if isinstance(m, MetricMust) and m.metric == "violation_rate":
            assert m.max is not None and m.confidence is not None
            violation_runs_needed(m.max, m.confidence)

    return demand
