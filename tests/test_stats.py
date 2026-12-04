"""Tests for the statistics module: bootstrap, Clopper-Pearson, quantiles."""

from __future__ import annotations

import math
import time

import pytest

from fault_matrix.demand import violation_runs_needed
from fault_matrix.stats import (
    Interval,
    boot_diff,
    boot_mean,
    boot_table,
    boot_tables,
    cp_lower,
    cp_upper,
    diff_interval,
    interval_of,
    pass_k,
    weighted_mean,
    z,
)


# ---------------------------------------------------------------------------
# weighted mean
# ---------------------------------------------------------------------------


def test_weighted_mean_ignores_empty_scenarios():
    values = {"a": [1.0, 3.0], "b": [], "c": [10.0]}
    weights = {"a": 1.0, "b": 99.0, "c": 1.0}
    assert weighted_mean(values, weights) == pytest.approx(6.0)


def test_weighted_mean_none_when_no_values():
    assert weighted_mean({"a": [], "b": []}, {"a": 1.0, "b": 1.0}) is None
    assert weighted_mean({}, {}) is None


def test_weighted_mean_uses_scenario_weights():
    values = {"a": [1.0], "b": [3.0]}
    assert weighted_mean(values, {"a": 3.0, "b": 1.0}) == pytest.approx(1.5)
    assert weighted_mean(values, {"a": 1.0, "b": 3.0}) == pytest.approx(2.5)


# ---------------------------------------------------------------------------
# Clopper-Pearson
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n", [1, 10, 100, 2995, 10000])
@pytest.mark.parametrize("c", [0.9, 0.95, 0.99])
def test_cp_upper_zero_violations_closed_form(n, c):
    expected = 1.0 - (1.0 - c) ** (1.0 / n)
    assert cp_upper(0, n, c) == pytest.approx(expected, abs=1e-9)


def _direct_cdf(p: float, k: int, n: int) -> float:
    """Binomial CDF by direct summation (no lgamma), independent of the module."""
    return sum(math.comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k + 1))


def test_cp_upper_matches_independent_method():
    """Fixed 1e-4 scan of the direct-sum CDF, then direct-sum bisection in that bracket.

    Independent of the module: direct summation instead of lgamma, and the root
    is bracketed by a scan rather than searched over [0, 1] blindly.
    """
    target = 0.05
    step = 1e-4
    lo, hi = 0.0, 1.0
    previous = _direct_cdf(0.0, 3, 100)
    for i in range(1, int(1.0 / step)):
        p = i * step
        current = _direct_cdf(p, 3, 100)
        if previous >= target >= current:
            lo, hi = p - step, p
            break
        previous = current
    for _ in range(50):
        mid = (lo + hi) / 2.0
        if _direct_cdf(mid, 3, 100) < target:
            hi = mid
        else:
            lo = mid
    expected = (lo + hi) / 2.0
    assert cp_upper(3, 100, 0.95) == pytest.approx(expected, abs=1e-9)
    assert abs(_direct_cdf(cp_upper(3, 100, 0.95), 3, 100) - target) < 1e-9


def test_cp_upper_all_violations_and_no_runs():
    assert cp_upper(10, 10, 0.95) == 1.0
    assert cp_upper(0, 0, 0.95) == 1.0


def test_cp_lower_zero_violations_is_zero():
    assert cp_lower(0, 17, 0.95) == 0.0


@pytest.mark.parametrize("k,n", [(1, 10), (3, 100), (7, 7), (0, 5)])
def test_cp_lower_is_symmetric_to_upper(k, n):
    """Small n: the direct lower bound agrees with 1 - cp_upper(n - k)."""
    assert cp_lower(k, n, 0.95) == pytest.approx(1.0 - cp_upper(n - k, n, 0.95), abs=1e-9)


def _direct_tail(p: float, k: int, n: int) -> float:
    """P(X >= k) by direct summation, independent of the module."""
    return sum(math.comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k, n + 1))


@pytest.mark.parametrize("k,n", [(1, 10), (3, 100), (7, 7), (2, 50)])
def test_cp_lower_satisfies_its_definition(k, n):
    lower = cp_lower(k, n, 0.95)
    assert abs(_direct_tail(lower, k, n) - 0.05) < 1e-9


def test_cp_lower_large_n_is_fast():
    start = time.perf_counter()
    lower = cp_lower(1, 10**6, 0.95)
    elapsed = time.perf_counter() - start
    assert elapsed < 0.05, f"cp_lower(1, 1e6) took {elapsed:.3f}s"
    assert 0.0 < lower < 1e-5


def test_runs_needed_matches_clopper_pearson():
    assert violation_runs_needed(0.001, 0.95) == 2995
    assert cp_upper(0, 2995, 0.95) <= 0.001
    assert cp_upper(0, 2994, 0.95) > 0.001


def test_z_matches_normal_quantile():
    assert z(0.975) == pytest.approx(1.959963984540054, abs=1e-12)
    assert z(0.5) == pytest.approx(0.0, abs=1e-12)


# ---------------------------------------------------------------------------
# pass^k
# ---------------------------------------------------------------------------


def test_pass_k_matches_formula():
    values = [1.0, 1.0, 0.0, 0.0]
    for k in range(0, 5):
        assert pass_k(values, k) == pytest.approx(
            math.comb(2, k) / math.comb(4, k) if k <= 4 else 0.0
        )
    assert pass_k([1.0, 1.0], 2) == 1.0


def test_pass_k_more_k_than_values_raises():
    with pytest.raises(ValueError) as excinfo:
        pass_k([1.0, 0.0], 3)
    message = str(excinfo.value)
    assert "2" in message and "3" in message


# ---------------------------------------------------------------------------
# bootstrap
# ---------------------------------------------------------------------------


def _pair(scenarios: int = 10, runs: int = 4) -> tuple[dict[str, list[float]], dict[str, list[float]]]:
    a = {f"s{i}": [1.0, 1.0, 1.0, 0.0] for i in range(scenarios)}
    b = {f"s{i}": [0.0, 0.0, 0.0, 1.0] for i in range(scenarios)}
    assert all(len(v) == runs for v in a.values())
    return a, b


def test_boot_mean_same_seed_is_identical():
    values = {"a": [1.0, 2.0, 3.0], "b": [4.0, 5.0]}
    weights = {"a": 1.0, "b": 2.0}
    first = boot_mean(values, weights, seed=11)
    second = boot_mean(values, weights, seed=11)
    assert first == second
    assert isinstance(first, Interval)


def test_boot_mean_different_seed_differs():
    values = {"a": [1.0, 2.0, 3.0], "b": [4.0, 5.0]}
    weights = {"a": 1.0, "b": 2.0}
    assert boot_mean(values, weights, seed=1) != boot_mean(values, weights, seed=2)


def test_boot_mean_point_is_weighted_mean():
    values = {"a": [1.0, 3.0], "b": [10.0]}
    weights = {"a": 1.0, "b": 3.0}
    interval = boot_mean(values, weights, seed=5)
    assert interval.point == pytest.approx(weighted_mean(values, weights))
    assert interval.level == 0.95
    assert interval.lo <= interval.point <= interval.hi
    assert interval.se > 0


def test_boot_diff_large_known_difference_excludes_zero():
    a, b = _pair()
    weights = {s: 1.0 for s in a}
    interval = boot_diff(a, b, weights, seed=3)
    assert interval.point == pytest.approx(0.5)
    assert interval.lo > 0.0


def test_boot_diff_identical_inputs_contains_zero():
    a, _ = _pair()
    weights = {s: 1.0 for s in a}
    interval = boot_diff(a, a, weights, seed=4)
    assert interval.point == 0.0
    assert interval.lo <= 0.0 <= interval.hi


def test_boot_diff_same_seed_identical_and_different_seed_differs():
    a, b = _pair()
    weights = {s: 1.0 for s in a}
    assert boot_diff(a, b, weights, seed=8) == boot_diff(a, b, weights, seed=8)
    assert boot_diff(a, b, weights, seed=8) != boot_diff(a, b, weights, seed=9)


def test_boot_diff_ignores_scenarios_only_one_side_has():
    a = {"shared": [1.0] * 4, "only_a": [100.0] * 4}
    b = {"shared": [0.0] * 4, "only_b": [-100.0] * 4}
    weights = {"shared": 1.0, "only_a": 1.0, "only_b": 1.0}
    interval = boot_diff(a, b, weights, seed=2)
    assert interval.point == pytest.approx(1.0)


def test_boot_mean_honours_weights_during_resampling():
    values = {"a": [1.0, 1.0], "b": [3.0, 3.0]}
    light_a = boot_mean(values, {"a": 1.0, "b": 3.0}, seed=6)
    heavy_a = boot_mean(values, {"a": 3.0, "b": 1.0}, seed=6)
    assert light_a.point == pytest.approx(2.5)
    assert heavy_a.point == pytest.approx(1.5)
    assert light_a.point > heavy_a.point


def test_boot_mean_supports_per_scenario_reducer():
    values = {"a": [1.0, 1.0, 0.0, 0.0], "b": [1.0, 1.0, 1.0, 1.0]}
    weights = {"a": 1.0, "b": 1.0}
    interval = boot_mean(values, weights, seed=9, per_scenario=lambda r: pass_k(r, 2))
    assert interval.point == pytest.approx((1.0 / 6.0 + 1.0) / 2.0)


def test_boot_diff_fixed_seed_matches_stored_literal():
    a, b = _pair()
    weights = {s: 1.0 for s in a}
    interval = boot_diff(a, b, weights, seed=7)
    assert (interval.point, interval.se, interval.lo, interval.hi) == (
        0.5,
        0.09627075164639197,
        0.30000000000000004,
        0.675,
    )


# ---------------------------------------------------------------------------
# shared-draw bootstrap table
# ---------------------------------------------------------------------------


def test_boot_mean_is_the_single_config_table():
    values = {"a": [1.0, 2.0, 3.0, 0.0], "b": [4.0, 5.0, 4.5, 5.0]}
    weights = {"a": 1.0, "b": 2.0}
    table = boot_table({"_": values}, weights, seed=13)
    point = weighted_mean(values, weights)
    assert interval_of(table["_"], point) == boot_mean(values, weights, seed=13)


def test_boot_table_same_seed_identical_and_different_seed_differs():
    values = {"a": [1.0, 2.0], "b": [3.0, 4.0]}
    weights = {"a": 1.0, "b": 1.0}
    first = boot_table({"x": values, "y": values}, weights, seed=21)
    assert first == boot_table({"x": values, "y": values}, weights, seed=21)
    assert first != boot_table({"x": values, "y": values}, weights, seed=22)


def test_boot_table_insertion_order_does_not_change_draws():
    a = {f"s{i}": [float(i), float(i + 1)] for i in range(6)}
    weights = {f"s{i}": 1.0 + i for i in range(6)}
    forward = boot_table({"x": a, "y": a}, weights, seed=28)
    reversed_a = dict(reversed(list(a.items())))
    backward = boot_table({"y": reversed_a, "x": reversed_a}, weights, seed=28)
    assert forward == backward


def test_boot_table_draws_runs_separately_per_config():
    """Same records under two ids: same scenarios, independent run draws."""
    values = {"a": [1.0, 3.0], "b": [2.0, 6.0]}
    weights = {"a": 1.0, "b": 1.0}
    table = boot_table({"x": values, "y": values}, weights, seed=23)
    assert table["x"] != table["y"]
    assert all(1.0 <= v <= 6.0 for v in table["x"] + table["y"])


def test_boot_table_config_with_one_scenario_uses_it_alone():
    weights = {"a": 1.0, "b": 1.0}
    table = boot_table({"only": {"a": [2.5], "b": []}, "both": {"a": [1.0], "b": [3.0]}}, weights, seed=24)
    assert table["only"] == [2.5] * len(table["only"])


def test_boot_table_falls_back_to_full_mean_for_missing_scenarios():
    weights = {"a": 1.0, "b": 1.0}
    only_a = {"a": [1.0, 3.0]}
    table = boot_table({"only": only_a, "both": {"a": [1.0], "b": [3.0]}}, weights, seed=25)
    samples = table["only"]
    # A scenario drawn twice gets two independent resampled means, so halves appear.
    assert all(v in (1.0, 1.5, 2.0, 2.5, 3.0) for v in samples)
    assert 2.0 in samples


def test_diff_interval_matches_boot_diff():
    """Same data, same ids, same seed: the cached table reproduces boot_diff exactly."""
    weights = {f"s{j}": 1.0 + j for j in range(5)}
    for i in range(20):
        a = {f"s{j}": [float(i % 3), float((i + j) % 2)] for j in range(5)}
        b = {f"s{j}": [float((i + j + 1) % 4), float(i % 2)] for j in range(5)}
        table = boot_table({"a": a, "b": b}, weights, seed=26 + i, resamples=500)
        point = weighted_mean(a, weights) - weighted_mean(b, weights)
        assert diff_interval(table["a"], table["b"], point) == boot_diff(a, b, weights, seed=26 + i, resamples=500)


@pytest.mark.slow
def test_boot_table_350_configs_under_fifteen_seconds():
    configs = {f"c{i}": {f"s{j}": [float(i % 3), float((i + j) % 2)] for j in range(5)} for i in range(350)}
    weights = {f"s{j}": 1.0 + j for j in range(5)}
    start = time.perf_counter()
    table = boot_table(configs, weights, seed=27)
    best = table["c0"]
    for i in range(1, 350):
        diff_interval(best, table[f"c{i}"], 0.0)
    elapsed = time.perf_counter() - start
    assert elapsed < 15.0, f"boot_table + 349 intervals took {elapsed:.2f}s"


# ---------------------------------------------------------------------------
# shared-draw many-metric table
# ---------------------------------------------------------------------------


def test_boot_tables_is_deterministic_and_seed_sensitive():
    values = {
        "x": {"s0": [1.0, 0.0], "s1": [1.0, 1.0]},
        "y": {"s0": [0.0, 0.0], "s1": [1.0, 0.0]},
    }
    weights = {"s0": 1.0, "s1": 2.0}
    first = boot_tables({"m": values}, weights, seed=31)
    assert first == boot_tables({"m": values}, weights, seed=31)
    assert first != boot_tables({"m": values}, weights, seed=32)
    assert set(first["m"]) == {"x", "y"}
    assert all(len(samples) == 2000 for samples in first["m"].values())


def test_boot_tables_shares_its_draws_across_metrics():
    values = {
        "x": {
            "s0": [1.0, 0.0, 1.0],
            "s1": [0.0, 1.0, 0.0],
            "s2": [1.0, 1.0, 0.0],
        }
    }
    weights = {"s0": 1.0, "s1": 2.0, "s2": 1.0}
    one = boot_tables({"m": values}, weights, seed=41)
    two = boot_tables({"m": values, "same": values}, weights, seed=41)
    assert two["m"] == one["m"]
    assert two["same"] == one["m"]


def test_boot_tables_two_run_cell_draws_each_pair_uniformly():
    """One scenario, two runs: resampled means are (0, 0.5, 0.5, 1) with equal probability."""
    table = boot_tables({"m": {"x": {"s0": [0.0, 1.0]}}}, {"s0": 1.0}, seed=43, resamples=4000)
    samples = table["m"]["x"]
    assert set(samples) == {0.0, 0.5, 1.0}
    assert samples.count(0.0) / len(samples) == pytest.approx(0.25, abs=0.03)
    assert samples.count(0.5) / len(samples) == pytest.approx(0.5, abs=0.03)


def test_boot_tables_supports_a_per_scenario_reducer():
    values = {"s0": [1.0, 1.0, 0.0, 0.0], "s1": [1.0, 1.0, 1.0, 1.0]}
    weights = {"s0": 1.0, "s1": 1.0}
    table = boot_tables(
        {"consistency": {"x": values}},
        weights,
        seed=44,
        per_scenarios={"consistency": lambda runs: pass_k(runs, 2)},
    )
    samples = table["consistency"]["x"]
    point = weighted_mean(values, weights, per_scenario=lambda runs: pass_k(runs, 2))
    interval = interval_of(samples, point)
    assert interval.lo <= point <= interval.hi
    assert 0.0 <= min(samples) and max(samples) <= 1.0


def test_boot_tables_skips_scenarios_a_config_does_not_have():
    """The scenario union comes from every config; a config's missing scenario is skipped."""
    values = {
        "x": {"s0": [1.0, 1.0]},
        "y": {"s0": [0.0, 0.0], "s1": [0.0, 0.0]},
    }
    weights = {"s0": 1.0, "s1": 1.0}
    table = boot_tables({"m": values}, weights, seed=45, resamples=500)
    assert table["m"]["x"] == [1.0] * 500
    assert table["m"]["y"] == [0.0] * 500
