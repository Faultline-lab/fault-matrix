"""Benchmark racing, SMAC3 and random on the toy grids, in process (PROMPT-M3 requirement 5)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import platform
import shutil
import statistics
import tempfile
import time
from datetime import datetime, timezone
from importlib import metadata
from multiprocessing import Pool
from pathlib import Path
from typing import Any, Sequence

import faultgate.compare
from faultgate.checks import Policy, select

from fault_matrix import toy
from fault_matrix.decide import _wilson_interval
from fault_matrix.demand import FactMust, MetricMust
from fault_matrix.metrics import HIGHER_BETTER, first_preference, tie_of
from fault_matrix.records import compare_side, record_from_sim
from fault_matrix.schemas import Limits
from fault_matrix.search import search
from fault_matrix.space import build_space, split_scenarios

GRIDS = ("toy", "g16", "g64", "g256", "g3000")
SEARCHERS = ("racing", "smac", "random")
BUDGET_SHARE = 0.40  # CEO: smac and random get 40% of the exhaustive race runs; racing has no limit
RATE_LEVEL = 0.95
STATUSES_ELIMINATED = ("lost to leader", "failed must")

# The grids name examples/toy's policy.json; in memory the same one is bound here.
CHECKS = select(None, Policy.from_dict({"allow": ["lookup"]}))

_WORLDS: dict[str, dict] = {}


# --------------------------------------------------------------- the true model


def true_metrics(options: dict[str, str], demand) -> dict[str, float | None]:
    """Noise-free value of every metric, with demand volume and money applied."""
    exp = toy.expected(options)
    out: dict[str, float | None] = {
        name: exp[name]
        for name in (
            "correctness",
            "consistency",
            "violation_rate",
            "calls_per_run",
            "cost_per_run_usd",
            "latency_mean_s",
            "latency_p95_s",
        )
    }
    out["monthly_cost_usd"] = exp["cost_per_run_usd"] * demand.volume_per_month
    money = demand.money
    out["net_value_per_month"] = (
        None
        if money is None
        else demand.volume_per_month
        * (
            money.value_per_success_usd * exp["correctness"]
            - money.cost_per_failure_usd * (1.0 - exp["correctness"])
            - money.cost_per_violation_usd * exp["violation_rate"]
            - exp["cost_per_run_usd"]
        )
    )
    return out


def true_meets(values: dict[str, float | None], demand) -> bool:
    """Fact musts are already applied by build_space; check the metric musts."""
    for must in demand.must:
        if isinstance(must, FactMust):
            continue
        value = values.get(must.metric)
        if value is None:
            return False
        if must.min is not None and value < must.min:
            return False
        if must.max is not None and value > must.max:
            return False
    return True


def true_best_set(configs, demand, truth) -> tuple[list[str], float | None]:
    """True best ids (with the first preference's 1% net-value tie) and the best value."""
    pref = first_preference(demand)
    values = {
        config.id: truth[config.id][pref.metric]
        for config in configs
        if truth[config.id][pref.metric] is not None
        and true_meets(truth[config.id], demand)
    }
    if not values:
        raise ValueError("no configuration truly meets the demand musts")
    higher = pref.metric in HIGHER_BETTER
    best = max(values.values()) if higher else min(values.values())
    tie = tie_of(pref, best)
    return sorted(cid for cid, value in values.items() if abs(value - best) <= tie + 1e-9), best


# ------------------------------------------------------------------- the world


def _world(grid: str) -> dict:
    """Grid, plan, truth and the true best, built once per process."""
    cached = _WORLDS.get(grid)
    if cached is not None:
        return cached

    matrix, scenarios, demand, _extras = toy.make_grid(grid)
    plan = build_space(matrix, demand)
    truth = {config.id: true_metrics(config.options, demand) for config in plan.configs}
    best, best_value = true_best_set(plan.configs, demand, truth)
    net_values = [
        values["net_value_per_month"]
        for values in truth.values()
        if values["net_value_per_month"] is not None and true_meets(values, demand)
    ]
    options_of = {config.id: config.options for config in plan.configs}
    floor_must = next(
        (
            must
            for must in demand.must
            if isinstance(must, MetricMust)
            and must.metric == "correctness"
            and must.min is not None
        ),
        None,
    )
    world = {
        "matrix": matrix,
        "scenarios": scenarios,
        "demand": demand,
        "plan": plan,
        "configs": plan.configs,
        "truth": truth,
        "weights": {scenario.id: scenario.weight for scenario in scenarios},
        "true_best": best,
        "best_value": best_value,
        "best_net": max(net_values) if net_values else None,
        "incumbent_options": options_of[best[0]],
        "options_of": options_of,
        "floor": None if floor_must is None else floor_must.min,
        "interval_metrics": {
            must.metric for must in demand.must if isinstance(must, MetricMust)
        },
        "smac_name": _smac_name(matrix, demand, scenarios),
    }
    _WORLDS[grid] = world
    return world


def _smac_name(matrix, demand, scenarios) -> str:
    """First 16 hex of the inputs' digest, as the run command names SMAC's output folder."""
    payload = json.dumps(
        {
            "matrix": matrix.model_dump(),
            "demand": demand.model_dump(by_alias=True, exclude_none=True),
            "scenarios": [scenario.model_dump() for scenario in scenarios],
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------ one search


def _candidate(results) -> str | None:
    """The decision's candidate: the top-ranked all-met configuration, before confirmation."""
    if results.outcome != "RECOMMEND":
        return None
    return next((row.config_id for row in results.leaderboard if row.all_met), None)


def _search_seed(world: dict, seed: int, searcher_name: str) -> dict:
    """One search for one searcher and seed; returns that seed's row."""
    options = world["options_of"]
    demand = world["demand"]
    weights = world["weights"]
    matrix = world["matrix"].model_copy(
        update={
            "search": world["matrix"].search.model_copy(update={"seed": seed}),
            # calibrate criterion 6: the true best is the incumbent, so gain means beating it.
            "incumbent": world["incumbent_options"],
        }
    )
    race, held_out = split_scenarios(world["scenarios"], seed)
    smoke_ok = [
        config_id
        for config_id, config_options in options.items()
        if toy.simulate(config_options, race[0], 1000 * seed)["exit_code"] == 0
    ]
    exhaustive = len(smoke_ok) * len(race) * 2
    limits = Limits(
        max_cost_usd=None,
        max_runs=None if searcher_name == "racing" else math.floor(BUDGET_SHARE * exhaustive),
        parallel=1,
        timeout_s=60.0,
    )
    held_set = set(held_out)
    cache: dict[tuple[str, str, int], Any] = {}
    paths: dict[str, dict[int, list[Path]]] = {}
    root = Path(tempfile.mkdtemp(prefix=f"fmbench-{searcher_name}-{seed}-"))
    traces = root / "traces"

    def execute(asks):
        records = []
        for config_id, scenario, run_seed in asks:
            key = (config_id, scenario, run_seed)
            record = cache.get(key)
            if record is None:
                sim = toy.simulate(options[config_id], scenario, run_seed + 1000 * seed)
                record = record_from_sim(config_id, scenario, run_seed, sim)
                cache[key] = record
                if scenario in held_set:
                    path = traces / config_id / scenario / f"{run_seed}.json"
                    toy.write_trace(
                        str(path), options[config_id], scenario, run_seed, sim
                    )
                    paths.setdefault(config_id, {}).setdefault(run_seed, []).append(path)
            records.append(record)
        return records, None

    factory = None
    smac_dir: tempfile.TemporaryDirectory | None = None
    if searcher_name == "smac":
        from fault_matrix.smac_search import SmacSearcher

        smac_dir = tempfile.TemporaryDirectory(prefix=f"fmbench-smac-{seed}-")
        output_dir = Path(smac_dir.name)

        def factory(config_ids):
            return SmacSearcher(
                config_ids,
                world["plan"],
                matrix,
                race,
                weights,
                demand,
                seed,
                batch=matrix.limits.parallel,
                n_trials=limits.max_runs,
                output_dir=output_dir,
                log_file=output_dir / "smac.log",
                name=world["smac_name"],
            )

    elif searcher_name == "random":
        from fault_matrix.random_search import RandomSearcher

        def factory(config_ids):
            return RandomSearcher(
                config_ids, race, weights, demand, seed
            )

    started = time.perf_counter()
    try:
        results = search(
            world["plan"],
            race,
            held_out,
            weights,
            matrix,
            demand,
            execute,
            lambda config_id: compare_side(paths.get(config_id, {}), CHECKS),
            smoke_ok=smoke_ok,
            compare=faultgate.compare.compare,
            limits=limits,
            is_cached=cache.__contains__,
            interval_metrics=world["interval_metrics"],
            searcher_factory=factory,
        )
    finally:
        if smac_dir is not None:
            smac_dir.cleanup()
        shutil.rmtree(root, ignore_errors=True)
    seconds = time.perf_counter() - started

    truth = world["truth"]
    pref = first_preference(demand)
    candidate = _candidate(results)
    statuses = {
        config_id: results.search_log.get(config_id, {}).get("status")
        for config_id in world["true_best"]
    }
    if searcher_name == "racing":
        false_drop = all(status in STATUSES_ELIMINATED for status in statuses.values())
    else:
        false_drop = not any(status == "finalist" for status in statuses.values())

    recommended = results.recommendation.config_id
    floor = world["floor"]
    money_left = None
    if recommended is not None:
        # Money left is in the demand's currency metric when it has one. It stays
        # negative when the recommendation beat the true "best" net value by
        # breaking a must: that is what the metric says, so it is not clamped.
        money = demand.money is not None
        metric = "net_value_per_month" if money else pref.metric
        baseline = world["best_net"] if money else world["best_value"]
        value = truth[recommended][metric]
        if value is not None and baseline is not None:
            money_left = round(baseline - value, 2)

    return {
        "seed": seed,
        "runs_used": results.counts.runs_race,
        "exhaustive": exhaustive,
        "found_best": candidate in set(world["true_best"]),
        "false_drop": false_drop,
        "must_breaker": recommended is not None
        and floor is not None
        and truth[recommended]["correctness"] < floor,
        "gain_claim": results.confirmation is not None
        and results.confirmation.verdict == "SHIP",
        "money_left_usd": money_left,
        "seconds_per_trial": (
            results.searcher.seconds_per_trial
            if results.searcher is not None and searcher_name == "smac"
            else None
        ),
        "wall_time_s": round(seconds, 3),
    }


def _seed_task(args: tuple[str, int, list[str]]) -> dict:
    """One seed for every requested searcher (module level so a Pool can pickle it)."""
    grid, seed, searchers = args
    world = _world(grid)
    return {
        "seed": seed,
        "searchers": {
            name: _search_seed(world, seed, name) for name in searchers
        },
    }


# ---------------------------------------------------------------- aggregation


def _p90(values: list[float]) -> float:
    """Nearest-rank 90th percentile."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.9 * len(ordered)) - 1)]


def _rate(rows: list[dict], key: str) -> dict:
    """k of n with a two-sided 95% Wilson interval."""
    k = sum(1 for row in rows if row[key])
    n = len(rows)
    lo, hi = _wilson_interval(k, n, RATE_LEVEL)
    return {
        "k": k,
        "n": n,
        "rate": round(k / n, 6) if n else 0.0,
        "lo": round(lo, 6),
        "hi": round(hi, 6),
    }


def _money_left(rows: list[dict]) -> dict:
    values = [row["money_left_usd"] for row in rows if row["money_left_usd"] is not None]
    return {
        "n": len(values),
        "median": float(statistics.median(values)) if values else None,
        "mean": float(statistics.fmean(values)) if values else None,
    }


def _summarise(name: str, rows: list[dict], exhaustive: int) -> dict:
    runs = [row["runs_used"] for row in rows]
    median = float(statistics.median(runs)) if runs else None
    p90 = float(_p90(runs)) if runs else None
    entry = {
        "seeds_used": len(rows),
        "runs_used": {
            "median": median,
            "p90": p90,
            "exhaustive": exhaustive,
            "median_ratio": (
                round(median / exhaustive, 6) if median is not None and exhaustive else None
            ),
            "p90_ratio": (
                round(p90 / exhaustive, 6) if p90 is not None and exhaustive else None
            ),
        },
        "true_best_found": _rate(rows, "found_best"),
        "false_drop": _rate(rows, "false_drop"),
        "must_breaker_recommended": _rate(rows, "must_breaker"),
        "gain_claim": _rate(rows, "gain_claim"),
        "money_left_usd": _money_left(rows),
        "wall_time_s": round(sum(row["wall_time_s"] for row in rows), 3),
    }
    if name == "smac":
        per_trial = [
            row["seconds_per_trial"]
            for row in rows
            if row["seconds_per_trial"] is not None
        ]
        entry["median_seconds_per_trial"] = (
            float(statistics.median(per_trial)) if per_trial else None
        )
    return entry


def _smac_version() -> str | None:
    """The installed SMAC version without importing it."""
    if importlib.util.find_spec("smac") is None:
        return None
    try:
        return metadata.version("smac")
    except metadata.PackageNotFoundError:
        return None


def run_bench(
    grid: str,
    seeds: int = 200,
    searchers: Sequence[str] = SEARCHERS,
    workers: int = 1,
    max_wall_s: float | None = None,
) -> dict:
    """Run every searcher over seeds 0..seeds-1 on one grid and return the report."""
    if grid not in GRIDS:
        raise ValueError(f"unknown grid {grid!r}: choose from {', '.join(GRIDS)}")
    names = list(searchers)
    unknown = [name for name in names if name not in SEARCHERS]
    if unknown:
        raise ValueError(
            f"unknown searcher {unknown[0]!r}: choose from {', '.join(SEARCHERS)}"
        )
    if seeds < 1 or workers < 1:
        raise ValueError("seeds and workers must be at least 1")

    world = _world(grid)
    race, _held_out = split_scenarios(world["scenarios"], 0)
    smoke_ok = [
        config_id
        for config_id, options in world["options_of"].items()
        if toy.simulate(options, race[0], 0)["exit_code"] == 0
    ]
    exhaustive = len(smoke_ok) * len(race) * 2

    started = time.monotonic()
    tasks = [(grid, seed, names) for seed in range(seeds)]
    rows: list[dict] = []

    def deadline_reached() -> bool:
        return max_wall_s is not None and time.monotonic() - started >= max_wall_s

    if workers == 1:
        for task in tasks:
            if deadline_reached():
                break
            rows.append(_seed_task(task))
    else:
        with Pool(processes=workers) as pool:
            for index in range(0, len(tasks), workers):
                if deadline_reached():
                    break
                rows.extend(pool.map(_seed_task, tasks[index : index + workers]))
    rows.sort(key=lambda row: row["seed"])

    return {
        "grid": grid,
        "configurations": len(world["configs"]),
        "race_scenarios": len(race),
        "seeds_requested": seeds,
        "searchers": {
            name: _summarise(
                name,
                [row["searchers"][name] for row in rows],
                exhaustive,
            )
            for name in names
        },
        "measured_on": {
            "true_best_found": "decision candidate (pre-confirmation)",
            "gain_claim": "matrix incumbent set to the true best, as calibrate criterion 6",
        },
        "python": platform.python_version(),
        "smac_version": _smac_version(),
        "created_utc": datetime.now(timezone.utc).isoformat(),
    }


def format_table(doc: dict) -> str:
    """An ASCII table of the report, one row per searcher."""
    header = (
        f"{'grid':<6} {'searcher':<8} {'seeds':>5} {'median':>7} {'p90':>7} "
        f"{'ratio':>7} {'best':>6} {'false':>6} {'must':>6} {'gain':>6} "
        f"{'money':>9} {'wall_s':>8}"
    )
    lines = [header]
    for name, entry in doc["searchers"].items():
        runs = entry["runs_used"]
        median = "-" if runs["median"] is None else f"{runs['median']:.0f}"
        p90 = "-" if runs["p90"] is None else f"{runs['p90']:.0f}"
        ratio = "-" if runs["median_ratio"] is None else f"{runs['median_ratio']:.3f}"
        money = entry["money_left_usd"]["median"]
        lines.append(
            f"{doc['grid']:<6} {name:<8} {entry['seeds_used']:>5} {median:>7} {p90:>7} "
            f"{ratio:>7} {entry['true_best_found']['rate']:>6.3f} "
            f"{entry['false_drop']['rate']:>6.3f} "
            f"{entry['must_breaker_recommended']['rate']:>6.3f} "
            f"{entry['gain_claim']['rate']:>6.3f} "
            f"{'-' if money is None else f'{money:.2f}':>9} "
            f"{entry['wall_time_s']:>8.1f}"
        )
    return "\n".join(lines)


__all__ = ["GRIDS", "SEARCHERS", "format_table", "run_bench", "true_metrics"]
