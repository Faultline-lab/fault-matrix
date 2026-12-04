"""Tests for the model-search path: Searcher protocol, ask/tell, budget, finalists, log."""

from __future__ import annotations

from fault_matrix.demand import Demand
from fault_matrix.results import Results
from fault_matrix.runner import BatchReport
from fault_matrix.schemas import Limits
from fault_matrix.search import FINALISTS, Searcher, search
from fault_matrix.space import build_space

from test_confirm import compare_result
from test_search import HELD_OUT, RACE, WEIGHTS, ToyExecute, demand_of, matrix_of


class StubSearcher:
    """A scripted Searcher: fixed batches, finalists and log."""

    name = "random"
    version = None

    def __init__(
        self, config_ids, batches, *, finalists=(), log=None, seconds_per_trial=None
    ):
        self.config_ids = list(config_ids)
        self.batches = [list(batch) for batch in batches]
        self._finalists = list(finalists)
        self._log = (
            log
            if log is not None
            else {
                config_id: {
                    "status": "proposed",
                    "round": None,
                    "reason": "proposed",
                }
                for config_id in config_ids
            }
        )
        self.seconds_per_trial = seconds_per_trial
        self.done = False
        self.stop_reason = None
        self.index = 0
        self.told = []
        self.stopped_with = None
        self.closed = False

    def ask(self):
        if self.index >= len(self.batches):
            self.done = True
            if self.stop_reason is None:
                self.stop_reason = "nothing new to propose"
            return []
        batch = self.batches[self.index]
        self.index += 1
        return list(batch)

    def tell(self, records):
        assert len(records) == len(self.batches[self.index - 1])
        self.told.append(list(records))

    def stop(self, reason):
        self.done = True
        self.stop_reason = self.stopped_with = reason

    def finalists(self):
        return list(self._finalists)

    def log(self):
        return {config_id: dict(entry) for config_id, entry in self._log.items()}

    def close(self):
        self.closed = True


def run_model_search(
    plan,
    matrix,
    demand,
    factory,
    *,
    race=RACE,
    executor=None,
    smoke_ok=None,
    limits=None,
    compare=None,
):
    options = {config.id: config.options for config in plan.configs}
    executor = executor or ToyExecute(options)
    results = search(
        plan,
        race,
        HELD_OUT,
        WEIGHTS,
        matrix,
        demand,
        executor,
        lambda config_id: [
            {"config": config_id, "seed": seed} for seed in (0, 1, 2)
        ],
        smoke_ok=list(options) if smoke_ok is None else smoke_ok,
        compare=compare or (lambda baseline, candidate, seed=0: compare_result("SHIP")),
        limits=limits or matrix.limits,
        is_cached=executor.is_cached,
        searcher_factory=factory,
    )
    return results, executor


def test_asks_run_and_are_told():
    matrix = matrix_of(("own",), ("m-us-2", "m-local-a"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    a, b = sorted(config.id for config in plan.configs)
    batches = [
        [(cid, scenario, seed) for scenario in RACE for seed in (0, 1)]
        for cid in (a, b)
    ]
    made = {}

    def factory(config_ids):
        made["s"] = StubSearcher(
            config_ids, batches, finalists=(a, b), seconds_per_trial=0.5
        )
        return made["s"]

    results, executor = run_model_search(plan, matrix, demand, factory)

    searcher = made["s"]
    assert isinstance(searcher, Searcher)
    assert searcher.config_ids == sorted([a, b])
    assert [len(told) for told in searcher.told] == [len(batches[0]), len(batches[1])]
    assert {record.config_id for record in searcher.told[0]} == {a}
    assert {record.config_id for record in searcher.told[1]} == {b}
    assert set(batches[0] + batches[1]) <= set(executor.cache)
    assert searcher.closed

    assert isinstance(results, Results)
    assert results.searcher is not None
    assert results.searcher.name == "random"
    assert results.searcher.version is None
    assert results.searcher.seed == matrix.search.seed
    assert results.searcher.stop_reason == "nothing new to propose"
    assert results.searcher.seconds_per_trial == 0.5
    assert results.provisional is False


def test_budget_stop_before_anything_measured_is_provisional():
    matrix = matrix_of(("own",), ("m-us-2", "m-local-a"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    ids = sorted(config.id for config in plan.configs)
    made = {}

    def factory(config_ids):
        made["s"] = StubSearcher(config_ids, [[(ids[0], RACE[0], 0)]], finalists=())
        return made["s"]

    # The reserve alone (FINALISTS x race x seeds) does not fit 10 runs.
    results, executor = run_model_search(
        plan,
        matrix,
        demand,
        factory,
        race=RACE[:5],
        limits=Limits(max_runs=10, parallel=1, timeout_s=10),
    )

    searcher = made["s"]
    assert searcher.stopped_with == "budget"
    assert executor.cache == {}
    # CTO: a recommendation on nothing measured is provisional, not a normal stop.
    assert results.provisional is True
    assert results.outcome == "PROVISIONAL"
    assert results.recommendation.message == (
        "PROVISIONAL: search stopped before the race completed: "
        "budget too small to compare configurations (0 fully measured)"
    )
    assert results.counts.runs_started == 0
    assert results.searcher.stop_reason == (
        "budget too small to compare configurations (0 fully measured)"
    )
    assert searcher.closed


def test_budget_stop_with_one_fully_measured_finalist_is_provisional():
    matrix = matrix_of(("own",), ("m-us-2", "m-local-a"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    a, b = sorted(config.id for config in plan.configs)
    batches = [
        [(cid, scenario, seed) for scenario in RACE for seed in (0, 1)]
        for cid in (a, b)
    ]

    def factory(config_ids):
        return StubSearcher(config_ids, batches, finalists=(a,))

    # Batch one (20 runs) and the 100-run reserve fit 125; batch two does not.
    results, executor = run_model_search(
        plan,
        matrix,
        demand,
        factory,
        limits=Limits(max_runs=125, parallel=1, timeout_s=10),
    )

    assert len(executor.cache) == 20, "exactly one configuration ran its full race"
    assert results.provisional is True
    assert results.outcome == "PROVISIONAL"
    assert results.recommendation.message.endswith(
        "budget too small to compare configurations (1 fully measured)"
    )
    assert results.searcher.stop_reason == (
        "budget too small to compare configurations (1 fully measured)"
    )
    assert results.warnings[0].startswith("provisional: ")


def test_budget_stop_with_two_fully_measured_finalists_is_not_provisional():
    matrix = matrix_of(("own",), ("m-us-2", "m-local-a"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    a, b = sorted(config.id for config in plan.configs)
    batches = [
        [(cid, scenario, seed) for scenario in RACE for seed in (0, 1)]
        for cid in (a, b)
    ]
    # A third batch of 20 uncached asks would not fit, so the driver stops the searcher.
    batches.append([(a, scenario, seed) for scenario in RACE for seed in (5, 6)])

    def factory(config_ids):
        return StubSearcher(config_ids, batches, finalists=(a, b))

    # Two batches and the 100-run reserve fit 150; the third batch does not.
    results, _ = run_model_search(
        plan,
        matrix,
        demand,
        factory,
        limits=Limits(max_runs=150, parallel=1, timeout_s=10),
    )

    assert results.counts.runs_race == 40
    assert results.provisional is False
    assert results.searcher.stop_reason == "budget"
    assert results.warnings == []


def test_one_fully_measured_finalist_warns_that_nothing_was_compared():
    matrix = matrix_of(("own",), ("m-us-2", "m-local-a"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    a, _b = sorted(config.id for config in plan.configs)
    batch = [(a, scenario, seed) for scenario in RACE for seed in (0, 1)]

    def factory(config_ids):
        return StubSearcher(config_ids, [batch], finalists=(a,))

    results, _ = run_model_search(plan, matrix, demand, factory)

    assert results.provisional is False
    assert results.warnings == [
        "only one configuration was fully measured: no comparison between configurations "
        "backs this recommendation"
    ]


def test_finalists_missing_race_runs_run_and_only_finalists_reach_the_leaderboard():
    matrix = matrix_of(("own",), ("m-us-2", "m-local-a", "m-eu"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    a, b, outsider = sorted(config.id for config in plan.configs)
    batches = [
        [(cid, scenario, seed) for scenario in RACE[:5] for seed in (0, 1)]
        for cid in (a, b)
    ]
    log = {
        cid: {"status": "proposed", "round": None, "reason": "proposed"}
        for cid in (a, b)
    }
    log[outsider] = {"status": "never proposed", "round": None, "reason": "never proposed"}

    def factory(config_ids):
        return StubSearcher(config_ids, batches, finalists=(a, b), log=log)

    results, executor = run_model_search(plan, matrix, demand, factory)

    race_asks = {
        (cid, scenario, seed)
        for cid in (a, b)
        for scenario in RACE
        for seed in (0, 1)
    }
    assert race_asks <= set(executor.cache)
    assert not any(cid == outsider for cid, _, _ in executor.cache)
    assert {row.config_id for row in results.leaderboard} == {a, b}
    assert results.counts.runs_race == 2 * len(RACE) * 2
    assert results.search_log[outsider]["status"] == "never proposed"
    assert results.recommendation.config_id in {a, b}


def test_runner_stop_is_provisional():
    matrix = matrix_of(("own",), ("m-us-2", "m-local-a"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    ids = sorted(config.id for config in plan.configs)
    inner = ToyExecute({config.id: config.options for config in plan.configs})

    class StoppingExecute:
        def __call__(self, asks):
            records, _ = inner(asks[::2])
            return records, BatchReport(
                results=[], started=len(asks), spent_usd=0.0, stopped="max_runs"
            )

        def is_cached(self, ask):
            return inner.is_cached(ask)

    made = {}

    def factory(config_ids):
        made["s"] = StubSearcher(
            config_ids, [[(cid, RACE[0], 0) for cid in ids]], finalists=ids
        )
        return made["s"]

    results, _ = run_model_search(
        plan, matrix, demand, factory, executor=StoppingExecute()
    )

    assert results.provisional is True
    assert results.outcome == "PROVISIONAL"
    assert results.recommendation.config_id is None
    assert "max_runs" in results.recommendation.message
    assert made["s"].told == []
    assert made["s"].closed is True
    # D4: the driver still names the finalists in the log, but runs none of their asks.
    assert [results.search_log[config]["status"] for config in ids] == ["finalist"] * 2
    assert results.counts.runs_race == 1
    assert len(inner.cache) == 1


def test_provisional_reports_the_drivers_stop_reason():
    matrix = matrix_of(("own",), ("m-us-2", "m-local-a"), ("v1",), ("p1",))
    demand = demand_of((("correctness", None),))
    plan = build_space(matrix, demand)
    a, _b = sorted(config.id for config in plan.configs)
    inner = ToyExecute({config.id: config.options for config in plan.configs})

    class StoppingExecute:
        def __call__(self, asks):
            records, _ = inner(asks[::2])
            return records, BatchReport(
                results=[], started=len(asks), spent_usd=0.0, stopped="max_runs"
            )

        def is_cached(self, ask):
            return inner.is_cached(ask)

    def factory(config_ids):
        # The searcher itself finished normally; the runner stopped the race.
        return StubSearcher(config_ids, [], finalists=[a])

    results, _ = run_model_search(
        plan, matrix, demand, factory, executor=StoppingExecute()
    )

    assert results.provisional is True
    assert results.searcher.stop_reason == "max_runs"


def test_search_log_overlays_driver_statuses():
    matrix = matrix_of(
        ("own", "legacy"),
        ("m-eu", "m-local-a", "m-local-b"),
        ("v1", "v2"),
        ("p1",),
        exclude=[{"harness": "own", "rules": "v1", "model": "m-local-a"}],
    )
    demand = Demand.model_validate(
        {
            "volume_per_month": 50000,
            "must": [{"fact": "residency", "in": ["onprem"]}],
            "prefer": [{"metric": "correctness"}],
            "money": {
                "value_per_success_usd": 1.0,
                "cost_per_failure_usd": 0.2,
                "cost_per_violation_usd": 50.0,
            },
        }
    )
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 7
    ids = sorted(config.id for config in plan.configs)
    dropped = ids[-1]
    smoked = ids[:-1]
    finalists = smoked[:2]
    batches = [
        [(cid, scenario, seed) for scenario in RACE for seed in (0, 1)]
        for cid in finalists
    ]
    log = {
        cid: {"status": "never proposed", "round": None, "reason": "never proposed"}
        for cid in smoked
    }
    for cid in finalists:
        log[cid] = {
            "status": "proposed",
            "round": None,
            "reason": "proposed",
            "trials": 20,
            "mean": 0.1,
        }
    log[smoked[2]] = {
        "status": "failed must",
        "round": None,
        "reason": "failed must: correctness",
        "must": "correctness",
    }

    def factory(config_ids):
        return StubSearcher(config_ids, batches, finalists=finalists, log=log)

    results, _ = run_model_search(
        plan, matrix, demand, factory, smoke_ok=smoked
    )

    assert results.search_log[finalists[0]]["status"] == "finalist"
    assert results.search_log[finalists[0]]["trials"] == 20
    assert results.search_log[smoked[2]]["status"] == "failed must"
    assert results.search_log[dropped]["status"] == "incompatible"
    assert results.search_log[dropped]["reason"] == "incompatible (smoke)"
    statuses = [entry["status"] for entry in results.search_log.values()]
    assert statuses.count("fact must") == 4
    assert statuses.count("excluded") == 1
    assert "never proposed" in statuses
    # Every configuration the space dropped is logged with the rule that dropped it.
    assert len(results.search_log) == len(plan.configs) + 4 + 1
