"""Diagnostics for Fault-Matrix E1: variance split, pairing, selection note.

Pure functions, standard library only (math, statistics).
Implements PROMPT-E1 requirements 6 and 7 (selection note formula).
"""

from __future__ import annotations

import math
import statistics

__all__ = ["pairing", "selection_note", "variance_split"]


def variance_split(values: dict[str, list[float]]) -> dict:
    """Variance split for correctness across scenarios and seeds.

    Parameters:
        values: scenario -> per-seed values for non-error runs.

    Returns:
        {"sigma_w2", "tau2", "icc", "design_effect", "scenarios", "seeds"}
        M = the common minimum number of values per scenario (over scenarios with >= 1 value);
        sigma_w2 = mean of within-scenario sample variances (None when M < 2);
        tau2 = max(0, sample variance of scenario means - sigma_w2 / M);
        icc = tau2 / (tau2 + sigma_w2) (None if denominator is 0 or sigma_w2 is None);
        design_effect = 1 + (M - 1) * icc (None if icc is None).
    """
    usable = {s: runs for s, runs in values.items() if len(runs) > 0}
    if not usable:
        return {
            "sigma_w2": None,
            "tau2": None,
            "icc": None,
            "design_effect": None,
            "scenarios": 0,
            "seeds": 0,
        }

    scenarios_count = len(usable)
    M = min(len(runs) for runs in usable.values())

    if M < 2:
        return {
            "sigma_w2": None,
            "tau2": None,
            "icc": None,
            "design_effect": None,
            "scenarios": scenarios_count,
            "seeds": M,
        }

    within_variances: list[float] = []
    scenario_means: list[float] = []
    for runs in usable.values():
        truncated = runs[:M]
        within_variances.append(statistics.variance(truncated))
        scenario_means.append(statistics.fmean(truncated))

    sigma_w2 = statistics.fmean(within_variances)

    if scenarios_count < 2:
        return {
            "sigma_w2": sigma_w2,
            "tau2": None,
            "icc": None,
            "design_effect": None,
            "scenarios": scenarios_count,
            "seeds": M,
        }

    var_means = statistics.variance(scenario_means)
    tau2 = max(0.0, var_means - sigma_w2 / M)

    denom = tau2 + sigma_w2
    if denom <= 0.0:
        icc = None
        design_effect = None
    else:
        icc = tau2 / denom
        design_effect = 1.0 + (M - 1) * icc

    return {
        "sigma_w2": sigma_w2,
        "tau2": tau2,
        "icc": icc,
        "design_effect": design_effect,
        "scenarios": scenarios_count,
        "seeds": M,
    }


def pairing(a: dict[str, float], b: dict[str, float]) -> dict:
    """Pairing candidate vs incumbent on shared scenarios.

    Parameters:
        a: per-scenario means of candidate
        b: per-scenario means of incumbent

    Returns:
        {"s1_2", "s2_2", "rho", "variance_ratio", "removed_pct"}
        ratio = (s1_2 + s2_2 - 2 * rho * s1 * s2) / (s1_2 + s2_2)
        removed_pct = 100 * (1 - ratio)
        All null when a variance is zero (or fewer than 2 shared scenarios).
    """
    null_result: dict[str, float | None] = {
        "s1_2": None,
        "s2_2": None,
        "rho": None,
        "variance_ratio": None,
        "removed_pct": None,
    }

    shared = sorted(s for s in a if s in b and a[s] is not None and b[s] is not None)
    if len(shared) < 2:
        return null_result

    vals_a = [float(a[s]) for s in shared]
    vals_b = [float(b[s]) for s in shared]

    s1_2 = statistics.variance(vals_a)
    s2_2 = statistics.variance(vals_b)

    if s1_2 <= 0.0 or s2_2 <= 0.0:
        return null_result

    s1 = math.sqrt(s1_2)
    s2 = math.sqrt(s2_2)

    cov = statistics.covariance(vals_a, vals_b)
    rho = cov / (s1 * s2)
    rho = max(-1.0, min(1.0, rho))

    denom = s1_2 + s2_2
    if denom <= 0.0:
        return null_result

    numerator = s1_2 + s2_2 - 2.0 * rho * s1 * s2
    if abs(numerator) < 1e-12:
        numerator = 0.0

    ratio = max(0.0, numerator / denom)
    removed_pct = 100.0 * (1.0 - ratio)

    return {
        "s1_2": s1_2,
        "s2_2": s2_2,
        "rho": rho,
        "variance_ratio": ratio,
        "removed_pct": removed_pct,
    }


def selection_note(se: float | None, k: int | None = None, *, K: int | None = None) -> dict | None:
    """Indicative selection note for winner's curse optimism.

    Formula:
        z_K = NormalDist().inv_cdf((K - 0.375) / (K + 0.25))
        optimism = se * z_K

    Returns:
        {"optimism": se * z_K, "z_K": z_K, "K": K, "label": "indicative"}
        or None if se is None or K < 1.
    """
    effective_k = k if k is not None else K
    if effective_k is None:
        raise TypeError("selection_note missing required argument: 'k' (or 'K')")
    if se is None or effective_k < 1:
        return None

    p = (effective_k - 0.375) / (effective_k + 0.25)
    z_K = statistics.NormalDist().inv_cdf(p)
    return {
        "optimism": se * z_K,
        "z_K": z_K,
        "K": effective_k,
        "label": "indicative",
    }
