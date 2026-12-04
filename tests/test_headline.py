"""Tests for the E1 held-out headline, holdout needs, and diagnostics wiring in search()."""

from __future__ import annotations

import dataclasses

import pytest

from fault_matrix.records import Record as RecordIn
from fault_matrix.sizing import zero_failure_n

from test_search import (
    EIGHT_CONFIGS,
    HELD_OUT,
    RACE,
    FixedExecute,
    demand_of,
    matrix_of,
    run_search,
)


def correctness_floor_demand():
    return demand_of(
        (("correctness", None),),
        musts=[{"metric": "correctness", "min": 0.85}],
    )


class Flip(FixedExecute):
    """FixedExecute with one (scenario, seed) success flipped for every configuration."""

    def __init__(self, success, scenario, seed):
        super().__init__(success)
        self.scenario = scenario
        self.seed = seed

    def __call__(self, asks):
        records, report = super().__call__(asks)
        return (
            [
                dataclasses.replace(record, success=1 - record.success)
                if (record.scenario, record.seed) == (self.scenario, self.seed)
                else record
                for record in records
            ],
            report,
        )


class CostFlip(FixedExecute):
    """FixedExecute with one (scenario, seed) run made expensive for every configuration."""

    def __init__(self, success, scenario, seed, cost_usd=0.5):
        super().__init__(success)
        self.scenario = scenario
        self.seed = seed
        self.flip_cost = cost_usd

    def __call__(self, asks):
        records, report = super().__call__(asks)
        return (
            [
                dataclasses.replace(record, cost_usd=self.flip_cost)
                if (record.scenario, record.seed) == (self.scenario, self.seed)
                else record
                for record in records
            ],
            report,
        )


def two_configs():
    return matrix_of(("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",))


def ids_of(plan):
    return [config.id for config in plan.configs]


def strip_created(results):
    data = results.model_dump()
    data["inputs"].pop("created_utc")
    return data


# ---------------------------------------------------------------- headline wiring


def test_headline_comes_from_held_out_records_only():
    matrix = two_configs()
    demand = correctness_floor_demand()
    plan = build_two(matrix, demand)
    ids = ids_of(plan)

    results, _, _ = run_search(
        plan, matrix, demand, executor=FixedExecute({cid: 1 for cid in ids})
    )

    headline = results.headline
    assert headline is not None
    assert headline["config_id"] == results.recommendation.config_id
    assert headline["label"] == "held-out (confirmation runs only)"
    assert headline["scenarios"] == len(HELD_OUT)
    assert headline["runs"] == len(HELD_OUT) * 3
    assert headline["metrics"]["correctness"] == 1.0
    assert results.headline_note is None

    rate_need = headline["rate_needs"]["correctness"]
    assert rate_need["deciding_scope"] == "scenario_set"
    assert rate_need["scope_label"] == "on your scenario set"
    assert set(rate_need["scenario_set"]) == {
        "label",
        "lower",
        "upper",
        "n",
        "k",
        "factor_up",
        "factor_low",
    }
    assert rate_need["scenario_set"]["n"] == len(HELD_OUT) * 3
    assert rate_need["population"]["n"] == len(HELD_OUT)
    assert rate_need["population"]["label"] == "on tasks like these"

    # Six clean held-out runs cannot certify 0.15 at alpha 0.05: unknown, 19 runs needed.
    assert len(results.holdout_needs) == 1
    need = results.holdout_needs[0]
    assert need["metric"] == "correctness"
    assert need["limit"] == pytest.approx(0.15)
    assert need["scope"] == "scenario_set"
    assert need["status"] == "unknown"
    assert need["unit"] == "runs"
    assert need["needed"] == zero_failure_n(0.15, 0.05) == 19


def test_held_out_change_moves_only_the_headline():
    matrix = two_configs()
    demand = correctness_floor_demand()
    plan = build_two(matrix, demand)
    ids = ids_of(plan)

    base, _, _ = run_search(
        plan, matrix, demand, executor=FixedExecute({cid: 1 for cid in ids})
    )
    changed, _, _ = run_search(
        plan,
        matrix,
        demand,
        executor=Flip({cid: 1 for cid in ids}, HELD_OUT[0], 0),
    )

    assert base.headline["metrics"]["correctness"] == 1.0
    assert changed.headline["metrics"]["correctness"] < 1.0
    assert base.headline != changed.headline
    # No leak: a held-out record never reached the leaderboard or the recommendation.
    assert base.leaderboard == changed.leaderboard
    assert base.recommendation == changed.recommendation


def test_race_change_keeps_the_headline():
    matrix = two_configs()
    demand = demand_of((("net_value_per_month", None),))
    plan = build_two(matrix, demand)
    ids = ids_of(plan)

    base, _, _ = run_search(
        plan, matrix, demand, executor=FixedExecute({cid: 1 for cid in ids})
    )
    changed, _, _ = run_search(
        plan,
        matrix,
        demand,
        executor=CostFlip({cid: 1 for cid in ids}, RACE[0], 0),
    )

    assert base.headline is not None
    assert changed.headline == base.headline
    assert changed.leaderboard != base.leaderboard


# ---------------------------------------------------------------- D7: missing held-out data


def test_provisional_search_has_no_headline_and_says_why():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", None),))
    from fault_matrix.schemas import Limits
    from fault_matrix.space import build_space

    plan = build_space(matrix, demand)
    results, _, _ = run_search(
        plan,
        matrix,
        demand,
        race=RACE[:5],
        limits=Limits(max_runs=9, parallel=1, timeout_s=10),
    )

    assert results.provisional is True
    assert results.headline is None
    assert results.headline_note.startswith("headline unavailable:")
    assert "stopped before the confirmation runs" in results.headline_note
    assert results.holdout_needs == []
    assert results.diagnostics["pairing"] is None


def test_incumbent_candidate_has_no_headline():
    from fault_matrix.space import build_space
    from test_search import incumbent_matrix

    matrix = incumbent_matrix()
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)

    results, _, _ = run_search(plan, matrix, demand)

    assert results.confirmation.verdict == "SKIPPED"
    assert results.recommendation.keep_incumbent is True
    assert results.headline is None
    assert results.headline_note.startswith("headline unavailable:")
    assert "no held-out confirmation runs" in results.headline_note
    assert results.holdout_needs == []
    assert results.diagnostics["pairing"] is None
    assert results.diagnostics["incumbent"]["held_out"] is None


def test_undecided_search_has_no_headline():
    from fault_matrix.demand import load_demand
    from fault_matrix.space import build_space
    from test_search import REPO_ROOT

    incumbent = {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"}
    matrix = matrix_of(
        ("own",), ("m-local-a", "m-local-b", "m-eu"), ("v1",), ("p1",), incumbent=incumbent
    )
    demand = load_demand(REPO_ROOT / "examples" / "toy" / "demand-safety.json")
    plan = build_space(matrix, demand)

    results, _, _ = run_search(plan, matrix, demand, race=RACE[:5])

    assert results.outcome == "UNDECIDED"
    assert results.headline is None
    assert results.headline_note == (
        "headline unavailable: no setup was proven, so no held-out confirmation ran"
    )
    assert results.holdout_needs == []


# ---------------------------------------------------------------- held-out failure


class HeldOutFails(FixedExecute):
    """Correctness 1 on race scenarios, 0 on held-out scenarios."""

    def __call__(self, asks):
        records = []
        for ask in asks:
            record = self.cache.get(ask)
            if record is None:
                config_id, scenario, seed = ask
                record = RecordIn(
                    config_id=config_id,
                    scenario=scenario,
                    seed=seed,
                    error=None,
                    success=0 if scenario in HELD_OUT else 1,
                    violation=0,
                    calls=1,
                    cost_usd=0.001,
                    latency_s=0.1,
                )
                self.cache[ask] = record
            records.append(record)
        return records, None


def test_held_out_failure_is_a_warning_and_never_changes_the_outcome():
    matrix = two_configs()
    demand = correctness_floor_demand()
    plan = build_two(matrix, demand)
    ids = ids_of(plan)

    results, _, _ = run_search(
        plan, matrix, demand, executor=HeldOutFails({cid: 1 for cid in ids})
    )

    assert results.confirmation.verdict == "SHIP"
    assert results.outcome == "RECOMMEND"
    assert results.headline["metrics"]["correctness"] == 0.0
    need = results.holdout_needs[0]
    assert need["status"] == "failed"
    assert need["needed"] is None
    assert (
        "held-out runs fail correctness (on your scenario set): "
        "the search estimate was optimistic" in results.warnings
    )


# ---------------------------------------------------------------- diagnostics / selection


def test_diagnostics_and_selection_note_are_filled():
    matrix = two_configs()
    demand = correctness_floor_demand()
    plan = build_two(matrix, demand)
    ids = ids_of(plan)

    results, _, _ = run_search(
        plan, matrix, demand, executor=FixedExecute({cid: 1 for cid in ids})
    )

    diagnostics = results.diagnostics
    assert set(diagnostics) == {"recommended", "incumbent", "pairing"}
    assert diagnostics["recommended"]["race"]["scenarios"] == len(RACE)
    assert diagnostics["recommended"]["race"]["seeds"] == 2
    assert diagnostics["recommended"]["held_out"]["scenarios"] == len(HELD_OUT)
    assert diagnostics["recommended"]["held_out"]["seeds"] == 3
    assert diagnostics["incumbent"] is None
    assert diagnostics["pairing"] is None

    assert results.selection_note is not None
    assert results.selection_note["K"] == len(results.leaderboard)
    assert results.selection_note["label"] == "indicative"


def build_two(matrix, demand):
    from fault_matrix.space import build_space

    return build_space(matrix, demand)
