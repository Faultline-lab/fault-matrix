"""Tests for the sizing module: sample sizing, critical k, power, and bounds."""

from __future__ import annotations

import math
import time

import pytest

from fault_matrix.sizing import (
    MAX_SIZE,
    NO_PRACTICAL_SIZE,
    best_possible,
    critical_k,
    power,
    size_for_power,
    zero_failure_n,
)
from fault_matrix.stats import _binomial_cdf


# ---------------------------------------------------------------------------
# zero_failure_n
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "limit,expected",
    [
        (0.15, 19),
        (0.05, 59),
        (0.001, 2995),
    ],
)
def test_zero_failure_n_contract_numbers(limit: float, expected: int):
    """Exact values required by Acceptance 11 at alpha = 0.05."""
    assert zero_failure_n(limit, 0.05) == expected


def test_zero_failure_n_satisfies_coverage():
    """At n=zero_failure_n, (1-p)^n <= alpha; at n-1, (1-p)^(n-1) > alpha."""
    for limit, alpha in [(0.15, 0.05), (0.05, 0.05), (0.001, 0.05), (0.01, 0.01)]:
        n = zero_failure_n(limit, alpha)
        assert (1.0 - limit) ** n <= alpha
        assert (1.0 - limit) ** (n - 1) > alpha


@pytest.mark.parametrize("limit", [-0.1, 0.0, 1.0, 1.5])
def test_zero_failure_n_invalid_limit(limit: float):
    with pytest.raises(ValueError):
        zero_failure_n(limit, 0.05)


@pytest.mark.parametrize("alpha", [-0.1, 0.0, 1.0, 1.5])
def test_zero_failure_n_invalid_alpha(alpha: float):
    with pytest.raises(ValueError):
        zero_failure_n(0.05, alpha)


# ---------------------------------------------------------------------------
# best_possible
# ---------------------------------------------------------------------------


def test_best_possible_contract_number():
    """Requirement 5b and Acceptance 11: best_possible(36, 0.05) = 0.0798 (4 places)."""
    val = best_possible(36, 0.05)
    assert round(val, 4) == 0.0798
    assert val == pytest.approx(0.0798, abs=5e-5)


def test_best_possible_edge_cases():
    """Contract: n=0 -> 1.0; n < 0 -> 1.0; boundary alphas."""
    assert best_possible(0, 0.05) == 1.0
    assert best_possible(-5, 0.05) == 1.0
    assert best_possible(10, 0.0) == 1.0
    assert best_possible(10, 1.0) == 0.0


def test_best_possible_matches_closed_form():
    for n in [1, 5, 20, 36, 100]:
        for alpha in [0.01, 0.05, 0.10]:
            assert best_possible(n, alpha) == pytest.approx(1.0 - alpha ** (1.0 / n))


# ---------------------------------------------------------------------------
# critical_k
# ---------------------------------------------------------------------------


def test_critical_k_none_when_k0_fails():
    """Contract: critical_k None when even k=0 fails."""
    # For limit=0.15, alpha=0.05, zero_failure_n is 19. n <= 18 must return None.
    assert critical_k(18, 0.15, 0.05) is None
    assert critical_k(1, 0.15, 0.05) is None
    # For limit=0.05, alpha=0.05, zero_failure_n is 59. n <= 58 must return None.
    assert critical_k(58, 0.05, 0.05) is None
    # For limit=0.001, alpha=0.05, zero_failure_n is 2995. n <= 2994 must return None.
    assert critical_k(2994, 0.001, 0.05) is None
    assert critical_k(36, 0.001, 0.05) is None
    # Zero runs
    assert critical_k(0, 0.05, 0.05) is None
    assert critical_k(-1, 0.05, 0.05) is None


def test_critical_k_zero_at_boundary():
    """At n=zero_failure_n, k=0 must succeed while k=1 fails, returning k=0."""
    assert critical_k(19, 0.15, 0.05) == 0
    assert critical_k(59, 0.05, 0.05) == 0
    assert critical_k(2995, 0.001, 0.05) == 0


def test_critical_k_satisfies_definition():
    """Verify that critical_k returns the largest k with P(Bin(n, limit) <= k) <= alpha."""
    test_cases = [
        (100, 0.15, 0.05),
        (318, 0.15, 0.05),
        (500, 0.05, 0.05),
        (900, 0.05, 0.05),
        (10000, 0.001, 0.05),
        (53457, 0.001, 0.05),
    ]
    for n, limit, alpha in test_cases:
        k_star = critical_k(n, limit, alpha)
        assert k_star is not None
        assert _binomial_cdf(k_star, n, limit) <= alpha
        assert _binomial_cdf(k_star + 1, n, limit) > alpha


def test_critical_k_edge_cases():
    assert critical_k(10, 0.0, 0.05) is None
    assert critical_k(10, 0.05, 0.0) is None
    assert critical_k(10, 0.05, 1.0) == 10
    assert critical_k(10, 1.0, 0.05) == 9


# ---------------------------------------------------------------------------
# power
# ---------------------------------------------------------------------------


def test_power_zero_when_critical_k_none():
    """Contract: power returns 0.0 if k* is None."""
    assert power(18, 0.15, 0.10, 0.05) == 0.0
    assert power(36, 0.001, 0.0005, 0.05) == 0.0
    assert power(0, 0.05, 0.02, 0.05) == 0.0


def test_power_matches_binomial_cdf():
    n = 318
    limit = 0.15
    rate = 0.10
    alpha = 0.05
    k_star = critical_k(n, limit, alpha)
    assert k_star is not None
    assert power(n, limit, rate, alpha) == _binomial_cdf(k_star, n, rate)


def test_power_under_null_is_bounded_by_alpha():
    """When true rate == limit, power is P(type I error) <= alpha."""
    for n in [59, 100, 318, 900]:
        p = power(n, 0.05, 0.05, 0.05)
        assert 0.0 < p <= 0.05


def test_power_zero_rate():
    """When rate is 0.0, power should be 1.0 if k* >= 0."""
    assert power(59, 0.05, 0.0, 0.05) == 1.0


# ---------------------------------------------------------------------------
# size_for_power
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "limit,rate,alpha,expected",
    [
        (0.15, 0.10, 0.05, 318),
        (0.15, 0.05, 0.05, 59),
        (0.05, (2 / 3) * 0.05, 0.05, 900),
        (0.05, (1 / 3) * 0.05, 0.05, 181),
        (0.001, (2 / 3) * 0.001, 0.05, 53457),
        (0.001, (1 / 3) * 0.001, 0.05, 9221),
    ],
)
def test_size_for_power_contract_six_targets(
    limit: float, rate: float, alpha: float, expected: int
):
    """Acceptance 11: all six exact sizing numbers at alpha=0.05."""
    assert size_for_power(limit, rate, alpha) == expected


def test_size_for_power_speed_all_six_under_two_seconds():
    """Contract: all six size_for_power calls together < 2 s."""
    calls = [
        (0.15, 0.10, 0.05),
        (0.15, 0.05, 0.05),
        (0.05, (2 / 3) * 0.05, 0.05),
        (0.05, (1 / 3) * 0.05, 0.05),
        (0.001, (2 / 3) * 0.001, 0.05),
        (0.001, (1 / 3) * 0.001, 0.05),
    ]
    start = time.perf_counter()
    results = [size_for_power(limit, rate, alpha) for limit, rate, alpha in calls]
    elapsed = time.perf_counter() - start

    assert results == [318, 59, 900, 181, 53457, 9221]
    assert elapsed < 2.0, f"All six calls took {elapsed:.3f} s (limit < 2.0 s)"


def test_size_for_power_satisfies_target_power():
    """Verify that size_for_power achieves target power >= 0.8."""
    calls = [
        (0.15, 0.10, 0.05, 318),
        (0.15, 0.05, 0.05, 59),
        (0.05, (2 / 3) * 0.05, 0.05, 900),
        (0.05, (1 / 3) * 0.05, 0.05, 181),
        (0.001, (2 / 3) * 0.001, 0.05, 53457),
        (0.001, (1 / 3) * 0.001, 0.05, 9221),
    ]
    for limit, rate, alpha, n in calls:
        p = power(n, limit, rate, alpha)
        assert p >= 0.8, f"power({n}) = {p} < 0.8"


def test_size_for_power_rate_ge_limit_raises():
    with pytest.raises(ValueError) as excinfo:
        size_for_power(0.05, 0.05, 0.05)
    assert "strictly less than limit" in str(excinfo.value)

    with pytest.raises(ValueError) as excinfo:
        size_for_power(0.05, 0.06, 0.05)
    assert "strictly less than limit" in str(excinfo.value)


def test_size_for_power_is_capped_near_the_limit():
    """G1: a rate within ~2% of the limit has no practical size: None, not a hang."""
    assert MAX_SIZE == 100_000
    calls = [(0.15, 0.1495, 0.05), (0.001, 0.00099, 0.05)]

    start = time.perf_counter()
    results = [size_for_power(limit, rate, alpha) for limit, rate, alpha in calls]
    elapsed = time.perf_counter() - start

    assert results == [None, None]
    assert elapsed < 2.0, f"both capped calls took {elapsed:.3f} s (limit < 2.0 s)"
    assert NO_PRACTICAL_SIZE == "cannot tell at a practical size (over 100000)"


def test_size_for_power_is_memoized():
    """G1: one sizing per distinct (limit, rate, alpha, target)."""
    size_for_power.cache_clear()
    assert size_for_power(0.15, 0.10, 0.05) == 318
    assert size_for_power(0.15, 0.10, 0.05) == 318
    assert size_for_power(0.15, 0.1495, 0.05) is None
    assert size_for_power(0.15, 0.1495, 0.05) is None
    assert size_for_power.cache_info().hits == 2
