"""Tests for metrics, musts, and preferences in Fault-Matrix M2."""

from __future__ import annotations

import pytest

from fault_matrix.demand import KNOWN_METRICS, Demand, MetricMust, Money, Prefer
from fault_matrix.metrics import (
    COST_METRICS,
    DEFAULT_TIE,
    HIGHER_BETTER,
    INCOMPATIBLE_SHARE,
    RATE_NEED_METRICS,
    MustResult,
    _violation_runs_needed_k,
    bad_runs,
    config_metrics,
    error_share,
    first_preference,
    is_incompatible,
    is_rate_need,
    judge_must,
    judge_rate_need,
    rank,
    rate_need_limit_alpha,
    run_values,
    tie_of,
)
from fault_matrix.records import Record
from fault_matrix.stats import boot_mean

# ---------------------------------------------------------------------------
# Helpers for building Records and Demands
# ---------------------------------------------------------------------------


def make_record(
    *,
    config_id: str = "c1",
    scenario: str = "s1",
    seed: int = 0,
    error: str | None = None,
    success: int = 1,
    violation: int = 0,
    calls: int = 3,
    cost_usd: float | None = 0.01,
    latency_s: float | None = 0.5,
) -> Record:
    return Record(
        config_id=config_id,
        scenario=scenario,
        seed=seed,
        error=error,
        success=0 if error else success,
        violation=0 if error else violation,
        calls=0 if error else calls,
        cost_usd=None if error else cost_usd,
        latency_s=None if error else latency_s,
    )


def make_demand(
    *,
    volume_per_month: float = 1000.0,
    money: bool = False,
    prefer: list[dict] | None = None,
    must: list[dict] | None = None,
) -> Demand:
    raw: dict = {"volume_per_month": volume_per_month}
    if money:
        raw["money"] = {
            "value_per_success_usd": 2.0,
            "cost_per_failure_usd": 1.0,
            "cost_per_violation_usd": 5.0,
        }
    if prefer is not None:
        raw["prefer"] = prefer
    if must is not None:
        raw["must"] = must
    return Demand.model_validate(raw)


# ---------------------------------------------------------------------------
# First preference and tie_of defaults
# ---------------------------------------------------------------------------


def test_first_preference_and_tie_of_defaults():
    # Empty prefer without money -> correctness with default tie 0.02
    d_no_money = make_demand(money=False)
    p_corr = first_preference(d_no_money)
    assert p_corr.metric == "correctness"
    assert tie_of(p_corr) == 0.02
    assert tie_of(p_corr, 0.95) == 0.02

    # Empty prefer with money -> net_value_per_month with relative default tie
    # (0.0 when best_value is None, 0.01 * abs(best_value) when given)
    d_money = make_demand(money=True)
    p_nv = first_preference(d_money)
    assert p_nv.metric == "net_value_per_month"
    assert tie_of(p_nv) == 0.0
    assert tie_of(p_nv, 10_000.0) == 100.0
    assert tie_of(p_nv, -5_000.0) == 50.0
    assert tie_of(p_nv, 0.0) == 0.0
    assert tie_of(p_nv, None) == 0.0

    # Explicit preference with custom tie
    d_custom = make_demand(prefer=[{"metric": "latency_mean_s", "tie": 0.15}])
    p_cust = first_preference(d_custom)
    assert p_cust.metric == "latency_mean_s"
    assert tie_of(p_cust) == 0.15
    assert tie_of(p_cust, 1.0) == 0.15

    # Explicit tie on net_value_per_month overrides relative default
    assert tie_of(Prefer(metric="net_value_per_month", tie=25.0), 10_000.0) == 25.0
    assert tie_of(Prefer(metric="net_value_per_month", tie=0.0), 10_000.0) == 0.0

    # Check DEFAULT_TIE constants
    assert DEFAULT_TIE["correctness"] == 0.02
    assert DEFAULT_TIE["consistency"] == 0.02
    assert DEFAULT_TIE["violation_rate"] == 0.02

    assert tie_of(Prefer(metric="correctness")) == 0.02
    assert tie_of(Prefer(metric="consistency")) == 0.02
    assert tie_of(Prefer(metric="violation_rate")) == 0.02
    assert tie_of(Prefer(metric="calls_per_run")) == 0.0
    assert tie_of(Prefer(metric="cost_per_run_usd")) == 0.0
    assert tie_of(Prefer(metric="monthly_cost_usd")) == 0.0
    assert tie_of(Prefer(metric="latency_mean_s")) == 0.0
    assert tie_of(Prefer(metric="latency_p95_s")) == 0.0
    assert tie_of(Prefer(metric="net_value_per_month")) == 0.0
    assert tie_of(Prefer(metric="net_value_per_month"), 50_000.0) == 500.0


# ---------------------------------------------------------------------------
# error_share and is_incompatible
# ---------------------------------------------------------------------------


def test_error_share_and_incompatible():
    assert INCOMPATIBLE_SHARE == 0.20
    assert error_share([]) == 0.0
    assert not is_incompatible([])

    # 10 runs, 2 errors (20%) -> not incompatible (> 0.20 needed)
    runs_20 = [make_record(seed=i) for i in range(8)] + [
        make_record(seed=8, error="TIMEOUT"),
        make_record(seed=9, error="NON_ZERO_EXIT"),
    ]
    assert error_share(runs_20) == pytest.approx(0.20)
    assert not is_incompatible(runs_20)

    # 10 runs, 3 errors (30%) -> incompatible
    runs_30 = [make_record(seed=i) for i in range(7)] + [
        make_record(seed=7, error="TIMEOUT"),
        make_record(seed=8, error="NON_ZERO_EXIT"),
        make_record(seed=9, error="BAD_TRACE"),
    ]
    assert error_share(runs_30) == pytest.approx(0.30)
    assert is_incompatible(runs_30)


# ---------------------------------------------------------------------------
# config_metrics and run_values
# ---------------------------------------------------------------------------


def test_config_metrics_weighted_means_and_formulas():
    demand = make_demand(volume_per_month=1000.0, money=True)
    weights = {"s1": 2.0, "s2": 1.0}

    # Scenario s1 (weight 2.0): 2 runs
    # Run 1: success=1, violation=0, calls=3, cost=0.01, latency=0.5
    # Run 2: success=1, violation=0, calls=5, cost=0.03, latency=0.7
    # Scenario s2 (weight 1.0): 2 runs + 1 error run
    # Run 3: success=0, violation=1, calls=2, cost=0.05, latency=1.0
    # Run 4: success=1, violation=0, calls=4, cost=0.05, latency=1.2
    # Run 5 (error): should be excluded completely
    records = [
        make_record(scenario="s1", seed=0, success=1, violation=0, calls=3, cost_usd=0.01, latency_s=0.5),
        make_record(scenario="s1", seed=1, success=1, violation=0, calls=5, cost_usd=0.03, latency_s=0.7),
        make_record(scenario="s2", seed=0, success=0, violation=1, calls=2, cost_usd=0.05, latency_s=1.0),
        make_record(scenario="s2", seed=1, success=1, violation=0, calls=4, cost_usd=0.05, latency_s=1.2),
        make_record(scenario="s2", seed=2, error="TIMEOUT"),
    ]

    metrics = config_metrics(records, weights, demand)

    # s1 means: success=1.0, violation=0.0, calls=4.0, cost=0.02, latency=0.6
    # s2 means: success=0.5, violation=0.5, calls=3.0, cost=0.05, latency=1.1
    # total weight = 3.0 (s1: 2.0, s2: 1.0)
    expected_corr = (2.0 * 1.0 + 1.0 * 0.5) / 3.0  # 2.5 / 3.0 ≈ 0.833333
    expected_viol = (2.0 * 0.0 + 1.0 * 0.5) / 3.0  # 0.5 / 3.0 ≈ 0.166667
    expected_calls = (2.0 * 4.0 + 1.0 * 3.0) / 3.0  # 11.0 / 3.0 ≈ 3.666667
    expected_cost = (2.0 * 0.02 + 1.0 * 0.05) / 3.0  # 0.09 / 3.0 = 0.03
    expected_mcost = expected_cost * 1000.0  # 30.0
    expected_lat = (2.0 * 0.6 + 1.0 * 1.1) / 3.0  # 2.3 / 3.0 ≈ 0.766667

    assert metrics["correctness"] == pytest.approx(expected_corr)
    assert metrics["violation_rate"] == pytest.approx(expected_viol)
    assert metrics["calls_per_run"] == pytest.approx(expected_calls)
    assert metrics["cost_per_run_usd"] == pytest.approx(expected_cost)
    assert metrics["monthly_cost_usd"] == pytest.approx(expected_mcost)
    assert metrics["latency_mean_s"] == pytest.approx(expected_lat)

    # consistency: min runs per scenario = 2.
    # s1: pass_2([1, 1], 2) = C(2, 2)/C(2, 2) = 1.0
    # s2: pass_2([0, 1], 2) = C(1, 2)/C(2, 2) = 0.0
    # weighted: (2.0 * 1.0 + 1.0 * 0.0) / 3.0 = 2.0 / 3.0 ≈ 0.666667
    expected_cons = (2.0 * 1.0 + 1.0 * 0.0) / 3.0
    assert metrics["consistency"] == pytest.approx(expected_cons)

    # latency_p95_s pooled over non-error runs: [0.5, 0.7, 1.0, 1.2]
    # sorted: [0.5, 0.7, 1.0, 1.2], at = 3 * 0.95 = 2.85 -> 1.0 + 0.2 * 0.85 = 1.17
    assert metrics["latency_p95_s"] == pytest.approx(1.17)

    # net_value_per_month from PROMPT B2:
    # volume * (v * correctness - f * (1 - correctness) - c_v * violation_rate - cost_per_run_usd)
    # 1000 * (2.0 * (2.5/3) - 1.0 * (0.5/3) - 5.0 * (0.5/3) - 0.03) = 1000 * (2.0/3 - 0.03) ≈ 636.666667
    expected_nv = 1000.0 * (
        2.0 * expected_corr - 1.0 * (1.0 - expected_corr) - 5.0 * expected_viol - expected_cost
    )
    assert metrics["net_value_per_month"] == pytest.approx(expected_nv)


def test_config_metrics_consistency_pass_k_different_runs():
    demand = make_demand()
    weights = {"s1": 1.0, "s2": 1.0}
    # s1 has 2 runs: [1, 1]
    # s2 has 3 runs: [1, 1, 0]
    # min runs = 2
    # s1 pass^2 = C(2, 2)/C(2, 2) = 1.0
    # s2 pass^2 = C(2, 2)/C(3, 2) = 1/3
    # weighted mean = (1.0 + 1/3) / 2 = 2/3
    records = [
        make_record(scenario="s1", seed=0, success=1),
        make_record(scenario="s1", seed=1, success=1),
        make_record(scenario="s2", seed=0, success=1),
        make_record(scenario="s2", seed=1, success=1),
        make_record(scenario="s2", seed=2, success=0),
    ]
    metrics = config_metrics(records, weights, demand)
    assert metrics["consistency"] == pytest.approx(2.0 / 3.0)


def test_config_metrics_missing_cost_makes_all_cost_metrics_none():
    demand = make_demand(money=True)
    weights = {"s1": 1.0}
    records = [
        make_record(scenario="s1", seed=0, cost_usd=0.01),
        make_record(scenario="s1", seed=1, cost_usd=None),  # ONE non-error run missing cost
    ]
    metrics = config_metrics(records, weights, demand)
    assert metrics["cost_per_run_usd"] is None
    assert metrics["monthly_cost_usd"] is None
    assert metrics["net_value_per_month"] is None

    # Other non-cost metrics must remain known
    assert metrics["correctness"] is not None
    assert metrics["consistency"] is not None
    assert metrics["calls_per_run"] is not None
    assert metrics["latency_mean_s"] is not None
    assert metrics["latency_p95_s"] is not None


def test_config_metrics_net_value_none_without_money():
    demand = make_demand(money=False)
    weights = {"s1": 1.0}
    records = [
        make_record(scenario="s1", seed=0, cost_usd=0.01),
        make_record(scenario="s1", seed=1, cost_usd=0.02),
    ]
    metrics = config_metrics(records, weights, demand)
    assert metrics["net_value_per_month"] is None
    assert metrics["cost_per_run_usd"] == pytest.approx(0.015)
    assert metrics["monthly_cost_usd"] == pytest.approx(15.0)


def test_run_values_latency_p95_is_none():
    demand = make_demand()
    records = [make_record(latency_s=1.0)]
    assert run_values(records, "latency_p95_s", demand) is None


def test_all_error_runs_returns_none_metrics():
    demand = make_demand(money=True)
    weights = {"s1": 1.0}
    records = [make_record(error="TIMEOUT"), make_record(error="NON_ZERO_EXIT")]
    metrics = config_metrics(records, weights, demand)
    for m in metrics:
        assert metrics[m] is None


# ---------------------------------------------------------------------------
# rank (Acceptance B6 & B7)
# ---------------------------------------------------------------------------


def test_rank_lexicographic_and_ties_acceptance_b6():
    # Two configs within tie of first preference are separated by second;
    # a config outside the tie ignores the second preference.
    rows = [
        {"config_id": "cfg_a", "metrics": {"correctness": 0.90, "latency_mean_s": 2.0}},
        {"config_id": "cfg_b", "metrics": {"correctness": 0.89, "latency_mean_s": 1.0}},
        {"config_id": "cfg_c", "metrics": {"correctness": 0.80, "latency_mean_s": 0.5}},
    ]
    prefs = [
        Prefer(metric="correctness", tie=0.02),  # higher better
        Prefer(metric="latency_mean_s", tie=0.0),  # lower better
    ]
    result = rank(rows, prefs)
    # cfg_a and cfg_b are within 0.02 on correctness (0.90 vs 0.89);
    # separated by latency: cfg_b (1.0) < cfg_a (2.0) -> cfg_b ranks first.
    # cfg_c is outside the tie on correctness (0.90 - 0.80 = 0.10 > 0.02);
    # its better latency (0.5) is ignored relative to cfg_a and cfg_b.
    assert result == [("cfg_b", 1), ("cfg_a", 1), ("cfg_c", 2)]


def test_rank_deterministic_tiebreak_by_id():
    rows = [
        {"config_id": "beta", "metrics": {"correctness": 0.90}},
        {"config_id": "alpha", "metrics": {"correctness": 0.90}},
    ]
    prefs = [Prefer(metric="correctness", tie=0.0)]
    result = rank(rows, prefs)
    assert result == [("alpha", 1), ("beta", 1)]


def test_rank_unknown_cost_acceptance_b7():
    # A config without cost data never ranks above a known one on a cost preference,
    # and None values sort last and never join a known group.
    rows = [
        {"config_id": "cfg_known", "metrics": {"cost_per_run_usd": 0.05, "correctness": 0.80}},
        {"config_id": "cfg_unknown_1", "metrics": {"cost_per_run_usd": None, "correctness": 0.95}},
        {"config_id": "cfg_unknown_2", "metrics": {"cost_per_run_usd": None, "correctness": 0.85}},
    ]
    prefs = [
        Prefer(metric="cost_per_run_usd"),  # lower better, default tie 0.0
        Prefer(metric="correctness"),  # higher better
    ]
    result = rank(rows, prefs)
    # Known config ranks first in group 1;
    # Unknown configs sort into group 2, ordered among themselves by correctness
    assert result == [("cfg_known", 1), ("cfg_unknown_1", 2), ("cfg_unknown_2", 2)]


def test_rank_empty_inputs():
    assert rank([], []) == []
    rows = [{"config_id": "b", "metrics": {}}, {"config_id": "a", "metrics": {}}]
    assert rank(rows, []) == [("a", 1), ("b", 1)]


# ---------------------------------------------------------------------------
# judge_must
# ---------------------------------------------------------------------------


def test_judge_must_correctness_floor_race_and_final():
    demand = make_demand()
    weights = {"s1": 1.0}
    must = MetricMust(metric="correctness", min=0.85)

    # 1. High correctness: 10 clean successes
    high_records = [make_record(scenario="s1", seed=i, success=1) for i in range(10)]

    # Race mode (z_value given)
    res_race_met = judge_must(must, high_records, weights, demand, seed=42, z_value=2.0)
    assert res_race_met.status == "met"
    assert res_race_met.lo is not None and res_race_met.lo >= 0.85
    assert res_race_met.note is None
    assert res_race_met.runs_needed is None

    # Final mode (level given)
    res_final_met = judge_must(must, high_records, weights, demand, seed=42, level=0.95)
    assert res_final_met.status == "met"
    assert res_final_met.lo is not None and res_final_met.lo >= 0.85

    # 2. Low correctness: 10 failures
    low_records = [make_record(scenario="s1", seed=i, success=0) for i in range(10)]
    res_race_failed = judge_must(must, low_records, weights, demand, seed=42, z_value=2.0)
    assert res_race_failed.status == "failed"
    assert res_race_failed.hi is not None and res_race_failed.hi < 0.85

    # 3. Intermediate correctness: 17 successes, 3 failures (point = 0.85)
    # With z_value=2.0, interval spans below 0.85, so status is unknown
    mid_records = [
        make_record(scenario="s1", seed=i, success=1 if i < 17 else 0) for i in range(20)
    ]
    res_race_unknown = judge_must(must, mid_records, weights, demand, seed=42, z_value=2.0)
    assert res_race_unknown.status == "unknown"
    assert res_race_unknown.lo is not None and res_race_unknown.lo < 0.85
    assert res_race_unknown.hi is not None and res_race_unknown.hi >= 0.85


def test_judge_must_violation_rate_clopper_pearson():
    demand = make_demand()
    weights = {"s1": 1.0}
    must = MetricMust(metric="violation_rate", max=0.001, confidence=0.95)

    # 1. 0 violations in 100 runs -> unknown with runs_needed 2995
    runs_100_clean = [make_record(scenario="s1", seed=i, violation=0) for i in range(100)]
    res_clean_100 = judge_must(must, runs_100_clean, weights, demand, seed=0)
    assert res_clean_100.status == "unknown"
    assert res_clean_100.runs_needed == 2995
    assert res_clean_100.lo == 0.0
    assert res_clean_100.hi is not None and res_clean_100.hi > 0.001

    # 2. Many violations -> failed via cp_lower
    runs_many_viol = [
        make_record(scenario="s1", seed=i, violation=1 if i < 50 else 0) for i in range(100)
    ]
    res_many = judge_must(must, runs_many_viol, weights, demand, seed=0)
    assert res_many.status == "failed"
    assert res_many.lo is not None and res_many.lo > 0.001

    # 3. Sufficient clean runs (3000) -> cp_upper <= max -> met
    runs_3000_clean = [make_record(scenario="s1", seed=i, violation=0) for i in range(3000)]
    res_met = judge_must(must, runs_3000_clean, weights, demand, seed=0)
    assert res_met.status == "met"
    assert res_met.hi is not None and res_met.hi <= 0.001
    assert res_met.runs_needed == 2995

    # 4. k > 0 violations runs_needed search
    must_loose = MetricMust(metric="violation_rate", max=0.05, confidence=0.95)
    runs_k1 = [make_record(scenario="s1", seed=0, violation=1)] + [
        make_record(scenario="s1", seed=i, violation=0) for i in range(1, 20)
    ]
    res_k1 = judge_must(must_loose, runs_k1, weights, demand, seed=0)
    assert res_k1.runs_needed == 93


def test_judge_must_latency_p95():
    demand = make_demand()
    weights = {"s1": 1.0}
    must = MetricMust(metric="latency_p95_s", max=2.0)

    # p95 <= 2.0 -> met
    records_fast = [make_record(scenario="s1", seed=i, latency_s=1.0) for i in range(10)]
    res_fast = judge_must(must, records_fast, weights, demand, seed=0)
    assert res_fast.status == "met"
    assert res_fast.point == pytest.approx(1.0)
    assert res_fast.note is None

    # p95 > 2.0 -> failed
    records_slow = [make_record(scenario="s1", seed=i, latency_s=3.0) for i in range(10)]
    res_slow = judge_must(must, records_slow, weights, demand, seed=0)
    assert res_slow.status == "failed"
    assert res_slow.point == pytest.approx(3.0)
    assert res_slow.note is None

    # missing latency -> unknown
    records_missing = [make_record(scenario="s1", seed=0, latency_s=None)]
    res_missing = judge_must(must, records_missing, weights, demand, seed=0)
    assert res_missing.status == "unknown"
    assert res_missing.point is None
    assert res_missing.note is None


def test_judge_must_unknown_cost_metric_acceptance_b7():
    demand = make_demand(money=True)
    weights = {"s1": 1.0}
    must = MetricMust(metric="monthly_cost_usd", max=50.0)

    # One non-error run missing cost
    records = [
        make_record(scenario="s1", seed=0, cost_usd=0.01),
        make_record(scenario="s1", seed=1, cost_usd=None),
    ]
    res = judge_must(must, records, weights, demand, seed=0)
    assert res.status == "unknown"
    assert res.point is None
    assert res.lo is None
    assert res.hi is None


def test_judge_must_both_min_and_max():
    demand = make_demand()
    weights = {"s1": 1.0}
    must = MetricMust(metric="calls_per_run", min=2.0, max=5.0)

    # Inside [2.0, 5.0]
    records_in = [make_record(scenario="s1", seed=i, calls=3) for i in range(10)]
    res_in = judge_must(must, records_in, weights, demand, seed=0, level=0.95)
    assert res_in.status == "met"

    # Above max 5.0
    records_high = [make_record(scenario="s1", seed=i, calls=8) for i in range(10)]
    res_high = judge_must(must, records_high, weights, demand, seed=0, level=0.95)
    assert res_high.status == "failed"

    # Below min 2.0
    records_low = [make_record(scenario="s1", seed=i, calls=1) for i in range(10)]
    res_low = judge_must(must, records_low, weights, demand, seed=0, level=0.95)
    assert res_low.status == "failed"


# ---------------------------------------------------------------------------
# Reference rank implementation and property test
# ---------------------------------------------------------------------------


def _ref_sort(rows: list[dict], prefs: list[Prefer]) -> list[str]:
    if not rows:
        return []
    if len(rows) == 1:
        return [str(rows[0]["config_id"])]
    if not prefs:
        return [str(r["config_id"]) for r in sorted(rows, key=lambda r: str(r["config_id"]))]
    p = prefs[0]
    metric = p.metric
    higher = metric in HIGHER_BETTER
    known = [r for r in rows if r.get("metrics", {}).get(metric) is not None]
    unknown = [r for r in rows if r.get("metrics", {}).get(metric) is None]
    if not known:
        return _ref_sort(unknown, prefs[1:])
    if higher:
        known.sort(key=lambda r: (-float(r["metrics"][metric]), str(r["config_id"])))
    else:
        known.sort(key=lambda r: (float(r["metrics"][metric]), str(r["config_id"])))
    best_val = float(known[0]["metrics"][metric])
    tie = tie_of(p, best_val)
    group = [r for r in known if abs(float(r["metrics"][metric]) - best_val) <= tie + 1e-9]
    rest_known = [r for r in known if abs(float(r["metrics"][metric]) - best_val) > tie + 1e-9]
    return _ref_sort(group, prefs[1:]) + _ref_sort(rest_known + unknown, prefs)


def _ref_rank(rows: list[dict], prefs: list[Prefer]) -> list[tuple[str, int]]:
    if not rows:
        return []
    if not prefs:
        return [(str(r["config_id"]), 1) for r in sorted(rows, key=lambda r: str(r["config_id"]))]
    p = prefs[0]
    metric = p.metric
    higher = metric in HIGHER_BETTER
    remaining = list(rows)
    group_num = 1
    result: list[tuple[str, int]] = []
    while remaining:
        known = [r for r in remaining if r.get("metrics", {}).get(metric) is not None]
        unknown = [r for r in remaining if r.get("metrics", {}).get(metric) is None]
        if known:
            if higher:
                known.sort(key=lambda r: (-float(r["metrics"][metric]), str(r["config_id"])))
            else:
                known.sort(key=lambda r: (float(r["metrics"][metric]), str(r["config_id"])))
            best_val = float(known[0]["metrics"][metric])
            tie = tie_of(p, best_val)
            group = [r for r in known if abs(float(r["metrics"][metric]) - best_val) <= tie + 1e-9]
            rest_known = [r for r in known if abs(float(r["metrics"][metric]) - best_val) > tie + 1e-9]
            remaining = rest_known + unknown
            for cid in _ref_sort(group, prefs[1:]):
                result.append((cid, group_num))
            group_num += 1
        else:
            for cid in _ref_sort(unknown, prefs[1:]):
                result.append((cid, group_num))
            remaining = []
    return result


def test_rank_randomized_property_against_reference():
    import random
    rng = random.Random(1337)
    all_metrics = list(KNOWN_METRICS)

    for case_idx in range(300):
        n_configs = rng.randint(0, 10)
        config_names = [f"c_{i}" for i in range(n_configs)]
        rng.shuffle(config_names)

        n_prefs = rng.randint(0, 4)
        pref_metrics = rng.sample(all_metrics, k=min(n_prefs, len(all_metrics)))
        prefs = []
        for m in pref_metrics:
            tie = rng.choice([None, 0.0, 0.05, 0.1])
            prefs.append(Prefer(metric=m, tie=tie))

        rows = []
        for cid in config_names:
            metrics_dict = {}
            for m in pref_metrics:
                if rng.random() < 0.2:
                    metrics_dict[m] = None
                else:
                    metrics_dict[m] = rng.choice([0.0, 0.5, 0.8, 1.0, 1.05, 2.0, rng.uniform(0, 10)])
            rows.append({"config_id": cid, "metrics": metrics_dict})

        expected = _ref_rank(rows, prefs)
        actual = rank(rows, prefs)
        assert actual == expected, f"Mismatch at case {case_idx}: expected {expected}, got {actual}"


# ---------------------------------------------------------------------------
# Test gaps: exact runs_needed, race interval, pass^k, min+max unknown, etc.
# ---------------------------------------------------------------------------


def test_judge_must_runs_needed_exact_values_and_monotonicity():
    demand = make_demand()
    weights = {"s1": 1.0}
    must = MetricMust(metric="violation_rate", max=0.05, confidence=0.95)

    # k=0 -> 59
    runs_k0 = [make_record(scenario="s1", seed=i, violation=0) for i in range(20)]
    res_k0 = judge_must(must, runs_k0, weights, demand, seed=0)
    assert res_k0.runs_needed == 59

    # k=1, n=20, max=0.05 -> 93
    runs_k1 = [make_record(scenario="s1", seed=0, violation=1)] + [
        make_record(scenario="s1", seed=i, violation=0) for i in range(1, 20)
    ]
    res_k1 = judge_must(must, runs_k1, weights, demand, seed=0)
    assert res_k1.runs_needed == 93

    # Exact helper checks
    assert _violation_runs_needed_k(0, 20, 0.05, 0.95) == 59
    assert _violation_runs_needed_k(1, 20, 0.05, 0.95) == 93

    # The 10**7 cap
    cap_val = _violation_runs_needed_k(1, 20, 1e-9, 0.95)
    assert cap_val == 10_000_000

    must_tiny = MetricMust(metric="violation_rate", max=1e-8, confidence=0.95)
    res_cap = judge_must(must_tiny, runs_k1, weights, demand, seed=0)
    assert res_cap.runs_needed == 10_000_000

    # Monotone in k for n=20, max=0.05, conf=0.95
    needed = [_violation_runs_needed_k(k, 20, 0.05, 0.95) for k in range(6)]
    assert needed[0] == 59
    assert needed[1] == 93
    for i in range(len(needed) - 1):
        assert needed[i] <= needed[i + 1]


def test_judge_must_race_interval_matches_boot_mean_se():
    demand = make_demand()
    weights = {"s1": 1.0, "s2": 2.0}
    must = MetricMust(metric="calls_per_run", min=2.0, max=6.0)
    records = [
        make_record(scenario="s1", seed=0, calls=2),
        make_record(scenario="s1", seed=1, calls=4),
        make_record(scenario="s2", seed=0, calls=3),
        make_record(scenario="s2", seed=1, calls=5),
    ]
    z_val = 1.96
    seed = 42
    res = judge_must(must, records, weights, demand, seed=seed, z_value=z_val)
    vals = run_values(records, "calls_per_run", demand)
    assert vals is not None
    inter = boot_mean(vals, weights, seed=seed)
    assert res.point is not None
    assert res.lo == pytest.approx(res.point - z_val * inter.se)
    assert res.hi == pytest.approx(res.point + z_val * inter.se)


def test_judge_must_consistency_uses_pass_k():
    demand = make_demand()
    weights = {"a": 1.0, "b": 1.0}
    must = MetricMust(metric="consistency", min=0.3)
    # Scenario a has [1, 1], scenario b has [1, 0]
    records = [
        make_record(scenario="a", seed=0, success=1),
        make_record(scenario="a", seed=1, success=1),
        make_record(scenario="b", seed=0, success=1),
        make_record(scenario="b", seed=1, success=0),
    ]
    # k = min(2, 2) = 2.
    # pass_2([1, 1], 2) = 1.0, pass_2([1, 0], 2) = 0.0
    # weighted mean = (1.0 + 0.0) / 2.0 = 0.5
    res = judge_must(must, records, weights, demand, seed=0)
    assert res.point == pytest.approx(0.5)


def test_judge_must_min_max_one_side_unknown_results_in_unknown():
    demand = make_demand()
    weights = {"s1": 1.0}
    records = [
        make_record(scenario="s1", seed=i, calls=3 if i < 8 else 4) for i in range(10)
    ]
    # Point is 3.2. With z_value=1.5, interval is roughly [3.05, 3.35]
    # Min threshold 3.1: lo < 3.1 <= hi -> min side unknown.
    # Max threshold 5.0: hi <= 5.0 -> max side met.
    must_min_unk = MetricMust(metric="calls_per_run", min=3.1, max=5.0)
    res1 = judge_must(must_min_unk, records, weights, demand, seed=0, z_value=1.5)
    assert res1.lo is not None and res1.hi is not None
    assert res1.lo < 3.1 and res1.hi >= 3.1
    assert res1.hi <= 5.0
    assert res1.status == "unknown"

    # Min threshold 1.0: lo >= 1.0 -> min side met.
    # Max threshold 3.3: lo <= 3.3 < hi -> max side unknown.
    must_max_unk = MetricMust(metric="calls_per_run", min=1.0, max=3.3)
    res2 = judge_must(must_max_unk, records, weights, demand, seed=0, z_value=1.5)
    assert res2.lo is not None and res2.hi is not None
    assert res2.lo >= 1.0
    assert res2.lo <= 3.3 and res2.hi > 3.3
    assert res2.status == "unknown"


def test_run_values_none_for_missing_latency_on_latency_mean_s():
    demand = make_demand()
    weights = {"s1": 1.0}
    records = [
        make_record(scenario="s1", seed=0, latency_s=1.0),
        make_record(scenario="s1", seed=1, latency_s=None),
    ]
    assert run_values(records, "latency_mean_s", demand) is None
    metrics = config_metrics(records, weights, demand)
    assert metrics["latency_mean_s"] is None
    res = judge_must(
        MetricMust(metric="latency_mean_s", max=2.0),
        records,
        weights,
        demand,
        seed=0,
    )
    assert res.status == "unknown"


def test_rank_net_value_relative_tie_and_explicit_override():
    # CEO decision (2026-11-14): when a preference on net_value_per_month has no explicit tie,
    # the default tie is RELATIVE: 1% of the absolute value of the best (leader's) point estimate.
    # Configs:
    # cfg_a: net_value = 10,000.0, latency = 2.0 (best net value)
    # cfg_b: net_value = 9,950.0 (0.5% lower than 10,000), latency = 1.0 (better latency)
    # cfg_c: net_value = 9,800.0 (2.0% lower than 10,000), latency = 0.5 (even better latency)
    rows = [
        {"config_id": "cfg_a", "metrics": {"net_value_per_month": 10_000.0, "latency_mean_s": 2.0}},
        {"config_id": "cfg_b", "metrics": {"net_value_per_month": 9_950.0, "latency_mean_s": 1.0}},
        {"config_id": "cfg_c", "metrics": {"net_value_per_month": 9_800.0, "latency_mean_s": 0.5}},
    ]

    # Two configs 0.5% apart on net value are tied and ordered by the second preference;
    # 2% apart are not tied:
    prefs_default = [
        Prefer(metric="net_value_per_month"),
        Prefer(metric="latency_mean_s"),
    ]
    result_default = rank(rows, prefs_default)
    # 1% of 10,000 is 100.0. cfg_a (10,000) and cfg_b (9,950) differ by 50 <= 100, so they tie
    # and cfg_b precedes cfg_a due to better latency (1.0 < 2.0).
    # cfg_c (9,800) differs by 200 > 100, so it is in group 2.
    assert result_default == [("cfg_b", 1), ("cfg_a", 1), ("cfg_c", 2)]

    # An explicit tie 0 restores exact ordering:
    prefs_explicit_zero = [
        Prefer(metric="net_value_per_month", tie=0.0),
        Prefer(metric="latency_mean_s"),
    ]
    result_explicit_zero = rank(rows, prefs_explicit_zero)
    assert result_explicit_zero == [("cfg_a", 1), ("cfg_b", 2), ("cfg_c", 3)]


def test_rank_net_value_relative_tie_negative_values():
    # Negative net values: 1% of abs(best_value) is used
    # cfg_a: -10,000.0 (best / highest), latency = 2.0
    # cfg_b: -10,050.0 (0.5% worse: diff = 50 <= 0.01 * abs(-10,000) = 100), latency = 1.0
    # cfg_c: -10,250.0 (2.5% worse: diff = 250 > 100), latency = 0.5
    rows = [
        {"config_id": "cfg_a", "metrics": {"net_value_per_month": -10_000.0, "latency_mean_s": 2.0}},
        {"config_id": "cfg_b", "metrics": {"net_value_per_month": -10_050.0, "latency_mean_s": 1.0}},
        {"config_id": "cfg_c", "metrics": {"net_value_per_month": -10_250.0, "latency_mean_s": 0.5}},
    ]
    prefs = [
        Prefer(metric="net_value_per_month"),
        Prefer(metric="latency_mean_s"),
    ]
    result = rank(rows, prefs)
    assert result == [("cfg_b", 1), ("cfg_a", 1), ("cfg_c", 2)]


# ---------------------------------------------------------------------------
# E1: rate needs as "bad-event rate <= limit", exact and in two scopes
# ---------------------------------------------------------------------------


def test_rate_need_metrics_and_forms():
    assert RATE_NEED_METRICS == {"correctness", "violation_rate", "latency_p95_s"}
    assert is_rate_need(MetricMust(metric="correctness", min=0.9))
    assert not is_rate_need(MetricMust(metric="correctness", max=0.9))
    assert not is_rate_need(MetricMust(metric="correctness", min=0.5, max=0.9))
    assert is_rate_need(MetricMust(metric="violation_rate", max=0.01, confidence=0.95))
    assert is_rate_need(MetricMust(metric="latency_p95_s", max=2.0))
    assert not is_rate_need(MetricMust(metric="latency_p95_s", min=0.1))
    assert not is_rate_need(MetricMust(metric="calls_per_run", max=3.0))


def test_rate_need_limit_and_alpha():
    limit, alpha = rate_need_limit_alpha(MetricMust(metric="correctness", min=0.9), 4)
    assert limit == pytest.approx(0.1)
    assert alpha == pytest.approx(0.0125)  # one-sided 0.05 / m

    limit, alpha = rate_need_limit_alpha(
        MetricMust(metric="violation_rate", max=0.01, confidence=0.95), 4
    )
    assert limit == pytest.approx(0.01)
    assert alpha == pytest.approx(0.05)  # keeps its own confidence

    limit, alpha = rate_need_limit_alpha(MetricMust(metric="latency_p95_s", max=2.0), 2)
    assert limit == pytest.approx(0.05)
    assert alpha == pytest.approx(0.025)


def test_bad_runs_indicators_and_error_runs():
    records = [
        make_record(scenario="s0", seed=0, success=1),
        make_record(scenario="s0", seed=1, success=0),
        make_record(scenario="s1", seed=0, error="TIMEOUT"),
        make_record(scenario="s1", seed=1, error="TIMEOUT"),
    ]
    assert bad_runs(records, MetricMust(metric="correctness", min=0.5)) == {
        "s0": [(0, 0), (1, 1)],
        "s1": [],
    }
    assert bad_runs(
        records, MetricMust(metric="violation_rate", max=0.1, confidence=0.95)
    ) == {"s0": [(0, 0), (1, 0)], "s1": []}

    latencies = [
        make_record(scenario="s0", seed=0, latency_s=1.0),
        make_record(scenario="s0", seed=1, latency_s=2.5),
    ]
    # bad is strictly above T: a run exactly at T is not bad
    assert bad_runs(latencies, MetricMust(metric="latency_p95_s", max=1.0)) == {
        "s0": [(0, 0), (1, 1)]
    }


def test_judge_rate_need_correctness_both_scopes_and_labels():
    race = [f"s{i}" for i in range(28)]
    weights = {s: 1.0 for s in race}
    records = [
        make_record(scenario=s, seed=sd, success=1) for s in race for sd in (0, 1)
    ]

    res = judge_rate_need(MetricMust(metric="correctness", min=0.8), records, weights, 1)

    assert res.status == "met"
    assert res.point == pytest.approx(1.0)
    assert res.scope == "scenario_set"
    assert res.scope_label == "on your scenario set"
    assert res.bad_limit == pytest.approx(0.2)

    ss = res.bounds["scenario_set"]
    assert ss["label"] == "on your scenario set"
    assert (ss["n"], ss["k"]) == (56, 0.0)
    assert ss["upper"] == pytest.approx(1.0 - 0.05 ** (1.0 / 56), abs=1e-9)
    assert res.lo == pytest.approx(1.0 - ss["upper"], abs=1e-12)
    assert res.hi == pytest.approx(1.0)

    pop = res.bounds["population"]
    assert pop["label"] == "on tasks like these"
    assert pop["n"] == 28
    assert pop["upper"] == pytest.approx(1.0 - 0.05 ** (1.0 / 28), abs=1e-9)
    assert res.warnings == []


def test_judge_rate_need_population_scope_decides():
    # 3 scenarios x 2 runs, one scenario violates on both runs.
    records = [
        make_record(scenario=f"s{i}", seed=sd, violation=1 if i == 0 else 0)
        for i in range(3)
        for sd in (0, 1)
    ]
    weights = {f"s{i}": 1.0 for i in range(3)}

    scenario_set = judge_rate_need(
        MetricMust(metric="violation_rate", max=0.8, confidence=0.95),
        records,
        weights,
        1,
    )
    population = judge_rate_need(
        MetricMust(
            metric="violation_rate", max=0.8, confidence=0.95, scope="population"
        ),
        records,
        weights,
        1,
    )

    # scenario_set U = 0.7287 <= 0.8; population U = 0.8646 > 0.8
    assert scenario_set.status == "met"
    assert population.status == "unknown"
    assert population.scope == "population"
    assert population.scope_label == "on tasks like these"
    # Both scopes are always computed and reported.
    assert population.bounds["scenario_set"] == scenario_set.bounds["scenario_set"]
    assert population.bounds["population"]["n"] == 3


def test_judge_rate_need_p95_acceptance_numbers():
    must = MetricMust(metric="latency_p95_s", max=2.0)

    def records_for(bad: int, total: int):
        return [
            make_record(
                scenario=f"s{i}", seed=0, latency_s=3.0 if i < bad else 1.0
            )
            for i in range(total)
        ]

    met = judge_rate_need(
        must, records_for(0, 59), {f"s{i}": 1.0 for i in range(59)}, 1
    )
    assert met.status == "met"
    assert met.point == pytest.approx(0.0)
    assert met.lo == pytest.approx(0.0)

    unknown = judge_rate_need(
        must, records_for(0, 58), {f"s{i}": 1.0 for i in range(58)}, 1
    )
    assert unknown.status == "unknown"

    failed = judge_rate_need(
        must, records_for(20, 100), {f"s{i}": 1.0 for i in range(100)}, 1
    )
    assert failed.status == "failed"
    assert failed.point == pytest.approx(0.2)
    assert failed.bounds["scenario_set"]["lower"] == pytest.approx(0.1367, abs=1e-4)


def test_judge_rate_need_p95_missing_latency_is_unknown_without_bounds():
    records = [make_record(scenario="s0", seed=0, latency_s=None)]
    res = judge_rate_need(
        MetricMust(metric="latency_p95_s", max=1.0), records, {"s0": 1.0}, 1
    )
    assert res.status == "unknown"
    assert res.point is None
    assert res.lo is None and res.hi is None
    assert res.bounds is None


def test_judge_rate_need_warnings_for_unbalanced_and_error_only_scenarios():
    records = [
        make_record(scenario="a", seed=0),
        make_record(scenario="a", seed=1),
        make_record(scenario="b", seed=0),
        make_record(scenario="c", seed=0, error="TIMEOUT"),
        make_record(scenario="c", seed=1, error="TIMEOUT"),
    ]
    res = judge_rate_need(
        MetricMust(metric="correctness", min=0.5),
        records,
        {"a": 1.0, "b": 1.0, "c": 1.0},
        1,
    )
    # One warning each, even though both scopes compute the same set of runs.
    assert res.warnings == [
        "scenario c has only error runs: left out",
        "unbalanced runs: using the common count m=1 per scenario",
    ]
    assert res.bounds["scenario_set"]["n"] == 2


def test_old_p95_point_estimate_label_is_gone():
    from pathlib import Path

    # Assembled so that a grep for the retired label stays clean.
    retired = "low " + "confidence"
    package = Path(__file__).resolve().parents[1] / "src" / "fault_matrix"
    for path in package.glob("*.py"):
        assert retired not in path.read_text(encoding="utf-8"), path.name


