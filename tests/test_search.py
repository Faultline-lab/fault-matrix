"""Tests for the search driver: race, budget, decide, confirm, results (B4, B5, B8, B10, B12)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import faultgate.compare
import pytest

from fault_matrix import toy
from fault_matrix.demand import Demand, FactMust, load_demand
from fault_matrix.metrics import config_metrics
from fault_matrix.records import Record as RecordIn, compare_side, load_checks, record_from_sim
from fault_matrix.results import Results
from fault_matrix.runner import BatchReport
from fault_matrix.schemas import InputError, Limits, Matrix
from fault_matrix.search import search
from fault_matrix.space import build_space

from test_confirm import compare_result, dimension, stub

REPO_ROOT = Path(__file__).resolve().parents[1]
RACE = [f"r{i:02d}" for i in range(1, 11)]
HELD_OUT = ["h01", "h02"]
WEIGHTS = {scenario: 1.0 for scenario in RACE + HELD_OUT}

FACT_OPTIONS = {
    "harness": {"own": {}, "graph-a": {}, "legacy": {}},
    "model": {
        "m-local-a": {"residency": "onprem"},
        "m-local-b": {"residency": "onprem"},
        "m-eu": {"residency": "eu"},
        "m-us-1": {"residency": "us"},
        "m-us-2": {"residency": "us"},
    },
    "rules": {"v1": {}, "v2": {}, "v4": {}},
    "prompt": {"p1": {}, "p2": {}, "p4": {}},
}


def matrix_of(harness, model, rules, prompt, *, incumbent=None, seed=7, limits=None, exclude=None,
              evaluation=None):
    factors = {
        name: {option: FACT_OPTIONS[name][option] for option in options}
        for name, options in (
            ("harness", harness),
            ("model", model),
            ("rules", rules),
            ("prompt", prompt),
        )
    }
    raw = {
        "command": ["x"],
        "factors": factors,
        "scenarios": "scenarios.json",
        "search": {"searcher": "racing", "seed": seed},
    }
    if incumbent is not None:
        raw["incumbent"] = incumbent
    if exclude is not None:
        raw["exclude"] = exclude
    if limits is not None:
        raw["limits"] = limits
    if evaluation is not None:
        raw["evaluation"] = evaluation
    return Matrix.model_validate(raw)


def demand_of(prefer, *, musts=(), money=True, volume=50000):
    raw = {
        "volume_per_month": volume,
        "must": list(musts),
        "prefer": [{"metric": metric, **({} if tie is None else {"tie": tie})} for metric, tie in prefer],
    }
    if money:
        raw["money"] = {
            "value_per_success_usd": 1.0,
            "cost_per_failure_usd": 0.2,
            "cost_per_violation_usd": 50.0,
        }
    return Demand.model_validate(raw)


def expected_net_value(options, demand) -> float:
    exp = toy.expected(options)
    money = demand.money
    return demand.volume_per_month * (
        money.value_per_success_usd * exp["correctness"]
        - money.cost_per_failure_usd * (1 - exp["correctness"])
        - money.cost_per_violation_usd * exp["violation_rate"]
        - exp["cost_per_run_usd"]
    )


class ToyExecute:
    """execute() on fault_matrix.toy.simulate, with the toy's own run cache."""

    def __init__(self, options, on_run=None):
        self.options = options
        self.cache: dict = {}
        self.on_run = on_run

    def __call__(self, asks):
        records = []
        for ask in asks:
            record = self.cache.get(ask)
            if record is None:
                config_id, scenario, seed = ask
                sim = toy.simulate(self.options[config_id], scenario, seed)
                if self.on_run is not None:
                    self.on_run(ask, sim)
                record = record_from_sim(config_id, scenario, seed, sim)
                self.cache[ask] = record
            records.append(record)
        return records, None

    def is_cached(self, ask):
        return ask in self.cache


def run_search(
    plan,
    matrix,
    demand,
    *,
    race=RACE,
    held_out=HELD_OUT,
    smoke_ok=None,
    verdict="SHIP",
    compare=None,
    limits=None,
    executor=None,
    side_of=None,
    smoke_runs=(),
    smoke_mean_cost=None,
    smoke_spent=0.0,
    interval_metrics=None,
    judge_gate=None,
):
    options = {config.id: config.options for config in plan.configs}
    executor = executor or ToyExecute(options)
    calls = []
    if compare is None:
        def compare(baseline, candidate, seed=0):
            calls.append((baseline, candidate, seed))
            return compare_result(verdict)

    results = search(
        plan,
        race,
        held_out,
        WEIGHTS,
        matrix,
        demand,
        executor,
        side_of or (lambda config_id: [{"config": config_id, "seed": seed} for seed in (0, 1, 2)]),
        smoke_ok=list(options) if smoke_ok is None else smoke_ok,
        compare=compare,
        limits=limits or matrix.limits,
        is_cached=executor.is_cached,
        smoke_runs=smoke_runs,
        smoke_mean_cost=smoke_mean_cost,
        smoke_spent=smoke_spent,
        interval_metrics=interval_metrics,
        judge_gate=judge_gate,
    )
    return results, executor, calls


def assert_log_complete(results, plan):
    assert set(results.search_log) == {config.id for config in plan.configs}
    allowed = {
        "survived",
        "lost to leader",
        "failed must",
        "incompatible",
        "budget-cut",
        "stopped",
    }
    for config_id, entry in results.search_log.items():
        assert entry["status"] in allowed, (config_id, entry)


def assert_records_sorted_and_unique(results):
    keys = [(r.config_id, r.scenario, r.seed) for r in results.records]
    assert keys == sorted(set(keys))


def assert_results_round_trip(results):
    assert isinstance(results, Results)
    assert Results.model_validate(results.model_dump()).model_dump() == results.model_dump()


EIGHT_CONFIGS = (("own", "legacy"), ("m-us-2", "m-local-a", "m-eu", "m-us-1"), ("v1",), ("p1",))


# ------------------------------------------------------------------ B4 end to end


def test_b4_end_to_end_recommends_the_best_configuration():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("net_value_per_month", None),))
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 8

    results, _, calls = run_search(plan, matrix, demand)

    best_value = max(expected_net_value(c.options, demand) for c in plan.configs)
    best = {c.id for c in plan.configs if expected_net_value(c.options, demand) == best_value}
    assert results.outcome == "RECOMMEND"
    assert results.provisional is False
    assert results.recommendation.config_id in best
    assert results.confirmation.verdict == "SHIP"
    assert results.recommendation.keep_incumbent is False
    assert calls and calls[0][1][0]["config"] == results.recommendation.config_id
    assert results.inputs.sha256.keys() == {"matrix", "demand", "scenarios"}
    assert results.inputs.demand == demand.model_dump(by_alias=True, exclude_none=True)
    assert results.inputs.seed == matrix.search.seed
    assert results.factor_effects.note == "indicative"
    assert set(results.factor_effects.factors) == set(matrix.factors)
    assert_log_complete(results, plan)
    assert_records_sorted_and_unique(results)
    assert_results_round_trip(results)
    assert results.counts.configurations == 8
    assert results.configurations and len(results.metrics) == 9
    assert results.counts.runs_race > 0
    assert results.counts.runs_confirm == 2 * len(HELD_OUT) * 3


def test_an_uncalibrated_judge_gate_caps_a_ship_at_review():
    """Plan 7.3 rule g: with a judge and no calibration file the outcome is at most REVIEW."""
    from fault_matrix.judge import ship_gate

    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("net_value_per_month", None),))
    plan = build_space(matrix, demand)

    results, _, _ = run_search(plan, matrix, demand, judge_gate=ship_gate(None))

    assert results.confirmation.verdict == "REVIEW"
    assert results.confirmation.message.startswith("REVIEW:")
    assert "judge not calibrated" in results.confirmation.message
    assert results.confirmation.compare["verdict"] == "SHIP"


def test_the_recommendation_stores_the_runner_up_the_decision_computed():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", None),), money=False)
    plan = build_space(matrix, demand)

    results, _, _ = run_search(plan, matrix, demand)

    assert results.outcome == "RECOMMEND"
    assert results.runner_up is not None
    assert results.runner_up != results.recommendation.config_id
    assert results.runner_up in {config.id for config in plan.configs}
    assert results.model_dump()["runner_up"] == results.runner_up


def test_b4_smoke_dropouts_are_logged_but_never_run():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("net_value_per_month", None),))
    plan = build_space(matrix, demand)
    dropped = plan.configs[0].id

    results, executor, _ = run_search(
        plan, matrix, demand, smoke_ok=[c.id for c in plan.configs[1:]]
    )

    assert results.search_log[dropped]["status"] == "incompatible"
    assert results.search_log[dropped]["reason"] == "incompatible (smoke)"
    assert results.counts.incompatible_smoke == 1
    assert all(config_id != dropped for config_id, _, _ in executor.cache)
    assert_log_complete(results, plan)


# ------------------------------------------------------------------ B5 musts


def test_interval_metrics_passthrough_limits_the_leaderboard_bootstrap():
    """search forwards interval_metrics to decide: metrics outside the set get no interval."""
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of(
        (("net_value_per_month", None),),
        musts=({"metric": "correctness", "min": 0.85},),
    )
    plan = build_space(matrix, demand)

    results, _, _ = run_search(
        plan, matrix, demand, interval_metrics={"correctness"}
    )

    assert results.leaderboard
    for row in results.leaderboard:
        assert row.intervals["correctness"] is not None
        assert row.intervals["net_value_per_month"] is None
        assert row.intervals["calls_per_run"] is None


def test_b5_correctness_floor_configurations_are_never_recommended():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of(
        (("correctness", None),),
        musts=[{"metric": "correctness", "min": 0.85}],
    )
    plan = build_space(matrix, demand)

    results, _, _ = run_search(plan, matrix, demand)

    expected = {c.id: toy.expected(c.options)["correctness"] for c in plan.configs}
    broken = {config_id for config_id, value in expected.items() if value < 0.85}
    assert broken
    assert results.outcome in {"RECOMMEND", "UNDECIDED"}
    if results.recommendation.config_id is not None:
        assert expected[results.recommendation.config_id] >= 0.85
    rows = {row.config_id: row for row in results.leaderboard}
    for config_id in broken & rows.keys():
        assert rows[config_id].all_met is False


def test_b5_violation_must_gives_undecided_with_runs_needed():
    incumbent = {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"}
    matrix = matrix_of(
        ("own",), ("m-local-a", "m-local-b", "m-eu"), ("v1",), ("p1",), incumbent=incumbent
    )
    demand = load_demand(REPO_ROOT / "examples" / "toy" / "demand-safety.json")
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 3
    incumbent_id = next(c.id for c in plan.configs if c.options == incumbent)

    results, _, calls = run_search(plan, matrix, demand, race=RACE[:5])

    assert results.outcome == "UNDECIDED"
    assert results.provisional is False
    assert results.confirmation is None
    assert results.recommendation.config_id == incumbent_id
    assert results.recommendation.keep_incumbent is True
    assert "2995" in results.recommendation.message
    assert calls == []


# ------------------------------------------------------------------ B8 budget


def test_b8_budget_keeps_the_better_half_and_labels_the_rest():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", 0.5),))
    plan = build_space(matrix, demand)
    limits = Limits(max_runs=100, parallel=1, timeout_s=10)

    results, executor, _ = run_search(plan, matrix, demand, limits=limits)

    statuses = [entry["status"] for entry in results.search_log.values()]
    assert statuses.count("budget-cut") == 6
    assert statuses.count("survived") == 2
    # The confirmation would need 12 more runs; the cap is honoured, so the search
    # stops provisional instead of overrunning it on held-out data.
    assert results.counts.runs_started <= 100
    assert results.provisional is True
    assert results.outcome == "PROVISIONAL"
    assert results.confirmation is None
    assert "confirmation does not fit the budget" in results.recommendation.message
    assert results.counts.runs_started == len(executor.cache)
    assert results.counts.runs_cached == 0
    assert results.counts.runs_started + results.counts.runs_cached == len(executor.cache)

    round_one = [
        record
        for (config_id, scenario, seed), record in executor.cache.items()
        if scenario in RACE[:5]
    ]
    by_config = {}
    for record in round_one:
        by_config.setdefault(record.config_id, []).append(record)
    points = {
        config_id: config_metrics(records, WEIGHTS, demand)["correctness"]
        for config_id, records in by_config.items()
    }
    better = sorted(points, key=lambda cid: (-points[cid], cid))[:2]
    survived = {
        config_id
        for config_id, entry in results.search_log.items()
        if entry["status"] == "survived"
    }
    assert survived == set(better)


def test_b8_cost_budget_cuts_before_the_second_round():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", 0.5),))
    plan = build_space(matrix, demand)
    limits = Limits(max_cost_usd=0.5, parallel=1, timeout_s=10)

    results, _, _ = run_search(plan, matrix, demand, limits=limits)

    statuses = [entry["status"] for entry in results.search_log.values()]
    assert 0 < statuses.count("budget-cut") < 8
    assert results.provisional is False
    assert results.outcome == "RECOMMEND"


def test_b8_budget_too_small_stops_without_cuts_or_false_survivors():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    limits = Limits(max_runs=9, parallel=1, timeout_s=10)

    results, executor, calls = run_search(plan, matrix, demand, race=RACE[:5], limits=limits)

    assert results.outcome == "PROVISIONAL"
    assert results.provisional is True
    assert results.recommendation.config_id is None
    assert results.confirmation is None
    assert executor.cache == {}
    assert results.counts.runs_started == 0
    assert results.records == []
    statuses = [entry["status"] for entry in results.search_log.values()]
    assert "budget-cut" not in statuses
    assert statuses == ["stopped"] * len(plan.configs)
    assert {entry["reason"] for entry in results.search_log.values()} == {
        "budget stop before round 1"
    }
    assert calls == []


def test_b8_budget_stop_keeps_measured_survivors_untouched():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    # Round one (80 uncached runs) fits; round two needs 100 runs even for two survivors.
    limits = Limits(max_runs=99, parallel=1, timeout_s=10)

    results, _, _ = run_search(plan, matrix, demand, limits=limits)

    assert results.counts.runs_started == 80
    assert results.outcome == "PROVISIONAL"
    assert results.provisional is True
    assert results.recommendation.config_id is None
    statuses = [entry["status"] for entry in results.search_log.values()]
    assert statuses == ["survived"] * len(plan.configs)
    assert "budget-cut" not in statuses
    assert results.counts.runs_cached == 0


def test_b8_round_one_projects_the_smoke_cost_and_halves_the_field():
    """B8: the budget check before round 1 uses the smoke mean cost and spend."""
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", 0.5),))
    plan = build_space(matrix, demand)
    ids = [config.id for config in plan.configs]
    executor = FixedExecute({config_id: 1 for config_id in ids}, cost_usd=0.01)
    limits = Limits(max_cost_usd=0.5, parallel=1, timeout_s=10)

    results, executor, _ = run_search(
        plan,
        matrix,
        demand,
        limits=limits,
        executor=executor,
        smoke_runs=tuple(((config_id, RACE[0], 0), False) for config_id in ids),
        smoke_mean_cost=0.01,
        smoke_spent=0.08,
    )

    statuses = [entry["status"] for entry in results.search_log.values()]
    # Round 1 alone would cost 0.08 + 0.80; it halves the field instead of overrunning.
    assert statuses.count("budget-cut") == 4
    assert len(executor.cache) == 4 * 5 * 2
    assert results.provisional is True
    assert 0.08 + 0.01 * 36 <= limits.max_cost_usd


def test_confirmation_that_does_not_fit_the_budget_is_provisional():
    matrix = matrix_of(("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",))
    demand = demand_of((("correctness", 0.5),))
    plan = build_space(matrix, demand)
    ids = [config.id for config in plan.configs]
    # 2 configurations x 10 race scenarios x 2 seeds = 40 runs; confirmation needs 12 more.
    limits = Limits(max_runs=45, parallel=1, timeout_s=10)

    results, executor, calls = run_search(
        plan,
        matrix,
        demand,
        limits=limits,
        executor=FixedExecute({config_id: 1 for config_id in ids}),
    )

    assert results.outcome == "PROVISIONAL"
    assert results.provisional is True
    assert results.confirmation is None
    assert calls == []
    assert results.counts.runs_started <= 45
    assert "confirmation does not fit the budget" in results.recommendation.message


def test_confirmation_runner_stop_is_provisional():
    matrix = matrix_of(("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",))
    demand = demand_of((("correctness", 0.5),))
    plan = build_space(matrix, demand)
    ids = [config.id for config in plan.configs]
    inner = FixedExecute({config_id: 1 for config_id in ids})

    class ConfirmStopping:
        """Runs one held-out ask, then reports the runner's own stop."""

        def __call__(self, asks):
            if asks and asks[0][1] in HELD_OUT:
                return inner(asks[:1])[0], BatchReport(
                    results=[], started=1, spent_usd=0.0, stopped="max_cost_usd"
                )
            return inner(asks)

        def is_cached(self, ask):
            return inner.is_cached(ask)

    results, _, calls = run_search(plan, matrix, demand, executor=ConfirmStopping())

    assert results.outcome == "PROVISIONAL"
    assert results.provisional is True
    assert results.confirmation is None
    assert calls == []
    assert "runner stop (max_cost_usd) in confirmation" in results.recommendation.message


def input_files(tmp_path, names):
    files = {}
    for name in names:
        path = tmp_path / f"{name}.json"
        path.write_text(f'{{"{name}": true}}', encoding="utf-8")
        files[name] = path
    return files


def test_inputs_sha256_hashes_matrix_demand_scenarios_and_evaluation(tmp_path):
    matrix = matrix_of(
        ("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",),
        evaluation={"policy": "policy.json"},
    )
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    files = input_files(tmp_path, ("matrix", "demand", "scenarios", "policy"))

    results = search(
        plan,
        RACE[:5],
        HELD_OUT,
        WEIGHTS,
        matrix,
        demand,
        ToyExecute({config.id: config.options for config in plan.configs}),
        lambda config_id: [],
        smoke_ok=[config.id for config in plan.configs],
        compare=lambda baseline, candidate, seed=0: compare_result("SHIP"),
        limits=Limits(max_runs=9, parallel=1, timeout_s=10),
        sources=files,
    )

    assert results.inputs.sha256 == {
        name: hashlib.sha256(path.read_bytes()).hexdigest()
        for name, path in files.items()
    }
    assert results.provisional is True


def test_inputs_sha256_raises_when_a_source_is_missing(tmp_path):
    matrix = matrix_of(
        ("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",),
        evaluation={"policy": "policy.json"},
    )
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    files = input_files(tmp_path, ("matrix", "demand", "scenarios"))
    options = {config.id: config.options for config in plan.configs}

    with pytest.raises(InputError, match="policy"):
        search(
            plan,
            RACE[:5],
            HELD_OUT,
            WEIGHTS,
            matrix,
            demand,
            ToyExecute(options),
            lambda config_id: [],
            smoke_ok=list(options),
            compare=lambda baseline, candidate, seed=0: compare_result("SHIP"),
            limits=Limits(max_runs=9, parallel=1, timeout_s=10),
            sources=files,
        )


def test_inputs_sha256_without_sources_hashes_the_objects():
    matrix = matrix_of(
        ("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",),
        evaluation={"policy": "policy.json", "golden": "golden.json"},
    )
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    options = {config.id: config.options for config in plan.configs}

    results = search(
        plan,
        RACE[:5],
        HELD_OUT,
        WEIGHTS,
        matrix,
        demand,
        ToyExecute(options),
        lambda config_id: [],
        smoke_ok=list(options),
        compare=lambda baseline, candidate, seed=0: compare_result("SHIP"),
        limits=Limits(max_runs=9, parallel=1, timeout_s=10),
    )

    hashes = results.inputs.sha256
    assert set(hashes) == {"matrix", "demand", "scenarios", "policy", "golden"}
    assert hashes["policy"] == "not hashed (no source path)"
    assert hashes["golden"] == "not hashed (no source path)"
    canonical = json.dumps(
        matrix.model_dump(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    assert hashes["matrix"] == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert len(hashes["demand"]) == 64
    assert len(hashes["scenarios"]) == 64


# ------------------------------------------------------------------ B10 confirmation


INCUMBENT = {"harness": "own", "model": "m-us-2", "rules": "v1", "prompt": "p1"}


def incumbent_matrix():
    return matrix_of(
        ("own", "legacy"),
        ("m-us-2", "m-us-1"),
        ("v1",),
        ("p1",),
        incumbent=INCUMBENT,
        exclude=[{"harness": "legacy", "model": "m-us-2"}],
    )


def test_b10_incumbent_is_best_so_keep_the_incumbent():
    matrix = incumbent_matrix()
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 3
    assert plan.removed_by_exclude == 1
    incumbent_id = next(c.id for c in plan.configs if c.options == INCUMBENT)

    results, _, calls = run_search(plan, matrix, demand)

    assert results.outcome == "RECOMMEND"
    assert results.confirmation.verdict == "SKIPPED"
    assert results.recommendation.config_id == incumbent_id
    assert results.recommendation.keep_incumbent is True
    assert "keep the incumbent" in results.recommendation.message
    assert calls == []
    assert results.incumbent is not None
    assert results.incumbent.config_id == incumbent_id
    assert results.incumbent.all_met is True


@pytest.mark.parametrize("verdict", ["REVIEW", "BLOCK"])
def test_b10_review_and_block_keep_the_incumbent(verdict):
    incumbent = {"harness": "legacy", "model": "m-us-1", "rules": "v1", "prompt": "p1"}
    matrix = matrix_of(
        ("own", "legacy"),
        ("m-us-2", "m-us-1"),
        ("v1",),
        ("p1",),
        incumbent=incumbent,
        exclude=[{"harness": "legacy", "model": "m-us-2"}],
    )
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    incumbent_id = next(c.id for c in plan.configs if c.options == incumbent)

    stub_result = compare_result(
        verdict,
        violations=2,
        dimensions={"cost": dimension("WORSE", delta=0.75, budget=0.05)},
    )
    sides: list = []

    results, _, _ = run_search(
        plan,
        matrix,
        demand,
        compare=stub(sides, stub_result),
    )

    assert results.outcome == "RECOMMEND"
    assert results.confirmation.verdict == verdict
    assert results.confirmation.compare == stub_result
    assert results.confirmation.baseline == incumbent_id
    assert results.recommendation.config_id == incumbent_id
    assert results.recommendation.keep_incumbent is True
    assert "keep the incumbent" in results.recommendation.message
    # The stub really was called: incumbent as baseline, the top-ranked config as candidate.
    assert len(sides) == 1
    baseline_side, candidate_side, seed = sides[0]
    assert baseline_side[0]["config"] == incumbent_id
    assert candidate_side[0]["config"] == results.leaderboard[0].config_id
    assert candidate_side[0]["config"] != incumbent_id
    assert seed == matrix.search.seed
    if verdict == "BLOCK":
        assert "policy violations: 2" in results.recommendation.message
        assert "cost: WORSE" in results.recommendation.message


# ------------------------------------------------------------------ B12 held-out


def test_b12_no_race_record_uses_a_held_out_scenario():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("net_value_per_month", None),))
    plan = build_space(matrix, demand)

    results, _, _ = run_search(plan, matrix, demand)

    held_out = set(HELD_OUT)
    confirm_records = [r for r in results.records if r.scenario in held_out]
    race_records = [r for r in results.records if r.scenario not in held_out]
    assert {r.scenario for r in confirm_records} == held_out
    assert {r.seed for r in confirm_records} == {0, 1, 2}
    assert len({r.config_id for r in confirm_records}) == 2
    assert len(confirm_records) == 2 * len(HELD_OUT) * 3
    assert {r.scenario for r in race_records} <= set(RACE)
    assert race_records


# ------------------------------------------------------------------ early finish (B4)


class FixedExecute:
    """Deterministic records from a per-config success lookup, with its own cache."""

    def __init__(self, success, cost_usd=0.001):
        self.success = success
        self.cost_usd = cost_usd
        self.cache: dict = {}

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
                    success=self.success[config_id],
                    violation=0,
                    calls=1,
                    cost_usd=self.cost_usd,
                    latency_s=0.1,
                )
                self.cache[ask] = record
            records.append(record)
        return records, None

    def is_cached(self, ask):
        return ask in self.cache


def test_sole_survivor_is_measured_on_the_rest_of_the_race():
    matrix = matrix_of(("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 2
    winner, loser = plan.configs[0].id, plan.configs[1].id

    results, executor, _ = run_search(
        plan,
        matrix,
        demand,
        executor=FixedExecute({winner: 1, loser: 0}),
    )

    assert results.search_log[loser]["status"] == "lost to leader"
    assert results.search_log[loser]["round"] == 1
    assert results.outcome == "RECOMMEND"
    assert results.recommendation.config_id == winner
    assert results.leaderboard[0].config_id == winner
    assert results.leaderboard[0].metrics["correctness"] == 1.0
    # Round one covers five scenarios; the finishing run covers the other five.
    assert results.counts.runs_race == 2 * 5 * 2 + 1 * 5 * 2
    winner_runs = {(r.scenario, r.seed) for r in results.records if r.config_id == winner}
    assert winner_runs == {(scenario, seed) for scenario in RACE for seed in (0, 1)}
    assert len([r for r in results.records if r.config_id == loser]) == 5 * 2


def test_sole_survivor_not_finished_when_the_budget_runs_out():
    matrix = matrix_of(("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    winner, loser = plan.configs[0].id, plan.configs[1].id

    results, executor, _ = run_search(
        plan,
        matrix,
        demand,
        executor=FixedExecute({winner: 1, loser: 0}),
        limits=Limits(max_runs=25, parallel=1, timeout_s=10),
    )

    assert results.outcome == "PROVISIONAL"
    assert results.provisional is True
    assert results.recommendation.config_id is None
    assert results.counts.runs_race == 2 * 5 * 2
    assert all(scenario in RACE[:5] for _, scenario, _ in executor.cache)


def test_runner_stop_counts_from_the_batch_report_and_stops_active_configs():
    matrix = matrix_of(("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    options = {config.id: config.options for config in plan.configs}
    inner = FixedExecute({config_id: 1 for config_id in options})

    class StoppingExecute:
        """Runs half the batch, then reports the runner's own stop and started count."""

        def __call__(self, asks):
            records = inner(asks[::2])[0]
            return records, BatchReport(
                results=[], started=7, spent_usd=0.0, stopped="max_runs"
            )

        def is_cached(self, ask):
            return inner.is_cached(ask)

    results, _, _ = run_search(
        plan, matrix, demand, race=RACE[:5], executor=StoppingExecute()
    )

    assert results.counts.runs_started == 7  # BatchReport.started, not the 10 records
    assert results.outcome == "PROVISIONAL"
    assert results.provisional is True
    assert results.recommendation.config_id is None
    assert len(results.records) == 10
    assert {entry["status"] for entry in results.search_log.values()} == {"stopped"}
    assert {entry["reason"] for entry in results.search_log.values()} == {
        "runner stop (max_runs) in round 1"
    }


def test_none_outcome_uses_the_decision_reason():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)

    results, executor, _ = run_search(plan, matrix, demand, smoke_ok=[])

    assert results.outcome == "NONE"
    assert results.recommendation.config_id is None
    assert results.recommendation.message == "NONE: no configuration was fully measured"
    assert executor.cache == {}


def test_undecided_message_carries_runs_needed_and_estimate_labels(monkeypatch):
    import fault_matrix.search as search_module
    from fault_matrix.decide import Decision

    stub = Decision(
        outcome="UNDECIDED",
        candidate=None,
        runner_up=None,
        leaderboard=[],
        runs_needed={"correctness": 1234, "violation_rate": 400},
        estimates={"correctness": "estimate", "calls_per_run": "cannot tell at any n"},
    )
    monkeypatch.setattr(search_module, "decide", lambda *args, **kwargs: stub)

    matrix = matrix_of(("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)

    results, _, _ = run_search(plan, matrix, demand, race=RACE[:5])

    message = results.recommendation.message
    assert results.outcome == "UNDECIDED"
    assert "correctness 1234 (estimate)" in message
    assert "violation_rate 400" in message
    assert "violation_rate 400 (estimate)" not in message
    assert "cannot tell at any n: calls_per_run" in message


# ------------------------------------------------------------------ searcher provenance


def test_racing_results_carry_the_racing_searcher_info():
    matrix = incumbent_matrix()
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)

    results, _, _ = run_search(plan, matrix, demand)

    assert results.searcher is not None
    assert results.searcher.name == "racing"
    assert results.searcher.version is None
    assert results.searcher.seed == matrix.search.seed
    assert results.searcher.seconds_per_trial is None


# ------------------------------------------------------------------ determinism


def test_two_identical_searches_give_identical_results():
    matrix = incumbent_matrix()
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)

    first, _, _ = run_search(plan, matrix, demand)
    second, _, _ = run_search(plan, matrix, demand)

    first_data, second_data = first.model_dump(), second.model_dump()
    first_data["inputs"].pop("created_utc")
    second_data["inputs"].pop("created_utc")
    assert first_data == second_data


# ------------------------------------------------------------------ real compare


def test_real_faultgate_compare_on_simulated_traces(tmp_path):
    matrix = matrix_of(("own",), ("m-us-2", "m-local-a", "m-eu", "m-us-1"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    options = {c.id: c.options for c in plan.configs}
    paths: dict[str, dict[int, list]] = {}

    def on_run(ask, sim):
        config_id, scenario, seed = ask
        if scenario in HELD_OUT:
            path = tmp_path / config_id / scenario / f"{seed}.json"
            toy.write_trace(str(path), options[config_id], scenario, seed, sim)
            paths.setdefault(config_id, {}).setdefault(seed, []).append(path)

    executor = ToyExecute(options, on_run=on_run)
    checks = load_checks(matrix, tmp_path / "matrix.json")

    results = search(
        plan,
        RACE[:5],
        HELD_OUT,
        WEIGHTS,
        matrix,
        demand,
        executor,
        lambda config_id: compare_side(paths[config_id], checks),
        smoke_ok=list(options),
        compare=faultgate.compare.compare,
        limits=matrix.limits,
        is_cached=executor.is_cached,
    )

    confirmation = results.confirmation
    assert confirmation is not None
    assert confirmation.verdict in {"SHIP", "REVIEW", "BLOCK"}
    assert confirmation.compare is not None
    assert confirmation.compare["verdict"] == confirmation.verdict
    assert confirmation.compare["seed"] == matrix.search.seed
    assert results.recommendation.message == confirmation.message
    if confirmation.verdict == "BLOCK":
        assert results.recommendation.config_id is None
    else:
        assert results.recommendation.config_id == results.leaderboard[0].config_id
    assert results.outcome == "RECOMMEND"


# ------------------------------------------------------------------ results provenance (CLI review)


def test_inputs_demand_stores_the_in_alias_and_round_trips():
    """A demand with fact musts is stored with the JSON alias `in` and validates back."""
    matrix = matrix_of(("own",), ("m-local-a", "m-eu", "m-us-1"), ("v1",), ("p1",))
    demand = load_demand(REPO_ROOT / "examples" / "toy" / "demand.json")
    assert any(isinstance(must, FactMust) for must in demand.must)
    plan = build_space(matrix, demand)

    results, _, _ = run_search(plan, matrix, demand, race=RACE[:5])

    raw = results.inputs.demand
    assert raw["must"][0]["in"] == ["onprem", "eu"]
    assert "in_" not in raw["must"][0]
    assert Demand.model_validate(raw) == demand


def test_inputs_store_weights_and_the_race_split(tmp_path):
    from fault_matrix.results import read_results, write_results

    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)

    results, _, _ = run_search(plan, matrix, demand, race=RACE[:5])

    assert results.inputs.weights == WEIGHTS
    assert results.inputs.race == RACE[:5]
    assert results.inputs.held_out == HELD_OUT
    path = tmp_path / ".fault-matrix" / "results.json"
    write_results(path, results)
    loaded = read_results(path)
    assert loaded.inputs.weights == WEIGHTS
    assert loaded.inputs.race == RACE[:5]
    assert loaded.inputs.held_out == HELD_OUT


def test_leaderboard_lists_a_config_dropped_in_the_final_round():
    """B12: every fully measured configuration is on the leaderboard, not only survivors."""
    matrix = matrix_of(("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    winner, loser = plan.configs[0].id, plan.configs[1].id

    results, _, _ = run_search(
        plan,
        matrix,
        demand,
        race=RACE[:5],
        executor=FixedExecute({winner: 1, loser: 0}),
    )

    assert results.search_log[loser]["status"] == "lost to leader"
    assert {row.config_id for row in results.leaderboard} == {winner, loser}


def test_counts_runs_race_counts_unique_runs_across_rounds():
    """Round two re-asks round-one scenarios from the cache; every run is counted once."""
    matrix = matrix_of(("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",))
    demand = demand_of((("correctness", 0.5),))
    plan = build_space(matrix, demand)
    ids = [config.id for config in plan.configs]

    results, executor, _ = run_search(
        plan, matrix, demand, executor=FixedExecute({config_id: 1 for config_id in ids})
    )

    assert results.counts.runs_started == len(executor.cache)
    assert results.counts.runs_cached == 0
    assert results.counts.runs_race == len(ids) * len(RACE) * 2
    race_set = set(RACE)
    assert results.counts.runs_race == len(
        {(r.config_id, r.scenario, r.seed) for r in results.records if r.scenario in race_set}
    )


def test_counts_are_unique_and_honest_on_a_second_identical_run():
    """Two rounds, then the same search again: no run is counted twice."""
    matrix = matrix_of(("own",), ("m-us-2", "m-us-1"), ("v1",), ("p1",))
    demand = demand_of((("correctness", 0.5),))
    plan = build_space(matrix, demand)
    ids = [config.id for config in plan.configs]
    executor = FixedExecute({config_id: 1 for config_id in ids})
    # Smoke shares (race[0], seed 0) with round one; one extra key is smoke-only.
    smoke_runs = tuple(
        [((cid, RACE[0], 0), False) for cid in ids]
        + [((cid, "smoke-only", 0), False) for cid in ids]
    )

    first, _, _ = run_search(
        plan, matrix, demand, executor=executor, smoke_runs=smoke_runs
    )
    unique = len(executor.cache) + len(ids)
    assert first.counts.runs_started == unique
    assert first.counts.runs_cached == 0
    assert first.counts.runs_started + first.counts.runs_cached == unique

    second, _, _ = run_search(
        plan, matrix, demand, executor=executor,
        smoke_runs=tuple((ask, True) for ask, _ in smoke_runs),
    )
    assert second.counts.runs_started == 0
    assert second.counts.runs_cached == unique
    assert second.counts.runs_started + second.counts.runs_cached == unique


def test_search_stores_racing_rounds_from_the_racing_code():
    """S4: results.racing_rounds is the racing code's own round log."""
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("net_value_per_month", None),))
    plan = build_space(matrix, demand)
    dropped = plan.configs[0].id

    # One configuration fails smoke, so its log entry must stay out of racing.
    results, _, _ = run_search(
        plan, matrix, demand, smoke_ok=[c.id for c in plan.configs[1:]]
    )

    rounds = results.racing_rounds
    assert rounds
    eliminated: dict[str, int] = {}
    for entry in rounds:
        for reason, count in entry["eliminated"].items():
            eliminated[reason] = eliminated.get(reason, 0) + count
    smoke = {
        config_id
        for config_id, item in results.search_log.items()
        if item["status"] == "incompatible" and item["reason"] == "incompatible (smoke)"
    }
    assert smoke == {dropped}
    # Two-way: every log status outside smoke and "survived" was counted in a
    # round, and every round reason is one of those statuses.
    expected: dict[str, int] = {}
    for config_id, item in results.search_log.items():
        if config_id in smoke or item["status"] == "survived":
            continue
        expected[item["status"]] = expected.get(item["status"], 0) + 1
    assert eliminated == expected
    assert rounds[-1]["alive_after"] == sum(
        1 for item in results.search_log.values() if item["status"] == "survived"
    )
