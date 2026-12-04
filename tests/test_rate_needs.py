"""E1: rate needs in the final decision - exact bounds, scopes, sizing, no leak."""

from __future__ import annotations

import pytest

import fault_matrix.decide as decide_module
from fault_matrix.decide import decide
from fault_matrix.demand import Demand, MetricMust
from fault_matrix.metrics import bad_runs, judge_rate_need
from fault_matrix.records import Record
from fault_matrix.sizing import NO_PRACTICAL_SIZE


def make_record(
    *,
    config_id: str = "c1",
    scenario: str = "s1",
    seed: int = 0,
    error: str | None = None,
    success: int = 1,
    violation: int = 0,
    calls: int = 3,
    cost_usd: float | None = 0.01,
    latency_s: float | None = 0.5,
) -> Record:
    return Record(
        config_id=config_id,
        scenario=scenario,
        seed=seed,
        error=error,
        success=0 if error else success,
        violation=0 if error else violation,
        calls=0 if error else calls,
        cost_usd=None if error else cost_usd,
        latency_s=None if error else latency_s,
    )


def make_demand(*, prefer: list[dict] | None = None, must: list[dict] | None = None) -> Demand:
    raw: dict = {"volume_per_month": 1000.0}
    if prefer is not None:
        raw["prefer"] = prefer
    if must is not None:
        raw["must"] = must
    return Demand.model_validate(raw)


# ---------------------------------------------------------------------------
# Acceptance 16: no leaderboard number is computed from held-out runs
# ---------------------------------------------------------------------------


def test_no_leaderboard_number_is_computed_from_held_out_runs():
    race = [f"s{i}" for i in range(10)]
    held_out = ["h0", "h1", "h2"]
    weights = {s: 1.0 for s in race}
    configs = {"c1": {"m": "1"}, "c2": {"m": "2"}}
    demand = make_demand(
        must=[
            {"metric": "correctness", "min": 0.5},
            {"metric": "violation_rate", "max": 0.05, "confidence": 0.95},
            {"metric": "latency_p95_s", "max": 1.0},
        ]
    )

    race_records = {
        "c1": [
            make_record(
                config_id="c1",
                scenario=s,
                seed=sd,
                success=0 if (s, sd) == ("s0", 1) else 1,
                latency_s=2.0 if (s, sd) == ("s3", 0) else 0.5,
            )
            for s in race
            for sd in (0, 1)
        ],
        "c2": [
            make_record(
                config_id="c2",
                scenario=s,
                seed=sd,
                success=0 if (s, sd) == ("s5", 0) else 1,
                violation=1 if (s, sd) == ("s7", 1) else 0,
            )
            for s in race
            for sd in (0, 1)
        ],
    }
    # Held-out runs would wreck every number if they leaked: all failures, all
    # violating, all slow, and their scenarios are not even in `weights`.
    noisy_records = {
        cid: list(recs)
        + [
            make_record(
                config_id=cid,
                scenario=h,
                seed=sd,
                success=0,
                violation=1,
                latency_s=10.0,
            )
            for h in held_out
            for sd in (0, 1, 2)
        ]
        for cid, recs in race_records.items()
    }

    clean = decide(race_records, configs, race, weights, demand, seed=42)
    noisy = decide(noisy_records, configs, race, weights, demand, seed=42)

    assert noisy.outcome == clean.outcome
    assert noisy.candidate == clean.candidate
    assert noisy.runner_up == clean.runner_up
    assert noisy.leaderboard == clean.leaderboard
    assert noisy.runs_needed == clean.runs_needed
    assert noisy.estimates == clean.estimates
    assert noisy.warnings == clean.warnings
    assert noisy.reason == clean.reason


# ---------------------------------------------------------------------------
# Acceptance 9: unbalanced runs and error-only scenarios
# ---------------------------------------------------------------------------


def test_error_only_scenario_is_left_out_with_one_warning():
    race = [f"s{i}" for i in range(10)]
    weights = {s: 1.0 for s in race}
    configs = {"c1": {}}
    demand = make_demand(must=[{"metric": "correctness", "min": 0.5}])
    records = {
        "c1": [
            make_record(
                config_id="c1",
                scenario=s,
                seed=sd,
                error="TIMEOUT" if s == "s0" else None,
            )
            for s in race
            for sd in (0, 1)
        ]
    }

    decision = decide(records, configs, race, weights, demand, seed=42)

    assert decision.warnings == ["scenario s0 has only error runs: left out"]
    must = decision.leaderboard[0]["musts"][0]
    assert must["status"] == "met"
    assert must["bounds"]["scenario_set"]["n"] == 18  # 9 scenarios x 2 seeds
    assert must["bounds"]["population"]["n"] == 9


# ---------------------------------------------------------------------------
# Acceptance 10 / D5: the deciding scope and its unit
# ---------------------------------------------------------------------------


def test_scenario_set_is_the_default_scope():
    race = [f"s{i}" for i in range(4)]
    weights = {s: 1.0 for s in race}
    configs = {"c1": {}}
    demand = make_demand(must=[{"metric": "correctness", "min": 0.5}])
    records = {
        "c1": [
            make_record(config_id="c1", scenario=s, seed=sd) for s in race for sd in (0, 1)
        ]
    }

    decision = decide(records, configs, race, weights, demand, seed=0)
    must = decision.leaderboard[0]["musts"][0]

    assert must["scope"] == "scenario_set"
    assert must["scope_label"] == "on your scenario set"
    assert must["bounds"]["population"]["label"] == "on tasks like these"
    assert must["bad_limit"] == 0.5


def test_population_scope_sizes_in_scenarios():
    race = [f"s{i}" for i in range(100)]  # 100 scenarios x 2 seeds = 200 runs
    weights = {s: 1.0 for s in race}
    configs = {"c1": {}}
    demand = make_demand(
        must=[{"metric": "correctness", "min": 0.95, "scope": "population"}]
    )
    # 5 scenarios have 1 bad run of 2: mu = 0.025, scenario_set 5/200.
    records = {
        "c1": [
            make_record(
                config_id="c1",
                scenario=s,
                seed=sd,
                success=0 if (i < 5 and sd == 0) else 1,
            )
            for i, s in enumerate(race)
            for sd in (0, 1)
        ]
    }

    decision = decide(records, configs, race, weights, demand, seed=7)
    must = decision.leaderboard[0]["musts"][0]

    assert decision.outcome == "UNDECIDED"
    assert must["status"] == "unknown"
    assert must["scope"] == "population"
    # size_for_power(limit 0.05, mu 0.025, alpha 0.05), unit = scenarios
    assert decision.runs_needed == {"correctness": 388}
    assert decision.estimates == {"correctness": "scenarios (population)"}
    assert must["runs_needed"] == 388


# ---------------------------------------------------------------------------
# Requirement 7 input: the winner's standard error on the first preference
# ---------------------------------------------------------------------------


def test_leaderboard_se_is_reported_for_the_first_preference():
    race = [f"s{i}" for i in range(6)]
    weights = {s: 1.0 for s in race}
    configs = {"c1": {}, "c2": {}}
    demand = make_demand(prefer=[{"metric": "correctness"}])
    records = {
        "c1": [
            make_record(config_id="c1", scenario=s, seed=sd, success=1)
            for s in race
            for sd in (0, 1)
        ],
        "c2": [
            make_record(
                config_id="c2",
                scenario=s,
                seed=sd,
                success=0 if sd == 1 else 1,
            )
            for s in race
            for sd in (0, 1)
        ],
    }

    decision = decide(records, configs, race, weights, demand, seed=3)

    for row in decision.leaderboard:
        assert set(row["se"]) == {"correctness"}
        assert isinstance(row["se"]["correctness"], float)
        assert row["se"]["correctness"] >= 0.0


def test_se_is_reported_when_the_first_preference_is_also_a_must():
    race = [f"s{i}" for i in range(6)]
    weights = {s: 1.0 for s in race}
    configs = {"c1": {}}
    demand = make_demand(
        must=[{"metric": "correctness", "min": 0.5}],
        prefer=[{"metric": "correctness"}],
    )
    records = {
        "c1": [
            make_record(config_id="c1", scenario=s, seed=sd, success=1 if sd == 0 else 0)
            for s in race
            for sd in (0, 1)
        ]
    }

    decision = decide(records, configs, race, weights, demand, seed=3)
    assert isinstance(decision.leaderboard[0]["se"]["correctness"], float)


def test_decision_warnings_default_to_empty():
    race = ["s0", "s1"]
    weights = {"s0": 1.0, "s1": 1.0}
    records = {
        "c1": [
            make_record(config_id="c1", scenario=s, seed=sd)
            for s in race
            for sd in (0, 1)
        ]
    }
    decision = decide(records, {"c1": {}}, race, weights, make_demand(), seed=0)
    assert decision.warnings == []


# ---------------------------------------------------------------------------
# Review fixes: no evidence must never look like a pass
# ---------------------------------------------------------------------------


def test_rate_need_without_non_error_evidence_is_unknown_not_met():
    must = MetricMust(metric="correctness", min=0.0)  # bad limit 1.0
    records = [
        make_record(scenario=s, seed=sd, error="TIMEOUT")
        for s in ("s0", "s1")
        for sd in (0, 1)
    ]

    result = judge_rate_need(must, records, {"s0": 1.0, "s1": 1.0}, 1)

    # upper 1.0 <= limit 1.0 used to look like a pass on zero evidence.
    assert result.status == "unknown"
    assert result.bounds["scenario_set"]["n"] == 0
    assert result.bounds["population"]["n"] == 0


def test_rate_need_with_a_vacuous_limit_is_met_when_there_is_evidence():
    race = ["s0", "s1"]
    weights = {s: 1.0 for s in race}
    records = {
        "c1": [
            make_record(scenario=s, seed=sd) for s in race for sd in (0, 1)
        ]
    }
    demand = make_demand(must=[{"metric": "correctness", "min": 0.0}])

    decision = decide(records, {"c1": {}}, race, weights, demand, seed=0)

    assert decision.leaderboard[0]["musts"][0]["status"] == "met"


def test_rate_need_with_a_zero_limit_does_not_crash_sizing():
    race = ["s0", "s1"]
    weights = {s: 1.0 for s in race}
    records = {
        "c1": [
            make_record(scenario=s, seed=sd) for s in race for sd in (0, 1)
        ]
    }
    demand = make_demand(must=[{"metric": "correctness", "min": 1.0}])  # limit 0.0

    decision = decide(records, {"c1": {}}, race, weights, demand, seed=0)

    assert decision.leaderboard[0]["musts"][0]["status"] == "unknown"
    assert decision.runs_needed == {}
    assert decision.estimates == {"correctness": "cannot tell at any n"}


def test_sizing_with_an_unsizable_limit_does_not_crash(monkeypatch):
    # Not constructible from a real demand (a limit >= 1 is always met when there
    # is evidence), so force the sizing limit to 1.0 for a need that stays unknown.
    monkeypatch.setattr(
        decide_module, "rate_need_limit_alpha", lambda m_spec, m_count: (1.0, 0.05)
    )
    race = [f"s{i}" for i in range(20)]
    weights = {s: 1.0 for s in race}
    records = {
        "c1": [
            make_record(
                config_id="c1",
                scenario=s,
                seed=sd,
                latency_s=2.0 if i == 0 and sd == 0 else 0.1,
            )
            for i, s in enumerate(race)
            for sd in (0, 1)
        ]
    }
    demand = make_demand(must=[{"metric": "latency_p95_s", "max": 1.0}])

    decision = decide(records, {"c1": {}}, race, weights, demand, seed=0)

    assert decision.leaderboard[0]["musts"][0]["status"] == "unknown"
    assert decision.runs_needed == {}
    assert decision.estimates == {"latency_p95_s": "cannot tell at any n"}


def test_bad_runs_rejects_a_non_error_p95_record_without_latency():
    must = MetricMust(metric="latency_p95_s", max=1.0)
    records = [make_record(latency_s=None)]

    with pytest.raises(ValueError):
        bad_runs(records, must)


# ---------------------------------------------------------------------------
# `rank` sizing: an unknown rate need still reports the size still needed (D5)
# ---------------------------------------------------------------------------


def test_unknown_rate_need_sizes_the_deciding_scope():
    # scenario_set: 4 scenarios x 2 seeds, 1 bad run -> k=1, n=8, rate 0.125.
    # Upper 0.471 > limit 0.3, lower 0.006 <= 0.3 -> unknown.
    records = [
        make_record(scenario=f"s{i}", seed=sd, success=0 if (i == 0 and sd == 0) else 1)
        for i in range(4)
        for sd in (0, 1)
    ]
    must = MetricMust(metric="correctness", min=0.7)
    result = judge_rate_need(must, records, {f"s{i}": 1.0 for i in range(4)}, 1)

    assert result.status == "unknown"
    assert result.runs_needed == 37  # size_for_power(0.3, 0.125, 0.05)

    # population: 10 scenarios, 2 of them bad in both runs -> mu 0.2,
    # upper 0.507 > limit 0.3 -> unknown; unit is scenarios.
    records = [
        make_record(scenario=f"s{i}", seed=sd, success=0 if i < 2 else 1)
        for i in range(10)
        for sd in (0, 1)
    ]
    must = MetricMust(metric="correctness", min=0.7, scope="population")
    result = judge_rate_need(must, records, {f"s{i}": 1.0 for i in range(10)}, 1)

    assert result.status == "unknown"
    assert result.runs_needed == 133  # size_for_power(0.3, mu 0.2, 0.05)


def test_unknown_rate_need_with_no_bad_runs_sizes_for_zero_failures():
    records = [
        make_record(scenario=f"s{i}", seed=sd) for i in range(10) for sd in (0, 1)
    ]
    must = MetricMust(metric="correctness", min=0.9, scope="population")
    result = judge_rate_need(must, records, {f"s{i}": 1.0 for i in range(10)}, 1)

    assert result.status == "unknown"
    assert result.runs_needed == 29  # zero_failure_n(0.1, 0.05)


def test_rate_need_beyond_the_size_cap_has_no_number_and_says_why():
    """G1: mu = 0.005 against limit 0.0051 needs millions of scenarios: no stall."""
    scenarios = [f"s{i}" for i in range(100)]
    weights = {s: 1.0 for s in scenarios}
    # one bad run among 200: population mean 0.005, just under the 0.0051 limit
    records = [
        make_record(
            config_id="c1",
            scenario=s,
            seed=sd,
            success=0 if (s == "s0" and sd == 0) else 1,
        )
        for s in scenarios
        for sd in (0, 1)
    ]
    must = MetricMust(metric="correctness", min=0.9949, scope="population")
    result = judge_rate_need(must, records, weights, 1)

    assert result.status == "unknown"
    assert result.runs_needed is None

    demand = make_demand(
        must=[{"metric": "correctness", "min": 0.9949, "scope": "population"}]
    )
    decision = decide({"c1": records}, {"c1": {}}, scenarios, weights, demand, seed=7)
    assert decision.runs_needed == {}
    assert decision.estimates == {"correctness": NO_PRACTICAL_SIZE}
