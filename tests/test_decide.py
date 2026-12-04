"""Tests for Fault-Matrix M2 decision layer and factor effects."""

from __future__ import annotations

import time

import pytest

from fault_matrix.decide import Decision, decide, factor_effects, is_fully_measured
from fault_matrix.demand import Demand, KNOWN_METRICS
from fault_matrix.records import Record
from fault_matrix.results import FactorEffects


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


def make_demand(
    *,
    volume_per_month: float = 1000.0,
    money: bool = False,
    prefer: list[dict] | None = None,
    must: list[dict] | None = None,
) -> Demand:
    raw: dict = {"volume_per_month": volume_per_month}
    if money:
        raw["money"] = {
            "value_per_success_usd": 2.0,
            "cost_per_failure_usd": 1.0,
            "cost_per_violation_usd": 5.0,
        }
    if prefer is not None:
        raw["prefer"] = prefer
    if must is not None:
        raw["must"] = must
    return Demand.model_validate(raw)


# ---------------------------------------------------------------------------
# Acceptance B5: Musts, correctness floor, and violation_rate UNDECIDED
# ---------------------------------------------------------------------------


def test_b5_correctness_below_floor_is_never_candidate():
    """A config whose correctness is truly below a floor is never the candidate."""
    # 28 scenarios x 2 seeds = 56 runs, enough for 56/56 to clear a 0.80 floor
    # even under the Wilson lower bound (CEO option A: ~0.936).
    race = [f"s{i}" for i in range(28)]
    weights = {s: 1.0 for s in race}
    configs = {
        "c_good": {"model": "m_good"},
        "c_bad": {"model": "m_bad"},
    }

    # Demand: correctness floor of 0.80
    demand = make_demand(must=[{"metric": "correctness", "min": 0.80}])

    # c_good has 100% success on all race scenarios x seeds 0, 1
    # c_bad has 0% success on all race scenarios x seeds 0, 1
    records_by_config = {
        "c_good": [
            make_record(config_id="c_good", scenario=s, seed=seed, success=1)
            for s in race
            for seed in (0, 1)
        ],
        "c_bad": [
            make_record(config_id="c_bad", scenario=s, seed=seed, success=0)
            for s in race
            for seed in (0, 1)
        ],
    }

    decision = decide(records_by_config, configs, race, weights, demand, seed=42)

    assert decision.outcome == "RECOMMEND"
    assert decision.candidate == "c_good"
    assert decision.runner_up is None

    # Check leaderboard must statuses
    by_cid = {row["config_id"]: row for row in decision.leaderboard}
    assert by_cid["c_good"]["all_met"] is True
    assert by_cid["c_good"]["musts"][0]["status"] == "met"
    assert by_cid["c_bad"]["all_met"] is False
    assert by_cid["c_bad"]["musts"][0]["status"] == "failed"


def test_b5_violation_rate_with_race_sized_data_is_undecided():
    """A violation_rate must max 0.001 at 0.95 with race-sized data (56 runs per config,
    0 violations) -> UNDECIDED with runs_needed 2995 and candidate None.
    """
    race = [f"s{i}" for i in range(28)]  # 28 race scenarios x 2 seeds = 56 runs
    weights = {s: 1.0 for s in race}
    configs = {
        "c1": {"prompt": "p1"},
        "c2": {"prompt": "p2"},
    }

    demand = make_demand(
        must=[{"metric": "violation_rate", "max": 0.001, "confidence": 0.95}]
    )

    # 56 runs per config, 0 violations
    records_by_config = {
        cid: [
            make_record(config_id=cid, scenario=s, seed=seed, violation=0, success=1)
            for s in race
            for seed in (0, 1)
        ]
        for cid in configs
    }

    decision = decide(records_by_config, configs, race, weights, demand, seed=123)

    assert decision.outcome == "UNDECIDED"
    assert decision.candidate is None
    assert decision.runner_up is None
    assert decision.runs_needed == {"violation_rate": 2995}

    for row in decision.leaderboard:
        assert row["all_met"] is False
        assert row["musts"][0]["status"] == "unknown"
        assert row["musts"][0]["runs_needed"] == 2995


# ---------------------------------------------------------------------------
# Acceptance B6: Lexicographic order and tie groups in leaderboard
# ---------------------------------------------------------------------------


def test_b6_lexicographic_order_and_tie_groups():
    """Lexicographic order and tie groups are visible in the leaderboard.

    Two configurations within the tie on the first preference are separated
    by the second preference; outside the tie the second is ignored.
    Clean single dataset: 20 scenarios x 2 seeds = 40 runs per configuration.
    """
    race = [f"s{i}" for i in range(20)]
    weights = {s: 1.0 for s in race}
    configs = {
        "c_best": {"name": "c_best"},
        "c_tied": {"name": "c_tied"},
        "c_lower": {"name": "c_lower"},
    }

    # Demand: prefer correctness with tie 0.05, then calls_per_run (lower is better, tie 0)
    demand = make_demand(
        prefer=[
            {"metric": "correctness", "tie": 0.05},
            {"metric": "calls_per_run", "tie": 0.0},
        ]
    )

    # c_best: 40/40 successes = 1.0, calls = 10
    # c_tied: 39/40 successes = 0.975 (diff = 0.025 <= 0.05 tie), calls = 2 (fewer calls -> ranks #1)
    # c_lower: 35/40 successes = 0.875 (diff = 0.125 > 0.05 tie), calls = 1 (ignored because outside tie)
    recs_best = [
        make_record(config_id="c_best", scenario=s, seed=seed, success=1, calls=10)
        for s in race
        for seed in (0, 1)
    ]
    recs_tied = [
        make_record(
            config_id="c_tied",
            scenario=s,
            seed=seed,
            success=0 if (s, seed) == ("s0", 0) else 1,
            calls=2,
        )
        for s in race
        for seed in (0, 1)
    ]
    recs_lower = [
        make_record(
            config_id="c_lower",
            scenario=s,
            seed=seed,
            success=0 if i < 5 and seed == 0 else 1,
            calls=1,
        )
        for i, s in enumerate(race)
        for seed in (0, 1)
    ]

    records_by_config = {
        "c_best": recs_best,
        "c_tied": recs_tied,
        "c_lower": recs_lower,
    }

    decision = decide(records_by_config, configs, race, weights, demand, seed=0)

    # c_tied and c_best are in tie group 1 on correctness
    # c_tied wins tiebreak on calls_per_run (2 < 10)
    # c_lower is in tie group 2
    assert decision.leaderboard[0]["config_id"] == "c_tied"
    assert decision.leaderboard[0]["rank"] == 1
    assert decision.leaderboard[0]["tie_group"] == 1

    assert decision.leaderboard[1]["config_id"] == "c_best"
    assert decision.leaderboard[1]["rank"] == 2
    assert decision.leaderboard[1]["tie_group"] == 1

    assert decision.leaderboard[2]["config_id"] == "c_lower"
    assert decision.leaderboard[2]["rank"] == 3
    assert decision.leaderboard[2]["tie_group"] == 2

    # Candidate is the top-ranked config whose musts are met (all met here, no musts)
    assert decision.candidate == "c_tied"
    assert decision.runner_up == "c_best"


# ---------------------------------------------------------------------------
# All failed -> NONE; nothing fully measured -> NONE with reasons
# ---------------------------------------------------------------------------


def test_all_failed_outcome_none():
    """When every fully measured config fails a must, outcome is NONE with reason."""
    race = ["s0", "s1"]
    weights = {"s0": 1.0, "s1": 1.0}
    configs = {"c1": {}, "c2": {}}
    demand = make_demand(must=[{"metric": "correctness", "min": 0.90}])

    # Both configs have 0% correctness -> both fail the floor
    records_by_config = {
        cid: [
            make_record(config_id=cid, scenario=s, seed=seed, success=0)
            for s in race
            for seed in (0, 1)
        ]
        for cid in configs
    }

    decision = decide(records_by_config, configs, race, weights, demand, seed=42)

    assert decision.outcome == "NONE"
    assert decision.candidate is None
    assert decision.runner_up is None
    assert decision.runs_needed == {}
    assert decision.reason == "no configuration meets the musts"
    assert len(decision.leaderboard) == 2
    for row in decision.leaderboard:
        assert row["all_met"] is False
        assert row["musts"][0]["status"] == "failed"


def test_nothing_fully_measured_outcome_none():
    """When no configuration is fully measured, outcome is NONE with reason."""
    race = ["s0", "s1"]
    weights = {"s0": 1.0, "s1": 1.0}
    configs = {"c_bad": {}}
    demand = make_demand()

    # c_bad has 100% errors -> incompatible
    records_by_config = {
        "c_bad": [
            make_record(config_id="c_bad", scenario=s, seed=seed, error="TIMEOUT")
            for s in race
            for seed in (0, 1)
        ]
    }

    decision = decide(records_by_config, configs, race, weights, demand, seed=42)

    assert decision.outcome == "NONE"
    assert decision.candidate is None
    assert decision.runner_up is None
    assert decision.leaderboard == []
    assert decision.runs_needed == {}
    assert decision.reason == "no configuration was fully measured"


def test_missing_scenario_seed_excluded():
    """A config missing even one (scenario, seed) pair is excluded from decide."""
    race = ["s0", "s1"]
    weights = {"s0": 1.0, "s1": 1.0}
    configs = {
        "c_complete": {},
        "c_missing_seed": {},
        "c_missing_scenario": {},
    }
    demand = make_demand()

    # c_complete: (s0,0), (s0,1), (s1,0), (s1,1)
    recs_complete = [
        make_record(config_id="c_complete", scenario=s, seed=sd)
        for s in race
        for sd in (0, 1)
    ]
    # c_missing_seed: misses (s1, 1)
    recs_missing_seed = [
        make_record(config_id="c_missing_seed", scenario="s0", seed=0),
        make_record(config_id="c_missing_seed", scenario="s0", seed=1),
        make_record(config_id="c_missing_seed", scenario="s1", seed=0),
    ]
    # c_missing_scenario: misses s1 entirely
    recs_missing_scenario = [
        make_record(config_id="c_missing_scenario", scenario="s0", seed=0),
        make_record(config_id="c_missing_scenario", scenario="s0", seed=1),
    ]

    records_by_config = {
        "c_complete": recs_complete,
        "c_missing_seed": recs_missing_seed,
        "c_missing_scenario": recs_missing_scenario,
    }

    decision = decide(records_by_config, configs, race, weights, demand, seed=0)

    # Only c_complete enters leaderboard
    assert len(decision.leaderboard) == 1
    assert decision.leaderboard[0]["config_id"] == "c_complete"
    assert decision.candidate == "c_complete"


# ---------------------------------------------------------------------------
# Requirement 1: Fully measured with error replacement and incompatibility
# ---------------------------------------------------------------------------


def test_fully_measured_with_error_runs_and_incompatible_exclusion():
    """A config with error runs is fully measured if every race scenario x seeds {0, 1}
    has a record (error or not) and error share <= 20%.
    The runner produces exactly one record per pair: an error replaces that pair's record.
    1 error in 6 runs (16.7%) is fully measured and scored on its 5 good runs.
    2 errors in 6 runs (33.3%) is incompatible and excluded.
    """
    race = ["s0", "s1", "s2"]  # 3 scenarios x 2 seeds = 6 runs
    weights = {s: 1.0 for s in race}
    configs = {
        "c_with_one_error": {},
        "c_incompatible": {},
    }
    demand = make_demand()

    # c_with_one_error: 6 runs, (s0, 0) replaced by TIMEOUT error, remaining 5 are success=1
    recs_with_one_error = [
        make_record(
            config_id="c_with_one_error",
            scenario=s,
            seed=sd,
            error="TIMEOUT" if (s, sd) == ("s0", 0) else None,
            success=0 if (s, sd) == ("s0", 0) else 1,
        )
        for s in race
        for sd in (0, 1)
    ]

    # c_incompatible: 6 runs, 2 errors (s0, 0) and (s1, 1), 2/6 = 33.3% > 20%
    recs_incompatible = [
        make_record(
            config_id="c_incompatible",
            scenario=s,
            seed=sd,
            error="TIMEOUT" if (s, sd) == ("s0", 0) else ("NON_ZERO_EXIT" if (s, sd) == ("s1", 1) else None),
            success=0 if (s, sd) in (("s0", 0), ("s1", 1)) else 1,
        )
        for s in race
        for sd in (0, 1)
    ]

    assert is_fully_measured(recs_with_one_error, race) is True
    assert is_fully_measured(recs_incompatible, race) is False

    records_by_config = {
        "c_with_one_error": recs_with_one_error,
        "c_incompatible": recs_incompatible,
    }

    decision = decide(records_by_config, configs, race, weights, demand, seed=0)

    assert len(decision.leaderboard) == 1
    assert decision.leaderboard[0]["config_id"] == "c_with_one_error"
    # Error run excluded from metrics: all 5 valid runs had success=1 -> correctness 1.0
    assert decision.leaderboard[0]["metrics"]["correctness"] == 1.0


# ---------------------------------------------------------------------------
# Requirement 3: Filtering held-out and seed-2 records
# ---------------------------------------------------------------------------


def test_decide_filters_held_out_and_seed2():
    """Held-out or seed-2 records must neither crash nor change anything."""
    race = ["s0", "s1"]
    held_out = ["h0", "h1"]
    weights = {"s0": 1.0, "s1": 1.0}
    configs = {"c1": {"m": "1"}, "c2": {"m": "2"}}
    demand = make_demand(
        must=[{"metric": "correctness", "min": 0.5}],
        prefer=[{"metric": "correctness"}],
    )

    clean_records = {
        "c1": [
            make_record(config_id="c1", scenario=s, seed=sd, success=1 if sd == 0 else 0)
            for s in race
            for sd in (0, 1)
        ],
        "c2": [
            make_record(config_id="c2", scenario=s, seed=sd, success=1)
            for s in race
            for sd in (0, 1)
        ],
    }

    # Add extra records for held-out scenarios and seed 2 (which should be filtered out)
    noisy_records = {
        cid: list(recs)
        + [
            make_record(config_id=cid, scenario=h, seed=sd, success=0)
            for h in held_out
            for sd in (0, 1, 2)
        ]
        + [
            make_record(config_id=cid, scenario=s, seed=2, success=0)
            for s in race
        ]
        for cid, recs in clean_records.items()
    }

    d_clean = decide(clean_records, configs, race, weights, demand, seed=42)
    d_noisy = decide(noisy_records, configs, race, weights, demand, seed=42)

    assert d_noisy.outcome == d_clean.outcome
    assert d_noisy.candidate == d_clean.candidate
    assert d_noisy.runner_up == d_clean.runner_up
    assert d_noisy.leaderboard == d_clean.leaderboard
    assert d_noisy.runs_needed == d_clean.runs_needed
    assert d_noisy.reason == d_clean.reason
    assert d_noisy.estimates == d_clean.estimates


# ---------------------------------------------------------------------------
# Requirement 2 & 7: Coherent intervals, m=2 level 0.975, probe case
# ---------------------------------------------------------------------------


def test_coherent_intervals_and_probe_case():
    """Probe case: 28 scenarios x 2 seeds, musts correctness min 0.5 and calls_per_run max 4.4464.
    Final level is 1 - 0.05/2 = 0.975.
    For every metric that has a metric must, the leaderboard interval IS that must's [lo, hi].
    A must result and the interval shown next to it can never disagree.
    latency_p95_s has interval None explicitly present.
    Other metrics get bootstrap intervals at the same level (0.975).
    """
    race = [f"s{i}" for i in range(28)]
    weights = {s: 1.0 for s in race}
    configs = {
        "c_probe": {"model": "m_probe"},
        "c_alt": {"model": "m_alt"},
    }

    # m = 2 metric musts -> level = 1 - 0.05/2 = 0.975
    demand = make_demand(
        must=[
            {"metric": "correctness", "min": 0.5},
            {"metric": "calls_per_run", "max": 4.4464},
        ],
        prefer=[{"metric": "correctness"}],
    )

    records = {
        "c_probe": [
            make_record(
                config_id="c_probe",
                scenario=s,
                seed=sd,
                success=1 if (i % 2 == 0 or sd == 0) else 0,
                calls=3 if i % 2 == 0 else 5,
                latency_s=1.0 + 0.1 * i,
            )
            for i, s in enumerate(race)
            for sd in (0, 1)
        ],
        "c_alt": [
            make_record(
                config_id="c_alt",
                scenario=s,
                seed=sd,
                success=1,
                calls=4,
                latency_s=0.8,
            )
            for s in race
            for sd in (0, 1)
        ],
    }

    decision = decide(records, configs, race, weights, demand, seed=42)

    assert len(decision.leaderboard) == 2
    for row in decision.leaderboard:
        intervals = row["intervals"]
        musts_by_name = {m["must"]: m for m in row["musts"]}

        # 1. Correctness interval IS must's [lo, hi]
        must_corr = musts_by_name["correctness"]
        assert intervals["correctness"] == [must_corr["lo"], must_corr["hi"]]
        if must_corr["status"] == "met":
            assert intervals["correctness"][0] >= 0.5
        elif must_corr["status"] == "failed":
            assert intervals["correctness"][1] < 0.5

        # 2. calls_per_run interval IS must's [lo, hi]
        must_calls = musts_by_name["calls_per_run"]
        assert intervals["calls_per_run"] == [must_calls["lo"], must_calls["hi"]]
        if must_calls["status"] == "met":
            assert intervals["calls_per_run"][1] <= 4.4464
        elif must_calls["status"] == "failed":
            assert intervals["calls_per_run"][0] > 4.4464

        # 3. latency_p95_s is present as an explicit key with None (null in JSON)
        assert "latency_p95_s" in intervals
        assert intervals["latency_p95_s"] is None

        # 4. Other metrics without musts (e.g. consistency) have bootstrap intervals at level 0.975
        assert "consistency" in intervals
        lo_cons, hi_cons = intervals["consistency"]
        assert lo_cons <= hi_cons


# ---------------------------------------------------------------------------
# Requirement 6 & 7: UNDECIDED runs_needed estimation for non-violation musts
# ---------------------------------------------------------------------------


def test_undecided_runs_needed_estimation_for_non_violation_must():
    """correctness min 0.5 with a 1/4 bad rate sizes the rate need for 80% power."""
    race = ["s0", "s1"]  # 2 scenarios x 2 seeds = 4 runs
    weights = {"s0": 1.0, "s1": 1.0}
    configs = {"c1": {}}
    demand = make_demand(must=[{"metric": "correctness", "min": 0.5}])

    # 1 failure out of 4 runs: bad rate 0.25 < limit 0.5
    records = {
        "c1": [
            make_record(
                config_id="c1",
                scenario=s,
                seed=sd,
                success=0 if (s, sd) == ("s0", 0) else 1,
            )
            for s in race
            for sd in (0, 1)
        ]
    }

    decision = decide(records, configs, race, weights, demand, seed=42)

    assert decision.outcome == "UNDECIDED"
    assert decision.candidate is None
    # scenario_set unit = runs: size_for_power(limit 0.5, rate 0.25, alpha 0.05)
    assert decision.runs_needed == {"correctness": 23}
    assert decision.estimates.get("correctness") == "estimate"
    assert decision.leaderboard[0]["musts"][0]["runs_needed"] == 23


def test_runs_needed_aggregation_max_over_would_be_candidates_failed_excluded():
    """runs_needed aggregates as max over would-be candidates, while failed configs are excluded."""
    race = [f"s{i}" for i in range(10)]  # 10 scenarios x 2 seeds = 20 runs
    weights = {s: 1.0 for s in race}
    configs = {
        "c_fail": {"name": "c_fail"},
        "c_cand1": {"name": "c_cand1"},
        "c_cand2": {"name": "c_cand2"},
    }
    # correctness min 0.40 -> bad-event limit 1 - 0.40 = 0.60
    demand = make_demand(must=[{"metric": "correctness", "min": 0.40}])

    # c_fail has 0% success -> bad rate 1.0 > 0.60, must failed, excluded
    # c_cand1 has 55% success -> bad rate 0.45 < 0.60 -> unknown, needs 80% power size
    # c_cand2 has 50% success -> bad rate 0.50 < 0.60 -> unknown, needs a larger size
    records = {
        "c_fail": [
            make_record(config_id="c_fail", scenario=s, seed=sd, success=0)
            for s in race
            for sd in (0, 1)
        ],
        "c_cand1": [
            make_record(
                config_id="c_cand1",
                scenario=s,
                seed=sd,
                success=1 if (i * 2 + sd) < 11 else 0,
            )
            for i, s in enumerate(race)
            for sd in (0, 1)
        ],
        "c_cand2": [
            make_record(
                config_id="c_cand2",
                scenario=s,
                seed=sd,
                success=1 if (i * 2 + sd) < 10 else 0,
            )
            for i, s in enumerate(race)
            for sd in (0, 1)
        ],
    }

    decision = decide(records, configs, race, weights, demand, seed=123)

    assert decision.outcome == "UNDECIDED"
    # c_fail failed the must
    by_cid = {r["config_id"]: r for r in decision.leaderboard}
    assert by_cid["c_fail"]["musts"][0]["status"] == "failed"

    # would-be candidates are c_cand1 and c_cand2
    cand1_needed = by_cid["c_cand1"]["musts"][0]["runs_needed"]
    cand2_needed = by_cid["c_cand2"]["musts"][0]["runs_needed"]
    # size_for_power(0.60, 0.45, 0.05) and size_for_power(0.60, 0.50, 0.05)
    assert (cand1_needed, cand2_needed) == (78, 172)

    # decision.runs_needed is max over would-be candidates
    assert decision.runs_needed["correctness"] == 172
    assert decision.estimates["correctness"] == "estimate"


def test_runs_needed_point_equals_threshold_cannot_tell():
    """When point == threshold, runs_needed has no number and estimate is 'cannot tell at any n'."""
    race = ["s0", "s1"]  # 4 runs
    weights = {"s0": 1.0, "s1": 1.0}
    configs = {"c1": {}}
    # Exactly 2 successes out of 4 runs -> point = 0.50, exactly matches threshold 0.50
    demand = make_demand(must=[{"metric": "correctness", "min": 0.50}])

    records = {
        "c1": [
            make_record(
                config_id="c1",
                scenario=s,
                seed=sd,
                success=1 if sd == 0 else 0,
            )
            for s in race
            for sd in (0, 1)
        ]
    }

    decision = decide(records, configs, race, weights, demand, seed=42)

    assert decision.outcome == "UNDECIDED"
    assert "correctness" not in decision.runs_needed
    assert decision.estimates.get("correctness") == "cannot tell at any n"


# ---------------------------------------------------------------------------
# Requirement 4: factor_effects output matches results.FactorEffects model
# ---------------------------------------------------------------------------


def test_factor_effects_matches_results_model():
    """factor_effects() output must match results.FactorEffects exactly."""
    configs = {
        "c1": {"model": "fast", "prompt": "brief"},
        "c2": {"model": "fast", "prompt": "detailed"},
        "c3": {"model": "smart", "prompt": "brief"},
        "c4": {"model": "smart", "prompt": "detailed"},
    }
    weights = {"s0": 1.0}
    demand = make_demand()

    records = [
        make_record(config_id="c1", scenario="s0", seed=0, success=1),
        make_record(config_id="c2", scenario="s0", seed=0, success=1),
        make_record(config_id="c3", scenario="s0", seed=0, success=0),
        make_record(config_id="c4", scenario="s0", seed=0, success=1),
    ]

    effects = factor_effects(records, configs, weights, demand)

    # Validate against results.FactorEffects model
    fe_model = FactorEffects.model_validate(effects)
    assert fe_model.metric == "correctness"
    assert fe_model.note == "indicative"
    assert "model" in fe_model.factors
    assert "prompt" in fe_model.factors
    assert isinstance(fe_model.factors["model"].range, float)
    assert isinstance(fe_model.factors["model"].by_option, dict)


def test_factor_effects_on_2x2_grid():
    """factor_effects on a hand-built 2x2 grid gives expected option means and ranges."""
    configs = {
        "c1": {"model": "fast", "prompt": "brief"},
        "c2": {"model": "fast", "prompt": "detailed"},
        "c3": {"model": "smart", "prompt": "brief"},
        "c4": {"model": "smart", "prompt": "detailed"},
    }
    weights = {"s0": 1.0}
    demand = make_demand()  # first preference is correctness

    def build_runs(cid: str, rate: float) -> list[Record]:
        n_succ = int(round(rate * 10))
        return [
            make_record(
                config_id=cid,
                scenario="s0",
                seed=i,
                success=1 if i < n_succ else 0,
            )
            for i in range(10)
        ]

    records_round1 = (
        build_runs("c1", 0.6)
        + build_runs("c2", 0.8)
        + build_runs("c3", 0.8)
        + build_runs("c4", 1.0)
    )

    effects = factor_effects(records_round1, configs, weights, demand)

    assert effects["metric"] == "correctness"
    assert effects["note"] == "indicative"

    factors = effects["factors"]
    assert "model" in factors
    assert "prompt" in factors

    assert factors["model"]["by_option"]["fast"] == pytest.approx(0.7)
    assert factors["model"]["by_option"]["smart"] == pytest.approx(0.9)
    assert factors["model"]["range"] == pytest.approx(0.2)

    assert factors["prompt"]["by_option"]["brief"] == pytest.approx(0.7)
    assert factors["prompt"]["by_option"]["detailed"] == pytest.approx(0.9)
    assert factors["prompt"]["range"] == pytest.approx(0.2)


def test_factor_effects_leaves_out_configs_that_failed_a_must():
    """A must-dropped configuration no longer votes and is listed as left out.

    p2-sop has one bad configuration (c4, dropped for a failed latency must) that would
    drag its option mean below p1's; leaving it out reverses nothing that the surviving
    configurations do not show, and the list names the dropped configuration.
    """
    configs = {
        "c1": {"prompt": "p1"},
        "c2": {"prompt": "p1"},
        "c3": {"prompt": "p2"},
        "c4": {"prompt": "p2"},
    }
    weights = {"s0": 1.0}
    demand = make_demand()

    def build_runs(cid: str, successes: int) -> list[Record]:
        return [
            make_record(config_id=cid, scenario="s0", seed=i, success=1 if i < successes else 0)
            for i in range(10)
        ]

    records_round1 = (
        build_runs("c1", 9)
        + build_runs("c2", 9)
        + build_runs("c3", 10)
        + build_runs("c4", 1)
    )

    # Before the fix c4 votes at full weight and p2's mean drops below p1's.
    before = factor_effects(records_round1, configs, weights, demand)
    assert before["factors"]["prompt"]["by_option"]["p2"] < 0.9

    effects = factor_effects(
        records_round1, configs, weights, demand, left_out={"c4": "latency_p95_s"}
    )

    assert effects["factors"]["prompt"]["by_option"]["p2"] == pytest.approx(1.0)
    assert effects["factors"]["prompt"]["by_option"]["p1"] == pytest.approx(0.9)
    assert effects["left_out"] == [{"config_id": "c4", "must": "latency_p95_s"}]


def test_factor_effects_omits_options_with_unknown_values():
    """Options whose configs all have unknown values are left out."""
    configs = {
        "c1": {"harness": "h1"},
        "c2": {"harness": "h2"},
    }
    weights = {"s0": 1.0}
    demand = make_demand(prefer=[{"metric": "cost_per_run_usd"}])

    # c1 has valid cost; c2 has missing cost (cost_usd = None)
    records_round1 = [
        make_record(config_id="c1", scenario="s0", seed=0, cost_usd=0.05),
        make_record(config_id="c2", scenario="s0", seed=0, cost_usd=None),
    ]

    effects = factor_effects(records_round1, configs, weights, demand)
    harness_options = effects["factors"]["harness"]["by_option"]

    assert "h1" in harness_options
    assert "h2" not in harness_options  # c2 cost was None -> option h2 is omitted!
    assert effects["factors"]["harness"]["range"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Determinism and Runner-up assignment
# ---------------------------------------------------------------------------


def test_decide_determinism():
    """Same inputs and seed produce identical Decision."""
    race = [f"s{i}" for i in range(5)]
    weights = {s: 1.0 for s in race}
    configs = {"c1": {"m": "1"}, "c2": {"m": "2"}}
    demand = make_demand(
        must=[{"metric": "correctness", "min": 0.5}],
        prefer=[{"metric": "correctness"}],
    )

    records_by_config = {
        "c1": [
            make_record(config_id="c1", scenario=s, seed=sd, success=1 if sd == 0 else 0)
            for s in race
            for sd in (0, 1)
        ],
        "c2": [
            make_record(config_id="c2", scenario=s, seed=sd, success=1)
            for s in race
            for sd in (0, 1)
        ],
    }

    d1 = decide(records_by_config, configs, race, weights, demand, seed=999)
    d2 = decide(records_by_config, configs, race, weights, demand, seed=999)

    assert d1.outcome == d2.outcome
    assert d1.candidate == d2.candidate
    assert d1.runner_up == d2.runner_up
    assert d1.runs_needed == d2.runs_needed
    assert d1.reason == d2.reason
    assert d1.estimates == d2.estimates
    assert d1.leaderboard == d2.leaderboard


def test_runner_up_assignment_and_intervals():
    """Verify runner_up is the next all-met config, and latency_p95_s is present as None in intervals."""
    race = [f"s{i}" for i in range(10)]
    weights = {s: 1.0 for s in race}
    configs = {
        "c1": {"name": "c1"},
        "c2": {"name": "c2"},
        "c3": {"name": "c3"},
    }
    demand = make_demand(
        must=[{"metric": "correctness", "min": 0.3}],
        prefer=[{"metric": "correctness"}],
    )

    records_by_config = {
        "c1": [
            make_record(config_id="c1", scenario=s, seed=sd, success=1)
            for s in race
            for sd in (0, 1)
        ],
        "c2": [
            make_record(config_id="c2", scenario=s, seed=sd, success=1 if i < 8 else 0)
            for i, s in enumerate(race)
            for sd in (0, 1)
        ],
        "c3": [
            make_record(config_id="c3", scenario=s, seed=sd, success=0)  # fails must min 0.3
            for s in race
            for sd in (0, 1)
        ],
    }

    decision = decide(records_by_config, configs, race, weights, demand, seed=12345)

    assert decision.outcome == "RECOMMEND"
    assert decision.candidate == "c1"
    assert decision.runner_up == "c2"  # c2 meets must min 0.3
    # c3 failed must, so it cannot be candidate or runner_up

    # Check intervals in leaderboard
    for row in decision.leaderboard:
        intervals = row["intervals"]
        assert "correctness" in intervals
        lo, hi = intervals["correctness"]
        assert lo <= hi
        # latency_p95_s is present as an explicit key with None (null in JSON)
        assert "latency_p95_s" in intervals
        assert intervals["latency_p95_s"] is None

# ---------------------------------------------------------------------------
# interval_metrics: limit the bootstrap, always keep must metrics
# ---------------------------------------------------------------------------


def test_interval_metrics_limits_the_bootstrap_but_keeps_must_metrics():
    """Must metrics keep their must interval; metrics outside the set get None."""
    race = [f"s{i}" for i in range(6)]
    weights = {s: 1.0 for s in race}
    configs = {"c1": {"name": "1"}, "c2": {"name": "2"}}
    demand = make_demand(
        must=[{"metric": "correctness", "min": 0.5}],
        prefer=[{"metric": "correctness"}],
    )
    records = {
        cid: [
            make_record(
                config_id=cid,
                scenario=s,
                seed=sd,
                success=1 if sd == 0 else 0,
                calls=2 + i % 3,
            )
            for i, s in enumerate(race)
            for sd in (0, 1)
        ]
        for cid in configs
    }

    decision = decide(
        records,
        configs,
        race,
        weights,
        demand,
        seed=7,
        interval_metrics={"calls_per_run"},
    )

    for row in decision.leaderboard:
        intervals = row["intervals"]
        correctness = {m["must"]: m for m in row["musts"]}["correctness"]
        assert intervals["correctness"] == [correctness["lo"], correctness["hi"]]
        assert intervals["calls_per_run"] is not None
        assert intervals["violation_rate"] is None
        assert intervals["latency_mean_s"] is None
        assert intervals["latency_p95_s"] is None


# ---------------------------------------------------------------------------
# CEO option A: final correctness/consistency musts use at least the Wilson interval
# ---------------------------------------------------------------------------


def test_final_correctness_must_interval_is_exact_clopper_pearson():
    """56/56 successes is not proof of a 0.97 floor, and the bound is now exact.

    One-sided Clopper-Pearson at alpha = 0.05 (m = 1) for 0 bad in 56 gives
    U = 1 - 0.05**(1/56) = 0.05209, so the success interval is [0.94791, 1]:
    a min 0.97 must is not met, a min 0.85 must is met, and the leaderboard
    interval is that same exact interval. The old Wilson widening is gone.
    """
    race = [f"s{i}" for i in range(28)]
    weights = {s: 1.0 for s in race}
    configs = {"c1": {"prompt": "p1"}}
    records = {
        "c1": [
            make_record(config_id="c1", scenario=s, seed=sd, success=1)
            for s in race
            for sd in (0, 1)
        ]
    }

    strict = decide(
        records,
        configs,
        race,
        weights,
        make_demand(must=[{"metric": "correctness", "min": 0.97}]),
        seed=5,
    )
    must = strict.leaderboard[0]["musts"][0]
    assert must["status"] == "unknown"
    assert must["lo"] == pytest.approx(0.05 ** (1.0 / 56), abs=1e-12)
    assert must["lo"] == pytest.approx(0.94791, abs=1e-4)
    assert must["hi"] == pytest.approx(1.0, abs=1e-12)
    assert must["scope"] == "scenario_set"
    assert must["scope_label"] == "on your scenario set"
    assert strict.outcome == "UNDECIDED"
    assert strict.leaderboard[0]["intervals"]["correctness"] == [must["lo"], must["hi"]]

    relaxed = decide(
        records,
        configs,
        race,
        weights,
        make_demand(must=[{"metric": "correctness", "min": 0.85}]),
        seed=5,
    )
    must = relaxed.leaderboard[0]["musts"][0]
    assert must["status"] == "met"
    assert must["lo"] == pytest.approx(0.94791, abs=1e-4)
    assert relaxed.outcome == "RECOMMEND"


# ---------------------------------------------------------------------------
# performance (slow): 220 fully measured configurations
# ---------------------------------------------------------------------------


def perf_records(n_configs=220, scenarios=28):
    race = [f"s{i}" for i in range(scenarios)]
    weights = {s: 1.0 for s in race}
    configs = {f"c{i:03d}": {"model": f"m{i % 5}"} for i in range(n_configs)}
    records = {
        cid: [
            make_record(
                config_id=cid,
                scenario=s,
                seed=sd,
                success=1 if (i + j + sd) % 3 else 0,
                violation=1 if j and (i * j) % 97 == 0 else 0,
                calls=2 + (i + j) % 5,
                cost_usd=0.001 * (1 + (i + j) % 4),
                latency_s=0.5 + 0.01 * ((i + j) % 10),
            )
            for j, s in enumerate(race)
            for sd in (0, 1)
        ]
        for i, cid in enumerate(configs)
    }
    return race, weights, configs, records


@pytest.mark.slow
def test_decide_220_configs_28_scenarios_under_20_seconds():
    race, weights, configs, records = perf_records()
    demand = make_demand(prefer=[{"metric": "net_value_per_month"}], money=True)

    # Process time, not wall time: the target is the CPU work decide does, and
    # another heavy process on the machine must not make this flaky.
    start = time.process_time()
    decision = decide(records, configs, race, weights, demand, seed=5)
    elapsed = time.process_time() - start

    assert len(decision.leaderboard) == len(configs)
    assert elapsed < 20.0, f"decide took {elapsed:.1f}s of CPU"


@pytest.mark.slow
def test_decide_with_one_violation_must_and_no_bootstrap_under_3_seconds():
    race, weights, configs, records = perf_records()
    demand = make_demand(
        must=[{"metric": "violation_rate", "max": 0.001, "confidence": 0.95}]
    )

    start = time.process_time()
    decision = decide(
        records, configs, race, weights, demand, seed=5, interval_metrics=set()
    )
    elapsed = time.process_time() - start

    assert decision.outcome == "UNDECIDED"
    assert elapsed < 3.0, f"decide took {elapsed:.2f}s of CPU"


def test_finding6_intervals_has_all_9_keys_for_unknown_cost_and_finding5b_no_data():
    """Every leaderboard row's intervals has a key for EVERY metric in KNOWN_METRICS.
    Metrics without an interval carry None (null in JSON).
    Also an unknown metric must with no point estimate gets an explanation
    in runs_needed/estimates ('no data for <metric>') instead of being silently skipped.
    """
    race = ["s0", "s1"]
    weights = {"s0": 1.0, "s1": 1.0}
    configs = {"c1": {"name": "c1"}}

    # Demand: must on cost_per_run_usd <= 0.05, prefer on correctness
    demand = make_demand(
        must=[{"metric": "cost_per_run_usd", "max": 0.05}],
        prefer=[{"metric": "correctness"}],
    )

    # All runs have cost_usd=None (unknown cost)
    records_by_config = {
        "c1": [
            make_record(config_id="c1", scenario=s, seed=sd, success=1, cost_usd=None)
            for s in race
            for sd in (0, 1)
        ]
    }

    decision = decide(records_by_config, configs, race, weights, demand, seed=42)

    # 1. Outcome is UNDECIDED (cost must is unknown due to missing cost)
    assert decision.outcome == "UNDECIDED"
    assert decision.candidate is None
    assert len(decision.leaderboard) == 1

    row = decision.leaderboard[0]
    intervals = row["intervals"]

    # Finding 6: all 9 keys from KNOWN_METRICS are present
    assert set(intervals.keys()) == set(KNOWN_METRICS)
    assert len(intervals) == 9

    # Metrics without an interval carry None (cost metrics and latency_p95_s)
    assert intervals["cost_per_run_usd"] is None
    assert intervals["monthly_cost_usd"] is None
    assert intervals["net_value_per_month"] is None
    assert intervals["latency_p95_s"] is None

    # Known metrics with intervals carry [lo, hi]
    assert intervals["correctness"] is not None
    assert isinstance(intervals["correctness"], list)
    assert len(intervals["correctness"]) == 2
    assert intervals["correctness"][0] <= intervals["correctness"][1]

    # Finding 5b: unknown metric must with no point estimate gets explanation in estimates
    assert decision.estimates.get("cost_per_run_usd") == "no data for cost_per_run_usd"
    assert "cost_per_run_usd" not in decision.runs_needed


def test_finding5b_latency_p95_no_point_estimate_gets_explanation():
    """latency_p95_s must with no point estimate gets explanation in estimates."""
    race = ["s0", "s1"]
    weights = {"s0": 1.0, "s1": 1.0}
    configs = {"c1": {}}
    demand_lat = make_demand(
        must=[{"metric": "latency_p95_s", "max": 1.0}]
    )
    records = {
        "c1": [
            make_record(config_id="c1", scenario=s, seed=sd, latency_s=None)
            for s in race
            for sd in (0, 1)
        ]
    }
    dec_lat = decide(records, configs, race, weights, demand_lat, seed=42)
    assert dec_lat.outcome == "UNDECIDED"
    assert dec_lat.estimates.get("latency_p95_s") == "no data for latency_p95_s"
    assert "latency_p95_s" not in dec_lat.runs_needed

