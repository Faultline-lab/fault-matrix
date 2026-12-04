"""Sample sizing and power analysis for exact binomial bounds.

Standard library only. Computes zero-failure sample sizes, best possible bounds,
critical rejection thresholds k*, power against true defect rates, and minimum
sample sizes for target statistical power.
"""

from __future__ import annotations

import functools
import math
import statistics

from fault_matrix.stats import _binomial_cdf

__all__ = [
    "MAX_SIZE",
    "NO_PRACTICAL_SIZE",
    "best_possible",
    "critical_k",
    "power",
    "size_for_power",
    "zero_failure_n",
]

MAX_SIZE = 100_000  # ponytail: power-search cap; raise it only if a real plan needs more runs
NO_PRACTICAL_SIZE = f"cannot tell at a practical size (over {MAX_SIZE})"


def zero_failure_n(limit: float, alpha: float) -> int:
    """Minimum sample size with zero failures to certify rate <= limit at level alpha.

    Solves (1 - limit)^n <= alpha: ceil(ln(alpha) / ln(1 - limit)).
    """
    if not (0.0 < limit < 1.0):
        raise ValueError(f"limit must be between 0 and 1 exclusive, got {limit}")
    if not (0.0 < alpha < 1.0):
        raise ValueError(f"alpha must be between 0 and 1 exclusive, got {alpha}")
    return math.ceil(math.log(alpha) / math.log(1.0 - limit))


def best_possible(n: int, alpha: float) -> float:
    """Best possible one-sided Clopper-Pearson upper bound with zero failures in n runs.

    Formula: 1 - alpha**(1/n); returns 1.0 for n <= 0.
    """
    if n <= 0 or alpha <= 0.0:
        return 1.0
    if alpha >= 1.0:
        return 0.0
    return 1.0 - alpha ** (1.0 / n)


def critical_k(n: int, limit: float, alpha: float) -> int | None:
    """Largest k in 0..n with P(Bin(n, limit) <= k) <= alpha; None if k=0 fails."""
    if n <= 0 or alpha <= 0.0 or limit <= 0.0:
        return None
    if alpha >= 1.0:
        return n
    if limit >= 1.0:
        return n - 1

    # When even k=0 fails (P(Bin(n, limit) <= 0) > alpha), no k can satisfy the condition.
    if _binomial_cdf(0, n, limit) > alpha:
        return None

    # k=0 satisfies the condition.
    # Bracket k* around the normal-approximation quantile: size_for_power scans up to
    # 175 values of n, so a gallop from 0 (O(n*limit) cdf terms each) is too slow.
    z = statistics.NormalDist().inv_cdf(1.0 - alpha)
    hint = round(n * limit - z * math.sqrt(n * limit * (1.0 - limit)))
    hint = min(max(hint, 0), n)

    if _binomial_cdf(hint, n, limit) <= alpha:
        lo, step = hint, 1
        while lo + step < n and _binomial_cdf(lo + step, n, limit) <= alpha:
            lo += step
            step *= 2
        hi = min(n, lo + step)
    else:
        hi, step = hint, 1
        while hi - step > 0 and _binomial_cdf(hi - step, n, limit) > alpha:
            hi -= step
            step *= 2
        lo = max(0, hi - step)

    # Invariant: cdf(lo) <= alpha < cdf(hi); binary search in (lo, hi].
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if _binomial_cdf(mid, n, limit) <= alpha:
            lo = mid
        else:
            hi = mid

    return lo


def power(n: int, limit: float, rate: float, alpha: float) -> float:
    """Statistical power P(Bin(n, rate) <= k*) to reject null (rate <= limit) at level alpha.

    Returns 0.0 if k* is None (even 0 failures cannot certify the limit).
    """
    k_star = critical_k(n, limit, alpha)
    if k_star is None:
        return 0.0
    return _binomial_cdf(k_star, n, rate)


@functools.lru_cache(maxsize=None)
def size_for_power(
    limit: float,
    rate: float,
    alpha: float,
    target: float = 0.8,
) -> int | None:
    """Sample size n needed to achieve power >= target against limit at significance alpha.

    Starts at n0 = zero_failure_n(limit, alpha) and increments by n = ceil(1.05 * n)
    until power(n, limit, rate, alpha) >= target. Returns None when MAX_SIZE still
    leaves power below target (a rate very close to the limit needs an impractical n).
    """
    if rate >= limit:
        raise ValueError(
            f"rate ({rate}) must be strictly less than limit ({limit}) to achieve target power {target}"
        )
    n = zero_failure_n(limit, alpha)
    while True:
        if power(n, limit, rate, alpha) >= target:
            return n
        if n >= MAX_SIZE:
            return None
        n = min(MAX_SIZE, math.ceil(1.05 * n))
