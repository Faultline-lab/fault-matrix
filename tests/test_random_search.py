"""Tests for the RandomSearcher baseline (M3 wave 2 task R)."""

from __future__ import annotations

from fault_matrix import toy
from fault_matrix.demand import Demand
from fault_matrix.random_search import RandomSearcher, make_random_searcher
from fault_matrix.records import Record, record_from_sim
from fault_matrix.schemas import Limits, Matrix
from fault_matrix.search import FINALISTS, Searcher, search
from fault_matrix.space import build_space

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

EIGHT_CONFIGS = (("own", "legacy"), ("m-us-2", "m-local-a", "m-eu", "m-us-1"), ("v1",), ("p1",))


def searcher_of(config_ids, race, demand, seed=0):
    """A RandomSearcher that weighs every race scenario equally."""
    return RandomSearcher(config_ids, race, {scenario: 1.0 for scenario in race}, demand, seed)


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


def compare_result(verdict: str = "SHIP") -> dict:
    return {
        "verdict": verdict,
        "exit_code": 1 if verdict == "BLOCK" else 0,
        "seed": 0,
        "resamples": 2000,
        "ci_level": 0.95,
        "n": 3,
        "runs": {"baseline": 3, "candidate": 3},
        "dimensions": {
            "correctness": {
                "baseline": 0.5,
                "candidate": 0.6,
                "delta": 0.0,
                "ci": [0.0, 0.1],
                "budget": 0.05,
                "gates": True,
                "label": "SAME",
                "scenarios_needed": None,
                "unit": "rate",
                "note": None,
            }
        },
        "safety": {
            "violations": 0,
            "budget": 0.0,
            "verdict": "PASS",
        },
    }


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


def make_mock_record(config_id: str, scenario: str, seed: int, *, success: int = 1,
                     violation: int = 0, calls: int = 1, cost_usd: float = 0.01,
                     latency_s: float = 0.1, error: str | None = None) -> Record:
    return Record(
        config_id=config_id,
        scenario=scenario,
        seed=seed,
        error=error,
        success=success if error is None else 0,
        violation=violation if error is None else 0,
        calls=calls if error is None else 0,
        cost_usd=cost_usd if error is None else None,
        latency_s=latency_s if error is None else None,
    )


# ------------------------------------------------------------------ Protocol compliance


def test_searcher_protocol_compliance():
    demand = demand_of((("correctness", None),))
    searcher = RandomSearcher(
        ["cfg_a", "cfg_b"], RACE[:3], {s: 1.0 for s in RACE[:3]}, demand, 42
    )

    assert isinstance(searcher, Searcher)
    assert searcher.name == "random"
    assert searcher.version is None
    assert searcher.seconds_per_trial is None
    assert searcher.done is False
    assert searcher.stop_reason is None


# ------------------------------------------------------------------ 1. Seeded order reproducible & covers each config once


def test_seeded_order_reproducible_and_covers_each_config_once():
    config_ids = [f"cfg_{i:02d}" for i in range(12)]
    demand = demand_of((("correctness", None),))

    s1 = searcher_of(config_ids, RACE[:2], demand, seed=42)
    s2 = searcher_of(config_ids, RACE[:2], demand, seed=42)

    # Identical seed -> identical order
    assert s1._order == s2._order

    # Covers each config once
    assert len(s1._order) == len(config_ids)
    assert set(s1._order) == set(config_ids)

    # Exhaust both searchers: sequence of asks must be identical
    asked_1 = []
    while True:
        batch = s1.ask()
        if not batch:
            break
        asked_1.append(batch[0][0])

    asked_2 = []
    while True:
        batch = s2.ask()
        if not batch:
            break
        asked_2.append(batch[0][0])

    assert asked_1 == asked_2
    assert asked_1 == s1._order
    assert len(asked_1) == len(config_ids)
    assert set(asked_1) == set(config_ids)
    assert s1.done is True
    assert s2.done is True

    # Different seed -> different permutation, still covers all
    s3 = searcher_of(config_ids, RACE[:2], demand, seed=999)
    assert s3._order != s1._order
    assert set(s3._order) == set(config_ids)


# ------------------------------------------------------------------ 2. Each ask = one config x every race scenario x seeds 0,1


def test_each_ask_one_config_x_every_race_scenario_x_seeds_0_1():
    race = ["scen_a", "scen_b", "scen_c", "scen_d"]
    config_ids = ["cfg_1", "cfg_2"]
    demand = demand_of((("correctness", None),))

    searcher = searcher_of(config_ids, race, demand, seed=7)

    # First ask: one config, every race scenario x seeds 0,1
    batch_1 = searcher.ask()
    assert len(batch_1) == len(race) * 2
    cfg_first = batch_1[0][0]
    expected_batch_1 = [(cfg_first, scenario, s) for scenario in race for s in (0, 1)]
    assert batch_1 == expected_batch_1
    assert searcher.done is False

    # Second ask: the second config
    batch_2 = searcher.ask()
    assert len(batch_2) == len(race) * 2
    cfg_second = batch_2[0][0]
    assert cfg_second != cfg_first
    expected_batch_2 = [(cfg_second, scenario, s) for scenario in race for s in (0, 1)]
    assert batch_2 == expected_batch_2
    assert searcher.done is False

    # Third ask: all asked, returns [] and sets done = True
    batch_3 = searcher.ask()
    assert batch_3 == []
    assert searcher.done is True

    # Subsequent asks remain [] and done
    assert searcher.ask() == []
    assert searcher.done is True


# ------------------------------------------------------------------ 3. stop("budget") -> remaining "budget-cut"


def test_stop_budget_marks_remaining_budget_cut():
    race = ["scen_1", "scen_2"]
    config_ids = ["c0", "c1", "c2", "c3", "c4"]
    demand = demand_of((("correctness", None),))

    searcher = searcher_of(config_ids, race, demand, seed=1)

    # Ask the first config and tell its records
    batch_1 = searcher.ask()
    c_told = batch_1[0][0]
    records = [
        make_mock_record(c_told, scenario, seed, success=1)
        for scenario in race
        for seed in (0, 1)
    ]
    searcher.tell(records)

    # Budget stop
    searcher.stop("budget")
    assert searcher.done is True
    assert searcher.stop_reason == "budget"
    assert searcher.ask() == []

    log = searcher.log()
    assert set(log.keys()) == set(config_ids)

    # Told config is proposed
    assert log[c_told]["status"] == "proposed"
    assert log[c_told]["trials"] == len(records)
    assert log[c_told]["mean"] == 1.0
    assert log[c_told]["round"] is None
    assert log[c_told]["reason"] == "proposed"

    # All unrun configs are budget-cut
    for cid in config_ids:
        if cid == c_told:
            continue
        entry = log[cid]
        assert entry["status"] == "budget-cut"
        assert entry["round"] is None
        assert entry["reason"] == "budget stop"


def test_stop_non_budget_marks_remaining_never_proposed():
    race = ["scen_1", "scen_2"]
    config_ids = ["c0", "c1", "c2"]
    demand = demand_of((("correctness", None),))

    searcher = searcher_of(config_ids, race, demand, seed=1)
    searcher.stop("interrupted")
    assert searcher.done is True
    assert searcher.stop_reason == "interrupted"

    log = searcher.log()
    for cid in config_ids:
        assert log[cid]["status"] == "never proposed"
        assert log[cid]["round"] is None
        assert log[cid]["reason"] == "never proposed"


# ------------------------------------------------------------------ 4. Finalists top FINALISTS by first-preference point estimate


def test_finalists_top_finalists_by_first_preference_point_estimate():
    race = ["s1", "s2"]
    demand = demand_of((("correctness", None),))
    # 8 configs: points on correctness from 0.2 to 0.95
    success_rates = {
        "cfg_0": 0.20,
        "cfg_1": 0.50,
        "cfg_2": 0.90,
        "cfg_3": 0.40,
        "cfg_4": 0.80,
        "cfg_5": 0.70,
        "cfg_6": 0.95,
        "cfg_7": 0.30,
    }
    config_ids = list(success_rates)
    searcher = searcher_of(config_ids, race, demand, seed=0)

    # Tell records for all configs
    for cid, rate in success_rates.items():
        # 100 runs with int(rate * 100) successes so point estimate equals rate
        recs = [
            make_mock_record(cid, "s1", i, success=1 if i < int(rate * 100) else 0)
            for i in range(100)
        ]
        searcher.tell(recs)

    finalists = searcher.finalists()
    assert len(finalists) == FINALISTS
    # Top 5 by correctness: cfg_6 (0.95), cfg_2 (0.90), cfg_4 (0.80), cfg_5 (0.70), cfg_1 (0.50)
    assert finalists == ["cfg_6", "cfg_2", "cfg_4", "cfg_5", "cfg_1"]


def test_finalists_id_tiebreak():
    race = ["s1"]
    demand = demand_of((("correctness", None),))
    # Three configs with identical correctness (1.0)
    configs = ["cfg_z", "cfg_a", "cfg_m"]
    searcher = searcher_of(configs, race, demand, seed=0)
    for cid in configs:
        searcher.tell([make_mock_record(cid, "s1", 0, success=1)])

    finalists = searcher.finalists()
    # Sorted alphabetically by ID when point estimates tie
    assert finalists == ["cfg_a", "cfg_m", "cfg_z"]


def test_finalists_unknown_point_estimate_last():
    race = ["s1"]
    demand = demand_of((("correctness", None),))
    configs = ["cfg_ok", "cfg_err"]
    searcher = searcher_of(configs, race, demand, seed=0)

    # cfg_ok has a valid run
    searcher.tell([make_mock_record("cfg_ok", "s1", 0, success=1)])
    # cfg_err has an error run (point estimate is None)
    searcher.tell([make_mock_record("cfg_err", "s1", 0, error="TIMEOUT")])

    finalists = searcher.finalists()
    assert finalists == ["cfg_ok", "cfg_err"]


def test_finalists_lower_better_metric():
    race = ["s1"]
    # Preference: cost_per_run_usd (lower is better)
    demand = demand_of((("cost_per_run_usd", None),), money=False)
    costs = {"c1": 0.05, "c2": 0.01, "c3": 0.10, "c4": 0.02, "c5": 0.04, "c6": 0.03}
    searcher = searcher_of(list(costs), race, demand, seed=0)
    for cid, cost in costs.items():
        searcher.tell([make_mock_record(cid, "s1", 0, cost_usd=cost)])

    finalists = searcher.finalists()
    assert len(finalists) == FINALISTS
    # Lowest cost first: c2 (0.01), c4 (0.02), c6 (0.03), c5 (0.04), c1 (0.05)
    assert finalists == ["c2", "c4", "c6", "c5", "c1"]


def test_finalists_fewer_than_max():
    race = ["s1"]
    demand = demand_of((("correctness", None),))
    searcher = searcher_of(["c1", "c2"], race, demand, seed=0)
    searcher.tell([make_mock_record("c1", "s1", 0, success=1)])
    searcher.tell([make_mock_record("c2", "s1", 0, success=0)])

    finalists = searcher.finalists()
    assert finalists == ["c1", "c2"]


# ------------------------------------------------------------------ 5. End to end through search.search


def test_end_to_end_search_with_random_searcher():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 8

    options = {c.id: c.options for c in plan.configs}
    executor = ToyExecute(options)
    race = RACE[:5]

    searcher_factory = make_random_searcher(
        race=race,
        demand=demand,
        weights=WEIGHTS,
        seed=matrix.search.seed,
    )

    results = search(
        plan,
        race,
        HELD_OUT,
        WEIGHTS,
        matrix,
        demand,
        executor,
        lambda config_id: [{"config": config_id, "seed": seed} for seed in (0, 1, 2)],
        smoke_ok=list(options),
        compare=lambda baseline, candidate, seed=0: compare_result("SHIP"),
        limits=matrix.limits,
        is_cached=executor.is_cached,
        searcher_factory=searcher_factory,
    )

    # Searcher metadata
    assert results.searcher is not None
    assert results.searcher.name == "random"
    assert results.searcher.version is None
    assert results.searcher.seconds_per_trial is None
    assert results.searcher.seed == matrix.search.seed
    assert results.searcher.stop_reason is None

    # Leaderboard has finalists ONLY
    leaderboard_ids = [row.config_id for row in results.leaderboard]
    assert 0 < len(leaderboard_ids) <= FINALISTS

    finalist_log_ids = [
        cid for cid, entry in results.search_log.items()
        if entry.get("status") == "finalist"
    ]
    assert len(finalist_log_ids) <= FINALISTS
    assert set(leaderboard_ids).issubset(set(finalist_log_ids))

    # Proposed non-finalists must have status "proposed"
    proposed_log_ids = [
        cid for cid, entry in results.search_log.items()
        if entry.get("status") == "proposed"
    ]
    assert len(proposed_log_ids) == len(plan.configs) - len(finalist_log_ids)
    for cid in proposed_log_ids:
        entry = results.search_log[cid]
        assert entry["trials"] == len(race) * 2
        assert entry["mean"] is not None

    # Never "lost to leader" for smac/random
    assert all(entry.get("status") != "lost to leader" for entry in results.search_log.values())

    # Successful outcome and recommendation
    assert results.outcome in ("RECOMMEND", "UNDECIDED")
    if results.outcome == "RECOMMEND":
        assert results.recommendation.config_id in finalist_log_ids
        assert results.confirmation.verdict == "SHIP"


def test_end_to_end_search_budget_stop():
    matrix = matrix_of(*EIGHT_CONFIGS)
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 8

    options = {c.id: c.options for c in plan.configs}
    executor = ToyExecute(options)
    race = RACE[:5]

    # Reserve is FINALISTS (5) * len(race) (5) * 2 = 50 runs.
    # Each proposed config takes 10 runs.
    # With max_runs = 75:
    # batch 1: uncached 10 + reserve 50 = 60 <= 75 -> runs
    # batch 2: uncached 10 + started 10 + reserve 50 = 70 <= 75 -> runs
    # batch 3: uncached 10 + started 20 + reserve 50 = 80 > 75 -> budget stop!
    limits = Limits(max_runs=75)

    searcher_factory = make_random_searcher(
        race=race,
        demand=demand,
        weights=WEIGHTS,
        seed=matrix.search.seed,
    )

    results = search(
        plan,
        race,
        HELD_OUT,
        WEIGHTS,
        matrix,
        demand,
        executor,
        lambda config_id: [{"config": config_id, "seed": seed} for seed in (0, 1, 2)],
        smoke_ok=list(options),
        compare=lambda baseline, candidate, seed=0: compare_result("SHIP"),
        limits=limits,
        is_cached=executor.is_cached,
        searcher_factory=searcher_factory,
    )

    assert results.searcher is not None
    assert results.searcher.name == "random"
    assert results.searcher.stop_reason == "budget"

    # Exactly 2 configs were evaluated before the budget stop
    finalist_log_ids = [
        cid for cid, entry in results.search_log.items()
        if entry.get("status") == "finalist"
    ]
    budget_cut_ids = [
        cid for cid, entry in results.search_log.items()
        if entry.get("status") == "budget-cut"
    ]
    assert len(finalist_log_ids) == 2
    assert len(budget_cut_ids) == 6

    # Leaderboard has only the finalists
    leaderboard_ids = [row.config_id for row in results.leaderboard]
    assert set(leaderboard_ids) == set(finalist_log_ids)


# ------------------------------------------------------------------ 6. Helper & close


def test_factory_and_close():
    race = ["r1"]
    demand = demand_of((("correctness", None),))
    factory = make_random_searcher(race, {scenario: 1.0 for scenario in race}, demand, 123)
    searcher = factory(["cfg_1", "cfg_2"])

    assert isinstance(searcher, RandomSearcher)
    assert searcher.name == "random"
    # close should execute cleanly without error
    searcher.close()
