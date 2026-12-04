"""Tests for the scenario-aware exact bounds: both scopes, weights, coverage."""

from __future__ import annotations

import math
import random

import pytest

from fault_matrix.bounds import (
    SCOPE_LABELS,
    Bound,
    _hb_formula_upper,
    cp_bounds,
    hb_lower,
    hb_upper,
    population_bound,
    scenario_set_bound,
)
from fault_matrix.stats import cp_lower, cp_upper


# ---------------------------------------------------------------------------
# independent binomial sums (direct summation, no lgamma), as in test_stats
# ---------------------------------------------------------------------------


def _cdf(k: int, n: int, p: float) -> float:
    return sum(math.comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k + 1))


def _tail(k: int, n: int, p: float) -> float:
    return sum(math.comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k, n + 1))


def _brute_upper(k: int, n: int, alpha: float, step: float = 0.01) -> float:
    """Grid scan for the cdf dropping through alpha, then bisection in the bracket."""
    lo, hi = 0.0, 1.0
    previous = _cdf(k, n, 0.0)
    p = 0.0
    while p < 1.0:
        p = min(1.0, p + step)
        current = _cdf(k, n, p)
        if previous >= alpha >= current:
            lo, hi = p - step, p
            break
        previous = current
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if _cdf(k, n, mid) <= alpha:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2.0


def _brute_lower(k: int, n: int, alpha: float, step: float = 0.01) -> float:
    """Grid scan for the upper tail rising through alpha, then bisection."""
    lo, hi = 0.0, 1.0
    previous = _tail(k, n, 0.0)
    p = 0.0
    while p < 1.0:
        p = min(1.0, p + step)
        current = _tail(k, n, p)
        if previous <= alpha <= current:
            lo, hi = p - step, p
            break
        previous = current
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if _tail(k, n, mid) < alpha:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _runs(values: dict[str, list[int]]) -> dict[str, list[tuple[int, int]]]:
    """Scenario -> [(seed, bad)] with seeds 0.. in order."""
    return {s: list(enumerate(v)) for s, v in values.items()}


# ---------------------------------------------------------------------------
# Clopper-Pearson
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n", [1, 2, 10, 28, 59, 100, 2995])
def test_cp_bounds_zero_bad_matches_closed_form(n):
    lower, upper = cp_bounds(0, n, 0.05)
    assert lower == 0.0
    assert upper == pytest.approx(1.0 - 0.05 ** (1.0 / n), abs=1e-9)


@pytest.mark.parametrize("n", [1, 2, 10, 28, 59])
def test_cp_bounds_all_bad_matches_closed_form(n):
    lower, upper = cp_bounds(n, n, 0.05)
    assert upper == 1.0
    assert lower == pytest.approx(0.05 ** (1.0 / n), abs=1e-9)


def test_cp_bounds_no_runs_is_uninformative():
    assert cp_bounds(0, 0, 0.05) == (0.0, 1.0)


@pytest.mark.parametrize("k", [-1, 6])
def test_cp_bounds_rejects_counts_outside_the_sample(k):
    with pytest.raises(ValueError):
        cp_bounds(k, 5, 0.05)


def test_cp_bounds_matches_brute_force_for_every_small_sample():
    """Every n <= 30 and every k: defining equations, brute force, monotonicity."""
    for n in range(1, 31):
        uppers, lowers = [], []
        for k in range(n + 1):
            lower, upper = cp_bounds(k, n, 0.05)
            assert 0.0 <= lower <= upper <= 1.0
            if k < n:
                assert upper == pytest.approx(_brute_upper(k, n, 0.05), abs=1e-9)
                assert abs(_cdf(k, n, upper) - 0.05) < 1e-9
            else:
                assert upper == 1.0
            if k > 0:
                assert lower == pytest.approx(_brute_lower(k, n, 0.05), abs=1e-9)
                assert abs(_tail(k, n, lower) - 0.05) < 1e-9
            else:
                assert lower == 0.0
            uppers.append(upper)
            lowers.append(lower)
        assert uppers == sorted(uppers)
        assert lowers == sorted(lowers)


def test_cp_bounds_28_clean_certifies_correctness():
    lower, upper = cp_bounds(0, 28, 0.05)
    assert lower == 0.0
    assert round(upper, 4) <= 0.1015
    assert round(1.0 - upper, 4) >= 0.8985


# ---------------------------------------------------------------------------
# Hoeffding-Bentkus
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n", [1, 10, 100])
def test_hb_upper_zero_events_matches_closed_form(n):
    assert hb_upper([0.0] * n, 0.05) == pytest.approx(1.0 - 0.05 ** (1.0 / n), abs=1e-9)


def test_hb_upper_all_zero_one_takes_the_cp_path():
    xs = [1.0] * 3 + [0.0] * 97
    assert hb_upper(xs, 0.05) == cp_bounds(3, 100, 0.05)[1]
    assert round(hb_upper(xs, 0.05), 4) == 0.0757


def test_hb_formula_three_of_hundred_is_conservative():
    """The prompt's HB number: x = 3 ones, 97 zeros through the formula itself."""
    upper = _hb_formula_upper([1.0] * 3 + [0.0] * 97, 0.05)
    assert round(upper, 4) == 0.0892
    assert upper > round(cp_bounds(3, 100, 0.05)[1], 4)


def test_hb_formula_satisfies_its_defining_equations():
    xs = [0.2, 0.0, 0.6, 0.1, 0.4, 0.0, 0.3, 0.5]
    upper = _hb_formula_upper(xs, 0.05)
    n, mu = len(xs), sum(xs) / len(xs)
    count = math.ceil(sum(xs) - 1e-9)

    def p_value(p0: float) -> float:
        a = min(mu, p0)
        h1 = 0.0 if a <= 0.0 else a * math.log(a / p0)
        if a < 1.0:
            h1 += (1.0 - a) * math.log((1.0 - a) / (1.0 - p0))
        return min(math.exp(-n * h1), math.e * _cdf(count, n, p0))

    assert upper >= mu
    assert p_value(upper) <= 0.05 + 1e-12
    assert p_value(max(mu, upper - 1e-3)) > 0.05


def test_hb_ceiling_tolerates_float_error_in_n_mu():
    """sum + 5e-10 over an integer must keep ceil(N mu) at the integer (conservative)."""
    noisy = [0.375] * 7 + [0.3750000005]
    assert _hb_formula_upper(noisy, 0.05) == pytest.approx(
        _hb_formula_upper([0.375] * 8, 0.05), abs=1e-6
    )


def test_hb_upper_never_below_the_mean():
    rng = random.Random(20261115)
    for _ in range(200):
        size = rng.randint(1, 60)
        xs = [rng.choice([0.0, 0.5, 0.25, 1.0, rng.random()]) for _ in range(size)]
        mean = sum(xs) / size
        assert hb_upper(xs, 0.05) >= mean - 1e-12
        assert hb_lower(xs, 0.05) <= mean + 1e-12


def test_hb_lower_is_the_mirror_of_upper():
    xs = [0.1, 0.0, 0.3, 0.7, 0.2]
    assert hb_lower(xs, 0.05) == pytest.approx(
        1.0 - hb_upper([1.0 - x for x in xs], 0.05), abs=1e-12
    )


# ---------------------------------------------------------------------------
# scenario_set scope
# ---------------------------------------------------------------------------


def test_scenario_set_bound_pools_the_common_run_count():
    runs = _runs({"a": [0, 1, 0], "b": [0, 0, 0], "c": [1, 0, 1]})
    bound = scenario_set_bound(runs, 0.05, None)
    expected_lower, expected_upper = cp_bounds(3, 9, 0.05)
    assert bound == Bound(
        scope="scenario_set",
        label="on your scenario set",
        lower=expected_lower,
        upper=expected_upper,
        n=9,
        k=3.0,
        factor_up=1.0,
        factor_low=1.0,
        warnings=(),
    )
    assert bound.label == SCOPE_LABELS["scenario_set"]


def test_scenario_set_bound_28_clean_runs_certify_correctness():
    runs = _runs({f"s{i:02d}": [0] for i in range(28)})
    bound = scenario_set_bound(runs, 0.05, None)
    assert bound.lower == 0.0
    assert round(bound.upper, 4) <= 0.1015
    assert round(1.0 - bound.upper, 4) >= 0.8985
    assert (bound.n, bound.k, bound.warnings) == (28, 0.0, ())


def test_scenario_set_bound_unbalanced_runs_use_the_lowest_seeds():
    runs = {
        "a": [(5, 0), (1, 1), (9, 1)],
        "b": [(2, 0), (7, 0)],
    }
    bound = scenario_set_bound(runs, 0.05, None)
    # lowest seeds of a are 1 and 5: bad = 1, 0; b contributes 0, 0.
    assert (bound.n, bound.k) == (4, 1.0)
    assert bound.warnings == ("unbalanced runs: using the common count m=2 per scenario",)


def test_scenario_set_bound_error_only_scenario_is_left_out():
    bound = scenario_set_bound({"a": [(0, 1)], "b": []}, 0.05, None)
    assert (bound.n, bound.k) == (1, 1.0)
    assert bound.warnings == ("scenario b has only error runs: left out",)


def test_scenario_set_bound_without_usable_runs_is_uninformative():
    bound = scenario_set_bound({"a": []}, 0.05, None)
    assert (bound.lower, bound.upper, bound.n) == (0.0, 1.0, 0)
    assert bound.warnings == ("scenario a has only error runs: left out",)


# ---------------------------------------------------------------------------
# population scope
# ---------------------------------------------------------------------------


def test_population_bound_fractional_shares_use_hoeffding_bentkus():
    runs = _runs({"a": [0, 1, 0, 0], "b": [0, 0, 0, 0], "c": [1, 1, 0, 0]})
    xs = [0.25, 0.0, 0.5]
    bound = population_bound(runs, 0.05, None)
    assert bound.scope == "population"
    assert bound.label == SCOPE_LABELS["population"]
    assert bound.n == 3
    assert bound.k == pytest.approx(sum(xs))
    assert bound.upper == pytest.approx(hb_upper(xs, 0.05), abs=1e-12)
    assert bound.lower == pytest.approx(hb_lower(xs, 0.05), abs=1e-12)
    assert (bound.factor_up, bound.factor_low, bound.warnings) == (1.0, 1.0, ())


def test_population_bound_all_zero_one_uses_the_cp_path():
    runs = _runs({"a": [0, 0], "b": [0, 0], "c": [0, 0], "d": [0, 0]})
    bound = population_bound(runs, 0.05, None)
    assert bound.k == 0.0
    assert bound.upper == pytest.approx(cp_bounds(0, 4, 0.05)[1], abs=1e-12)
    assert bound.upper == pytest.approx(1.0 - 0.05 ** (1.0 / 4), abs=1e-9)


def test_population_bound_zero_events_matches_closed_form():
    runs = _runs({f"s{i:02d}": [0, 0, 0] for i in range(10)})
    bound = population_bound(runs, 0.05, None)
    assert bound.upper == pytest.approx(1.0 - 0.05 ** (1.0 / 10), abs=1e-9)


def test_population_bound_error_only_scenario_is_left_out():
    bound = population_bound({"a": [(0, 1), (1, 0)], "b": []}, 0.05, None)
    assert (bound.n, bound.k) == (1, 0.5)
    assert bound.warnings == ("scenario b has only error runs: left out",)


# ---------------------------------------------------------------------------
# weights
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("builder", [scenario_set_bound, population_bound])
def test_equal_weights_give_factor_one_and_identical_numbers(builder):
    runs = _runs({"a": [0, 1, 0], "b": [1, 0, 0], "c": [0, 0, 0]})
    plain = builder(runs, 0.05, None)
    equal = builder(runs, 0.05, {"a": 2.0, "b": 2.0, "c": 2.0})
    assert (equal.factor_up, equal.factor_low) == (1.0, 1.0)
    assert equal == plain


@pytest.mark.parametrize("builder", [scenario_set_bound, population_bound])
def test_skewed_weights_scale_both_ends(builder):
    runs = _runs({"a": [0, 1, 0], "b": [1, 0, 0], "c": [0, 0, 0]})
    weights = {"a": 3.0, "b": 1.0, "c": 1.0}
    plain = builder(runs, 0.05, None)
    bound = builder(runs, 0.05, weights)
    factor_up = 3 * (3.0 / 5.0)
    factor_low = 3 * (1.0 / 5.0)
    assert (bound.factor_up, bound.factor_low) == pytest.approx((factor_up, factor_low))
    assert bound.upper == pytest.approx(min(1.0, factor_up * plain.upper), abs=1e-12)
    assert bound.lower == pytest.approx(factor_low * plain.lower, abs=1e-12)


@pytest.mark.parametrize("builder", [scenario_set_bound, population_bound])
def test_upper_never_below_the_weighted_mean(builder):
    rng = random.Random(31)
    for _ in range(50):
        size = rng.randint(1, 12)
        runs = {
            f"s{i}": [(seed, int(rng.random() < 0.3)) for seed in range(rng.randint(1, 6))]
            for i in range(size)
        }
        weights = {f"s{i}": rng.uniform(0.5, 2.0) for i in range(size)}
        bound = builder(runs, 0.05, weights)
        total = sum(weights[s] for s in runs)
        mean = sum(
            weights[s] * (sum(bad for _, bad in rows) / len(rows)) for s, rows in runs.items()
        ) / total
        assert bound.upper >= mean - 1e-12


# ---------------------------------------------------------------------------
# calibration: coverage (slow)
# ---------------------------------------------------------------------------


def _population_trials(rng: random.Random, trials: int, draw) -> int:
    misses = 0
    for _ in range(trials):
        xs = draw(rng)
        if hb_upper(xs, 0.05) < sum(xs) / len(xs):
            misses += 1
    return misses


@pytest.mark.slow
def test_coverage_population_beta_and_point_mass():
    """Acceptance 4: 3000 trials of N=100, false certification <= 5%."""
    rng = random.Random(11)
    trials = 3000
    beta_misses = _population_trials(
        rng, trials, lambda r: [r.betavariate(0.3, 1.7) for _ in range(100)]
    )
    point_misses = _population_trials(
        rng, trials, lambda r: [0.5 if r.random() < 0.03 else 0.0 for _ in range(100)]
    )
    assert beta_misses / trials <= 0.05, f"beta miss {beta_misses}/{trials}"
    assert point_misses / trials <= 0.05, f"point miss {point_misses}/{trials}"


@pytest.mark.slow
def test_coverage_scenario_set_clustered():
    """Acceptance 5: 4000 trials, 54 scenarios at 0.02 and 6 at 0.6, 5 runs each."""
    rng = random.Random(5)
    trials = 4000
    rates = [0.02] * 54 + [0.6] * 6
    true_rate = sum(rates) / len(rates)
    misses = 0
    for _ in range(trials):
        runs = {
            f"s{i}": [(seed, int(rng.random() < rate)) for seed in range(5)]
            for i, rate in enumerate(rates)
        }
        if scenario_set_bound(runs, 0.05, None).upper < true_rate:
            misses += 1
    assert true_rate == pytest.approx(0.078)
    assert misses / trials <= 0.05, f"miss {misses}/{trials}"


@pytest.mark.slow
def test_population_bound_avoids_the_run_level_trap():
    """Acceptance 6: 300 scenarios x 10 runs, 0.4% bad scenarios at 50% violation.

    True rate 0.002, limit 0.001: the population bound must certify in <= 5%,
    while run-level Clopper-Pearson certifies in > 15% (documented, not used).
    """
    rng = random.Random(7)
    trials = 3000
    population_certs = run_level_certs = 0
    for _ in range(trials):
        runs, bad_runs = {}, 0
        for i in range(300):
            rate = 0.5 if rng.random() < 0.004 else 0.0
            rows = [(seed, int(rng.random() < rate)) for seed in range(10)]
            bad_runs += sum(bad for _, bad in rows)
            runs[f"s{i}"] = rows
        if population_bound(runs, 0.05, None).upper <= 0.001:
            population_certs += 1
        if cp_upper(bad_runs, 3000, 0.95) <= 0.001:
            run_level_certs += 1
    assert population_certs / trials <= 0.05, f"population cert {population_certs}/{trials}"
    assert run_level_certs / trials > 0.15, f"run-level cert {run_level_certs}/{trials}"


@pytest.mark.slow
def test_coverage_scenario_set_with_skewed_weights():
    """Acceptance 7: skewed weights on the clustered set miss the weighted rate <= 5%."""
    rng = random.Random(9)
    trials = 4000
    rates = [0.02] * 54 + [0.6] * 6
    raw = [1.0] * 54 + [4.0] * 6
    total = sum(raw)
    weights = {f"s{i}": w / total for i, w in enumerate(raw)}
    true_rate = sum(weights[f"s{i}"] * rates[i] for i in range(60))
    misses = 0
    for _ in range(trials):
        runs = {
            f"s{i}": [(seed, int(rng.random() < rate)) for seed in range(5)]
            for i, rate in enumerate(rates)
        }
        if scenario_set_bound(runs, 0.05, weights).upper < true_rate:
            misses += 1
    assert misses / trials <= 0.05, f"miss {misses}/{trials}"
