#!/usr/bin/env python
"""Write a valid schema_version 3 results.json through the real decision layer.

Every variant runs fault_matrix.toy.make_grid + toy.simulate, then the same
in-process chain bench uses: search() (driver -> decide() -> confirm -> headline)
and results.write_results. No agent processes, no second decision layer.

usage: python scripts/make_results_fixture.py --grid toy --variant plain \
           --out PATH [--seed N]

Variants:
- plain            every configuration fully measured, as the grid is
- null-cost        one configuration's runs have no cost, so its cost row is null
- provisional      the budget pays for the full race but not the confirmation
- zero-violation   the recommendation has zero violations in its runs
- holdout-failed   a held-out correctness need fails (floor raised to 0.87 to
                   make the held-out bound fail while the race bound passes)
- xss              the two payload strings in fact values, search-log reasons
                   and scenario ids

--seed is the search seed. holdout-failed advances it until the held-out need
fails, so the same --seed always writes the same bytes.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fault_matrix import toy  # noqa: E402
from fault_matrix.demand import Demand, MetricMust  # noqa: E402
from fault_matrix.metrics import judge_rate_need  # noqa: E402
from fault_matrix.records import record_from_sim  # noqa: E402
from fault_matrix.results import Results, write_results  # noqa: E402
from fault_matrix.schemas import Limits, Matrix  # noqa: E402
from fault_matrix.search import CONFIRM_SEEDS, search  # noqa: E402
from fault_matrix.space import build_space, split_scenarios  # noqa: E402

VARIANTS = (
    "plain",
    "null-cost",
    "provisional",
    "zero-violation",
    "holdout-failed",
    "xss",
)
GRIDS = ("toy", "g16", "g64", "g256", "g3000")
XSS_IMG = "<img src=x onerror=window.__xss=1>"
XSS_SCRIPT = "<script>window.__xss=1</script>"
RUN_SEED_STEP = 1000  # bench draws seed s's runs with logical seed r + 1000*s
HOLDOUT_FLOOR = 0.87  # the race bound can pass at this floor; the held-out bound can fail
SEED_SCAN_LIMIT = 20000
FIXED_CREATED_UTC = "2026-01-01T00:00:00+00:00"


class _Exhaustive:
    """A searcher that proposes nothing and names every configuration a finalist.

    The driver then measures every finalist on the full race and decides once,
    so the leaderboard holds every fully measured configuration. That is the
    bench chain without racing rounds, not a second decision layer.
    """

    name = "racing"
    version = None
    done = True
    stop_reason = None
    seconds_per_trial = None

    def __init__(self, config_ids: list[str]) -> None:
        self.config_ids = config_ids

    def ask(self):
        return []

    def tell(self, records):
        pass

    def stop(self, reason):
        pass

    def finalists(self):
        return sorted(self.config_ids)

    def log(self):
        return {}

    def close(self):
        pass


def _tightened(demand: Demand) -> Demand:
    """The same demand with a correctness floor the held-out bound can fail."""
    musts = [
        must.model_copy(update={"min": HOLDOUT_FLOOR})
        if isinstance(must, MetricMust) and must.metric == "correctness"
        else must
        for must in demand.must
    ]
    return demand.model_copy(update={"must": musts})


def _metric_musts(demand: Demand) -> list[MetricMust]:
    return [must for must in demand.must if isinstance(must, MetricMust)]


def _holdout_fails(demand: Demand, held_out: list[str], weights: dict[str, float], options, seed: int) -> bool:
    """Would the incumbent's held-out runs fail a rate need under this demand."""
    records = [
        record_from_sim(
            "incumbent",
            scenario,
            run_seed,
            toy.simulate(options, scenario, run_seed + RUN_SEED_STEP * seed),
        )
        for scenario in held_out
        for run_seed in CONFIRM_SEEDS
    ]
    m_count = max(len(_metric_musts(demand)), 1)
    return any(
        must.metric == "correctness"
        and judge_rate_need(must, records, weights, m_count).status == "failed"
        for must in _metric_musts(demand)
    )


def _next_failing_seed(
    matrix: Matrix,
    scenarios,
    demand: Demand,
    weights: dict[str, float],
    start: int,
) -> int | None:
    """First seed >= start whose held-out correctness bound fails, or None."""
    assert matrix.incumbent is not None
    for seed in range(start, start + SEED_SCAN_LIMIT):
        _race, held_out = split_scenarios(scenarios, seed)
        if _holdout_fails(demand, held_out, weights, matrix.incumbent, seed):
            return seed
    return None


def _add_xss_facts(matrix: Matrix) -> None:
    """Payloads in real matrix fact values, so /api/config serves them."""
    matrix.factors["rules"]["v1"]["note"] = XSS_IMG
    matrix.factors["prompt"]["p1"]["note"] = XSS_SCRIPT


def _add_xss_text(results: Results) -> Results:
    """Payloads in search-log reasons and scenario ids (allowed for xss only)."""
    race = list(results.inputs.race)
    held_out = list(results.inputs.held_out)
    race[0] = XSS_IMG
    held_out[0] = XSS_SCRIPT
    renamed = {
        old: new
        for old, new in zip(results.inputs.race + results.inputs.held_out, race + held_out)
        if old != new
    }
    results.inputs = results.inputs.model_copy(
        update={
            "race": race,
            "held_out": held_out,
            "weights": {renamed.get(key, key): value for key, value in results.inputs.weights.items()},
        }
    )
    results.records = [
        record.model_copy(update={"scenario": renamed.get(record.scenario, record.scenario)})
        for record in results.records
    ]
    results.search_log = {
        config_id: {
            **entry,
            "reason": XSS_IMG if index % 2 == 0 else XSS_SCRIPT,
        }
        for index, (config_id, entry) in enumerate(sorted(results.search_log.items()))
    }
    return results


def _run(matrix: Matrix, scenarios, demand: Demand, variant: str, seed: int) -> Results:
    matrix = matrix.model_copy(
        update={"search": matrix.search.model_copy(update={"seed": seed})}
    )
    plan = build_space(matrix, demand)
    race, held_out = split_scenarios(scenarios, seed)
    options = {config.id: config.options for config in plan.configs}
    weights = {scenario.id: scenario.weight for scenario in scenarios}
    smoke_ok = [
        config_id
        for config_id, config_options in options.items()
        if toy.simulate(config_options, race[0], RUN_SEED_STEP * seed)["exit_code"] == 0
    ]
    null_cost_id = max(smoke_ok) if variant == "null-cost" and smoke_ok else None

    def execute(asks):
        records = []
        for config_id, scenario, run_seed in asks:
            sim = toy.simulate(
                options[config_id], scenario, run_seed + RUN_SEED_STEP * seed
            )
            record = record_from_sim(config_id, scenario, run_seed, sim)
            if config_id == null_cost_id:
                record = dataclasses.replace(record, cost_usd=None)
            records.append(record)
        return records, None

    max_runs = None
    if variant == "provisional":
        # Pays for the whole race, then the held-out confirmation does not fit.
        max_runs = len(smoke_ok) * len(race) * 2 + 20

    results = search(
        plan,
        race,
        held_out,
        weights,
        matrix,
        demand,
        execute,
        lambda config_id: [],
        smoke_ok=smoke_ok,
        limits=Limits(max_cost_usd=None, max_runs=max_runs, parallel=1, timeout_s=60.0),
        searcher_factory=_Exhaustive,
        interval_metrics={"correctness"},
    )
    # A fixture must be byte-identical for a given seed.
    results.inputs = results.inputs.model_copy(update={"created_utc": FIXED_CREATED_UTC})
    if variant == "xss":
        results = _add_xss_text(results)
    return results


def build(grid: str, variant: str, seed: int) -> Results:
    """Build one fixture through the real search driver and decision layer."""
    matrix, scenarios, demand, _extras = toy.make_grid(grid)
    matrix = matrix.model_copy(deep=True)
    if variant == "xss":
        _add_xss_facts(matrix)
    if variant != "holdout-failed":
        return _run(matrix, scenarios, demand, variant, seed)

    demand = _tightened(demand)
    weights = {scenario.id: scenario.weight for scenario in scenarios}
    candidate = seed
    while True:
        found = _next_failing_seed(matrix, scenarios, demand, weights, candidate)
        if found is None:
            raise SystemExit(
                f"holdout-failed: no seed in {candidate}..{candidate + SEED_SCAN_LIMIT} "
                f"on grid {grid!r} fails a held-out need"
            )
        results = _run(matrix, scenarios, demand, variant, found)
        if any(warning.startswith("held-out runs fail ") for warning in results.warnings):
            return results
        candidate = found + 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--grid", required=True, choices=GRIDS)
    parser.add_argument("--variant", required=True, choices=VARIANTS)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args(argv)

    results = build(args.grid, args.variant, args.seed)
    write_results(args.out, results)
    print(
        f"{args.out}: {args.variant} on {args.grid}, "
        f"{len(results.leaderboard)} leaderboard rows, outcome {results.outcome}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
