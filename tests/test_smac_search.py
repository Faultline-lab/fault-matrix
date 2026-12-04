"""Tests for the SMAC3 ask-and-tell searcher: legality, instances, files, musts, crashes, finalists."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest

from fault_matrix import smac_search  # noqa: E402
from fault_matrix.demand import Demand  # noqa: E402
from fault_matrix.metrics import config_metrics  # noqa: E402
from fault_matrix.records import record_from_sim  # noqa: E402
from fault_matrix.schemas import InputError, Matrix, Scenario  # noqa: E402
from fault_matrix.search import FINALISTS, Searcher  # noqa: E402
from fault_matrix.space import build_space, config_id, split_scenarios  # noqa: E402

SRC = Path(__file__).resolve().parents[1] / "src"
# The caller names SMAC's output folder (cli: digest of the inputs, bench: its world).
NAME = "0123456789abcdef"


@pytest.fixture
def needs_smac():
    """Only the tests that build a real searcher need the optional extra."""
    pytest.importorskip("smac")

# 2 x 2 x 2 = 8 combinations; the fact must drops "slow", the exclude drops one.
FACTORS = {
    "model": {"fast": {"residency": "us"}, "slow": {"residency": "eu"}},
    "rules": {"good": {}, "bad": {}},
    "prompt": {"plain": {}, "rich": {}},
}


def world(*, correctness_floor: bool = False, incumbent=None, prefer="correctness"):
    matrix = Matrix.model_validate(
        {
            "command": ["toy", "{model}", "{rules}", "{prompt}"],
            "factors": FACTORS,
            "exclude": [{"model": "fast", "rules": "bad", "prompt": "rich"}],
            "incumbent": incumbent
            or {"model": "fast", "rules": "good", "prompt": "plain"},
            "scenarios": "scenarios.json",
            "search": {"searcher": "smac", "seed": 3},
        }
    )
    must = [{"fact": "residency", "in": ["us"]}]
    if correctness_floor:
        must.append({"metric": "correctness", "min": 0.85})
    demand = Demand.model_validate(
        {
            "volume_per_month": 1000,
            "must": must,
            "prefer": [{"metric": prefer}],
        }
    )
    scenarios = [Scenario(id=f"s{i:02d}") for i in range(14)]
    race, held_out = split_scenarios(scenarios, seed=1)
    weights = {scenario.id: scenario.weight for scenario in scenarios}
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 3
    return plan, matrix, demand, race, held_out, weights


def wide_world():
    """A 47-configuration space: enough trials for >= 10-trial finalists."""
    matrix = Matrix.model_validate(
        {
            "command": ["toy", "{model}", "{rules}", "{prompt}"],
            "factors": {
                "model": {
                    "fast1": {"residency": "us"},
                    "fast2": {"residency": "us"},
                    "fast3": {"residency": "us"},
                    "slow": {"residency": "eu"},
                },
                "rules": {"good1": {}, "good2": {}, "good3": {}, "bad": {}},
                "prompt": {f"p{i}": {} for i in range(4)},
            },
            "exclude": [{"model": "fast1", "rules": "bad", "prompt": "p1"}],
            "incumbent": {"model": "fast1", "rules": "good1", "prompt": "p0"},
            "scenarios": "scenarios.json",
            "search": {"searcher": "smac", "seed": 3},
        }
    )
    demand = Demand.model_validate(
        {
            "volume_per_month": 1000,
            "must": [{"fact": "residency", "in": ["us"]}],
            "prefer": [{"metric": "correctness"}],
        }
    )
    scenarios = [Scenario(id=f"s{i:02d}") for i in range(14)]
    race, held_out = split_scenarios(scenarios, seed=1)
    weights = {scenario.id: scenario.weight for scenario in scenarios}
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 47
    return plan, matrix, demand, race, held_out, weights


def sim_of(options: dict[str, str], scenario: str, seed: int) -> dict:
    """Deterministic toy-like run: 'bad' rules never succeed, calls vary per run."""
    payload = json.dumps([options, scenario, seed], sort_keys=True, separators=(",", ":"))
    noise = int(hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8], 16)
    success = 0 if options["rules"] == "bad" else 1
    calls = 2 if options["rules"] == "bad" else 5 + noise % 3
    return {
        "exit_code": 0,
        "success": success,
        "violation": 0,
        "tool_calls": calls,
        "cost_usd": round(0.001 * (calls + 1), 6),
        "duration_s": round(0.1 + calls / 100.0, 6),
    }


class Runner:
    """The test's own run function: counts calls, records, and can crash one config."""

    def __init__(self, options, *, crash=()):
        self.options = options
        self.crash = set(crash)
        self.count = 0
        self.records = []

    def __call__(self, ask):
        config, scenario, seed = ask
        self.count += 1
        if config in self.crash:
            sim = {
                "exit_code": 1,
                "success": 0,
                "violation": 0,
                "tool_calls": 0,
                "cost_usd": None,
                "duration_s": None,
            }
        else:
            sim = sim_of(self.options[config], scenario, seed)
        record = record_from_sim(config, scenario, seed, sim)
        self.records.append(record)
        return record


def make_searcher(
    plan,
    matrix,
    demand,
    race,
    weights,
    tmp_path,
    *,
    config_ids=None,
    seed=3,
    batch=4,
    n_trials=60,
    output_name="smac",
):
    ids = sorted(config.id for config in plan.configs)
    if config_ids is not None:
        ids = sorted(config_ids)
    output_dir = tmp_path / output_name
    return smac_search.SmacSearcher(
        ids,
        plan,
        matrix,
        race,
        weights,
        demand,
        seed,
        batch=batch,
        n_trials=n_trials,
        output_dir=output_dir,
        log_file=output_dir / "smac.log",
        name=NAME,
    )


def drive(searcher, runner, *, max_trials):
    asks, told = [], 0
    while not searcher.done and told < max_trials:
        batch = searcher.ask()
        if not batch:
            break
        asks.extend(batch)
        records = [runner(ask) for ask in batch]
        searcher.tell(records)
        told += len(records)
    return asks, told


def bad_id(plan) -> str:
    return next(config.id for config in plan.configs if config.options["rules"] == "bad")


def cid_of(matrix, configuration) -> str:
    options = {factor: str(configuration[factor]) for factor in sorted(matrix.factors)}
    facts = {factor: matrix.factors[factor][options[factor]] for factor in options}
    return config_id(options, facts, matrix.command)


def test_legal_only_and_target_function_never_called(monkeypatch, tmp_path, needs_smac):
    plan, matrix, demand, race, held_out, weights = world()
    ids = sorted(config.id for config in plan.configs)
    smoke = ids[:1]
    called = []

    def spy(config, instance, seed):
        called.append(1)
        raise RuntimeError("SMAC must not run trials")

    monkeypatch.setattr(smac_search, "_never", spy)
    searcher = make_searcher(plan, matrix, demand, race, weights, tmp_path, config_ids=smoke)
    runner = Runner({config.id: config.options for config in plan.configs})
    asks, told = drive(searcher, runner, max_trials=12)
    searcher.close()

    assert isinstance(searcher, Searcher)
    assert searcher.name == "smac"
    assert searcher.version == metadata.version("smac")
    assert asks
    assert {ask[0] for ask in asks} <= set(smoke)
    assert called == []
    assert runner.count == told


@pytest.mark.slow
def test_instances_are_race_scenarios_with_seeds_zero_and_one(tmp_path, needs_smac):
    plan, matrix, demand, race, held_out, weights = world()
    searcher = make_searcher(plan, matrix, demand, race, weights, tmp_path)
    runner = Runner({config.id: config.options for config in plan.configs})
    asks, _ = drive(searcher, runner, max_trials=16)
    searcher.close()

    assert asks
    for _, scenario, seed in asks:
        assert scenario in race
        assert scenario not in held_out
        assert seed in (0, 1)


@pytest.mark.slow
def test_writes_only_under_output_dir_and_smac_never_prints(capfd, tmp_path, needs_smac):
    plan, matrix, demand, race, held_out, weights = world()
    before = set(tmp_path.iterdir())
    searcher = make_searcher(plan, matrix, demand, race, weights, tmp_path)
    runner = Runner({config.id: config.options for config in plan.configs})
    drive(searcher, runner, max_trials=8)
    searcher.close()
    out, err = capfd.readouterr()

    assert out == ""
    assert err == ""
    assert set(tmp_path.iterdir()) - before == {tmp_path / "smac"}
    assert (tmp_path / "smac" / NAME / "3").is_dir(), "the caller's name names SMAC's folder"
    log = tmp_path / "smac" / "smac.log"
    assert log.is_file() and log.stat().st_size > 0


@pytest.mark.slow
def test_failed_must_tells_the_worst_cost_before_each_later_trial(tmp_path, needs_smac):
    bad = {"model": "fast", "rules": "bad", "prompt": "plain"}
    plan, matrix, demand, race, held_out, weights = world(
        correctness_floor=True, incumbent=bad, prefer="calls_per_run"
    )
    bad = bad_id(plan)
    searcher = make_searcher(plan, matrix, demand, race, weights, tmp_path, batch=1, n_trials=40)
    runner = Runner({config.id: config.options for config in plan.configs})
    runhistory = searcher._facade.runhistory

    worst: float | None = None
    failed = False
    checked = 0
    while not searcher.done and runner.count < 40:
        batch = searcher.ask()
        if not batch:
            break
        records = [runner(ask) for ask in batch]
        costs = [float(record.calls) for record in records]
        searcher.tell(records)
        for record in records:
            if failed and record.config_id == bad:
                smac_ids = {
                    runhistory.get_config_id(config)
                    for config in runhistory.get_configs()
                    if cid_of(matrix, config) == bad
                }
                key = next(
                    key
                    for key in runhistory
                    if key.config_id in smac_ids
                    and key.instance == f"{record.scenario}::{record.seed}"
                )
                assert runhistory[key].cost == worst
                checked += 1
        worst = max(costs) if worst is None else max(worst, max(costs))
        if searcher.log()[bad]["status"] == "failed must":
            failed = True
    searcher.close()

    assert failed
    assert checked > 0


@pytest.mark.slow
def test_crashed_config_does_not_break_the_forest_and_never_leads_a_finalist(tmp_path, needs_smac):
    from smac.runhistory.enumerations import StatusType

    plan, matrix, demand, race, held_out, weights = wide_world()
    crashed = next(config.id for config in plan.configs if config.options == matrix.incumbent)
    searcher = make_searcher(plan, matrix, demand, race, weights, tmp_path, n_trials=60)
    runner = Runner({config.id: config.options for config in plan.configs}, crash={crashed})

    asks, told = drive(searcher, runner, max_trials=60)
    assert told > 10
    finalists = searcher.finalists()
    searcher.close()

    runhistory = searcher._facade.runhistory
    smac_ids = {
        runhistory.get_config_id(config)
        for config in runhistory.get_configs()
        if cid_of(matrix, config) == crashed
    }
    statuses = [
        value.status for key, value in runhistory.items() if key.config_id in smac_ids
    ]
    assert StatusType.CRASHED in statuses
    # The forest trained: asks continued after the crashed trial was told.
    assert len(asks) > 1
    working = [config for config in finalists if config != crashed]
    assert working
    if crashed in finalists:
        assert finalists.index(working[0]) < finalists.index(crashed)


@pytest.mark.slow
def test_crashed_trials_are_told_a_cost_worse_than_every_working_cost(tmp_path, needs_smac):
    # Correctness is higher-is-better and every working run succeeds, so the old
    # "worst cost so far" crash cost equalled the worst working cost told so far.
    plan, matrix, demand, race, held_out, weights = wide_world()
    crashed = next(config.id for config in plan.configs if config.options == matrix.incumbent)
    # One ask per batch: each told cost can be compared with every earlier one.
    searcher = make_searcher(
        plan, matrix, demand, race, weights, tmp_path, batch=1, n_trials=60
    )
    runner = Runner({config.id: config.options for config in plan.configs})

    def run(ask):
        # Crash the config only once working costs exist, so the comparison means something.
        if ask[0] == crashed and len(runner.records) >= 8:
            runner.crash.add(crashed)
        return runner(ask)

    worst: float | None = None
    checked = 0
    while not searcher.done and runner.count < 60:
        batch = searcher.ask()
        if not batch:
            break
        assert len(batch) == 1
        record = run(batch[0])
        searcher.tell([record])
        cost = searcher._told[record.config_id][-1]
        if record.error is not None:
            # A crash is never the 1e12 sentinel and stays worse than every working cost.
            assert cost < 1e9
            if worst is not None:
                assert cost > worst
                checked += 1
        else:
            worst = cost if worst is None else max(worst, cost)
    finalists = searcher.finalists()
    searcher.close()

    assert checked > 0
    assert finalists and finalists[0] != crashed


@pytest.mark.slow
def test_log_mean_is_the_first_preference_point_estimate(tmp_path, needs_smac):
    plan, matrix, demand, race, held_out, weights = world()
    searcher = make_searcher(plan, matrix, demand, race, weights, tmp_path, n_trials=20)
    runner = Runner({config.id: config.options for config in plan.configs})

    drive(searcher, runner, max_trials=16)
    log = searcher.log()
    searcher.close()

    by_config: dict[str, list] = {}
    for record in runner.records:
        by_config.setdefault(record.config_id, []).append(record)
    proposed = [config for config, entry in log.items() if entry["status"] == "proposed"]
    assert proposed
    for config in proposed:
        expected = config_metrics(by_config[config], weights, demand)["correctness"]
        assert log[config]["mean"] == pytest.approx(expected)
        # Correctness is higher-is-better: the log keeps its unit and direction (0..1).
        assert 0.0 <= log[config]["mean"] <= 1.0
    assert max(log[config]["mean"] for config in proposed) > 0.0


@pytest.mark.slow
def test_best_by_point_finalist_needs_a_known_point_estimate(tmp_path, needs_smac):
    plan, matrix, demand, race, held_out, weights = wide_world()
    searcher = make_searcher(plan, matrix, demand, race, weights, tmp_path, n_trials=20)
    crashed = sorted(config.id for config in plan.configs)[0]
    # 10+ error-only records: enough trials, but no point estimate.
    searcher._records[crashed] = [
        record_from_sim(
            crashed,
            race[0],
            run_seed,
            {
                "exit_code": 1,
                "success": 0,
                "violation": 0,
                "tool_calls": 0,
                "cost_usd": None,
                "duration_s": None,
            },
        )
        for run_seed in range(10)
    ]

    finalists = searcher.finalists()
    searcher.close()

    assert finalists == []
    assert all(searcher._point(config) is not None for config in finalists)


@pytest.mark.slow
def test_same_seed_gives_the_same_ask_sequence(tmp_path, needs_smac):
    plan, matrix, demand, race, held_out, weights = world()
    options = {config.id: config.options for config in plan.configs}
    sequences = []
    for name in ("a", "b"):
        searcher = make_searcher(
            plan, matrix, demand, race, weights, tmp_path, output_name=name, n_trials=20
        )
        runner = Runner(options)
        asks, _ = drive(searcher, runner, max_trials=12)
        searcher.close()
        sequences.append(asks)
    assert sequences[0] == sequences[1]


@pytest.mark.slow
def test_finalists_are_at_most_five_and_include_the_best_by_point(tmp_path, needs_smac):
    plan, matrix, demand, race, held_out, weights = wide_world()
    options = {config.id: config.options for config in plan.configs}
    searcher = make_searcher(plan, matrix, demand, race, weights, tmp_path, n_trials=100)
    runner = Runner(options)
    drive(searcher, runner, max_trials=80)
    finalists = searcher.finalists()
    searcher.close()

    assert 0 < len(finalists) <= FINALISTS
    by_config: dict[str, list] = {}
    for record in runner.records:
        by_config.setdefault(record.config_id, []).append(record)
    points = {
        config: config_metrics(records, weights, demand).get("correctness")
        for config, records in by_config.items()
        if len(records) >= 10
    }
    known = {config: point for config, point in points.items() if point is not None}
    assert known
    # Same order as the searcher: best point first, config_id breaks ties.
    best = min(known, key=lambda config: (-known[config], config))
    assert best in finalists
    assert finalists[0] == best


@pytest.mark.slow
def test_no_listening_socket_during_or_after_the_search(tmp_path, needs_smac):
    psutil = pytest.importorskip("psutil")
    process = psutil.Process()

    def listeners():
        return [
            connection
            for connection in process.net_connections(kind="inet")
            if connection.status == psutil.CONN_LISTEN
        ]

    assert listeners() == []
    plan, matrix, demand, race, held_out, weights = world()
    searcher = make_searcher(plan, matrix, demand, race, weights, tmp_path, batch=2)
    runner = Runner({config.id: config.options for config in plan.configs})
    for _ in range(4):
        batch = searcher.ask()
        if not batch:
            break
        searcher.tell([runner(ask) for ask in batch])
        assert listeners() == []
    searcher.close()
    assert listeners() == []


@pytest.mark.slow
def test_long_output_path_raises_input_error_before_writing(tmp_path, needs_smac):
    plan, matrix, demand, race, held_out, weights = world()
    ids = sorted(config.id for config in plan.configs)
    deep = tmp_path / ("x" * 240)
    with pytest.raises(InputError):
        smac_search.SmacSearcher(
            ids,
            plan,
            matrix,
            race,
            weights,
            demand,
            3,
            batch=2,
            n_trials=10,
            output_dir=deep,
            log_file=deep / "smac.log",
            name=NAME,
        )
    assert list(tmp_path.iterdir()) == []


def test_importing_the_module_does_not_import_smac():
    code = (
        "import sys\n"
        "import fault_matrix.smac_search\n"
        "bad = [m for m in ('smac', 'dask', 'distributed', 'sklearn', 'emcee', 'pynisher')"
        " if m in sys.modules]\n"
        "assert not bad, bad\n"
    )
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.slow
def test_seconds_per_trial_on_a_256_configuration_grid(tmp_path, needs_smac):
    factors = {
        name: {f"{name}{i}": {} for i in range(4)}
        for name in ("harness", "model", "rules", "prompt")
    }
    matrix = Matrix.model_validate(
        {
            "command": ["toy", "{harness}", "{model}", "{rules}", "{prompt}"],
            "factors": factors,
            "scenarios": "scenarios.json",
            "search": {"searcher": "smac", "seed": 3},
        }
    )
    demand = Demand.model_validate(
        {"volume_per_month": 1000, "prefer": [{"metric": "correctness"}]}
    )
    scenarios = [Scenario(id=f"s{i:02d}") for i in range(14)]
    race, _ = split_scenarios(scenarios, seed=1)
    weights = {scenario.id: scenario.weight for scenario in scenarios}
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 256

    searcher = make_searcher(
        plan, matrix, demand, race, weights, tmp_path, n_trials=300, batch=8
    )
    runner = Runner({config.id: config.options for config in plan.configs})
    _, told = drive(searcher, runner, max_trials=300)
    seconds = searcher.seconds_per_trial
    stop_reason = searcher.stop_reason
    searcher.close()

    # SMAC stops itself once it cannot find a new configuration ("nothing new to
    # propose"), so 256 configurations yield a little fewer than 300 trials.
    assert told >= 200
    assert seconds is not None and seconds > 0
    print(
        f"SMAC seconds_per_trial on 256 configurations, {told} trials "
        f"(stop: {stop_reason}): {seconds:.4f}"
    )
