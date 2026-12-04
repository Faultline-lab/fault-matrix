"""Sweet-spot reference: the view's formulas as pure functions over plain dicts.

Inputs are a results document (schema 3, as ``results.json`` stores it) and a
demand document (as ``inputs.demand`` stores it), so the React view has a
standard-library Python twin to check itself against. Keys of the setup and
inputs dicts are the view's own camelCase names from the spec.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from fault_matrix.demand import same_json

# The five measured numbers every plotted setup needs, and where each is stored.
MEASURED = {
    "correctness": "correctness",
    "violationRate": "violation_rate",
    "costPerRun": "cost_per_run_usd",
    "latencyP95": "latency_p95_s",
    "consistency": "consistency",
}


def _document(results: dict[str, Any] | str | Path) -> dict[str, Any]:
    if isinstance(results, (str, Path)):
        return json.loads(Path(results).read_text(encoding="utf-8"))
    return results


def _flat_facts(entry: dict[str, Any]) -> dict[str, list[Any]]:
    """Every declared value of every fact, keyed by fact name, JSON types kept (D4)."""
    facts: dict[str, list[Any]] = {}
    for per_factor in entry.get("facts", {}).values():
        for key, value in per_factor.items():
            facts.setdefault(key, []).append(value)
    return facts


def setups_from_results(results: dict[str, Any] | str | Path) -> list[dict[str, Any]]:
    """The leaderboard rows as view setups, with their configurations' facts."""
    doc = _document(results)
    facts = {
        entry["config_id"]: _flat_facts(entry)
        for entry in doc.get("configurations", [])
    }
    setups = []
    for row in doc.get("leaderboard", []):
        setup: dict[str, Any] = {
            "configId": row["config_id"],
            "label": row["config_id"],
            "options": row.get("options", {}),
            "facts": facts.get(row["config_id"], {}),
            "tieGroup": row.get("tie_group"),
        }
        metrics = row.get("metrics", {})
        setup.update({name: metrics.get(key) for name, key in MEASURED.items()})
        setups.append(setup)
    return setups


def inputs_from_demand(demand: dict[str, Any]) -> dict[str, Any]:
    """The view's inputs from a demand: volume and money as stored, its musts as defaults.

    D5: no stored must is dropped. A fact must keeps its own ``in``/``not_in``
    shape with its JSON values, the running-cost cap becomes the budget field, and
    ``metricMusts`` keeps every metric must with its scope, confidence and both
    bounds.
    """
    money = demand.get("money") or {}
    limits: dict[str, float] = {}
    fact_musts: list[dict[str, Any]] = []
    metric_musts: list[dict[str, Any]] = []
    for must in demand.get("must", []):
        fact = must.get("fact")
        if fact is not None:
            if must.get("not_in") is not None:
                fact_musts.append({"fact": fact, "not_in": list(must["not_in"])})
            else:
                fact_musts.append({"fact": fact, "allowed": list(must.get("in") or [])})
            continue
        metric_musts.append(
            {
                key: must[key]
                for key in ("metric", "min", "max", "scope", "confidence")
                if must.get(key) is not None
            }
        )
        metric = must.get("metric")
        if metric == "monthly_cost_usd" and must.get("max") is not None:
            limits["maxMonthlyCost"] = must["max"]
        elif metric == "correctness" and must.get("min") is not None:
            limits["minCorrectness"] = must["min"]
        elif metric == "latency_p95_s":
            if must.get("max") is not None:
                limits["maxLatencyP95"] = must["max"]
            if must.get("min") is not None:
                limits["minLatencyP95"] = must["min"]
    return {
        "volume": demand["volume_per_month"],
        # D6: no money, no rate. A missing rate stays null, never a zero substitute.
        "money": {
            "valuePerSuccess": money.get("value_per_success_usd"),
            "costPerFailure": money.get("cost_per_failure_usd"),
            "costPerViolation": money.get("cost_per_violation_usd"),
        },
        "limits": limits,
        "factMusts": fact_musts,
        "metricMusts": metric_musts,
    }


def numbers(setup: dict[str, Any], inputs: dict[str, Any]) -> dict[str, float] | None:
    """The six money numbers of one setup, or None when a number is missing.

    D6: a missing money rate prices nothing, exactly as the TypeScript calculator
    does; the setup is reported as not fully measured instead of carrying an
    invented zero failure cost.
    """
    if any(setup.get(name) is None for name in MEASURED):
        return None
    money = inputs["money"]
    value_per_success = money["valuePerSuccess"]
    cost_per_failure = money["costPerFailure"]
    cost_per_violation = money["costPerViolation"]
    if (
        value_per_success is None
        or cost_per_failure is None
        or cost_per_violation is None
    ):
        return None
    volume = inputs["volume"]
    running = setup["costPerRun"] * volume
    failure = volume * (1.0 - setup["correctness"]) * cost_per_failure
    violation = volume * setup["violationRate"] * cost_per_violation
    poor_quality = failure + violation
    total = running + poor_quality
    net = volume * setup["correctness"] * value_per_success - total
    return {
        "runningCost": running,
        "failureCost": failure,
        "violationCost": violation,
        "poorQualityCost": poor_quality,
        "totalCost": total,
        "netValue": net,
    }


# The three money metrics: the only limits that compare at the cent (D3).
MONEY_METRICS = frozenset({"cost_per_run_usd", "monthly_cost_usd", "net_value_per_month"})

# A metric must the form also edits keeps the form's own reason word, so it is
# reported once, not once per path that checks it.
BOUND_REASONS = {
    ("correctness", "min"): "min correctness",
    ("latency_p95_s", "max"): "max p95 latency",
    ("latency_p95_s", "min"): "min p95 latency",
    ("monthly_cost_usd", "max"): "max monthly budget",
}

# A stored metric must's measured point, as the browser's metricPoint maps it.
METRIC_POINTS = {
    "correctness": "correctness",
    "violation_rate": "violationRate",
    "cost_per_run_usd": "costPerRun",
    "latency_p95_s": "latencyP95",
    "consistency": "consistency",
}


def excluded_by(
    setup: dict[str, Any], totals: dict[str, float], inputs: dict[str, Any]
) -> list[str]:
    """The fact musts and limits this setup breaks, by name."""
    reasons = []
    for must in inputs.get("factMusts", []):
        values = setup["facts"].get(must["fact"])
        if must.get("not_in") is not None:
            # A missing fact passes not_in, as the server predicate does; one
            # declared forbidden value is enough to exclude the setup.
            if values and any(
                same_json(value, forbidden) for value in values for forbidden in must["not_in"]
            ):
                reasons.append(must["fact"])
            continue
        # Every declared value must be allowed; a fact nobody declares fails closed.
        allowed = must.get("allowed", [])
        if not values or any(
            not any(same_json(value, option) for option in allowed) for value in values
        ):
            reasons.append(must["fact"])
    limits = inputs.get("limits") or {}
    max_cost = limits.get("maxMonthlyCost")
    # D1: the budget caps running cost (costPerRun * volume), never failure or
    # violation losses: those are business losses, not spend.
    if max_cost is not None and cents(totals["runningCost"]) > cents(max_cost):
        reasons.append("max monthly budget")
    max_latency = limits.get("maxLatencyP95")
    if max_latency is not None and setup["latencyP95"] > max_latency:
        reasons.append("max p95 latency")
    min_latency = limits.get("minLatencyP95")
    if min_latency is not None and setup["latencyP95"] < min_latency:
        reasons.append("min p95 latency")
    min_correctness = limits.get("minCorrectness")
    if min_correctness is not None and setup["correctness"] < min_correctness:
        reasons.append("min correctness")

    # Every stored metric must the form may not edit (e.g. violation_rate) is
    # part of the demand; money compares at the cent, the rest raw (D3).
    for must in inputs.get("metricMusts", []):
        metric = must.get("metric")
        value = (
            totals["runningCost"]
            if metric == "monthly_cost_usd"
            else totals["netValue"]
            if metric == "net_value_per_month"
            else setup.get(METRIC_POINTS.get(metric, ""))
        )
        if value is None:
            continue
        grain = cents if metric in MONEY_METRICS else None
        if must.get("min") is not None and (
            grain(value) < grain(must["min"]) if grain else value < must["min"]
        ):
            reasons.append(BOUND_REASONS.get((metric, "min"), metric))
        if must.get("max") is not None and (
            grain(value) > grain(must["max"]) if grain else value > must["max"]
        ):
            reasons.append(BOUND_REASONS.get((metric, "max"), metric))
    return list(dict.fromkeys(reasons))


def frontier(points: list[dict[str, Any]]) -> list[str]:
    """Ids no other point beats on both axes (lower-or-equal cost, higher-or-equal quality)."""
    front: list[str] = []
    for index, point in enumerate(points):
        cost, quality = point.get("cost"), point.get("quality")
        if cost is None or quality is None:
            continue
        beaten = any(
            other.get("cost") is not None
            and other.get("quality") is not None
            and other["cost"] <= cost
            and other["quality"] >= quality
            and (other["cost"] < cost or other["quality"] > quality)
            for position, other in enumerate(points)
            if position != index
        )
        if not beaten:
            front.append(point["id"])
    return front


def cents(amount: float) -> int:
    """Money in whole cents, half up, exactly as the browser does it (D3).

    ``math.floor(x * 100 + 0.5)`` and never a relative epsilon: an amount and a
    limit a cent apart are decided by their cents ($0.125 is over a $0.12 cap),
    and a float tail from summing thousands of runs ($900,000,000.10) still beats
    a limit of $900,000,000.00.
    """
    return math.floor(amount * 100 + 0.5)


def sweet_spot(setups: list[dict[str, Any]]) -> str | None:
    """Highest net value in cents; ties go to the lower total cost, then the lower config id."""
    allowed = [setup for setup in setups if not setup["excluded"]]
    if not allowed:
        return None
    best = min(
        allowed,
        key=lambda setup: (
            -cents(setup["netValue"]),
            cents(setup["totalCost"]),
            setup["configId"],
        ),
    )
    return best["configId"]


def compute_sweet_spot(
    setups: list[dict[str, Any]], inputs: dict[str, Any]
) -> dict[str, Any]:
    """Every setup's numbers, exclusions and frontier membership, plus the sweet spot."""
    measured: list[dict[str, Any]] = []
    not_measured: list[dict[str, Any]] = []
    for setup in setups:
        totals = numbers(setup, inputs)
        if totals is None:
            not_measured.append(setup)
            continue
        measured.append(
            {
                **setup,
                **totals,
                "measured": True,
                "excludedBy": excluded_by(setup, totals, inputs),
            }
        )
    for setup in measured:
        setup["excluded"] = bool(setup["excludedBy"])

    # The display frontier is about eligible trade-offs: an excluded point must
    # not dominate (and so hide) an eligible one.
    front = set(
        frontier(
            [
                {
                    "id": setup["configId"],
                    "cost": setup["totalCost"],
                    "quality": setup["correctness"],
                }
                for setup in measured
                if not setup["excluded"]
            ]
        )
    )
    for setup in measured:
        setup["onFrontier"] = setup["configId"] in front
    measured.sort(key=lambda setup: (setup["correctness"], setup["configId"]))
    return {
        "setups": measured,
        "notMeasured": not_measured,
        "sweetSpot": sweet_spot(measured),
    }


def compute_results(
    results: dict[str, Any] | str | Path, demand: dict[str, Any]
) -> dict[str, Any]:
    """The whole reference answer for one results document and one demand."""
    setups = setups_from_results(results)
    return compute_sweet_spot(setups, inputs_from_demand(demand))


__all__ = [
    "cents",
    "compute_results",
    "compute_sweet_spot",
    "excluded_by",
    "frontier",
    "inputs_from_demand",
    "numbers",
    "setups_from_results",
    "sweet_spot",
]
