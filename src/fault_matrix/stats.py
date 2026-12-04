"""Statistics for the racing search: two-level paired bootstrap and exact bounds.

Standard library only. Every bootstrap call uses one ``random.Random(seed)`` and
draws in a fixed order: for each resample, all scenario indices first over the
union of scenarios in sorted order (the same draw for every configuration and
both sides of a paired difference), then the runs of the drawn scenarios for each
configuration on its own ``random.Random`` seeded from ``sha256(seed:config_id)``
(B4: runs resampled separately for each configuration). Same inputs and seed
therefore give identical numbers.
"""

from __future__ import annotations

import hashlib
import math
import random
import statistics
from collections.abc import Callable
from dataclasses import dataclass

Values = dict[str, list[float]]


@dataclass(frozen=True)
class Interval:
    point: float
    se: float
    lo: float
    hi: float
    level: float


def weighted_mean(
    values: Values,
    weights: dict[str, float],
    per_scenario=statistics.fmean,
) -> float | None:
    """Weighted mean over scenarios that have at least one value; None when none do."""
    total = 0.0
    acc = 0.0
    for scenario, runs in values.items():
        if runs:
            weight = weights[scenario]
            acc += weight * per_scenario(runs)
            total += weight
    return acc / total if total else None


def _percentile(sample: list[float], p: float) -> float:
    """Linear-interpolated percentile of a sample, p in [0, 1]."""
    ordered = sorted(sample)
    at = (len(ordered) - 1) * p
    lo, hi = math.floor(at), math.ceil(at)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (at - lo)


def _interval(point: float, stats: list[float], level: float) -> Interval:
    alpha = (1.0 - level) / 2.0
    return Interval(
        point=point,
        se=statistics.stdev(stats),
        lo=_percentile(stats, alpha),
        hi=_percentile(stats, 1.0 - alpha),
        level=level,
    )


def interval_of(samples: list[float], point: float, level: float = 0.95) -> Interval:
    """Bootstrap interval from resampled statistics of one config."""
    return _interval(point, samples, level)


def diff_interval(
    samples_a: list[float],
    samples_b: list[float],
    point: float,
    level: float = 0.95,
) -> Interval:
    """Paired interval from two configs' resampled statistics (same resamples)."""
    return _interval(point, [x - y for x, y in zip(samples_a, samples_b)], level)


def _config_rng(seed: int, config_id: str) -> random.Random:
    return random.Random(int(hashlib.sha256(f"{seed}:{config_id}".encode("utf-8")).hexdigest()[:16], 16))


_FMEAN = statistics.fmean


def boot_table(
    values_by_config: dict[str, Values],
    weights: dict[str, float],
    seed: int,
    resamples: int = 2000,
    per_scenario=statistics.fmean,
) -> dict[str, list[float]]:
    """Resampled weighted means per config, sharing one scenario draw per resample.

    Draw order: resample 1..resamples, each draws the sorted scenario union's
    indices with replacement; then for each config in insertion order its runs
    are drawn within each drawn scenario. A drawn scenario a config has no
    values for is skipped for it; a resample with none at all uses the config's
    full-data weighted mean.
    """
    config_ids = list(values_by_config)
    union = sorted(
        {
            scenario
            for values in values_by_config.values()
            for scenario, runs in values.items()
            if runs
        }
    )
    m = len(union)
    rng = random.Random(seed)
    draws = [tuple(rng.randrange(m) for _ in range(m)) for _ in range(resamples)]
    position = {scenario: i for i, scenario in enumerate(union)}
    inline_fmean = per_scenario is _FMEAN
    table: dict[str, list[float]] = {}
    for config_id in config_ids:
        values = values_by_config[config_id]
        fallback = weighted_mean(values, weights, per_scenario)
        if fallback is None:
            raise ValueError(f"boot_table: config {config_id!r} has no values")
        cells: list[tuple[float, tuple[float, ...]] | None] = [None] * m
        for scenario, runs in values.items():
            if runs:
                cells[position[scenario]] = (weights[scenario], tuple(runs))
        draw_run = _config_rng(seed, config_id).randrange
        samples: list[float] = []
        for drawn in draws:
            acc = 0.0
            total = 0.0
            for j in drawn:
                cell = cells[j]
                if cell is None:
                    continue
                weight, runs = cell
                n = len(runs)
                if inline_fmean:
                    value = 0.0
                    for _ in range(n):
                        value += runs[draw_run(n)]
                    value /= n
                else:
                    value = per_scenario([runs[draw_run(n)] for _ in range(n)])
                acc += weight * value
                total += weight
            samples.append(acc / total if total else fallback)
        table[config_id] = samples
    return table


def boot_mean(
    values: Values,
    weights: dict[str, float],
    seed: int,
    resamples: int = 2000,
    level: float = 0.95,
    per_scenario=statistics.fmean,
) -> Interval:
    """Bootstrap the weighted mean: draw scenarios with replacement, then runs within each."""
    point = weighted_mean(values, weights, per_scenario)
    if point is None:
        raise ValueError("boot_mean: no values")
    table = boot_table({"_": values}, weights, seed, resamples, per_scenario)
    return interval_of(table["_"], point, level)


def _draw_code(getrandbits, n: int) -> tuple[int, ...]:
    """Uniform run indices 0..n-1 for one drawn scenario (no modulo bias)."""
    if n == 1:
        return (0,)
    bits = (n - 1).bit_length()
    indices = []
    for _ in range(n):
        index = getrandbits(bits)
        while index >= n:
            index = getrandbits(bits)
        indices.append(index)
    return tuple(indices)


def boot_tables(
    values_by_metric: dict[str, dict[str, Values]],
    weights: dict[str, float],
    seed: int,
    resamples: int = 2000,
    per_scenarios: dict[str, Callable[[list[float]], float]] | None = None,
) -> dict[str, dict[str, list[float]]]:
    """Resampled weighted means per metric and config from one shared draw table.

    Same two-level bootstrap as ``boot_table``: scenarios are drawn with
    replacement from the sorted union, then runs within each drawn scenario.
    One table is drawn per config and reused by every metric of it, so the run
    draws are shared instead of repeated per metric:

    * scenario indices come from ``random.Random(seed)``, exactly as boot_table;
    * run indices come from the per-config stream ``sha256(seed:config_id)``
      like boot_table, but are drawn with ``getrandbits`` (bulk two-bit chunks
      when every scenario has two runs) instead of ``randrange``.

    Adding a metric over the same scenarios therefore leaves the other
    metrics' samples unchanged, and every metric of a config must describe the
    same runs (same scenarios, same run counts) or ValueError is raised.

    Per metric, the samples are the weighted mean over drawn scenarios of the
    run-resampled value; a draw that contains only scenarios the config has no
    values for falls back to the config's full-data weighted mean.
    ``per_scenarios`` maps a metric to its per-scenario reducer (fmean default).
    """
    metrics = list(values_by_metric)
    if not metrics:
        return {}
    reducers = per_scenarios or {}
    union = sorted(
        {
            scenario
            for by_config in values_by_metric.values()
            for values in by_config.values()
            for scenario, runs in values.items()
            if runs
        }
    )
    m = len(union)
    if not m:
        raise ValueError("boot_tables: no values")
    position = {scenario: i for i, scenario in enumerate(union)}
    rng = random.Random(seed)
    draws = [tuple(rng.randrange(m) for _ in range(m)) for _ in range(resamples)]
    # When a config runs every scenario in the union its resample denominator,
    # sum of drawn scenario weights, depends only on the shared draw.
    packed_totals = [
        sum(weights[union[j]] for j in drawn) for drawn in draws
    ]
    config_ids = list(
        dict.fromkeys(
            config_id for metric in metrics for config_id in values_by_metric[metric]
        )
    )
    out: dict[str, dict[str, list[float]]] = {metric: {} for metric in metrics}
    for config_id in config_ids:
        present = [
            metric for metric in metrics if config_id in values_by_metric[metric]
        ]
        reference = values_by_metric[present[0]][config_id]
        scenarios = {scenario for scenario, runs in reference.items() if runs}
        cells = [None] * m
        for scenario, runs in reference.items():
            if runs:
                cells[position[scenario]] = tuple(runs)
        fallbacks: dict[str, float] = {}
        for metric in present:
            reducer = reducers.get(metric, _FMEAN)
            values = values_by_metric[metric][config_id]
            if set(values) != scenarios or any(
                len(values[scenario]) != len(reference[scenario])
                for scenario in scenarios
            ):
                raise ValueError(
                    f"boot_tables: metrics disagree on the runs of {config_id!r}"
                )
            fallback = weighted_mean(values, weights, reducer)
            if fallback is None:
                raise ValueError(
                    f"boot_tables: config {config_id!r} has no values for {metric!r}"
                )
            fallbacks[metric] = fallback
        # Every scenario has two runs: pack one uniform two-bit code per drawn
        # cell (the high bit is the first run's index, the low bit the second's)
        # instead of two getrandbits calls.
        packed = m <= 64 and all(
            cell is not None and len(cell) == 2 for cell in cells
        )
        getrandbits = _config_rng(seed, config_id).getrandbits
        index_draws: list[tuple] = []
        totals: list[float] = packed_totals if packed else []
        for drawn in draws:
            if packed:
                bits = getrandbits(2 * m)
                row = tuple((j, (bits >> (2 * t)) & 3) for t, j in enumerate(drawn))
            else:
                row = tuple(
                    (j, _draw_code(getrandbits, len(cells[j])))
                    for j in drawn
                    if cells[j] is not None
                )
            index_draws.append(row)
            if not packed:
                totals.append(sum(weights[union[j]] for j, _ in row))
        for metric in present:
            reducer = reducers.get(metric, _FMEAN)
            values = values_by_metric[metric][config_id]
            samples: list[float] = []
            if packed:
                weighted = [None] * m
                for scenario, runs in values.items():
                    if runs:
                        p = position[scenario]
                        w = weights[scenario]
                        first, second = runs
                        if reducer is _FMEAN:
                            middle = w * (first + second) * 0.5
                            weighted[p] = (w * first, middle, middle, w * second)
                        else:
                            # Reducer values for the four ordered run pairs (codes 0..3).
                            weighted[p] = (
                                w * reducer([first, first]),
                                w * reducer([first, second]),
                                w * reducer([second, first]),
                                w * reducer([second, second]),
                            )
                for row, total in zip(index_draws, totals):
                    acc = 0.0
                    for j, code in row:
                        acc += weighted[j][code]
                    samples.append(acc / total if total else fallbacks[metric])
            else:
                runs_by_position = [None] * m
                for scenario, runs in values.items():
                    if runs:
                        runs_by_position[position[scenario]] = tuple(runs)
                for row, total in zip(index_draws, totals):
                    acc = 0.0
                    for j, code in row:
                        runs = runs_by_position[j]
                        if reducer is not _FMEAN:
                            value = reducer([runs[i] for i in code])
                        elif len(runs) == 2:
                            value = (runs[code[0]] + runs[code[1]]) * 0.5
                        else:
                            value = sum(runs[i] for i in code) / len(runs)
                        acc += weights[union[j]] * value
                    samples.append(acc / total if total else fallbacks[metric])
            out[metric][config_id] = samples
    return out


def boot_diff(
    a: Values,
    b: Values,
    weights: dict[str, float],
    seed: int,
    resamples: int = 2000,
    level: float = 0.95,
    per_scenario=statistics.fmean,
) -> Interval:
    """Paired two-level bootstrap of mean(a) - mean(b) over scenarios both sides have."""
    shared = [s for s, runs in a.items() if runs and b.get(s)]
    if not shared:
        raise ValueError("boot_diff: no scenarios shared by both sides")
    side_a = {s: a[s] for s in shared}
    side_b = {s: b[s] for s in shared}
    point_a = weighted_mean(side_a, weights, per_scenario)
    point_b = weighted_mean(side_b, weights, per_scenario)
    assert point_a is not None and point_b is not None
    table = boot_table({"a": side_a, "b": side_b}, weights, seed, resamples, per_scenario)
    return diff_interval(table["a"], table["b"], point_a - point_b, level)


def _binomial_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p), summed in log space."""
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 1.0 if k >= n else 0.0
    if k >= n:
        return 1.0
    log_p = math.log(p)
    log_q = math.log1p(-p)
    lgamma_n = math.lgamma(n + 1)
    logs = [
        lgamma_n - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_p + (n - i) * log_q
        for i in range(k + 1)
    ]
    top = max(logs)
    return math.exp(top) * sum(math.exp(value - top) for value in logs)


def cp_upper(k: int, n: int, confidence: float) -> float:
    """One-sided Clopper-Pearson upper bound for k violations in n runs."""
    if n <= 0 or k >= n:
        return 1.0
    if k < 0:
        return 0.0
    target = 1.0 - confidence
    lo, hi = 0.0, 1.0
    while hi - lo > 1e-12:
        mid = (lo + hi) / 2.0
        if _binomial_cdf(k, n, mid) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def cp_lower(k: int, n: int, confidence: float) -> float:
    """One-sided Clopper-Pearson lower bound: solves P(X <= k - 1 | p) = confidence.

    Sums the k terms directly, so small k stays fast for large n.
    """
    if n <= 0 or k <= 0:
        return 0.0
    lo, hi = 0.0, 1.0
    while hi - lo > 1e-12:
        mid = (lo + hi) / 2.0
        if _binomial_cdf(k - 1, n, mid) > confidence:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def z(p: float) -> float:
    """Standard normal quantile."""
    return statistics.NormalDist().inv_cdf(p)


def pass_k(values: list[float], k: int) -> float:
    """Unbiased pass^k estimate C(c, k) / C(r, k)."""
    if k > len(values):
        raise ValueError(f"pass_k: k={k} exceeds the {len(values)} values")
    return math.comb(int(round(sum(values))), k) / math.comb(len(values), k)
