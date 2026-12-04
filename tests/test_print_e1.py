"""Tests for Fault-Matrix E1 recommendation printing and rank scope re-judging."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from fault_matrix.bounds import SCOPE_LABELS
from fault_matrix.cli import _must_key, _print_recommendation_block, _rank_from_stored, app
from fault_matrix.demand import Demand, MetricMust
from fault_matrix.metrics import judge_rate_need
from fault_matrix.records import Record
from fault_matrix.results import MustResult as StoredMustResult


def _make_sample_results(
    *,
    headline: dict[str, Any] | None = None,
    headline_note: str | None = None,
    holdout_needs: list[dict[str, Any]] | None = None,
    selection_note: dict[str, Any] | None = None,
    diagnostics: dict[str, Any] | None = None,
    must_scope: str = "scenario_set",
) -> SimpleNamespace:
    """Build a SimpleNamespace mimicking a Results document with E1 fields."""
    cand_musts = [
        {
            "must": "correctness",
            "status": "met",
            "point": 0.95,
            "lo": 0.90,
            "hi": 0.98,
            "runs_needed": None,
            "note": None,
            "scope": must_scope,
            "scope_label": SCOPE_LABELS[must_scope],
            "bad_limit": 0.15,
        },
        {
            "must": "violation_rate",
            "status": "met",
            "point": 0.0,
            "lo": 0.0,
            "hi": 0.001,
            "runs_needed": 0,
            "note": None,
            "scope": must_scope,
            "scope_label": SCOPE_LABELS[must_scope],
            "bad_limit": 0.001,
        },
    ]

    leaderboard = [
        SimpleNamespace(
            config_id="cfg-1",
            rank=1,
            tie_group=1,
            options={"model": "m1", "rules": "v1"},
            metrics={"correctness": 0.95, "violation_rate": 0.0},
            musts=cand_musts,
            all_met=True,
            intervals={"correctness": [0.90, 0.98], "latency_p95_s": None},
        ),
        SimpleNamespace(
            config_id="cfg-2",
            rank=2,
            tie_group=2,
            options={"model": "m2", "rules": "v1"},
            metrics={"correctness": 0.88, "violation_rate": 0.002},
            musts=cand_musts,
            all_met=False,
            intervals={"correctness": [0.82, 0.92], "latency_p95_s": None},
        ),
    ]

    rec = SimpleNamespace(
        config_id="cfg-1",
        options={"model": "m1", "rules": "v1"},
        keep_incumbent=False,
        message="Recommended cfg-1 over incumbent",
    )

    conf = SimpleNamespace(
        verdict="SHIP",
        message="Passed held-out confirmation",
    )

    counts = SimpleNamespace(
        runs_started=100,
        runs_cached=20,
        runs_race=72,
        runs_confirm=48,
    )

    return SimpleNamespace(
        outcome="RECOMMEND",
        recommendation=rec,
        confirmation=conf,
        leaderboard=leaderboard,
        incumbent=None,
        factor_effects=None,
        search_log={},
        warnings=[],
        provisional=False,
        counts=counts,
        headline=headline,
        headline_note=headline_note,
        holdout_needs=holdout_needs or [],
        selection_note=selection_note,
        diagnostics=diagnostics,
    )


def test_headline_block_comes_first_and_has_both_scopes(capsys):
    """Headline block comes first and every rate bound line carries both scope labels."""
    demand = Demand(
        volume_per_month=1000,
        prefer=[{"metric": "correctness"}],
        must=[{"metric": "correctness", "min": 0.85}],
    )

    headline = {
        "config_id": "cfg-1",
        "label": "held-out (confirmation runs only)",
        "scenarios": 12,
        "runs": 36,
        "metrics": {"correctness": 0.95, "calls_per_run": 3.2},
        "rate_needs": {
            "correctness": {
                "limit": 0.15,
                "alpha": 0.025,
                "deciding_scope": "scenario_set",
                "scope_label": SCOPE_LABELS["scenario_set"],
                "status": "met",
                "scenario_set": {
                    "label": SCOPE_LABELS["scenario_set"],
                    "lower": 0.90,
                    "upper": 0.08,
                    "n": 36,
                    "k": 1,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
                "population": {
                    "label": SCOPE_LABELS["population"],
                    "lower": 0.88,
                    "upper": 0.12,
                    "n": 12,
                    "k": 1,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
            }
        },
    }

    results = _make_sample_results(headline=headline)
    _print_recommendation_block(results, demand)

    lines = capsys.readouterr().out.splitlines()
    assert len(lines) > 0
    # Assertion 1: headline block comes first
    assert lines[0] == "held-out result (confirmation runs only):"

    # Assertion 2: both scope labels on each rate bound line
    rate_bound_lines = [l for l in lines if "rate need:" in l]
    assert len(rate_bound_lines) == 1
    for line in rate_bound_lines:
        assert SCOPE_LABELS["scenario_set"] in line
        assert SCOPE_LABELS["population"] in line
        # Deciding scope is marked
        assert "deciding: on your scenario set" in line


def test_headline_note_printed_when_headline_is_none(capsys):
    """When headline is None, headline_note is printed first."""
    demand = Demand(
        volume_per_month=1000,
        prefer=[{"metric": "correctness"}],
    )
    note_msg = "candidate is the incumbent: no confirmation run needed"
    results = _make_sample_results(headline=None, headline_note=note_msg)
    _print_recommendation_block(results, demand)

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == note_msg


def test_holdout_needs_table_printed(capsys):
    """holdout_needs table is printed with metric, status, scope label, and size needed."""
    demand = Demand(
        volume_per_month=1000,
        prefer=[{"metric": "correctness"}],
    )
    holdout_needs = [
        {
            "metric": "correctness",
            "limit": 0.15,
            "alpha": 0.025,
            "scope": "scenario_set",
            "scope_label": SCOPE_LABELS["scenario_set"],
            "status": "met",
            "lower": 0.90,
            "upper": 0.08,
            "needed": 0,
            "unit": "runs",
            "note": None,
        },
        {
            "metric": "violation_rate",
            "limit": 0.001,
            "alpha": 0.05,
            "scope": "population",
            "scope_label": SCOPE_LABELS["population"],
            "status": "unknown",
            "lower": 0.0,
            "upper": 0.005,
            "needed": 45,
            "unit": "scenarios",
            "note": None,
        },
    ]

    results = _make_sample_results(holdout_needs=holdout_needs)
    _print_recommendation_block(results, demand)

    out = capsys.readouterr().out
    assert "holdout needs:" in out
    assert f"correctness: met ({SCOPE_LABELS['scenario_set']})" in out
    assert f"violation_rate: unknown ({SCOPE_LABELS['population']})" in out
    assert "45 scenarios needed" in out


def test_every_leaderboard_number_line_has_search_estimate_optimistic(capsys):
    """Every leaderboard line containing a metric value is labelled search estimate (optimistic)."""
    demand = Demand(
        volume_per_month=1000,
        prefer=[{"metric": "correctness"}],
    )
    results = _make_sample_results()
    _print_recommendation_block(results, demand)

    lines = capsys.readouterr().out.splitlines()
    lb_lines = [l for l in lines if l.startswith("#")]
    assert len(lb_lines) == 2
    for line in lb_lines:
        assert "search estimate (optimistic)" in line
        assert "correctness=" in line
    # The candidate's race numbers on the preference and must lines are labelled too.
    race_lines = [l for l in lines if l.startswith(("preference:", "must:"))]
    assert race_lines
    for line in race_lines:
        assert "search estimate (optimistic)" in line


def test_no_rate_bound_line_without_scope_label(capsys):
    """Scan all printed lines: any line with 'upper' or 'bound' MUST have a scope label."""
    demand = Demand(
        volume_per_month=1000,
        prefer=[{"metric": "correctness"}],
        must=[
            {"metric": "correctness", "min": 0.85},
            {"metric": "violation_rate", "max": 0.001, "confidence": 0.95},
        ],
    )

    headline = {
        "config_id": "cfg-1",
        "label": "held-out (confirmation runs only)",
        "scenarios": 12,
        "runs": 36,
        "metrics": {"correctness": 0.95},
        "rate_needs": {
            "correctness": {
                "limit": 0.15,
                "alpha": 0.025,
                "deciding_scope": "scenario_set",
                "scope_label": SCOPE_LABELS["scenario_set"],
                "status": "met",
                "scenario_set": {
                    "label": SCOPE_LABELS["scenario_set"],
                    "lower": 0.90,
                    "upper": 0.08,
                    "n": 36,
                    "k": 1,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
                "population": {
                    "label": SCOPE_LABELS["population"],
                    "lower": 0.88,
                    "upper": 0.12,
                    "n": 12,
                    "k": 1,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
            }
        },
    }

    holdout_needs = [
        {
            "metric": "correctness",
            "limit": 0.15,
            "alpha": 0.025,
            "scope": "scenario_set",
            "scope_label": SCOPE_LABELS["scenario_set"],
            "status": "met",
            "lower": 0.90,
            "upper": 0.08,
            "needed": 0,
            "unit": "runs",
            "note": None,
        }
    ]

    results = _make_sample_results(
        headline=headline,
        holdout_needs=holdout_needs,
        selection_note={"optimism": 0.0215, "z_K": 1.5, "K": 10, "label": "indicative"},
        diagnostics={
            "pairing": {"removed_pct": 38.5},
            "recommended": {"race": {"design_effect": 1.25}},
        },
    )

    _print_recommendation_block(results, demand)
    out = capsys.readouterr().out
    lines = out.splitlines()

    rate_bound_lines_found = 0
    for line in lines:
        if "upper" in line or "bound" in line:
            rate_bound_lines_found += 1
            has_scope = (
                SCOPE_LABELS["scenario_set"] in line
                or SCOPE_LABELS["population"] in line
            )
            assert has_scope, f"Line contains 'upper' or 'bound' without scope label: {line}"

    assert rate_bound_lines_found >= 3


def test_factor_effect_race_numbers_labelled(capsys):
    """Factor effects are computed from race runs, so their numbers carry the label too."""
    demand = Demand(
        volume_per_month=1000,
        prefer=[{"metric": "correctness"}],
    )
    results = _make_sample_results()
    results.factor_effects = SimpleNamespace(
        metric="correctness",
        factors={"model": {"by_option": {"m1": 0.9, "m2": 0.8}, "range": 0.1}},
    )
    _print_recommendation_block(results, demand)

    lines = capsys.readouterr().out.splitlines()
    effect_lines = [l for l in lines if l.strip().startswith("model:")]
    assert len(effect_lines) == 1
    assert "search estimate (optimistic)" in effect_lines[0]


def test_factor_effects_say_what_the_number_is(capsys):
    """FIX4: the block says it averages first-round scores, one vote per configuration,
    with must-dropped configurations left out (FIX3's "dropped later still count" is gone)."""
    demand = Demand(
        volume_per_month=1000,
        prefer=[{"metric": "correctness"}],
    )
    results = _make_sample_results()
    results.factor_effects = SimpleNamespace(
        metric="correctness",
        factors={"model": {"by_option": {"m1": 0.9, "m2": 0.8}, "range": 0.1}},
    )
    _print_recommendation_block(results, demand)

    lines = capsys.readouterr().out.splitlines()
    meaning = [l for l in lines if l.strip().startswith("what this is:")]
    assert len(meaning) == 1
    line = meaning[0]
    assert "first race round" in line
    assert "one vote per configuration" in line
    assert "dropped for failing a must are left out" in line
    assert "still count" not in line


def test_factor_effects_list_must_dropped_configurations_as_left_out(capsys):
    """FIX4: the block names how many configurations a failed must took out of the means."""
    demand = Demand(
        volume_per_month=1000,
        prefer=[{"metric": "correctness"}],
    )
    results = _make_sample_results()
    results.factor_effects = SimpleNamespace(
        metric="correctness",
        factors={"model": {"by_option": {"m1": 0.9, "m2": 0.8}, "range": 0.1}},
        left_out=[
            {"config_id": "c4", "must": "latency_p95_s"},
            {"config_id": "c5", "must": "latency_p95_s"},
            {"config_id": "c6", "must": "correctness"},
        ],
    )
    _print_recommendation_block(results, demand)

    lines = capsys.readouterr().out.splitlines()
    left_out = [l.strip() for l in lines if l.strip().startswith("left out:")]
    assert left_out == [
        "left out: 3 configurations dropped for failing a must (e.g. latency_p95_s)"
    ]
    meaning = [l for l in lines if l.strip().startswith("what this is:")]
    assert len(meaning) == 1
    assert "dropped for failing a must are left out" in meaning[0]
    assert "dropped later still count" not in meaning[0]


def _unproven_results(outcome: str, *, verdict: str | None, keep_incumbent: bool,
                      rec_config: str | None, rec_options: dict[str, str] | None,
                      incumbent: SimpleNamespace | None) -> SimpleNamespace:
    results = _make_sample_results()
    results.outcome = outcome
    results.recommendation = SimpleNamespace(
        config_id=rec_config,
        options=rec_options,
        keep_incumbent=keep_incumbent,
        message=f"{outcome}: no configuration has every must met",
    )
    results.confirmation = (
        None if verdict is None else SimpleNamespace(verdict=verdict, message=f"{verdict}: message")
    )
    results.incumbent = incumbent
    return results


def test_undecided_does_not_recommend_the_incumbent(capsys):
    """FIX4: UNDECIDED keeps the current setup in words, never on the recommend line."""
    demand = Demand(volume_per_month=1000, prefer=[{"metric": "correctness"}])
    incumbent_options = {"model": "m1", "rules": "v1"}
    results = _unproven_results(
        "UNDECIDED",
        verdict=None,
        keep_incumbent=True,
        rec_config="cfg-1",
        rec_options=incumbent_options,
        incumbent=SimpleNamespace(config_id="cfg-1", options=incumbent_options),
    )
    _print_recommendation_block(results, demand)

    lines = capsys.readouterr().out.splitlines()
    assert not [l for l in lines if l.startswith("recommend:")]
    keep = [l for l in lines if l.startswith("no setup is proven yet:")]
    assert keep == [
        "no setup is proven yet: keep the current setup (model=m1 rules=v1) until more tests decide"
    ]


def test_review_does_not_recommend_the_kept_incumbent(capsys):
    """FIX4: REVIEW (top-level RECOMMEND, candidate not proven) does not say recommend:."""
    demand = Demand(volume_per_month=1000, prefer=[{"metric": "correctness"}])
    incumbent_options = {"model": "m1", "rules": "v1"}
    results = _unproven_results(
        "RECOMMEND",
        verdict="REVIEW",
        keep_incumbent=True,
        rec_config="cfg-1",
        rec_options=incumbent_options,
        incumbent=SimpleNamespace(config_id="cfg-1", options=incumbent_options),
    )
    _print_recommendation_block(results, demand)

    lines = capsys.readouterr().out.splitlines()
    assert not [l for l in lines if l.startswith("recommend:")]
    assert "no setup is proven yet: keep the current setup (model=m1 rules=v1) until more tests decide" in lines


def test_block_does_not_recommend_the_kept_incumbent(capsys):
    """FIX4: BLOCK keeps the incumbent, so it is not printed as a recommendation."""
    demand = Demand(volume_per_month=1000, prefer=[{"metric": "correctness"}])
    incumbent_options = {"model": "m1", "rules": "v1"}
    results = _unproven_results(
        "RECOMMEND",
        verdict="BLOCK",
        keep_incumbent=True,
        rec_config="cfg-1",
        rec_options=incumbent_options,
        incumbent=SimpleNamespace(config_id="cfg-1", options=incumbent_options),
    )
    _print_recommendation_block(results, demand)

    lines = capsys.readouterr().out.splitlines()
    assert not [l for l in lines if l.startswith("recommend:")]
    assert "no setup is proven yet: keep the current setup (model=m1 rules=v1) until more tests decide" in lines


def test_review_without_incumbent_says_leading_so_far_not_proven(capsys):
    """FIX4: when a non-incumbent leads but is not proven, say so and do not recommend it."""
    demand = Demand(volume_per_month=1000, prefer=[{"metric": "correctness"}])
    results = _unproven_results(
        "RECOMMEND",
        verdict="REVIEW",
        keep_incumbent=False,
        rec_config="cfg-2",
        rec_options={"model": "m2", "rules": "v1"},
        incumbent=None,
    )
    _print_recommendation_block(results, demand)

    lines = capsys.readouterr().out.splitlines()
    assert not [l for l in lines if l.startswith("recommend:")]
    assert "leading so far, not proven: model=m2 rules=v1" in lines
    assert "no setup is proven yet: there is no current setup to keep" in lines


def test_selection_note_and_diagnostics_formatting(capsys):
    """Selection note is marked indicative and diagnostics prints pairing variance removal and design effect."""
    demand = Demand(
        volume_per_month=1000,
        prefer=[{"metric": "correctness"}],
    )
    results = _make_sample_results(
        selection_note={"optimism": 0.0345, "z_K": 1.25, "K": 4, "label": "indicative"},
        diagnostics={
            "pairing": {"removed_pct": 42.1},
            "recommended": {"race": {"design_effect": 1.3456}},
        },
    )
    _print_recommendation_block(results, demand)

    out = capsys.readouterr().out
    assert "selection note: indicative: the winner's search estimate is likely optimistic by about 0.0345" in out
    assert "pairing removed 42.1% of the variance" in out
    assert "diagnostics: design effect (race) 1.3456" in out


def test_must_key_includes_scope():
    """_must_key distinguishes scope: scenario_set vs population."""
    m_set = MetricMust(metric="correctness", min=0.85, scope="scenario_set")
    m_pop = MetricMust(metric="correctness", min=0.85, scope="population")
    m_default = MetricMust(metric="correctness", min=0.85)

    assert _must_key(m_set) != _must_key(m_pop)
    assert _must_key(m_set) == _must_key(m_default)


def test_must_key_includes_m_count_for_rate_needs():
    """G4: _must_key includes m_count for correctness and p95 rate needs."""
    m_corr = MetricMust(metric="correctness", min=0.85)
    m_p95 = MetricMust(metric="latency_p95_s", max=0.5)
    m_vr = MetricMust(metric="violation_rate", max=0.001, confidence=0.95)

    # Correctness and p95 rate needs depend on m_count (alpha = 0.05 / m_count)
    assert _must_key(m_corr, 1) != _must_key(m_corr, 2)
    assert _must_key(m_p95, 1) != _must_key(m_p95, 2)
    # violation_rate alpha is 1 - confidence, independent of m_count
    assert _must_key(m_vr, 1) == _must_key(m_vr, 2)
    # Non rate needs do not depend on m_count
    m_non_rn = MetricMust(metric="correctness", min=0.85, max=0.99)
    assert _must_key(m_non_rn, 1) == _must_key(m_non_rn, 2)


def test_rank_scope_change_rejudges_must(tmp_path: Path):
    """rank re-judges the must when demand changes scope and prints the new scope label."""
    runner = CliRunner()
    scens = [f"s{i:02d}" for i in range(10)]
    weights = {s: 1.0 for s in scens}

    # All runs success except scenario s00 seed 0
    records = []
    for s in scens:
        for seed in (0, 1):
            records.append(
                {
                    "config_id": "cfg_0",
                    "scenario": s,
                    "seed": seed,
                    "error": None,
                    "success": 0 if (s == "s00" and seed == 0) else 1,
                    "violation": 0,
                    "calls": 2,
                    "cost_usd": 0.01,
                    "latency_s": 0.5,
                }
            )

    stored_demand = {
        "volume_per_month": 1000,
        "must": [{"metric": "correctness", "min": 0.85, "scope": "scenario_set"}],
        "prefer": [{"metric": "correctness"}],
    }

    results_doc = {
        # schema_version is left to results.py's default: 1 on this slice, 2 once
        # the schema-2 branch merges.
        "inputs": {
            "sha256": {"matrix": "m", "demand": "d", "scenarios": "s"},
            "demand": stored_demand,
            "seed": 0,
            "faultgate_version": "0.5.0",
            "fault_matrix_version": "0.1.0",
            "created_utc": "2026-11-14T00:00:00Z",
            "weights": weights,
            "race": scens,
            "held_out": [],
        },
        "counts": {
            "combinations": 1,
            "removed_by_fact_must": [],
            "removed_by_exclude": 0,
            "configurations": 1,
            "incompatible_smoke": 0,
            "race_scenarios": 10,
            "held_out_scenarios": 0,
            "runs_race": len(records),
            "runs_confirm": 0,
            "runs_started": len(records),
            "runs_cached": 0,
        },
        "outcome": "RECOMMEND",
        "recommendation": {
            "config_id": "cfg_0",
            "options": {"model": "m0"},
            "keep_incumbent": False,
            "message": "",
        },
        "confirmation": None,
        "leaderboard": [
            {
                "config_id": "cfg_0",
                "options": {"model": "m0"},
                "metrics": {"correctness": 0.95},
                "intervals": {"correctness": [0.85, 0.99], "latency_p95_s": None},
                "musts": [
                    {
                        "must": "correctness",
                        "status": "met",
                        "point": 0.95,
                        "lo": 0.85,
                        "hi": 0.99,
                        "runs_needed": None,
                        "note": None,
                        "scope": "scenario_set",
                        "scope_label": SCOPE_LABELS["scenario_set"],
                        "bad_limit": 0.15,
                    }
                ],
                "all_met": True,
                "tie_group": 1,
                "rank": 1,
            }
        ],
        "incumbent": None,
        "factor_effects": None,
        "search_log": {"cfg_0": {"status": "survived", "round": None, "reason": "survived"}},
        "records": records,
        "warnings": [],
        "provisional": False,
    }

    results_path = tmp_path / "results.json"
    results_path.write_text(json.dumps(results_doc), encoding="utf-8")

    # Demand with scope changed to population
    new_demand = {
        "volume_per_month": 1000,
        "must": [{"metric": "correctness", "min": 0.85, "scope": "population"}],
        "prefer": [{"metric": "correctness"}],
    }
    demand_path = tmp_path / "demand_population.json"
    demand_path.write_text(json.dumps(new_demand), encoding="utf-8")

    res = runner.invoke(app, ["rank", str(results_path), "--demand", str(demand_path)])
    assert res.exit_code == 0, f"rank failed:\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}"

    # Scope label for population must be printed
    assert SCOPE_LABELS["population"] in res.stdout
    # The must was re-judged with the exact population bound, not copied from store
    pop_must = judge_rate_need(
        MetricMust(metric="correctness", min=0.85, scope="population"),
        [Record(**r) for r in records],
        weights,
        1,
    )
    assert f"interval [{pop_must.lo:.4f}, {pop_must.hi:.4f}]" in res.stdout, res.stdout
    assert "[0.8500, 0.9900]" not in res.stdout
    # Demand changed notice printed
    assert "provisional: demand differs from the demand used during search" in res.stdout


def test_rank_adding_second_metric_must_rejudges_correctness(tmp_path: Path):
    """G4: adding a second metric must re-judges the correctness need instead of reusing it."""
    scens = [f"s{i:02d}" for i in range(10)]
    weights = {s: 1.0 for s in scens}

    # All runs success except scenario s00 seed 0
    records = []
    for s in scens:
        for seed in (0, 1):
            records.append(
                Record(
                    config_id="cfg_0",
                    scenario=s,
                    seed=seed,
                    error=None,
                    success=0 if (s == "s00" and seed == 0) else 1,
                    violation=0,
                    calls=2,
                    cost_usd=0.01,
                    latency_s=0.5,
                )
            )

    stored_demand = Demand(
        volume_per_month=1000,
        must=[MetricMust(metric="correctness", min=0.85)],
        prefer=[{"metric": "correctness"}],
    )

    # Must result for m_count=1 (alpha 0.05)
    m1_must = judge_rate_need(
        MetricMust(metric="correctness", min=0.85),
        records,
        weights,
        m_count=1,
    )
    # Stored row has the m_count=1 must result, in the shape read_results produces
    # (a LeaderboardRow whose musts are MustResult models, not plain dicts).
    stored_rows = {
        "cfg_0": SimpleNamespace(
            musts=[StoredMustResult(**dataclasses.asdict(m1_must))],
            intervals={"correctness": [m1_must.lo, m1_must.hi], "latency_p95_s": None},
        )
    }

    # New demand with second metric must (m_count=2, so alpha becomes 0.05 / 2 = 0.025)
    new_demand = Demand(
        volume_per_month=1000,
        must=[
            MetricMust(metric="correctness", min=0.85),
            MetricMust(metric="latency_p95_s", max=1.0),
        ],
        prefer=[{"metric": "correctness"}],
    )

    # 1. Directly in _rank_from_stored:
    decision = _rank_from_stored(
        records_by_config={"cfg_0": records},
        configs={"cfg_0": {"model": "m0"}},
        race=scens,
        weights=weights,
        stored_demand=stored_demand,
        new_demand=new_demand,
        stored_rows=stored_rows,
        seed=0,
    )

    m2_must = judge_rate_need(
        MetricMust(metric="correctness", min=0.85),
        records,
        weights,
        m_count=2,
    )

    corr_res = next(m for m in decision.leaderboard[0]["musts"] if m["must"] == "correctness")
    # Correctness was re-judged with m_count=2 (alpha 0.025), NOT reused from store (alpha 0.05)
    assert corr_res["lo"] == pytest.approx(m2_must.lo, rel=1e-5)
    assert corr_res["hi"] == pytest.approx(m2_must.hi, rel=1e-5)
    # The interval at alpha 0.025 is wider (lower lower-bound) than at alpha 0.05
    assert m2_must.lo < m1_must.lo
    assert corr_res["lo"] != pytest.approx(m1_must.lo, rel=1e-5)

    # 2. End-to-end CLI invocation:
    runner = CliRunner()
    results_doc = {
        "inputs": {
            "sha256": {"matrix": "m", "demand": "d", "scenarios": "s"},
            "demand": {
                "volume_per_month": 1000,
                "must": [{"metric": "correctness", "min": 0.85}],
                "prefer": [{"metric": "correctness"}],
            },
            "seed": 0,
            "faultgate_version": "0.5.0",
            "fault_matrix_version": "0.1.0",
            "created_utc": "2026-11-14T00:00:00Z",
            "weights": weights,
            "race": scens,
            "held_out": [],
        },
        "counts": {
            "combinations": 1,
            "removed_by_fact_must": [],
            "removed_by_exclude": 0,
            "configurations": 1,
            "incompatible_smoke": 0,
            "race_scenarios": 10,
            "held_out_scenarios": 0,
            "runs_race": len(records),
            "runs_confirm": 0,
            "runs_started": len(records),
            "runs_cached": 0,
        },
        "outcome": "RECOMMEND",
        "recommendation": {
            "config_id": "cfg_0",
            "options": {"model": "m0"},
            "keep_incumbent": False,
            "message": "",
        },
        "confirmation": None,
        "leaderboard": [
            {
                "config_id": "cfg_0",
                "options": {"model": "m0"},
                "metrics": {"correctness": 0.95},
                "intervals": {"correctness": [m1_must.lo, m1_must.hi], "latency_p95_s": None},
                "musts": [dataclasses.asdict(m1_must)],
                "all_met": True,
                "tie_group": 1,
                "rank": 1,
            }
        ],
        "incumbent": None,
        "factor_effects": None,
        "search_log": {"cfg_0": {"status": "survived", "round": None, "reason": "survived"}},
        "records": [dataclasses.asdict(r) for r in records],
        "warnings": [],
        "provisional": False,
    }
    results_path = tmp_path / "results_g4.json"
    results_path.write_text(json.dumps(results_doc), encoding="utf-8")

    demand_two_path = tmp_path / "demand_two.json"
    demand_two_path.write_text(
        json.dumps(
            {
                "volume_per_month": 1000,
                "must": [
                    {"metric": "correctness", "min": 0.85},
                    {"metric": "latency_p95_s", "max": 1.0},
                ],
                "prefer": [{"metric": "correctness"}],
            }
        ),
        encoding="utf-8",
    )

    res = runner.invoke(app, ["rank", str(results_path), "--demand", str(demand_two_path)])
    assert res.exit_code == 0, f"rank failed:\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    # Re-judged with m_count=2 interval, not the stored m_count=1 interval
    assert f"interval [{m2_must.lo:.4f}, {m2_must.hi:.4f}]" in res.stdout
    assert f"interval [{m1_must.lo:.4f}, {m1_must.hi:.4f}]" not in res.stdout


def test_heldout_block_prints_failure_rate_bound_for_correctness(capsys):
    """G5: held-out headline and holdout-needs table label a bad-event bound as such."""
    demand = Demand(
        volume_per_month=1000,
        prefer=[{"metric": "correctness"}],
        must=[
            {"metric": "correctness", "min": 0.85},
            {"metric": "violation_rate", "max": 0.001, "confidence": 0.95},
            {"metric": "latency_p95_s", "max": 0.5},
        ],
    )
    headline = {
        "config_id": "cfg-1",
        "label": "held-out (confirmation runs only)",
        "scenarios": 12,
        "runs": 36,
        "metrics": {"correctness": 0.95, "violation_rate": 0.0, "latency_p95_s": 0.42},
        "rate_needs": {
            "correctness": {
                "limit": 0.15,
                "alpha": 0.025,
                "deciding_scope": "scenario_set",
                "scope_label": SCOPE_LABELS["scenario_set"],
                "status": "met",
                "scenario_set": {
                    "label": SCOPE_LABELS["scenario_set"],
                    "lower": 0.01,
                    "upper": 0.08,
                    "n": 36,
                    "k": 1,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
                "population": {
                    "label": SCOPE_LABELS["population"],
                    "lower": 0.02,
                    "upper": 0.12,
                    "n": 12,
                    "k": 1,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
            },
            "violation_rate": {
                "limit": 0.001,
                "alpha": 0.05,
                "deciding_scope": "population",
                "scope_label": SCOPE_LABELS["population"],
                "status": "met",
                "scenario_set": {
                    "label": SCOPE_LABELS["scenario_set"],
                    "lower": 0.0,
                    "upper": 0.0005,
                    "n": 36,
                    "k": 0,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
                "population": {
                    "label": SCOPE_LABELS["population"],
                    "lower": 0.0,
                    "upper": 0.0008,
                    "n": 12,
                    "k": 0,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
            },
            "latency_p95_s": {
                "limit": 0.05,
                "alpha": 0.05,
                "deciding_scope": "scenario_set",
                "scope_label": SCOPE_LABELS["scenario_set"],
                "status": "unknown",
                "scenario_set": {
                    "label": SCOPE_LABELS["scenario_set"],
                    "lower": 0.01,
                    "upper": 0.09,
                    "n": 36,
                    "k": 1,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
                "population": {
                    "label": SCOPE_LABELS["population"],
                    "lower": 0.02,
                    "upper": 0.13,
                    "n": 12,
                    "k": 1,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
            },
        },
    }
    holdout_needs = [
        {
            "metric": "correctness",
            "limit": 0.15,
            "alpha": 0.025,
            "scope": "scenario_set",
            "scope_label": SCOPE_LABELS["scenario_set"],
            "status": "met",
            "lower": 0.01,
            "upper": 0.08,
            "needed": 0,
            "unit": "runs",
            "note": None,
        },
        {
            "metric": "violation_rate",
            "limit": 0.001,
            "alpha": 0.05,
            "scope": "population",
            "scope_label": SCOPE_LABELS["population"],
            "status": "met",
            "lower": 0.0,
            "upper": 0.0008,
            "needed": 0,
            "unit": "scenarios",
            "note": None,
        },
        {
            "metric": "latency_p95_s",
            "limit": 0.05,
            "alpha": 0.05,
            "scope": "scenario_set",
            "scope_label": SCOPE_LABELS["scenario_set"],
            "status": "unknown",
            "lower": 0.01,
            "upper": 0.09,
            "needed": 100,
            "unit": "runs",
            "note": None,
        },
    ]

    results = _make_sample_results(headline=headline, holdout_needs=holdout_needs)
    _print_recommendation_block(results, demand)

    out = capsys.readouterr().out
    lines = out.splitlines()

    # In headline: correctness uses 'failure-rate bound' while violation_rate uses 'bound'
    corr_headline = next(l for l in lines if "rate need: correctness" in l)
    assert "on your scenario set failure-rate bound [0.0100, 0.0800]" in corr_headline
    assert "on tasks like these failure-rate bound [0.0200, 0.1200]" in corr_headline

    vr_headline = next(l for l in lines if "rate need: violation_rate" in l)
    assert "failure-rate bound" not in vr_headline
    assert "bound [" in vr_headline

    # In holdout_needs: correctness uses 'failure-rate bound'. The metrics lines
    # above also start with the metric name, so select the row that carries its
    # scope label (every rate bound must be printed with one).
    corr_hn = next(
        l for l in lines
        if l.strip().startswith("correctness:") and SCOPE_LABELS["scenario_set"] in l
    )
    assert "failure-rate bound [0.0100, 0.0800]" in corr_hn

    vr_hn = next(
        l for l in lines
        if l.strip().startswith("violation_rate:") and SCOPE_LABELS["population"] in l
    )
    assert "failure-rate bound" not in vr_hn
    assert "bound [0.0000, 0.0008]" in vr_hn

    # p95's printed bound is the share above T, not seconds, so it is labelled
    # the same way: a reader must not take 0.09 for a latency bound.
    p95_headline = next(l for l in lines if "rate need: latency_p95_s" in l)
    assert "failure-rate bound [0.0100, 0.0900]" in p95_headline
    p95_hn = next(
        l for l in lines
        if l.strip().startswith("latency_p95_s:") and SCOPE_LABELS["scenario_set"] in l
    )
    assert "failure-rate bound [0.0100, 0.0900]" in p95_hn
