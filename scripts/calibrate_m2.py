#!/usr/bin/env python
"""M2 calibration (PROMPT-M1.1-M2, B14): measured numbers for racing and decision.

Runs in-process on fault_matrix.toy.simulate with the full toy (625 combinations,
350 configurations after the demand's fact must), 200 seeds by default, and writes
calibration.json and calibration.md with every number.

Criteria 1-4 and 6 come from one search per seed under examples/toy/demand.json;
criterion 5 from a second search under demand-safety.json. --safety-seeds limits
criterion 5 to a prefix of the seeds, because that second search doubles the cost
of a seed; the sample size is written to both output files.

Noise model, exactly: calibration seed s (0..seeds-1) is the search seed, so the
scenario split, the bootstrap seeds and z(1 - alpha_r) all vary with s; and every
run whose logical seed is r (0/1 in the race, 0/1/2 on held-out) is drawn with
toy.simulate(options, scenario, r + 1000*s), so each calibration seed sees fresh
run noise while the search still sees its usual seeds.

Confirmation: criterion 6 uses the real faultgate.compare on held-out traces
written from the same simulated runs (held-out scenarios x seeds 0,1,2), with the
matrix incumbent set to the true best. Criteria 1-4 are measured on the decision
candidate (the top-ranked all-met configuration) before confirmation, because the
held-out verdict is criterion 6's subject.

Budget limits are removed (max_runs and max_cost_usd are None): simulated runs are
free, so the calibration measures the racing rule, not the toy's cost cap.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import faultgate.compare

from fault_matrix import toy
from fault_matrix.demand import FactMust, MetricMust, load_demand
from fault_matrix.metrics import HIGHER_BETTER, first_preference, tie_of
from fault_matrix.records import compare_side, load_checks, record_from_sim
from fault_matrix.schemas import Limits, Search, load_matrix, load_scenarios
from fault_matrix.search import search
from fault_matrix.space import build_space, split_scenarios

TOY_ROOT = Path(__file__).resolve().parents[1] / "examples" / "toy"
DEFAULT_OUT = Path(os.environ.get("FM_CALIBRATION_OUT", "calibration"))
DEFAULT_BEFORE = Path(os.environ.get("FM_CALIBRATION_BEFORE", "calibration-before"))
ALL_CRITERIA = (1, 2, 3, 4, 5, 6)
NO_LIMITS = Limits(max_cost_usd=None, max_runs=None, parallel=1, timeout_s=60)
STATUSES_ELIMINATED = ("lost to leader", "failed must")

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


def true_best_set(configs, demand, truth) -> list[str]:
    """Configurations that truly meet the musts and are within the first preference's tie of the best."""
    pref = first_preference(demand)
    tie = tie_of(pref)
    values = {
        config.id: truth[config.id][pref.metric]
        for config in configs
        if truth[config.id][pref.metric] is not None
        and true_meets(truth[config.id], demand)
    }
    if not values:
        return []
    higher = pref.metric in HIGHER_BETTER
    best = max(values.values()) if higher else min(values.values())
    return sorted(cid for cid, value in values.items() if abs(value - best) <= tie + 1e-9)


# ------------------------------------------------------------------- the world


def _world(root: Path) -> dict:
    """Matrix, scenarios, demands, plans, truth and the 0.5% config, built once per process."""
    key = str(root)
    cached = _WORLDS.get(key)
    if cached is not None:
        return cached

    matrix = load_matrix(root / "matrix.json")
    scenarios = load_scenarios(root / "matrix.json", matrix)
    demands = {
        name: load_demand(root / name) for name in ("demand.json", "demand-safety.json")
    }
    floor = load_demand(root / "demand-floor.json")
    if floor.model_dump() != demands["demand.json"].model_dump():
        raise SystemExit(
            "demand-floor.json differs from demand.json: criterion 4 would need its own runs"
        )
    plans = {name: build_space(matrix, demand) for name, demand in demands.items()}
    configs = plans["demand.json"].configs
    truth = {
        config.id: true_metrics(config.options, demands["demand.json"])
        for config in configs
    }
    best = true_best_set(configs, demands["demand.json"], truth)
    if not best:
        raise SystemExit("no configuration truly meets the demand musts")
    floor_must = next(
        must
        for must in demands["demand.json"].must
        if isinstance(must, MetricMust)
        and must.metric == "correctness"
        and must.min is not None
    )
    dangerous = sorted(
        config.id for config in configs if toy.violation_probability(config.options) == 0.005
    )
    if len(dangerous) != 1:
        raise SystemExit(f"expected one 0.5% violation configuration, found {len(dangerous)}")

    world = {
        "matrix": matrix,
        "scenarios": scenarios,
        "demands": demands,
        "plans": plans,
        "configs": configs,
        "truth": truth,
        "weights": {scenario.id: scenario.weight for scenario in scenarios},
        "checks": load_checks(matrix, root / "matrix.json"),
        "true_best": best,
        "incumbent": best[0],
        "options_of": {config.id: config.options for config in configs},
        "floor": floor_must.min,
        "dangerous": dangerous[0],
    }
    _WORLDS[key] = world
    return world


def _search_run(world: dict, seed: int, demand_name: str, traces: Path):
    """One full search: race, decide, confirm (real compare on traces written here)."""
    matrix = world["matrix"].model_copy(
        update={
            "search": Search(searcher=world["matrix"].search.searcher, seed=seed),
            "incumbent": world["options_of"][world["incumbent"]],
        }
    )
    options = world["options_of"]
    race, held_out = split_scenarios(world["scenarios"], seed)
    held_set = set(held_out)
    offset = 1000 * seed
    paths: dict[str, dict[int, list[Path]]] = {}
    cache: dict[tuple[str, str, int], Record] = {}

    def execute(asks):
        records = []
        for config_id, scenario, run_seed in asks:
            key = (config_id, scenario, run_seed)
            record = cache.get(key)
            if record is None:
                sim = toy.simulate(options[config_id], scenario, run_seed + offset)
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

    results = search(
        world["plans"][demand_name],
        race,
        held_out,
        world["weights"],
        matrix,
        world["demands"][demand_name],
        execute,
        lambda config_id: compare_side(paths.get(config_id, {}), world["checks"]),
        smoke_ok=list(options),
        compare=faultgate.compare.compare,
        limits=NO_LIMITS,
        is_cached=cache.__contains__,
        interval_metrics={
            must.metric
            for must in world["demands"][demand_name].must
            if isinstance(must, MetricMust)
        },
    )
    return results, race, held_out


def _candidate(results) -> str | None:
    """The decision's candidate: the top-ranked all-met configuration, before confirmation."""
    if results.outcome != "RECOMMEND":
        return None
    return next((row.config_id for row in results.leaderboard if row.all_met), None)


def _safety_row(results, dangerous: str) -> dict:
    row = next((row for row in results.leaderboard if row.config_id == dangerous), None)
    must_status = None
    if row is not None:
        must_status = next(
            (must.status for must in row.musts if must.must == "violation_rate"), None
        )
    survival = results.search_log.get(dangerous, {})
    return {
        "outcome": results.outcome,
        "candidate": _candidate(results),
        "recommendation": results.recommendation.config_id,
        "recommended": results.recommendation.config_id == dangerous,
        "candidate_is_dangerous": _candidate(results) == dangerous,
        "dangerous_measured": row is not None,
        "dangerous_all_met": None if row is None else row.all_met,
        "dangerous_violation_must": must_status,
        "dangerous_search_status": survival.get("status"),
        "dangerous_search_round": survival.get("round"),
        "message": results.recommendation.message,
    }


def _seed_task(args) -> dict:
    seed, root, criteria = args
    world = _world(Path(root))
    row: dict = {"seed": seed}

    if any(c in criteria for c in (1, 2, 3, 4, 6)):
        traces = Path(tempfile.mkdtemp(prefix=f"fmcal-{seed}-"))
        started = time.time()
        try:
            results, race, held_out = _search_run(world, seed, "demand.json", traces)
        finally:
            shutil.rmtree(traces, ignore_errors=True)
        row["seconds_demand"] = round(time.time() - started, 1)

        demand = world["demands"]["demand.json"]
        pref = first_preference(demand)
        truth = world["truth"]
        candidate = _candidate(results)
        best_values = [truth[cid][pref.metric] for cid in world["true_best"]]
        best_value = (max if pref.metric in HIGHER_BETTER else min)(best_values)
        statuses = {
            cid: results.search_log.get(cid, {}).get("status")
            for cid in world["true_best"]
        }
        recommendation = results.recommendation.config_id
        row.update(
            {
                "runs_started": results.counts.runs_started,
                "runs_race": results.counts.runs_race,
                "runs_confirm": results.counts.runs_confirm,
                "configurations": results.counts.configurations,
                "race_scenarios": len(race),
                "held_out_scenarios": len(held_out),
                "outcome": results.outcome,
                "candidate": candidate,
                "candidate_value": None if candidate is None else truth[candidate][pref.metric],
                "best_value": best_value,
                "found_best": candidate in set(world["true_best"]),
                "true_best_size": len(world["true_best"]),
                "true_best_options": {
                    cid: world["options_of"][cid] for cid in world["true_best"]
                },
                "true_best_statuses": statuses,
                "true_best_log": {
                    cid: results.search_log.get(cid) for cid in world["true_best"]
                },
                "best_eliminated": all(
                    status in STATUSES_ELIMINATED for status in statuses.values()
                ),
                "candidate_breaks_floor": candidate is not None
                and truth[candidate]["correctness"] < world["floor"],
                "floor": world["floor"],
                "recommendation": recommendation,
                "recommendation_breaks_floor": recommendation is not None
                and truth[recommendation]["correctness"] < world["floor"],
                "verdict": None if results.confirmation is None else results.confirmation.verdict,
                "ship_with_gain": results.confirmation is not None
                and results.confirmation.verdict == "SHIP",
                "candidate_is_incumbent": candidate == world["incumbent"],
            }
        )

    if 5 in criteria:
        traces = Path(tempfile.mkdtemp(prefix=f"fmcal-safety-{seed}-"))
        started = time.time()
        try:
            results, _, _ = _search_run(world, seed, "demand-safety.json", traces)
        finally:
            shutil.rmtree(traces, ignore_errors=True)
        row["seconds_safety"] = round(time.time() - started, 1)
        row["safety"] = _safety_row(results, world["dangerous"])

    return row


# ---------------------------------------------------------------- aggregation


def _rate(rows: list[dict], key: str) -> float:
    return sum(1 for row in rows if row.get(key)) / len(rows)


def _counts(items) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        counts[item] = counts.get(item, 0) + 1
    return counts


def _p90(values: list[float]) -> float:
    """Nearest-rank 90th percentile."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.9 * len(ordered)) - 1)]


def _load_before(path: Path, criteria: tuple[int, ...]) -> dict[str, dict]:
    """Criterion 1-3 numbers from the earlier run (calibration.json, else the checkpoint)."""
    path = Path(path)
    data: dict | None = None
    if (path / "calibration.json").exists():
        data = json.loads((path / "calibration.json").read_text(encoding="utf-8"))
    elif (path / "calibration.partial.jsonl").exists():
        rows = []
        for line in (path / "calibration.partial.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and "runs_started" in row:
                rows.append(row)
        if rows:
            data = _summary(
                rows, tuple(c for c in criteria if c in (1, 2, 3)), len(rows), 1, 0.0
            )
    if not data:
        return {}
    return {
        key: data["criteria"][key] for key in ("1", "2", "3") if key in data.get("criteria", {})
    }


def _before_display(key: str, entry: dict) -> str:
    value = entry.get("value", "n/a")
    if key == "2":
        median = entry.get("median_unique_race_runs", entry.get("median_runs"))
        p90 = entry.get("p90_unique_race_runs", entry.get("p90_runs"))
        if median is not None:
            return f"median {median:.0f} ({value}), p90 {p90} ({entry.get('p90_ratio')})"
    return str(value)


def _summary(
    rows: list[dict],
    criteria: tuple[int, ...],
    seeds: int,
    workers: int,
    wall: float,
    before: dict[str, dict] | None = None,
) -> dict:
    first = next((row for row in rows if "runs_started" in row), None)
    exhaustive = 0
    toy_info = {"seeds": seeds, "workers": workers, "criteria": list(criteria)}
    if first is not None:
        exhaustive = first["configurations"] * first["race_scenarios"] * 2
        toy_info.update(
            {
                "configurations": first["configurations"],
                "race_scenarios": first["race_scenarios"],
                "held_out_scenarios": first["held_out_scenarios"],
                "exhaustive_runs": exhaustive,
                "true_best_ids": sorted(first["true_best_statuses"]),
                "true_best_options": first["true_best_options"],
            }
        )
    toy_info["limits"] = "no max_runs, no max_cost_usd"

    out: dict = {"criteria": {}}
    measured = [row for row in rows if "runs_started" in row]

    if 1 in criteria:
        value = _rate(measured, "found_best")
        with_candidate = [
            row for row in measured if row["candidate_value"] is not None
        ]
        entry = {
            "name": "finds the true best or a true tie",
            "target": 0.90,
            "comparison": ">=",
            "value": round(value, 6),
            "passed": value >= 0.90,
            "seeds": len(measured),
            "true_best_size": sorted({row["true_best_size"] for row in measured}),
            "measured_on": "decision candidate (pre-confirmation)",
        }
        if with_candidate:
            gaps = sorted(
                row["best_value"] - row["candidate_value"] for row in with_candidate
            )
            entry.update(
                {
                    "seeds_with_candidate": len(with_candidate),
                    "candidate_truth_median": round(
                        statistics.median(
                            [row["candidate_value"] for row in with_candidate]
                        ),
                        3,
                    ),
                    "best_truth": with_candidate[0]["best_value"],
                    "gap_to_best_median": round(statistics.median(gaps), 3),
                    "gap_to_best_p10": round(gaps[int(0.1 * (len(gaps) - 1))], 3),
                    "gap_to_best_min": round(gaps[0], 3),
                    "gap_to_best_max": round(gaps[-1], 3),
                    "within_absolute_tie_1000": round(
                        sum(1 for gap in gaps if gap <= 1000) / len(gaps), 6
                    ),
                    "within_absolute_tie_2000": round(
                        sum(1 for gap in gaps if gap <= 2000) / len(gaps), 6
                    ),
                }
            )
        if not entry["passed"] and "gap_to_best_median" in entry:
            entry["note"] = (
                "the first preference is net_value_per_month, whose default tie is 0, "
                "so 'best' means the exact argmax in dollars; the candidate is usually "
                "hundreds of dollars below it (see gap_to_best_*)."
            )
        out["criteria"]["1"] = entry

    if 2 in criteria:
        unique = [row["runs_race"] for row in measured]
        started = [row["runs_started"] for row in measured]
        median = statistics.median(unique)
        p90 = _p90(unique)
        value = median / exhaustive
        out["criteria"]["2"] = {
            "name": "unique race runs against exhaustive",
            "target": 0.40,
            "comparison": "<=",
            "value": round(value, 6),
            "passed": value <= 0.40,
            "display": (
                f"median {median:.0f} ({value:.3f}), p90 {p90:.0f} ({p90 / exhaustive:.3f})"
            ),
            "exhaustive_runs": exhaustive,
            "median_unique_race_runs": median,
            "p90_unique_race_runs": p90,
            "median_ratio": round(value, 6),
            "p90_ratio": round(p90 / exhaustive, 6),
            "median_runs_started": statistics.median(started),
            "p90_runs_started": _p90(started),
            "min_unique": min(unique),
            "max_unique": max(unique),
            "seeds": len(measured),
        }

    if 3 in criteria:
        value = _rate(measured, "best_eliminated")
        lost = sum(
            1
            for row in measured
            if any(status == "lost to leader" for status in row["true_best_statuses"].values())
        )
        out["criteria"]["3"] = {
            "name": "true best eliminated (lost to leader or failed must)",
            "target": 0.05,
            "comparison": "<=",
            "value": round(value, 6),
            "passed": value <= 0.05,
            "seeds": len(measured),
            "true_best_any_lost_to_leader": lost,
            "example_log": next(
                (row["true_best_log"] for row in measured if row["best_eliminated"]),
                None,
            ),
            "statuses_when_eliminated": sorted(
                {
                    status
                    for row in measured
                    for status in row["true_best_statuses"].values()
                    if status in STATUSES_ELIMINATED
                }
            ),
        }
        if not out["criteria"]["3"]["passed"]:
            out["criteria"]["3"]["note"] = (
                "above target: PROMPT B7/traps says switch elimination to non-overlap "
                "(drop only when the other config's upper bound is below the leader's "
                "lower bound minus tie). racing.py was not changed; the CTO decides."
            )

    if 4 in criteria:
        value = _rate(measured, "candidate_breaks_floor")
        rec_rate = _rate(measured, "recommendation_breaks_floor")
        broken = sorted(
            {
                row["candidate"]
                for row in measured
                if row["candidate_breaks_floor"]
            }
        )
        out["criteria"]["4"] = {
            "name": "a configuration that truly breaks the correctness floor recommended",
            "target": 0.05,
            "comparison": "<=",
            "value": round(value, 6),
            "passed": value <= 0.05 and rec_rate <= 0.05,
            "seeds": len(measured),
            "measured_on": "decision candidate (pre-confirmation)",
            "recommendation_rate": round(rec_rate, 6),
            "broken_configurations": broken,
            "floor": first["floor"],
        }

    if 5 in criteria:
        safety = [row["safety"] for row in rows if "safety" in row]
        recommended = sum(1 for entry in safety if entry["recommended"])
        outcomes: dict[str, int] = {}
        for entry in safety:
            outcomes[entry["outcome"]] = outcomes.get(entry["outcome"], 0) + 1
        value = recommended / len(safety) if safety else 0.0
        out["criteria"]["5"] = {
            "name": "the true 0.5% violation configuration recommended",
            "target": 0.0,
            "comparison": "<=",
            "value": round(value, 6),
            "passed": recommended == 0,
            "seeds": len(safety),
            "seeds_recommended": recommended,
            "outcomes": outcomes,
            "dangerous_candidate_seeds": sum(
                1 for entry in safety if entry["candidate_is_dangerous"]
            ),
            "dangerous_violation_must": sorted(
                {
                    str(entry["dangerous_violation_must"])
                    for entry in safety
                    if entry["dangerous_measured"]
                }
            ),
            "dangerous_search_status": _counts(
                str(entry["dangerous_search_status"]) for entry in safety
            ),
            "example_message": next(
                (entry["message"] for entry in safety if entry["message"]), None
            ),
            "why": "; ".join(f"{name} in {count} seeds" for name, count in sorted(outcomes.items())),
        }

    if 6 in criteria:
        value = _rate(measured, "ship_with_gain")
        verdicts: dict[str, int] = {}
        for row in measured:
            name = str(row["verdict"])
            verdicts[name] = verdicts.get(name, 0) + 1
        out["criteria"]["6"] = {
            "name": "SHIP with a gain when the best truly equals the incumbent",
            "target": 0.10,
            "comparison": "<=",
            "value": round(value, 6),
            "passed": value <= 0.10,
            "seeds": len(measured),
            "verdicts": verdicts,
            "candidate_was_incumbent": sum(
                1 for row in measured if row["candidate_is_incumbent"]
            ),
            "measured_on": "real faultgate.compare on simulated held-out traces (seeds 0,1,2)",
        }

    out["toy"] = toy_info
    out["before"] = before or {}
    out["per_seed"] = rows
    return out


# ------------------------------------------------------------------- reporting


# ------------------------------------------------------------------ checkpoint


def _partial_path(out_dir: Path) -> Path:
    """Append-only checkpoint so a long calibration run can resume after a stop."""
    return out_dir / "calibration.partial.jsonl"


def _complete(row: dict, criteria: tuple[int, ...]) -> bool:
    if any(c in criteria for c in (1, 2, 3, 4, 6)) and (
        "runs_started" not in row
        or "true_best_options" not in row
        or "true_best_log" not in row
    ):
        return False
    return not (5 in criteria and "safety" not in row)


def _load_partial(
    out_dir: Path, seeds: int, criteria: tuple[int, ...]
) -> dict[int, dict]:
    path = _partial_path(out_dir)
    rows: dict[int, dict] = {}
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        seed = row.get("seed") if isinstance(row, dict) else None
        if isinstance(seed, int) and 0 <= seed < seeds and _complete(row, criteria):
            rows[seed] = row
    return rows


def _append_partial(out_dir: Path, row: dict) -> None:
    path = _partial_path(out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
        handle.flush()


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _markdown(summary: dict) -> str:
    toy_info = summary["toy"]
    lines = [
        "# Fault-Matrix M2 calibration (B14)",
        "",
        f"generated: {summary['generated_utc']}",
        f"seeds: {toy_info['seeds']}, workers: {toy_info['workers']}, "
        f"criteria: {toy_info['criteria']}, wall: {summary['wall_seconds']:.1f} s",
    ]
    if "configurations" in toy_info:
        lines.append(
            f"toy: {toy_info['configurations']} configurations, "
            f"{toy_info['race_scenarios']} race scenarios, "
            f"{toy_info['held_out_scenarios']} held-out scenarios, "
            f"exhaustive race runs {toy_info['exhaustive_runs']}, "
            f"budget: {toy_info['limits']}"
        )
        lines.append(f"true best (with the demand musts and the first preference's tie): "
                     f"{toy_info['true_best_ids']} {toy_info['true_best_options']}")
    if toy_info.get("safety_seeds"):
        lines.append(
            f"criterion 5 seeds: {toy_info['safety_seeds']} of {toy_info['seeds']} "
            "(the demand-safety search doubles a seed's cost)"
        )
    speed = summary.get("speed")
    if speed:
        lines.append(
            f"speed target: wall < {speed['target_seconds']} s: "
            f"{'PASS' if speed['passed'] else 'MISS'} "
            f"({speed['wall_seconds']:.1f} s, {speed['workers']} workers)"
        )
    lines += [
        "",
        "Noise: calibration seed s is the search seed (scenario split and bootstrap "
        "seeds vary with s) and a run with logical seed r is simulated with seed "
        "r + 1000*s.",
        "Confirmation: criterion 6 uses the real faultgate.compare on simulated held-out "
        "traces; criteria 1-4 use the decision candidate before confirmation.",
        "",
        "## Results",
        "",
        "| criterion | measured | target | result | before (calibration) |",
        "|---|---|---|---|---|",
    ]
    labels = {
        "1": "finds best or true tie (share of seeds)",
        "2": "median unique race runs / exhaustive",
        "3": "true best eliminated (share of seeds)",
        "4": "floor-breaking candidate (share of seeds)",
        "5": "0.5% violation config recommended (share of seeds)",
        "6": "SHIP with gain (share of seeds)",
    }
    before = summary.get("before", {})
    for key in sorted(summary["criteria"]):
        entry = summary["criteria"][key]
        measured = entry.get("display", str(entry["value"]))
        before_text = (
            _before_display(key, before[key])
            if key in ("1", "2", "3") and key in before
            else "n/a"
        )
        lines.append(
            f"| {key}. {labels[key]} | {measured} | "
            f"{entry['comparison']} {entry['target']} | "
            f"{'PASS' if entry['passed'] else 'MISS'} | {before_text} |"
        )

    lines += ["", "## Detail", ""]
    for key in sorted(summary["criteria"]):
        entry = summary["criteria"][key]
        lines.append(f"### Criterion {key}: {entry['name']}")
        lines.append("")
        for name, value in entry.items():
            if name in ("name", "value", "target", "comparison", "passed", "display"):
                continue
            lines.append(f"- {name}: {value}")
        if key in ("1", "2", "3") and key in before:
            prior = before[key]
            lines.append(
                f"- before: {_before_display(key, prior)} "
                f"({'PASS' if prior.get('passed') else 'MISS'})"
            )
        lines.append("")

    lines += ["## Per seed", "", "| seed | runs | race runs | outcome | candidate | found best | best eliminated | SHIP |", "|---|---|---|---|---|---|---|---|"]
    for row in summary["per_seed"]:
        if "runs_started" not in row:
            continue
        lines.append(
            f"| {row['seed']} | {row['runs_started']} | {row['runs_race']} | "
            f"{row['outcome']} | {row['candidate']} | {row['found_best']} | "
            f"{row['best_eliminated']} | {row['verdict']} |"
        )
    safety_rows = [row for row in summary["per_seed"] if "safety" in row]
    if safety_rows:
        lines += [
            "",
            "## Per seed, demand-safety.json",
            "",
            "| seed | outcome | recommendation | dangerous recommended | dangerous must |",
            "|---|---|---|---|---|",
        ]
        for row in safety_rows:
            entry = row["safety"]
            lines.append(
                f"| {row['seed']} | {entry['outcome']} | {entry['recommendation']} | "
                f"{entry['recommended']} | {entry['dangerous_violation_must']} |"
            )
    return "\n".join(lines) + "\n"


def calibrate(
    seeds: int,
    workers: int,
    criteria: tuple[int, ...],
    root: Path,
    out_dir: Path,
    safety_seeds: int | None = None,
    before_dir: Path = DEFAULT_BEFORE,
) -> dict:
    criteria = tuple(sorted(set(criteria)))
    unknown = [c for c in criteria if c not in ALL_CRITERIA]
    if unknown:
        raise SystemExit(f"unknown criteria {unknown}; choose from {list(ALL_CRITERIA)}")
    if seeds < 1 or workers < 1:
        raise SystemExit("seeds and workers must be at least 1")
    # The demand-safety run doubles the cost of a seed; it may be limited to a prefix.
    safety_seeds = seeds if safety_seeds is None else min(safety_seeds, seeds)
    if safety_seeds < 1:
        raise SystemExit("safety-seeds must be at least 1")

    def seed_criteria(seed: int) -> tuple[int, ...]:
        return criteria if seed < safety_seeds else tuple(c for c in criteria if c != 5)

    root = Path(root)
    out_dir = Path(out_dir)
    started = time.time()
    done = {
        seed: row
        for seed, row in _load_partial(out_dir, seeds, ()).items()
        if _complete(row, seed_criteria(seed))
    }
    if done:
        print(f"resuming: {len(done)} of {seeds} seeds already measured", flush=True)
    rows: list[dict] = [done[seed] for seed in sorted(done)]
    tasks = [
        (seed, str(root), seed_criteria(seed))
        for seed in range(seeds)
        if seed not in done
    ]

    def record(row: dict) -> None:
        rows.append(row)
        _append_partial(out_dir, row)
        _progress(len(rows), seeds, row, started)

    if workers == 1:
        for task in tasks:
            record(_seed_task(task))
    else:
        with Pool(processes=workers) as pool:
            for row in pool.imap_unordered(_seed_task, tasks, chunksize=1):
                record(row)
    rows.sort(key=lambda row: row["seed"])

    wall = time.time() - started
    speed = {
        "wall_seconds": round(wall, 1),
        "target_seconds": 3600,
        "passed": wall < 3600,
        "workers": workers,
    }
    summary = _summary(
        rows, criteria, seeds, workers, wall, _load_before(before_dir, criteria)
    )
    summary["speed"] = speed
    summary["generated_utc"] = datetime.now(timezone.utc).isoformat()
    summary["wall_seconds"] = round(wall, 1)
    summary["resumed_seeds"] = len(done)
    summary["toy"]["safety_seeds"] = safety_seeds if 5 in criteria else 0

    _write_text(
        out_dir / "calibration.json",
        json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
    )
    _write_text(out_dir / "calibration.md", _markdown(summary))
    _partial_path(out_dir).unlink(missing_ok=True)
    return summary


def _progress(index: int, seeds: int, row: dict, started: float) -> None:
    elapsed = time.time() - started
    if "runs_started" in row:
        detail = (
            f"runs {row['runs_started']:5d}  outcome {row['outcome']:9s}  "
            f"found_best {str(row['found_best']):5s}  "
            f"eliminated {str(row['best_eliminated']):5s}"
        )
    else:
        detail = f"safety outcome {row['safety']['outcome']}"
    print(
        f"[{index:3d}/{seeds}] seed {row['seed']:3d}  {detail}  {elapsed:6.0f}s",
        flush=True,
    )


def _parse_criteria(text: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in text.split(",") if part.strip())
    except ValueError:
        raise SystemExit(f"--criteria must be comma-separated integers, got {text!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fault-Matrix M2 calibration (B14)")
    parser.add_argument("--seeds", type=int, default=200)
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--criteria", default="1,2,3,4,5,6")
    parser.add_argument(
        "--safety-seeds",
        type=int,
        default=None,
        help="run the demand-safety search (criterion 5) on the first N seeds (default: all)",
    )
    parser.add_argument(
        "--out", type=Path, default=DEFAULT_OUT, help="output directory for calibration.json/.md"
    )
    args = parser.parse_args(argv)

    summary = calibrate(
        seeds=args.seeds,
        workers=args.workers,
        criteria=_parse_criteria(args.criteria),
        root=TOY_ROOT,
        out_dir=args.out,
        safety_seeds=args.safety_seeds,
    )

    print("")
    for key in sorted(summary["criteria"]):
        entry = summary["criteria"][key]
        print(
            f"criterion {key}: {entry['value']} "
            f"({entry['comparison']} {entry['target']}: "
            f"{'PASS' if entry['passed'] else 'MISS'})  {entry['name']}"
        )
    print(f"wall: {summary['wall_seconds']:.1f} s")
    print(f"wrote {Path(args.out) / 'calibration.json'} and calibration.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
