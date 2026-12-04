"""Metrics, musts, and preferences for Fault-Matrix M2."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Literal

from fault_matrix.bounds import SCOPE_LABELS, population_bound, scenario_set_bound
from fault_matrix.demand import (
    KNOWN_METRICS,
    Demand,
    MetricMust,
    Prefer,
    is_rate_need,
    violation_runs_needed,
)
from fault_matrix.records import Record
from fault_matrix.sizing import size_for_power, zero_failure_n
from fault_matrix.stats import (
    Values,
    boot_mean,
    cp_lower,
    cp_upper,
    pass_k,
    weighted_mean,
)

HIGHER_BETTER = {"correctness", "consistency", "net_value_per_month"}
DEFAULT_TIE = {"correctness": 0.02, "consistency": 0.02, "violation_rate": 0.02}
COST_METRICS = {"cost_per_run_usd", "monthly_cost_usd", "net_value_per_month"}
INCOMPATIBLE_SHARE = 0.20
# The metrics judged as "bad-event rate <= limit" after the search (E1 D3).
RATE_NEED_METRICS = {"correctness", "violation_rate", "latency_p95_s"}


def error_share(records: list[Record]) -> float:
    """Share of runner error runs among all records."""
    if not records:
        return 0.0
    return sum(1 for r in records if r.error is not None) / len(records)


def is_incompatible(records: list[Record]) -> bool:
    """True when more than 20% of runs failed with runner errors."""
    return error_share(records) > INCOMPATIBLE_SHARE


def run_values(records: list[Record], metric: str, demand: Demand) -> Values | None:
    """Per-run values grouped by scenario for non-error runs of one configuration.

    Returns None when the metric is unknown for the configuration (any non-error
    run lacks the needed measurement, e.g. missing cost or latency, or net_value
    without money), or when metric is latency_p95_s (which is pooled across runs).
    """
    if metric == "latency_p95_s" or metric not in KNOWN_METRICS:
        return None

    valid = [r for r in records if r.error is None]
    if not valid:
        return None

    if metric in COST_METRICS:
        if any(r.cost_usd is None for r in valid):
            return None
        if metric == "net_value_per_month" and demand.money is None:
            return None

    if metric == "latency_mean_s":
        if any(r.latency_s is None for r in valid):
            return None

    vol = demand.volume_per_month
    money = demand.money

    values: dict[str, list[float]] = {}
    for r in valid:
        if metric in ("correctness", "consistency"):
            val = float(r.success)
        elif metric == "violation_rate":
            val = float(r.violation)
        elif metric == "calls_per_run":
            val = float(r.calls)
        elif metric == "cost_per_run_usd":
            assert r.cost_usd is not None
            val = float(r.cost_usd)
        elif metric == "monthly_cost_usd":
            assert r.cost_usd is not None
            val = float(r.cost_usd) * vol
        elif metric == "latency_mean_s":
            assert r.latency_s is not None
            val = float(r.latency_s)
        else:
            assert money is not None and r.cost_usd is not None
            val = vol * (
                money.value_per_success_usd * r.success
                - money.cost_per_failure_usd * (1 - r.success)
                - money.cost_per_violation_usd * r.violation
                - r.cost_usd
            )
        values.setdefault(r.scenario, []).append(float(val))

    return values


def _percentile(vals: list[float], p: float) -> float:
    """Linear-interpolated percentile of a pooled sample, p in [0, 1]."""
    ordered = sorted(vals)
    at = (len(ordered) - 1) * p
    lo, hi = math.floor(at), math.ceil(at)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (at - lo)


def config_metrics(
    records: list[Record],
    weights: dict[str, float],
    demand: Demand,
) -> dict[str, float | None]:
    """Point estimates of all 9 metrics for one configuration."""
    valid = [r for r in records if r.error is None]
    if not valid:
        return {m: None for m in KNOWN_METRICS}

    out: dict[str, float | None] = {}

    # correctness
    corr = run_values(records, "correctness", demand)
    out["correctness"] = weighted_mean(corr, weights) if corr is not None else None

    # consistency: pass_k with k = min runs per scenario
    cons = run_values(records, "consistency", demand)
    if cons is not None:
        k = min(len(runs) for runs in cons.values())
        out["consistency"] = weighted_mean(
            cons, weights, per_scenario=lambda runs: pass_k(runs, k)
        )
    else:
        out["consistency"] = None

    # violation_rate
    viol = run_values(records, "violation_rate", demand)
    out["violation_rate"] = weighted_mean(viol, weights) if viol is not None else None

    # calls_per_run
    calls = run_values(records, "calls_per_run", demand)
    out["calls_per_run"] = weighted_mean(calls, weights) if calls is not None else None

    # cost_per_run_usd
    cost = run_values(records, "cost_per_run_usd", demand)
    out["cost_per_run_usd"] = weighted_mean(cost, weights) if cost is not None else None

    # monthly_cost_usd
    mcost = run_values(records, "monthly_cost_usd", demand)
    out["monthly_cost_usd"] = weighted_mean(mcost, weights) if mcost is not None else None

    # latency_mean_s
    lat = run_values(records, "latency_mean_s", demand)
    out["latency_mean_s"] = weighted_mean(lat, weights) if lat is not None else None

    # latency_p95_s: pooled over non-error runs
    if any(r.latency_s is None for r in valid):
        out["latency_p95_s"] = None
    else:
        out["latency_p95_s"] = _percentile([float(r.latency_s) for r in valid], 0.95)

    # net_value_per_month
    nv = run_values(records, "net_value_per_month", demand)
    out["net_value_per_month"] = weighted_mean(nv, weights) if nv is not None else None

    return out


def first_preference(demand: Demand) -> Prefer:
    """First preference: demand.prefer[0], or net_value_per_month if money else correctness."""
    if demand.prefer:
        return demand.prefer[0]
    if demand.money is not None:
        return Prefer(metric="net_value_per_month")
    return Prefer(metric="correctness")


def tie_of(p: Prefer, best_value: float | None = None) -> float:
    """Absolute tie allowance for preference p; defaults by metric type.

    For net_value_per_month without an explicit tie, the default tie is relative:
    1% of the absolute value of the best (leader's) point estimate on that preference:
    tie = 0.01 * abs(best_value) (0.0 when best_value is None).
    An explicit tie in the demand is still absolute and wins.
    """
    if p.tie is not None:
        return float(p.tie)
    if p.metric == "net_value_per_month":
        return 0.01 * abs(float(best_value)) if best_value is not None else 0.0
    return DEFAULT_TIE.get(p.metric, 0.0)


MustStatus = Literal["met", "failed", "unknown"]


@dataclass(frozen=True)
class MustResult:
    must: str
    status: MustStatus
    point: float | None
    lo: float | None
    hi: float | None
    runs_needed: int | None = None
    note: str | None = None
    # E1 rate needs: the deciding scope, its label, the bad-event limit, and both
    # scopes' exact bounds. Defaults keep the positional calls in racing.py working.
    scope: str | None = None
    scope_label: str | None = None
    bad_limit: float | None = None
    bounds: dict[str, dict] | None = None
    warnings: list[str] = field(default_factory=list)


def _violation_runs_needed_k(
    k: int, n: int, max_rate: float, confidence: float, cap: int = 10_000_000
) -> int:
    """Clean runs needed to bound violation_rate at confidence level given k violations so far."""
    if k == 0:
        return violation_runs_needed(max_rate, confidence)
    if cp_upper(k, n, confidence) <= max_rate:
        return n
    if cp_upper(k, cap, confidence) > max_rate:
        return cap
    lo = n
    hi = max(n, 1)
    while hi < cap and cp_upper(k, hi, confidence) > max_rate:
        hi = min(hi * 2, cap)
    while lo < hi:
        mid = (lo + hi) // 2
        if cp_upper(k, mid, confidence) <= max_rate:
            hi = mid
        else:
            lo = mid + 1
    return lo


def judge_must(
    m: MetricMust,
    records: list[Record],
    weights: dict[str, float],
    demand: Demand,
    *,
    seed: int = 0,
    z_value: float | None = None,
    level: float | None = None,
) -> MustResult:
    """Evaluate a metric must against records."""
    valid = [r for r in records if r.error is None]

    if m.metric == "violation_rate":
        assert m.confidence is not None and m.max is not None
        if not valid:
            needed = violation_runs_needed(m.max, m.confidence)
            return MustResult(
                must=m.metric,
                status="unknown",
                point=None,
                lo=0.0,
                hi=1.0,
                runs_needed=needed,
                note=None,
            )
        n = len(valid)
        k = sum(r.violation for r in valid)
        pt = k / n
        upper = cp_upper(k, n, m.confidence)
        lower = cp_lower(k, n, m.confidence)
        needed = _violation_runs_needed_k(k, n, m.max, m.confidence)

        if upper <= m.max:
            status: MustStatus = "met"
        elif lower > m.max:
            status = "failed"
        else:
            status = "unknown"

        return MustResult(
            must=m.metric,
            status=status,
            point=pt,
            lo=lower,
            hi=upper,
            runs_needed=needed,
            note=None,
        )

    if m.metric == "latency_p95_s":
        if not valid or any(r.latency_s is None for r in valid):
            return MustResult(
                must=m.metric,
                status="unknown",
                point=None,
                lo=None,
                hi=None,
                runs_needed=None,
                note=None,
            )
        latencies = [float(r.latency_s) for r in valid]
        pt = _percentile(latencies, 0.95)

        failed_min = m.min is not None and pt < m.min
        failed_max = m.max is not None and pt > m.max

        if failed_min or failed_max:
            status: MustStatus = "failed"
        else:
            status = "met"

        return MustResult(
            must=m.metric,
            status=status,
            point=pt,
            lo=None,
            hi=None,
            runs_needed=None,
            note=None,
        )

    # General metric path: correctness, consistency, calls, costs, latency_mean_s, net_value
    vals = run_values(records, m.metric, demand)
    if vals is None:
        return MustResult(
            must=m.metric,
            status="unknown",
            point=None,
            lo=None,
            hi=None,
            runs_needed=None,
            note=None,
        )

    if m.metric == "consistency":
        k_val = min(len(runs) for runs in vals.values())
        per_scen = lambda runs: pass_k(runs, k_val)  # noqa: E731
    else:
        per_scen = statistics.fmean

    pt = weighted_mean(vals, weights, per_scenario=per_scen)
    if pt is None:
        return MustResult(
            must=m.metric,
            status="unknown",
            point=None,
            lo=None,
            hi=None,
            runs_needed=None,
            note=None,
        )

    if z_value is not None:
        inter = boot_mean(vals, weights, seed=seed, per_scenario=per_scen)
        se = inter.se
        lo = pt - z_value * se
        hi = pt + z_value * se
    else:
        lvl = level if level is not None else 0.95
        inter = boot_mean(vals, weights, seed=seed, level=lvl, per_scenario=per_scen)
        lo = inter.lo
        hi = inter.hi

    failed_min = m.min is not None and hi < m.min
    met_min = m.min is None or lo >= m.min
    failed_max = m.max is not None and lo > m.max
    met_max = m.max is None or hi <= m.max

    if failed_min or failed_max:
        status = "failed"
    elif met_min and met_max:
        status = "met"
    else:
        status = "unknown"

    return MustResult(
        must=m.metric,
        status=status,
        point=pt,
        lo=lo,
        hi=hi,
        runs_needed=None,
        note=None,
    )


def rate_need_limit_alpha(m: MetricMust, m_count: int) -> tuple[float, float]:
    """(bad-event limit, one-sided alpha) for one rate need.

    correctness and p95 share M2's 0.05 split across the metric musts; the
    violation rate keeps its own confidence (E1 D4).
    """
    if m.metric == "correctness":
        assert m.min is not None
        return 1.0 - m.min, 0.05 / max(m_count, 1)
    if m.metric == "violation_rate":
        assert m.max is not None and m.confidence is not None
        return m.max, 1.0 - m.confidence
    assert m.metric == "latency_p95_s" and m.max is not None
    return 0.05, 0.05 / max(m_count, 1)


def bad_runs(records: list[Record], m: MetricMust) -> dict[str, list[tuple[int, int]]]:
    """scenario -> [(seed, bad)] over non-error runs; error-only scenarios keep [].

    Keeping the empty list lets the bound warn that the scenario was left out.
    """
    if m.metric == "correctness":
        def is_bad(r: Record) -> int:
            return 1 - int(r.success)
    elif m.metric == "violation_rate":
        def is_bad(r: Record) -> int:
            return int(r.violation)
    elif m.metric == "latency_p95_s":
        assert m.max is not None

        def is_bad(r: Record) -> int:
            if r.latency_s is None:
                raise ValueError(
                    "bad_runs: latency_p95_s needs latency_s on every non-error run"
                )
            return int(r.latency_s > m.max)
    else:
        raise ValueError(f"bad_runs: {m.metric} is not a rate need")

    runs: dict[str, list[tuple[int, int]]] = {}
    for r in records:
        rows = runs.setdefault(r.scenario, [])
        if r.error is None:
            rows.append((r.seed, is_bad(r)))
    return runs


def _bound_entry(b) -> dict:
    """JSON shape of one scope's bound (label says what the number is a claim about)."""
    return {
        "label": b.label,
        "lower": b.lower,
        "upper": b.upper,
        "n": b.n,
        "k": b.k,
        "factor_up": b.factor_up,
        "factor_low": b.factor_low,
    }


def judge_rate_need(
    m: MetricMust,
    records: list[Record],
    weights: dict[str, float],
    m_count: int,
) -> MustResult:
    """Judge a rate need with both exact scopes; the deciding scope sets the status.

    Point and lo/hi stay on the metric scale (correctness: 1 - bad rate).
    """
    limit, alpha = rate_need_limit_alpha(m, m_count)
    if m.metric == "latency_p95_s":
        valid = [r for r in records if r.error is None]
        if not valid or any(r.latency_s is None for r in valid):
            return MustResult(
                must=m.metric,
                status="unknown",
                point=None,
                lo=None,
                hi=None,
                scope=m.scope,
                scope_label=SCOPE_LABELS[m.scope],
                bad_limit=limit,
            )

    runs = bad_runs(records, m)
    ss = scenario_set_bound(runs, alpha, weights)
    pop = population_bound(runs, alpha, weights)
    decided = ss if m.scope == "scenario_set" else pop

    total = sum(len(rows) for rows in runs.values())
    rate = (
        sum(bad for rows in runs.values() for _, bad in rows) / total if total else None
    )
    point = None if rate is None else (1.0 - rate if m.metric == "correctness" else rate)
    if m.metric == "correctness":
        lo, hi = 1.0 - decided.upper, 1.0 - decided.lower
    else:
        lo, hi = decided.lower, decided.upper

    if decided.n > 0 and decided.upper <= limit:
        status: MustStatus = "met"
    elif decided.lower > limit:
        status = "failed"
    else:
        status = "unknown"

    # E1 D5: size the deciding scope from its observed rate so `rank` can say how
    # many more runs (or scenarios, for the population scope) would settle it.
    runs_needed: int | None = None
    if status == "unknown" and decided.n > 0 and 0.0 < limit < 1.0:
        rate = float(decided.k or 0.0) / decided.n
        if rate <= 0.0:
            runs_needed = zero_failure_n(limit, alpha)
        elif rate < limit:
            runs_needed = size_for_power(limit, rate, alpha)

    warnings: list[str] = []
    for warning in ss.warnings + pop.warnings:
        if warning not in warnings:
            warnings.append(warning)

    return MustResult(
        must=m.metric,
        status=status,
        point=point,
        lo=lo,
        hi=hi,
        runs_needed=runs_needed,
        note=None,
        scope=m.scope,
        scope_label=SCOPE_LABELS[m.scope],
        bad_limit=limit,
        bounds={"scenario_set": _bound_entry(ss), "population": _bound_entry(pop)},
        warnings=warnings,
    )


def rank(rows: list[dict], prefs: list[Prefer]) -> list[tuple[str, int]]:
    """Rank configurations lexicographically with tie groups numbered 1, 2, ..."""
    if not rows:
        return []
    if len(rows) == 1:
        return [(str(rows[0]["config_id"]), 1)]
    if not prefs:
        sorted_rows = sorted(rows, key=lambda r: str(r["config_id"]))
        return [(str(r["config_id"]), 1) for r in sorted_rows]

    p = prefs[0]
    metric = p.metric
    higher = metric in HIGHER_BETTER

    remaining = list(rows)
    group_num = 1
    result: list[tuple[str, int]] = []

    while remaining:
        known: list[dict] = []
        unknown: list[dict] = []
        for r in remaining:
            val = r.get("metrics", {}).get(metric)
            if val is not None:
                known.append(r)
            else:
                unknown.append(r)

        if known:
            if higher:
                known.sort(key=lambda r: (-float(r["metrics"][metric]), str(r["config_id"])))
            else:
                known.sort(key=lambda r: (float(r["metrics"][metric]), str(r["config_id"])))

            best_val = float(known[0]["metrics"][metric])
            tie = tie_of(p, best_val)
            group: list[dict] = []
            rest_known: list[dict] = []
            for r in known:
                val = float(r["metrics"][metric])
                if abs(val - best_val) <= tie + 1e-9:
                    group.append(r)
                else:
                    rest_known.append(r)

            remaining = rest_known + unknown
            for cid, _ in rank(group, prefs[1:]):
                result.append((cid, group_num))
            group_num += 1
        else:
            for cid, _ in rank(unknown, prefs[1:]):
                result.append((cid, group_num))
            remaining = []

    return result


UNIT: dict[str, str] = {
    "correctness": "fraction",
    "consistency": "fraction",
    "violation_rate": "fraction",
    "calls_per_run": "calls",
    "cost_per_run_usd": "USD",
    "monthly_cost_usd": "USD/month",
    "latency_mean_s": "s",
    "latency_p95_s": "s",
    "net_value_per_month": "USD/month",
}

KIND: dict[str, Literal["rate", "mean", "money", "count"]] = {
    "correctness": "rate",
    "consistency": "rate",
    "violation_rate": "rate",
    "calls_per_run": "count",
    "cost_per_run_usd": "money",
    "monthly_cost_usd": "money",
    "latency_mean_s": "mean",
    "latency_p95_s": "mean",
    "net_value_per_month": "money",
}


def metric_info() -> list[dict]:
    """Metric specifications in KNOWN_METRICS order."""
    out: list[dict] = []
    for name in KNOWN_METRICS:
        if name == "net_value_per_month":
            default_tie = 0.01
            default_tie_relative = True
        else:
            default_tie = DEFAULT_TIE.get(name, 0.0)
            default_tie_relative = False
        out.append(
            {
                "name": name,
                "direction": "higher" if name in HIGHER_BETTER else "lower",
                "unit": UNIT[name],
                "default_tie": default_tie,
                "default_tie_relative": default_tie_relative,
                "kind": KIND[name],
            }
        )
    return out
