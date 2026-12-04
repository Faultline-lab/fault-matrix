"""Racing must not read a transport/budget outage as evidence against configurations.

2026-11-23: the model gateway answered HTTP 402 for 108 of 160 round-1 runs and
racing eliminated 12 of 16 configurations as "incompatible", so the outcome was
NONE for configurations that were fine.
"""

from __future__ import annotations

import random

import pytest

from fault_matrix.demand import Demand
from fault_matrix.metrics import error_share, run_values
from fault_matrix.racing import Racing
from fault_matrix.records import Record
from fault_matrix.space import build_space
from fault_matrix.stats import weighted_mean


def make_demand() -> Demand:
    return Demand.model_validate(
        {"volume_per_month": 1000.0, "prefer": [{"metric": "correctness"}]}
    )


def fake_runner(asks, probs, errors=frozenset(), error="NON_ZERO_EXIT"):
    """Stand-in agent command: a seeded coin per run, or a runner error for that ask."""
    out = []
    for config_id, scenario, seed in asks:
        if (config_id, scenario, seed) in errors:
            out.append(Record(config_id, scenario, seed, error, 0, 0, 0, None, None))
            continue
        success = int(random.Random(f"{config_id}|{scenario}|{seed}").random() < probs[config_id])
        out.append(
            Record(config_id, scenario, seed, None, success, 0, 3, 0.01, 0.1)
        )
    return out


def race_of(count: int = 10) -> list[str]:
    return [f"s{i}" for i in range(count)]


def test_round_with_most_runs_erroring_eliminates_nobody_and_reports_the_stop():
    race = race_of()
    probs = {config_id: 0.9 for config_id in ("a", "b", "c", "d")}
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, make_demand(), seed=0)

    asks = racing.ask()
    assert len(asks) == 40  # 4 configs x 5 scenarios x 2 seeds
    # A global transport/budget stop: the first 7 of each config's 10 runs error,
    # i.e. 28 of 40 (70%) - the shape of the 108-of-160 field incident.
    errors = {ask for i, ask in enumerate(asks) if i % 10 < 7}
    racing.tell(fake_runner(asks, probs, errors=errors))

    assert racing.done
    assert sorted(racing.survivors) == ["a", "b", "c", "d"]
    assert not [e for e in racing.log.values() if e["status"] == "incompatible"]
    assert all(e["status"] == "stopped" for e in racing.log.values())
    assert racing.rounds_log[-1]["eliminated"] == {}
    assert racing.rounds_log[-1]["alive_after"] == 4
    assert racing.stop_reason is not None
    assert racing.stop_reason.startswith("stopped: 28 of 40 runs failed to run")
    assert "transport/budget errors" in racing.stop_reason
    assert "resume" in racing.stop_reason


def test_config_whose_runs_all_error_is_still_incompatible_when_others_succeed():
    race = race_of()
    probs = {"broken": 0.9, "a": 0.9, "b": 0.9}
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, make_demand(), seed=0)

    asks = racing.ask()
    errors = {ask for ask in asks if ask[0] == "broken"}
    assert len(errors) == 10
    racing.tell(fake_runner(asks, probs, errors=errors, error="TIMEOUT"))

    entry = racing.log["broken"]
    assert entry["status"] == "incompatible"
    assert entry["errors"] == ["TIMEOUT"]
    assert entry["share"] == 1.0
    assert "broken" not in racing.survivors
    # 10 of 40 runs errored: this is one broken config, not a global outage.
    assert racing.stop_reason is None


def test_errored_runs_score_as_missing_data_not_failures():
    """A config with 8 successes and 2 errored runs of 10 scores 8/8, not 8/10."""
    race = race_of(5)  # 5 scenarios x 2 seeds = 10 runs per config, one round
    probs = {"a": 1.0, "b": 0.3}
    weights = {s: 1.0 for s in race}
    racing = Racing(list(probs), race, weights, make_demand(), seed=0)

    asks = racing.ask()
    # Two errored runs in different scenarios, so "a" still has every scenario.
    errors = {("a", race[0], 0), ("a", race[1], 1)}
    records = fake_runner(asks, probs, errors=errors)
    assert error_share([r for r in records if r.config_id == "a"]) == 0.2
    racing.tell(records)

    # Every run counts towards the incompatibility share and the outage guard ...
    assert len(racing._records["a"]) == 10
    # ... but an errored run never reaches the scoring data.
    assert [r.success for r in racing._scored("a")] == [1] * 8
    assert all(r.error is None for r in racing._scored("a"))

    # "a" leads on 8/8 = 1.0, so "b" loses by 1.0 minus its own non-error mean.
    own_b = weighted_mean(
        run_values([r for r in records if r.config_id == "b"], "correctness", make_demand()),
        weights,
    )
    dropped = racing.log["b"]
    assert dropped["leader"] == "a"
    assert dropped["difference"] == pytest.approx(1.0 - own_b)
    assert "a" in racing.survivors


def test_outage_guard_stop_reaches_the_result_outcome():
    """The 402 field incident reported outcome NONE; it must carry the stop instead."""
    from test_search import EIGHT_CONFIGS, RACE, ToyExecute, demand_of, matrix_of, run_search

    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)

    class OutageExecute:
        """The toy agent command, failing 7 of every 10 runs like the 402 gateway."""

        def __init__(self, options):
            self.inner = ToyExecute(options)

        def __call__(self, asks):
            records, report = self.inner(asks)
            return [
                Record(r.config_id, r.scenario, r.seed, "NON_ZERO_EXIT", 0, 0, 0, None, None)
                if i % 10 < 7
                else r
                for i, r in enumerate(records)
            ], report

        def is_cached(self, ask):
            return self.inner.is_cached(ask)

    assert len(RACE) == 10
    results, _, calls = run_search(
        plan,
        matrix,
        demand,
        executor=OutageExecute({c.id: c.options for c in plan.configs}),
    )

    assert results.outcome == "PROVISIONAL"
    assert results.provisional is True
    assert results.searcher.stop_reason.startswith("stopped: 56 of 80 runs failed to run")
    assert results.recommendation.message.startswith("PROVISIONAL:")
    assert "transport/budget errors" in results.recommendation.message
    assert any(w.startswith("provisional: stopped:") for w in results.warnings)
    # Nothing was compared or confirmed, so nothing is claimed about a configuration.
    assert results.confirmation is None
    assert calls == []
