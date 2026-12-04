"""Fault-Matrix M2 — decision layer.

Ranks fully measured configurations against demand musts and preferences,
determines candidates and runner-ups, builds the leaderboard with bootstrap
confidence intervals, and calculates indicative factor effects.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
import math
import statistics
from typing import Callable, Literal

from fault_matrix.demand import Demand, MetricMust
from fault_matrix.metrics import (
    KNOWN_METRICS,
    config_metrics,
    first_preference,
    is_incompatible,
    is_rate_need,
    judge_must,
    judge_rate_need,
    rank,
    rate_need_limit_alpha,
    run_values,
)
from fault_matrix.records import Record
from fault_matrix.sizing import NO_PRACTICAL_SIZE, size_for_power, zero_failure_n
from fault_matrix.stats import Values, boot_mean, boot_tables, interval_of, pass_k


@dataclass
class Decision:
    """The result of evaluating fully measured configurations against a demand."""

    outcome: Literal["RECOMMEND", "UNDECIDED", "NONE"]
    candidate: str | None
    runner_up: str | None
    leaderboard: list[dict]
    runs_needed: dict[str, int]
    reason: str | None = None
    estimates: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _wilson_interval(k: int, n: int, level: float) -> tuple[float, float]:
    """Two-sided Wilson score interval for k successes in n pooled runs."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    z = statistics.NormalDist().inv_cdf(1.0 - (1.0 - level) / 2.0)
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = p + z2 / (2.0 * n)
    half = z * math.sqrt(p * (1.0 - p) / n + z2 / (4.0 * n * n))
    return max(0.0, (centre - half) / denom), min(1.0, (centre + half) / denom)


def _must_status(m: MetricMust, lo: float, hi: float) -> str:
    """Same status rule as metrics.judge_must, applied to a widened interval."""
    if (m.min is not None and hi < m.min) or (m.max is not None and lo > m.max):
        return "failed"
    if (m.min is None or lo >= m.min) and (m.max is None or hi <= m.max):
        return "met"
    return "unknown"


def _widen_with_wilson(res, m: MetricMust, records: list[Record], level: float):
    """Never let a bootstrap interval be narrower than the Wilson score interval.

    A binomial proportion estimated from few runs (e.g. 56/56 successes) has no
    honest bootstrap lower bound; the Wilson interval is the floor (CEO option A).
    """
    valid = [r for r in records if r.error is None]
    if not valid or res.lo is None or res.hi is None:
        return res
    w_lo, w_hi = _wilson_interval(sum(r.success for r in valid), len(valid), level)
    lo = min(res.lo, w_lo)
    hi = max(res.hi, w_hi)
    return dataclasses.replace(res, lo=lo, hi=hi, status=_must_status(m, lo, hi))


def is_fully_measured(records: list[Record], race: list[str]) -> bool:
    """True if records cover every (scenario, seed) for scenario in race and seed in {0, 1}
    (error or not) AND the config is not incompatible (error share <= 20%).
    """
    if not race:
        return False
    race_set = set(race)
    relevant = [r for r in records if r.scenario in race_set and r.seed in (0, 1)]
    if not relevant:
        return False
    if is_incompatible(relevant):
        return False
    required = {(s, seed) for s in race for seed in (0, 1)}
    covered = {(r.scenario, r.seed) for r in relevant}
    return required.issubset(covered)


def decide(
    records_by_config: dict[str, list[Record]],
    configs: dict[str, dict],
    race: list[str],
    weights: dict[str, float],
    demand: Demand,
    seed: int,
    *,
    interval_metrics: set[str] | None = None,
) -> Decision:
    """Evaluate fully measured configurations, rank them, and determine recommendation outcome.

    ``interval_metrics`` limits the bootstrap intervals to that set of metrics
    (must metrics always keep their must interval); metrics left out get a
    null interval. None bootstraps every metric.
    """
    race_set = set(race)
    # Filter records to only race scenarios and seeds {0, 1}
    filtered_records: dict[str, list[Record]] = {}
    for cid, recs in records_by_config.items():
        filtered_records[cid] = [
            r for r in recs if r.scenario in race_set and r.seed in (0, 1)
        ]

    # Only configs covering every race scenario x seeds {0, 1} and error share <= 20% enter
    fully_measured_cids = [
        cid
        for cid in configs
        if cid in filtered_records and is_fully_measured(filtered_records[cid], race)
    ]

    if not fully_measured_cids:
        return Decision(
            outcome="NONE",
            candidate=None,
            runner_up=None,
            leaderboard=[],
            runs_needed={},
            reason="no configuration was fully measured",
        )

    # 1. Point metrics for all fully measured configs (error runs excluded by config_metrics)
    point_metrics: dict[str, dict[str, float | None]] = {}
    for cid in fully_measured_cids:
        point_metrics[cid] = config_metrics(filtered_records[cid], weights, demand)

    # 2. Final must evaluation at level = 1 - 0.05/m (m = number of metric musts, at least 1)
    metric_musts = [m for m in demand.must if isinstance(m, MetricMust)]
    m_count = max(len(metric_musts), 1)
    level = 1.0 - 0.05 / m_count
    prefs = demand.prefer if demand.prefer else [first_preference(demand)]

    config_must_results: dict[str, list[dict]] = {}
    config_all_met: dict[str, bool] = {}
    warnings: list[str] = []

    for cid in fully_measured_cids:
        recs = filtered_records[cid]
        must_list: list[dict] = []
        for m_spec in metric_musts:
            if is_rate_need(m_spec):
                res = judge_rate_need(m_spec, recs, weights, m_count)
            else:
                res = judge_must(m_spec, recs, weights, demand, seed=seed, level=level)
                # A correctness form that is not a rate need keeps the M2 Wilson
                # floor; the rate-need correctness bound above replaces it.
                if m_spec.metric in ("correctness", "consistency"):
                    res = _widen_with_wilson(res, m_spec, recs, level)
            for warning in res.warnings:
                if warning not in warnings:
                    warnings.append(warning)
            must_list.append(dataclasses.asdict(res))
        config_must_results[cid] = must_list
        config_all_met[cid] = all(m["status"] == "met" for m in must_list)

    # 3. Coherent intervals for the leaderboard:
    # 3a. For metrics that have a metric must, copy [lo, hi] directly from the must result.
    # Initialize every metric in KNOWN_METRICS to None for each fully measured config
    config_intervals: dict[str, dict[str, list[float] | None]] = {
        cid: {m: None for m in KNOWN_METRICS} for cid in fully_measured_cids
    }
    must_metric_names = {m.metric for m in metric_musts}
    for cid in fully_measured_cids:
        for m_res in config_must_results[cid]:
            m_name = m_res["must"]
            if m_name == "latency_p95_s":
                config_intervals[cid][m_name] = None
            elif m_res["lo"] is not None and m_res["hi"] is not None:
                config_intervals[cid][m_name] = [float(m_res["lo"]), float(m_res["hi"])]
            else:
                config_intervals[cid][m_name] = None

    # 3b. latency_p95_s is always present as an explicit key with None (null in JSON)
    for cid in fully_measured_cids:
        config_intervals[cid]["latency_p95_s"] = None

    # 3c. Other metrics: bootstrap percentile interval at the same level 1 - 0.05/m.
    # One shared draw table answers every metric (must metrics keep the must interval).
    other_metrics = [
        m for m in KNOWN_METRICS if m not in must_metric_names and m != "latency_p95_s"
    ]
    selected = other_metrics
    if interval_metrics is not None:
        wanted = set(interval_metrics)
        selected = [m for m in other_metrics if m in wanted]

    values_by_metric: dict[str, dict[str, Values]] = {}
    reducers: dict[str, Callable[[list[float]], float]] = {}
    for metric in selected:
        values_by_config = {}
        for cid in fully_measured_cids:
            vals = run_values(filtered_records[cid], metric, demand)
            if vals is not None and any(runs for runs in vals.values()):
                values_by_config[cid] = vals
        if not values_by_config:
            continue
        if metric == "consistency":
            k_val = min(
                len(runs)
                for vals in values_by_config.values()
                for runs in vals.values()
                if runs
            )
            reducers[metric] = lambda runs, _k=k_val: pass_k(runs, _k)
        values_by_metric[metric] = values_by_config

    tables: dict[str, dict[str, list[float]]] = {}
    if values_by_metric:
        tables = boot_tables(
            values_by_metric, weights, seed, per_scenarios=reducers
        )
        for metric, by_config in tables.items():
            for cid, samples in by_config.items():
                pt = point_metrics[cid].get(metric)
                if pt is not None:
                    inter = interval_of(samples, pt, level=level)
                    config_intervals[cid][metric] = [inter.lo, inter.hi]

    # 3e. Standard error on the race set for the first preference (selection note).
    # Reuses the bootstrap samples; a first preference that is itself a must metric
    # gets one bootstrap draw per config only when the full bootstrap was asked for.
    se_metric = prefs[0].metric
    se_by_config: dict[str, float | None] = {cid: None for cid in fully_measured_cids}
    for cid, samples in tables.get(se_metric, {}).items():
        se_by_config[cid] = statistics.stdev(samples)
    if se_metric not in tables and interval_metrics is None:
        for cid in fully_measured_cids:
            vals = run_values(filtered_records[cid], se_metric, demand)
            if vals is None or not any(vals.values()):
                continue
            per_scen = statistics.fmean
            if se_metric == "consistency":
                k_val = min(len(runs) for runs in vals.values() if runs)
                per_scen = lambda runs, _k=k_val: pass_k(runs, _k)  # noqa: E731
            se_by_config[cid] = boot_mean(
                vals, weights, seed=seed, level=level, per_scenario=per_scen
            ).se

    # 3d. Ensure all 9 known metrics have a key in config_intervals[cid] (None if no interval)
    for cid in fully_measured_cids:
        for m in KNOWN_METRICS:
            if m not in config_intervals[cid]:
                config_intervals[cid][m] = None

    # 4. Rank with metrics.rank over all fully measured configs
    rank_rows = [
        {"config_id": cid, "metrics": point_metrics[cid]}
        for cid in fully_measured_cids
    ]
    ranked_pairs = rank(rank_rows, prefs)

    # 5. Build leaderboard sorted by rank
    leaderboard: list[dict] = []
    for rank_idx, (cid, tie_group) in enumerate(ranked_pairs, start=1):
        row = {
            "config_id": cid,
            "options": configs[cid],
            "metrics": point_metrics[cid],
            "intervals": config_intervals[cid],
            "musts": config_must_results[cid],
            "all_met": config_all_met[cid],
            "tie_group": tie_group,
            "rank": rank_idx,
            "se": {se_metric: se_by_config[cid]},
        }
        leaderboard.append(row)

    # 6. Candidate, runner-up, outcome, runs_needed, reason, and estimates
    all_met_cids = [row["config_id"] for row in leaderboard if row["all_met"]]

    if all_met_cids:
        candidate: str | None = all_met_cids[0]
        runner_up: str | None = all_met_cids[1] if len(all_met_cids) > 1 else None
        outcome: Literal["RECOMMEND", "UNDECIDED", "NONE"] = "RECOMMEND"
        runs_needed: dict[str, int] = {}
        reason = None
        estimates: dict[str, str] = {}
    else:
        candidate = None
        runner_up = None
        all_failed = all(
            any(m["status"] == "failed" for m in row["musts"])
            for row in leaderboard
        )
        if all_failed:
            outcome = "NONE"
            runs_needed = {}
            reason = "no configuration meets the musts"
            estimates = {}
        else:
            outcome = "UNDECIDED"
            reason = None
            runs_needed = {}
            estimates = {}

            # Would-be candidates are fully measured configs with no failed must
            would_be_candidates = [
                row
                for row in leaderboard
                if not any(m["status"] == "failed" for m in row["musts"])
            ]

            n_race = len(race)
            alpha = 1.0 - level
            z_val = statistics.NormalDist().inv_cdf(1.0 - alpha / 2.0)

            for m_spec in metric_musts:
                metric_name = m_spec.metric
                rate_need = is_rate_need(m_spec)
                needed_list: list[int] = []
                cannot_tell = False
                too_big = False
                has_unknown = False
                for row in would_be_candidates:
                    cid = row["config_id"]
                    for m_res in row["musts"]:
                        if m_res["must"] != metric_name or m_res["status"] != "unknown":
                            continue
                        has_unknown = True

                        if rate_need:
                            # E1 D5: size the scope that decides, from its observed rate.
                            bound = (m_res.get("bounds") or {}).get(m_spec.scope)
                            if not bound or not bound["n"]:
                                continue  # no data for this metric
                            limit, rate_alpha = rate_need_limit_alpha(m_spec, m_count)
                            if not 0.0 < limit < 1.0:
                                cannot_tell = True
                                continue
                            rate = float(bound["k"] or 0.0) / int(bound["n"])
                            if rate <= 0.0:
                                number = zero_failure_n(limit, rate_alpha)
                            elif rate < limit:
                                number = size_for_power(limit, rate, rate_alpha)
                                if number is None:
                                    too_big = True
                                    continue
                            else:
                                cannot_tell = True
                                continue
                            m_res["runs_needed"] = number
                            needed_list.append(number)
                            continue

                        pt = m_res["point"]
                        if pt is None:
                            continue

                        if m_spec.min is not None and m_spec.max is not None:
                            threshold = (
                                m_spec.min
                                if abs(pt - m_spec.min) <= abs(pt - m_spec.max)
                                else m_spec.max
                            )
                        elif m_spec.min is not None:
                            threshold = m_spec.min
                        elif m_spec.max is not None:
                            threshold = m_spec.max
                        else:
                            continue

                        diff = abs(pt - threshold)
                        if diff < 1e-12:
                            cannot_tell = True
                            continue

                        vals = run_values(filtered_records[cid], metric_name, demand)
                        if vals is None or not any(vals.values()):
                            continue

                        if metric_name == "consistency":
                            k_val = min(len(runs) for runs in vals.values() if runs)

                            def _cons_fn(runs: list[float], _k: int = k_val) -> float:
                                return pass_k(runs, _k)

                            per_scen = _cons_fn
                        else:
                            per_scen = statistics.fmean

                        inter = boot_mean(
                            vals, weights, seed=seed, level=level, per_scenario=per_scen
                        )
                        se = inter.se
                        scen_needed = math.ceil(n_race * ((z_val * se) / diff) ** 2)
                        run_needed = scen_needed * 2
                        m_res["runs_needed"] = run_needed
                        needed_list.append(run_needed)

                if needed_list:
                    runs_needed[metric_name] = max(needed_list)
                    estimates[metric_name] = (
                        "scenarios (population)"
                        if rate_need and m_spec.scope == "population"
                        else "estimate"
                    )
                elif too_big:
                    estimates[metric_name] = NO_PRACTICAL_SIZE
                elif cannot_tell:
                    estimates[metric_name] = "cannot tell at any n"
                elif has_unknown:
                    estimates[metric_name] = f"no data for {metric_name}"

    return Decision(
        outcome=outcome,
        candidate=candidate,
        runner_up=runner_up,
        leaderboard=leaderboard,
        runs_needed=runs_needed,
        reason=reason,
        estimates=estimates,
        warnings=warnings,
    )


def factor_effects(
    records_round1: list[Record],
    configs: dict[str, dict],
    weights: dict[str, float],
    demand: Demand,
    left_out: dict[str, str] | None = None,
) -> dict:
    """Indicative factor effects from round 1 (balanced) records.

    For the first preference, computes the mean of per-config point estimates
    per option, and per factor the best-to-worst range of those option means.
    Options whose configs all have an unknown metric value are left out.
    ``left_out`` maps configuration ids to the must they failed: those
    configurations no longer vote and are listed separately.
    """
    pref = first_preference(demand)
    metric_name = pref.metric
    excluded = {cid: must for cid, must in (left_out or {}).items() if cid in configs}

    # Group round 1 records by config_id
    records_by_cfg: dict[str, list[Record]] = {}
    for r in records_round1:
        records_by_cfg.setdefault(r.config_id, []).append(r)

    # Compute point estimate of metric_name for each config
    config_pts: dict[str, float | None] = {}
    for cid in configs:
        if cid in excluded:
            continue
        recs = records_by_cfg.get(cid, [])
        pts = config_metrics(recs, weights, demand)
        config_pts[cid] = pts.get(metric_name)

    # Discover factors across configs preserving first-seen order
    factors: dict[str, dict] = {}
    seen_factors: set[str] = set()
    factor_names: list[str] = []
    for options in configs.values():
        for f in options:
            if f not in seen_factors:
                seen_factors.add(f)
                factor_names.append(f)

    for f in factor_names:
        by_option_vals: dict[str, list[float]] = {}
        for cid, options in configs.items():
            if f not in options:
                continue
            opt_str = str(options[f])
            val = config_pts.get(cid)
            if val is not None:
                by_option_vals.setdefault(opt_str, []).append(val)

        by_option_means: dict[str, float] = {}
        for opt_str, vals in by_option_vals.items():
            if vals:
                by_option_means[opt_str] = statistics.fmean(vals)

        if by_option_means:
            rng = max(by_option_means.values()) - min(by_option_means.values())
        else:
            rng = 0.0

        factors[f] = {
            "by_option": by_option_means,
            "range": float(rng),
        }

    return {
        "factors": factors,
        "metric": metric_name,
        "note": "indicative",
        "left_out": [
            {"config_id": cid, "must": must} for cid, must in sorted(excluded.items())
        ]
        or None,
    }
