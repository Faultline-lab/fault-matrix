"""Exact, scenario-aware bounds for the rate needs: two labelled scopes.

``scenario_set`` pools runs (one-sided Clopper-Pearson on the common run count);
``population`` treats each scenario as one unit and uses Hoeffding-Bentkus
(Learn then Test arXiv:2110.01052) unless every share is 0 or 1, where
Clopper-Pearson is exact and tighter. Both always computed; the label says what
the number is a claim about.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from fault_matrix.stats import _binomial_cdf, cp_lower, cp_upper

SCOPE_LABELS = {
    "scenario_set": "on your scenario set",
    "population": "on tasks like these",
}

# ceil(N mu) counts bad runs. Subtracting slack only removes float overshoot just
# above an exact integer count (e.g. 3.0000000000000004 -> 3); a larger count is
# the conservative side.
_CEIL_SLACK = 1e-9


@dataclass(frozen=True)
class Bound:
    scope: str
    label: str
    lower: float
    upper: float
    n: int
    k: float | None
    factor_up: float
    factor_low: float
    warnings: tuple[str, ...]


def cp_bounds(k: int, n: int, alpha: float) -> tuple[float, float]:
    """One-sided Clopper-Pearson (lower, upper): P(Bin(n,U) <= k) = alpha, etc."""
    if n <= 0:
        return (0.0, 1.0)
    if not 0 <= k <= n:
        raise ValueError(f"cp_bounds: k={k} outside 0..{n}")
    lower = 0.0 if k == 0 else cp_lower(k, n, 1.0 - alpha)
    upper = 1.0 if k == n else cp_upper(k, n, 1.0 - alpha)
    return (lower, upper)


def _h1(a: float, b: float) -> float:
    """h1(a,b) = a ln(a/b) + (1-a) ln((1-a)/(1-b)), 0 ln 0 = 0."""
    if b >= 1.0:
        return math.inf
    total = 0.0 if a <= 0.0 else a * math.log(a / b)
    if a < 1.0:
        total += (1.0 - a) * math.log((1.0 - a) / (1.0 - b))
    return total


def _hb_formula_upper(xs: list[float], alpha: float) -> float:
    """Smallest p0 in [mu, 1] with min(exp(-N h1(mu,p0)), e P(Bin(N,p0)<=ceil(N mu))) <= alpha."""
    n = len(xs)
    mu = sum(xs) / n
    count = math.ceil(sum(xs) - _CEIL_SLACK)

    def p_value(p0: float) -> float:
        return min(
            math.exp(-n * _h1(mu, p0)),
            math.e * _binomial_cdf(count, n, p0),
        )

    if p_value(mu) <= alpha:
        return mu
    lo, hi = mu, 1.0
    while hi - lo > 1e-12:
        mid = (lo + hi) / 2.0
        if p_value(mid) <= alpha:
            hi = mid
        else:
            lo = mid
    return hi


def hb_upper(xs: list[float], alpha: float) -> float:
    """Hoeffding-Bentkus upper bound on the mean; exact CP when every x is 0 or 1."""
    n = len(xs)
    if n == 0:
        return 1.0
    if all(x == 0.0 or x == 1.0 for x in xs):
        return cp_upper(int(sum(xs)), n, 1.0 - alpha)
    return _hb_formula_upper(xs, alpha)


def hb_lower(xs: list[float], alpha: float) -> float:
    """Mirror bound: 1 - upper bound for the values 1 - x."""
    return 1.0 - hb_upper([1.0 - x for x in xs], alpha)


def _used(
    runs: dict[str, list[tuple[int, int]]],
) -> tuple[dict[str, list[tuple[int, int]]], list[str]]:
    """Scenarios with at least one non-error run, runs ordered by seed."""
    used: dict[str, list[tuple[int, int]]] = {}
    warnings: list[str] = []
    for scenario in sorted(runs):
        rows = runs[scenario]
        if not rows:
            warnings.append(f"scenario {scenario} has only error runs: left out")
            continue
        used[scenario] = sorted(rows, key=lambda row: row[0])
    return used, warnings


def _factors(used: dict[str, list[tuple[int, int]]], weights: dict[str, float] | None):
    """(f_up, f_low) = (N max w, N min w) over normalised weights; exactly 1 when equal."""
    if weights is None:
        return 1.0, 1.0
    raw = [weights[scenario] for scenario in used]
    if len(set(raw)) == 1:
        return 1.0, 1.0
    total = sum(raw)
    return len(raw) * max(raw) / total, len(raw) * min(raw) / total


def _empty(scope: str, warnings: list[str]) -> Bound:
    return Bound(scope, SCOPE_LABELS[scope], 0.0, 1.0, 0, 0.0, 1.0, 1.0, tuple(warnings))


def scenario_set_bound(
    runs: dict[str, list[tuple[int, int]]],
    alpha: float,
    weights: dict[str, float] | None,
) -> Bound:
    """Clopper-Pearson over the runs each scenario shares (its m lowest seeds)."""
    used, warnings = _used(runs)
    if not used:
        return _empty("scenario_set", warnings)
    counts = {len(rows) for rows in used.values()}
    m = min(counts)
    if len(counts) > 1:
        warnings.append(f"unbalanced runs: using the common count m={m} per scenario")
    k = sum(bad for rows in used.values() for _, bad in rows[:m])
    n = len(used) * m
    lower, upper = cp_bounds(k, n, alpha)
    factor_up, factor_low = _factors(used, weights)
    return Bound(
        scope="scenario_set",
        label=SCOPE_LABELS["scenario_set"],
        lower=factor_low * lower,
        upper=min(1.0, factor_up * upper),
        n=n,
        k=float(k),
        factor_up=factor_up,
        factor_low=factor_low,
        warnings=tuple(warnings),
    )


def population_bound(
    runs: dict[str, list[tuple[int, int]]],
    alpha: float,
    weights: dict[str, float] | None,
) -> Bound:
    """Hoeffding-Bentkus over per-scenario bad-run shares (unit = scenario)."""
    used, warnings = _used(runs)
    if not used:
        return _empty("population", warnings)
    xs = [sum(bad for _, bad in rows) / len(rows) for rows in used.values()]
    lower, upper = hb_lower(xs, alpha), hb_upper(xs, alpha)
    factor_up, factor_low = _factors(used, weights)
    return Bound(
        scope="population",
        label=SCOPE_LABELS["population"],
        lower=factor_low * lower,
        upper=min(1.0, factor_up * upper),
        n=len(xs),
        k=float(sum(xs)),
        factor_up=factor_up,
        factor_low=factor_low,
        warnings=tuple(warnings),
    )
