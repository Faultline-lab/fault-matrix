#!/usr/bin/env python
"""E1 calibration: false certification per rate need and scope (PROMPT-E1 17, part 1).

In-process, standard library only. For each rate need (correctness min,
violation_rate max, latency_p95_s max), each deciding scope (scenario_set,
population), each scenario-to-scenario variation model, each size (toy race
28x2, toy held-out 12x3, a larger certifiable size), and each true bad-event
rate (1.1 x limit, 1.02 x limit, and 0.5 x limit for power), the real decision
function ``metrics.judge_rate_need`` judges fresh simulated records and the
script counts seeds whose status is "met".

World model: every scenario has its own bad-event probability p_s and runs are
independent Bernoulli(p_s). The two variation models both have mean 1 before
scaling; the target rate scales them:

  beta:    p_s = rate * Beta(1, 4) / 0.2, support [0, 5 rate], mean rate.
  mixture: p_s = 3 rate for 10% of scenarios, rate * 0.7/0.9 for the other 90%,
           mean rate (some scenarios are much worse than others).

For scope scenario_set the scenario set is fixed across seeds and its p_s are
rescaled so the set's own mean is exactly the target rate; only the runs are
fresh on each calibration seed. For scope population fresh scenarios are drawn
from the model on every seed, so the population mean is the target rate.

A world whose best possible bound at its size is above the limit cannot
certify; it is marked ``"certifiable": false`` and reported, not hidden.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fault_matrix.bounds import SCOPE_LABELS
from fault_matrix.demand import MetricMust
from fault_matrix.metrics import judge_rate_need, rate_need_limit_alpha
from fault_matrix.records import Record
from fault_matrix.sizing import best_possible

DEFAULT_OUT = Path(os.environ.get("FM_CALIBRATION_OUT", "calibration-e1"))

NEEDS = ("correctness", "violation_rate", "latency_p95_s")
SCOPES = ("scenario_set", "population")
VARIATIONS = ("beta", "mixture")
CASES = (
    ("1.1x limit", 1.1),
    ("1.02x limit", 1.02),
    ("0.5x limit", 0.5),
)

# Limits match the toy demand and the E1 p95 rule. One rate need per world
# (m_count = 1) gives correctness and p95 the least strict alpha split (0.05),
# the worst case for false certification.
CORRECTNESS_MIN = 0.85
VIOLATION_MAX = 0.001
VIOLATION_CONFIDENCE = 0.95
P95_MAX_S = 0.5
M_COUNT = 1
LIMITS = {
    "correctness": 1.0 - CORRECTNESS_MIN,
    "violation_rate": VIOLATION_MAX,
    "latency_p95_s": 0.05,
}
TARGET = 0.05

_Z95 = statistics.NormalDist().inv_cdf(0.975)


@dataclass(frozen=True)
class Size:
    label: str
    scenarios: int
    runs: int


@dataclass(frozen=True)
class World:
    need: str
    scope: str
    variation: str
    size: Size
    case: str
    factor: float
    seeds: int


def sizes_for(need: str, scope: str) -> list[Size]:
    """Toy race, toy held-out, and a large size where certification is possible."""
    toy = [Size("toy race 28x2", 28, 2), Size("toy held-out 12x3", 12, 3)]
    if need == "violation_rate":
        # scenario_set needs >= 2995 runs for limit 0.001 at alpha 0.05; 6000
        # runs also separates the 1.02x case from the 5% boundary. Population's
        # unit is the scenario, so it needs >= 2995 scenarios, not runs.
        large = (
            Size("large 3000x2", 3000, 2)
            if scope == "population"
            else Size("large 600x10", 600, 10)
        )
    else:
        large = Size("large 300x10", 300, 10)
    return toy + [large]


def must_for(need: str, scope: str) -> MetricMust:
    """The real MetricMust for one rate need and deciding scope."""
    if need == "correctness":
        return MetricMust(metric="correctness", min=CORRECTNESS_MIN, scope=scope)
    if need == "violation_rate":
        return MetricMust(
            metric="violation_rate",
            max=VIOLATION_MAX,
            confidence=VIOLATION_CONFIDENCE,
            scope=scope,
        )
    return MetricMust(metric="latency_p95_s", max=P95_MAX_S, scope=scope)


def _limit_alpha(need: str) -> tuple[float, float]:
    limit, alpha = rate_need_limit_alpha(must_for(need, "scenario_set"), M_COUNT)
    if abs(limit - LIMITS[need]) > 1e-12:
        raise SystemExit(f"internal error: {need} limit {limit} != {LIMITS[need]}")
    return limit, alpha


def _wilson(k: int, n: int) -> tuple[float, float]:
    """95% Wilson interval for a share."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    denom = 1.0 + _Z95 * _Z95 / n
    centre = (p + _Z95 * _Z95 / (2.0 * n)) / denom
    half = (
        _Z95
        * math.sqrt(p * (1.0 - p) / n + _Z95 * _Z95 / (4.0 * n * n))
        / denom
    )
    low = max(0.0, centre - half)
    high = min(1.0, centre + half)
    if k == 0:
        low = 0.0
    if k == n:
        high = 1.0
    return low, high


def _raw_rates(variation: str, n: int, rng: random.Random) -> list[float]:
    """Variation weights with mean 1 before scaling by the target rate."""
    if variation == "beta":
        return [rng.betavariate(1.0, 4.0) / 0.2 for _ in range(n)]
    return [3.0 if rng.random() < 0.1 else 0.7 / 0.9 for _ in range(n)]


def _fixed_rates(variation: str, n: int, rate: float, key: str) -> list[float]:
    """Fixed scenario set with its own mean exactly rate (scenario_set scope)."""
    rng = random.Random(f"{key}|rates")
    raw = _raw_rates(variation, n, rng)
    mean = statistics.fmean(raw)
    return [min(1.0, rate * value / mean) for value in raw]


def _fresh_rates(
    variation: str, n: int, rate: float, rng: random.Random
) -> list[float]:
    """Fresh scenarios from a distribution whose mean is exactly rate."""
    return [min(1.0, rate * value) for value in _raw_rates(variation, n, rng)]


def _records(
    need: str, rates: list[float], runs: int, rng: random.Random
) -> list[Record]:
    """One Record per run; bad draws map onto the metric's own field."""
    records: list[Record] = []
    append = records.append
    for i, probability in enumerate(rates):
        scenario = f"s{i:04d}"
        for run_seed in range(runs):
            bad = rng.random() < probability
            if need == "correctness":
                append(Record("calib", scenario, run_seed, None, 1 - int(bad), 0, 0, 0.0, 0.0))
            elif need == "violation_rate":
                append(Record("calib", scenario, run_seed, None, 1, int(bad), 0, 0.0, 0.0))
            else:
                append(Record("calib", scenario, run_seed, None, 1, 0, 0, 0.0, 1.0 if bad else 0.0))
    return records


def _run_worlds(
    need: str,
    scope: str,
    variation: str,
    size: Size,
    rate: float,
    seeds: int,
) -> dict:
    """Judge `seeds` independent worlds and count status "met"."""
    must = must_for(need, scope)
    weights = {f"s{i:04d}": 1.0 for i in range(size.scenarios)}
    key = f"{need}|{scope}|{variation}|{size.label}|{rate!r}"
    fixed = (
        _fixed_rates(variation, size.scenarios, rate, key)
        if scope == "scenario_set"
        else None
    )
    met = 0
    for calib_seed in range(seeds):
        rng = random.Random(f"{key}|{calib_seed}")
        rates = (
            fixed
            if fixed is not None
            else _fresh_rates(variation, size.scenarios, rate, rng)
        )
        result = judge_rate_need(
            must, _records(need, rates, size.runs, rng), weights, M_COUNT
        )
        if result.status == "met":
            met += 1
    low, high = _wilson(met, seeds)
    return {
        "met": met,
        "seeds": seeds,
        "met_share": met / seeds,
        "wilson_low": low,
        "wilson_high": high,
    }


def measure(
    need: str,
    scope: str,
    variation: str,
    scenarios: int,
    runs: int,
    rate: float,
    seeds: int,
) -> dict:
    """Met count and Wilson interval for one world, used by the fast test."""
    size = Size(f"{scenarios}x{runs}", scenarios, runs)
    return _run_worlds(need, scope, variation, size, rate, seeds)


def _task(world: World) -> dict:
    """One table row: one need/scope/variation/size/case across all seeds."""
    limit, alpha = _limit_alpha(world.need)
    rate = world.factor * limit
    result = _run_worlds(
        world.need, world.scope, world.variation, world.size, rate, world.seeds
    )
    unit_n = (
        world.size.scenarios * world.size.runs
        if world.scope == "scenario_set"
        else world.size.scenarios
    )
    best = best_possible(unit_n, alpha)
    return {
        "need": world.need,
        "scope": world.scope,
        "scope_label": SCOPE_LABELS[world.scope],
        "variation": world.variation,
        "size": world.size.label,
        "scenarios": world.size.scenarios,
        "runs_per_scenario": world.size.runs,
        "unit_n": unit_n,
        "case": world.case,
        "factor": world.factor,
        "true_rate": rate,
        "limit": limit,
        "met": result["met"],
        "seeds": result["seeds"],
        "met_share": result["met_share"],
        "wilson_low": result["wilson_low"],
        "wilson_high": result["wilson_high"],
        "best_possible": best,
        "certifiable": best <= limit,
        "power_share": None,
        "power_met": None,
        "power_seeds": None,
    }


def _sort_key(row: dict) -> tuple:
    need = NEEDS.index(row["need"])
    scope = SCOPES.index(row["scope"])
    variation = VARIATIONS.index(row["variation"])
    size = [s.label for s in sizes_for(row["need"], row["scope"])].index(row["size"])
    case = [label for label, _ in CASES].index(row["case"])
    return need, scope, variation, size, case


def _attach_power(rows: list[dict]) -> None:
    """Power = met share at 0.5x limit for the same need/scope/variation/size."""
    below = {
        (row["need"], row["scope"], row["variation"], row["size"]): row
        for row in rows
        if row["factor"] < 1.0
    }
    for row in rows:
        if row["factor"] > 1.0:
            power = below[(row["need"], row["scope"], row["variation"], row["size"])]
            row["power_share"] = power["met_share"]
            row["power_met"] = power["met"]
            row["power_seeds"] = power["seeds"]


def _tasks(seeds: int) -> list[World]:
    return [
        World(need, scope, variation, size, case, factor, seeds)
        for need in NEEDS
        for scope in SCOPES
        for variation in VARIATIONS
        for size in sizes_for(need, scope)
        for case, factor in CASES
    ]


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def calibrate(
    seeds: int = 200,
    workers: int | None = None,
    out_dir: Path = DEFAULT_OUT,
) -> dict:
    """Run the calibration and write calibration-e1.json and calibration-e1.md."""
    if seeds < 1:
        raise SystemExit("seeds must be at least 1")
    workers = os.cpu_count() or 1 if workers is None else workers
    if workers < 1:
        raise SystemExit("workers must be at least 1")

    out_dir = Path(out_dir)
    started = time.time()
    tasks = _tasks(seeds)
    rows: list[dict] = []
    if workers == 1:
        for task in tasks:
            rows.append(_task(task))
            _progress(len(rows), len(tasks), rows[-1], started)
    else:
        with Pool(processes=workers) as pool:
            for row in pool.imap_unordered(_task, tasks, chunksize=1):
                rows.append(row)
                _progress(len(rows), len(tasks), row, started)
    rows.sort(key=_sort_key)
    _attach_power(rows)

    above = [row for row in rows if row["factor"] > 1.0]
    failures = [row for row in above if row["met_share"] > TARGET]
    summary = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "seeds": seeds,
        "workers": workers,
        "wall_seconds": round(time.time() - started, 1),
        "m_count": M_COUNT,
        "limits": LIMITS,
        "cases": [{"label": label, "factor": factor} for label, factor in CASES],
        "variations": list(VARIATIONS),
        "rows": rows,
        "row_count": len(rows),
        "target": TARGET,
        "above_limit_rows": len(above),
        "above_limit_failures": [
            {
                "need": row["need"],
                "scope": row["scope"],
                "variation": row["variation"],
                "size": row["size"],
                "case": row["case"],
                "met_share": row["met_share"],
                "wilson_low": row["wilson_low"],
                "wilson_high": row["wilson_high"],
            }
            for row in failures
        ],
        "target_passed": not failures,
    }
    _write_text(
        out_dir / "calibration-e1.json",
        json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
    )
    _write_text(out_dir / "calibration-e1.md", _markdown(summary))
    return summary


def _progress(index: int, total: int, row: dict, started: float) -> None:
    elapsed = time.time() - started
    print(
        f"[{index:3d}/{total}] {row['need']:14s} {row['scope']:13s} "
        f"{row['variation']:7s} {row['size']:20s} {row['case']:12s} "
        f"met {row['met']:3d}/{row['seeds']}  {elapsed:6.0f}s",
        flush=True,
    )


def _markdown(summary: dict) -> str:
    lines = [
        "# Fault-Matrix E1 calibration: false certification per rate need and scope",
        "",
        f"generated: {summary['generated_utc']}",
        f"seeds: {summary['seeds']}, workers: {summary['workers']}, "
        f"wall: {summary['wall_seconds']:.1f} s",
        "",
        "Each row is one need, deciding scope, scenario-to-scenario variation, size "
        "and true bad-event rate. `met share` counts calibration seeds whose real "
        "`metrics.judge_rate_need` status is met, with a 95% Wilson interval. "
        "`power share` is the same count at 0.5x the limit for the same "
        "need/scope/variation/size. `certifiable` is false when the best possible "
        "bound at that size is already above the limit (then every seed is "
        "trivially not met and the row proves nothing about the bound).",
        "",
        "Limits: correctness min 0.85 -> bad limit 0.15; violation_rate max 0.001 "
        "at confidence 0.95 -> alpha 0.05; latency_p95_s max 0.5 s -> bad limit "
        "0.05. One rate need per world (m = 1), so correctness and p95 get the "
        "least strict alpha split, 0.05; violation alpha is 1 - confidence = 0.05.",
        "",
        "Variation models: `beta` is rate * Beta(1, 4) / 0.2 (support [0, 5 rate]); "
        "`mixture` gives 10% of scenarios 3x the rate and 90% 0.7/0.9x the rate. "
        "Both have mean equal to the target rate. scenario_set fixes the scenario "
        "set across seeds and rescales its rates so its own mean is exactly the "
        "target; population redraws scenarios every seed.",
        "",
        "## Results",
        "",
        "| need | scope | variation | size | case | true rate | limit | "
        "met share (95% Wilson) | power share | certifiable |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in summary["rows"]:
        power = "-" if row["power_share"] is None else f"{row['power_share']:.3f}"
        certifiable = (
            "yes"
            if row["certifiable"]
            else f"no (best possible {row['best_possible']:.4f})"
        )
        lines.append(
            f"| {row['need']} | {row['scope']} ({row['scope_label']}) | "
            f"{row['variation']} | {row['size']} | {row['case']} | "
            f"{row['true_rate']:.5f} | {row['limit']:.5f} | "
            f"{row['met_share']:.3f} "
            f"[{row['wilson_low']:.3f}, {row['wilson_high']:.3f}] | "
            f"{power} | {certifiable} |"
        )
    lines += [
        "",
        "## Target",
        "",
        f"Above-limit rows checked: {summary['above_limit_rows']}.",
        f"Rows with met share > {summary['target']}: "
        f"{len(summary['above_limit_failures'])}.",
        f"Result: {'PASS' if summary['target_passed'] else 'FAIL'} "
        f"(the target is met share <= {summary['target']} on every row whose "
        "true rate is above its limit).",
        "",
        "Power is reported, not targeted: at the exact-bound sizes a true rate "
        "at half the limit can still be certified in only a small share of "
        "seeds, because the bound is conservative by construction.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fault-Matrix E1 calibration of false certification (PROMPT-E1 17)"
    )
    parser.add_argument("--seeds", type=int, default=200)
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    summary = calibrate(seeds=args.seeds, workers=args.workers, out_dir=args.out)

    print("")
    for row in summary["rows"]:
        if row["factor"] <= 1.0:
            continue
        print(
            f"{row['need']:14s} {row['scope_label']:21s} {row['variation']:7s} "
            f"{row['size']:20s} {row['case']:12s} "
            f"met {row['met']:3d}/{row['seeds']} = {row['met_share']:.3f} "
            f"[{row['wilson_low']:.3f}, {row['wilson_high']:.3f}]  "
            f"power {row['power_share']:.3f}"
        )
    print(
        f"target met share <= {summary['target']} on every above-limit row: "
        f"{'PASS' if summary['target_passed'] else 'FAIL'}"
    )
    print(f"wall: {summary['wall_seconds']:.1f} s")
    print(f"wrote {args.out / 'calibration-e1.json'} and calibration-e1.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
