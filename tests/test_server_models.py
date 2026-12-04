"""Tests for Fault-Matrix server Pydantic models.

Verifies:
1. Every model field across all models defined in models.py has a non-empty description.
2. Every model enforces extra='forbid'.
3. Headline, HoldoutNeed, SelectionNote, Diagnostics, and FactorEffectsView validate
   the exact dictionary structures produced by their respective writer functions.
4. Validation constraints (e.g. interval length, closed enum sets, page models).
"""

from __future__ import annotations

import typing
from typing import Any, get_args

import pytest
from pydantic import BaseModel, ValidationError

from fault_matrix.diagnostics import pairing, selection_note, variance_split
from fault_matrix.results import (
    SEARCH_LOG_STATUSES,
    Counts,
    Inputs,
    MetricInfo,
    MustResult,
    Recommendation,
    Record,
    SearcherInfo,
)
import fault_matrix.server.models as m


def _get_server_model_classes() -> list[type[BaseModel]]:
    """Discover all BaseModel subclasses defined in fault_matrix.server.models."""
    classes = []
    for name in dir(m):
        obj = getattr(m, name)
        if (
            isinstance(obj, type)
            and issubclass(obj, BaseModel)
            and obj.__module__ == m.__name__
        ):
            classes.append(obj)
    return classes


# ---------------------------------------------------------------------------
# Requirement: Every field has a non-empty description
# ---------------------------------------------------------------------------


def test_every_model_field_has_non_empty_description():
    """Every field in every model written in models.py must have a non-empty description."""
    model_classes = _get_server_model_classes()
    assert len(model_classes) >= 15, f"Expected at least 15 models, found {len(model_classes)}"

    missing_descriptions: list[str] = []
    for cls in model_classes:
        for field_name, field_info in cls.model_fields.items():
            desc = field_info.description
            if desc is None or not desc.strip():
                missing_descriptions.append(f"{cls.__name__}.{field_name}")

    assert (
        not missing_descriptions
    ), f"Fields missing descriptions: {missing_descriptions}"


def test_every_model_enforces_extra_forbid():
    """All models in models.py must configure extra='forbid'."""
    model_classes = _get_server_model_classes()
    for cls in model_classes:
        extra = cls.model_config.get("extra")
        assert (
            extra == "forbid"
        ), f"{cls.__name__} has extra={extra!r}, expected 'forbid'"


# ---------------------------------------------------------------------------
# Headline validation against search.py writer
# ---------------------------------------------------------------------------


def test_headline_validates_writer_output():
    """Headline validates the exact dictionary structure written in search.py."""
    headline_data = {
        "config_id": "cfg-abc-123",
        "label": "held-out (confirmation runs only)",
        "scenarios": 5,
        "runs": 15,
        "metrics": {
            "correctness": 0.92,
            "consistency": 0.88,
            "violation_rate": 0.0,
            "calls_per_run": 3.0,
            "cost_per_run_usd": 0.015,
            "monthly_cost_usd": 750.0,
            "latency_mean_s": 1.25,
            "latency_p95_s": 2.1,
            "net_value_per_month": None,
        },
        "rate_needs": {
            "correctness": {
                "limit": 0.1,
                "alpha": 0.05,
                "deciding_scope": "scenario_set",
                "scope_label": "on your scenario set",
                "status": "met",
                "scenario_set": {
                    "label": "on your scenario set",
                    "lower": 0.0,
                    "upper": 0.08,
                    "n": 15,
                    "k": 1.0,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
                "population": {
                    "label": "on tasks like these",
                    "lower": 0.0,
                    "upper": 0.14,
                    "n": 5,
                    "k": 1.0,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
            }
        },
    }

    validated = m.Headline.model_validate(headline_data)
    assert validated.config_id == "cfg-abc-123"
    assert validated.scenarios == 5
    assert validated.runs == 15
    assert validated.metrics["correctness"] == 0.92
    assert "correctness" in validated.rate_needs
    assert validated.rate_needs["correctness"].status == "met"
    assert validated.rate_needs["correctness"].scenario_set.upper == 0.08

    # Reject unexpected fields
    bad_data = dict(headline_data, unexpected_field="should_fail")
    with pytest.raises(ValidationError):
        m.Headline.model_validate(bad_data)


# ---------------------------------------------------------------------------
# HoldoutNeed validation against search.py writer
# ---------------------------------------------------------------------------


def test_holdout_need_validates_writer_output():
    """HoldoutNeed validates the exact dictionary structures written in search.py."""
    need_runs = {
        "metric": "correctness",
        "limit": 0.1,
        "alpha": 0.05,
        "scope": "scenario_set",
        "scope_label": "on your scenario set",
        "status": "met",
        "lower": 0.0,
        "upper": 0.08,
        "needed": None,
        "unit": "runs",
        "note": None,
    }
    v1 = m.HoldoutNeed.model_validate(need_runs)
    assert v1.metric == "correctness"
    assert v1.unit == "runs"
    assert v1.needed is None

    need_scenarios = {
        "metric": "violation_rate",
        "limit": 0.01,
        "alpha": 0.025,
        "scope": "population",
        "scope_label": "on tasks like these",
        "status": "unknown",
        "lower": 0.0,
        "upper": 0.03,
        "needed": 64,
        "unit": "scenarios",
        "note": "cannot tell at any n",
    }
    v2 = m.HoldoutNeed.model_validate(need_scenarios)
    assert v2.metric == "violation_rate"
    assert v2.unit == "scenarios"
    assert v2.needed == 64
    assert v2.note == "cannot tell at any n"

    # Reject unexpected fields
    with pytest.raises(ValidationError):
        m.HoldoutNeed.model_validate(dict(need_runs, extra="bad"))


# ---------------------------------------------------------------------------
# SelectionNote validation against diagnostics.py writer
# ---------------------------------------------------------------------------


def test_selection_note_validates_writer_output():
    """SelectionNote validates the real output of diagnostics.selection_note."""
    writer_output = selection_note(se=0.035, K=16)
    assert writer_output is not None

    validated = m.SelectionNote.model_validate(writer_output)
    assert validated.K == 16
    assert validated.label == "indicative"
    assert validated.z_K == pytest.approx(writer_output["z_K"])
    assert validated.optimism == pytest.approx(writer_output["optimism"])

    # Reject unexpected fields
    with pytest.raises(ValidationError):
        m.SelectionNote.model_validate(dict(writer_output, extra="bad"))


# ---------------------------------------------------------------------------
# Diagnostics validation against diagnostics.py writers
# ---------------------------------------------------------------------------


def test_diagnostics_validates_writer_output():
    """Diagnostics validates the exact structures from variance_split and pairing."""
    race_split = variance_split({"s1": [1.0, 2.0], "s2": [2.0, 3.0]})
    held_split = variance_split({"h1": [1.0, 1.0], "h2": [0.0, 1.0]})
    pair_res = pairing({"h1": 1.0, "h2": 0.5}, {"h1": 0.5, "h2": 1.0})

    diag_dict: dict[str, Any] = {
        "recommended": {
            "race": race_split,
            "held_out": held_split,
        },
        "incumbent": {
            "race": race_split,
            "held_out": None,
        },
        "pairing": pair_res,
    }

    validated = m.Diagnostics.model_validate(diag_dict)
    assert validated.recommended is not None
    assert validated.recommended.race is not None
    assert validated.recommended.race.scenarios == 2
    assert validated.pairing is not None
    assert validated.pairing.removed_pct == pytest.approx(pair_res["removed_pct"])

    # Nullable sections when no incumbent or held_out
    empty_diag = {
        "recommended": {"race": None, "held_out": None},
        "incumbent": None,
        "pairing": None,
    }
    v_empty = m.Diagnostics.model_validate(empty_diag)
    assert v_empty.incumbent is None
    assert v_empty.pairing is None

    # Reject unexpected fields
    with pytest.raises(ValidationError):
        m.Diagnostics.model_validate(dict(diag_dict, extra="bad"))


# ---------------------------------------------------------------------------
# FactorEffectsView validation against decide.py writer
# ---------------------------------------------------------------------------


def test_factor_effects_view_validates_writer_output():
    """FactorEffectsView validates the exact dictionary shape from decide.factor_effects."""
    factor_effects_dict = {
        "factors": {
            "model": {
                "by_option": {"gpt-4": 0.95, "claude-3": 0.91},
                "range": 0.04,
            },
            "rules": {
                "by_option": {"strict": 0.94, "loose": 0.92},
                "range": 0.02,
            },
        },
        "metric": "correctness",
        "note": "indicative",
    }

    validated = m.FactorEffectsView.model_validate(factor_effects_dict)
    assert validated.metric == "correctness"
    assert validated.note == "indicative"
    assert "model" in validated.factors
    assert validated.factors["model"].range == 0.04
    assert validated.factors["model"].by_option["gpt-4"] == 0.95

    # Reject unexpected fields
    with pytest.raises(ValidationError):
        m.FactorEffectsView.model_validate(dict(factor_effects_dict, extra="bad"))


def test_factor_effects_view_accepts_left_out_configurations():
    """FIX4: the view carries the writer's left-out list, and old files default to none."""
    legacy = m.FactorEffectsView.model_validate(
        {"factors": {}, "metric": "correctness", "note": "indicative"}
    )
    assert legacy.left_out == []
    assert legacy.left_out_note is None

    view = m.FactorEffectsView.model_validate(
        {
            "factors": {},
            "metric": "correctness",
            "note": "indicative",
            "left_out": [{"config_id": "c4", "must": "latency_p95_s"}],
        }
    )
    assert view.left_out[0].config_id == "c4"
    assert view.left_out[0].must == "latency_p95_s"


# ---------------------------------------------------------------------------
# ErrorCode and ErrorBody validation
# ---------------------------------------------------------------------------


def test_error_codes_match_contract():
    """ErrorCode matches the exact 13 codes in the frozen Wave 2 contract."""
    expected_codes = {
        "bad_host",
        "bad_path",
        "bad_origin",
        "unauthorized",
        "write_requires_localhost",
        "not_found",
        "already_exists",
        "job_already_running",
        "invalid_job_state",
        "too_large",
        "unsupported_media_type",
        "invalid_request",
        "internal",
    }
    assert set(get_args(m.ErrorCode)) == expected_codes


def test_error_body_validation():
    """ErrorBody and ErrorDetail validate valid error payloads and reject invalid ones."""
    body = m.ErrorBody(error=m.ErrorDetail(code="not_found", message="resource not found"))
    assert body.error.code == "not_found"
    assert body.error.message == "resource not found"

    with pytest.raises(ValidationError):
        m.ErrorDetail(code="unknown_code", message="error")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# MetricValue interval validation
# ---------------------------------------------------------------------------


def test_metric_value_interval_validation():
    """MetricValue requires interval to be None or exactly 2 items [lower, upper]."""
    mv_none = m.MetricValue(value=0.9)
    assert mv_none.value == 0.9
    assert mv_none.interval is None

    mv_two = m.MetricValue(value=0.9, interval=[0.85, 0.95], interval_kind="estimate")
    assert mv_two.interval == [0.85, 0.95]

    with pytest.raises(ValidationError):
        m.MetricValue(value=0.9, interval=[0.85])

    with pytest.raises(ValidationError):
        m.MetricValue(value=0.9, interval=[0.85, 0.90, 0.95])


# ---------------------------------------------------------------------------
# SearchLogStatus closed set
# ---------------------------------------------------------------------------


def test_search_log_statuses_match_results():
    """SearchLogStatus matches results.SEARCH_LOG_STATUSES closed set."""
    assert set(get_args(m.SearchLogStatus)) == set(SEARCH_LOG_STATUSES)

    item = m.SearchLogItem(
        config_id="cfg-1",
        options={"model": "m1"},
        status="survived",
        reason="passed race",
        round=2,
    )
    assert item.status == "survived"

    with pytest.raises(ValidationError):
        m.SearchLogItem(
            config_id="cfg-1",
            status="unknown_status",  # type: ignore[arg-type]
            reason="invalid",
        )


# ---------------------------------------------------------------------------
# StatusResponse validation
# ---------------------------------------------------------------------------


def test_status_response_validation():
    """StatusResponse validates full status payloads."""
    searcher = SearcherInfo(
        name="racing",
        version="0.1.0",
        seed=42,
        reason="all rounds completed",
        stop_reason=None,
        seconds_per_trial=None,
    )
    status = m.StatusResponse(
        fault_matrix_version="0.1.0",
        schema_version=3,
        sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        modified_utc="2026-11-15T12:00:00Z",
        provisional=False,
        searcher=searcher,
        warnings=["warning 1"],
        reload_warning=None,
    )
    assert status.schema_version == 3
    assert status.searcher is not None
    assert status.searcher.name == "racing"


# ---------------------------------------------------------------------------
# Page models validation (no generic Page)
# ---------------------------------------------------------------------------


def test_page_models_have_explicit_names_and_items():
    """LeaderboardPage, SearchLogPage, and RunsPage have explicit models and types."""
    lb_page = m.LeaderboardPage(
        items=[
            m.LeaderboardItem(
                config_id="cfg-1",
                options={"model": "m1"},
                rank=1,
                tie_group=1,
                all_met=True,
                metrics={
                    "correctness": m.MetricValue(
                        value=0.9,
                        interval=[0.85, 0.95],
                        interval_kind="estimate",
                    )
                },
                musts=[
                    MustResult(
                        must="correctness",
                        status="met",
                        point=0.9,
                        lo=0.85,
                        hi=0.95,
                    )
                ],
            )
        ],
        total=1,
        offset=0,
        limit=100,
    )
    assert len(lb_page.items) == 1
    assert lb_page.total == 1

    sl_page = m.SearchLogPage(
        items=[
            m.SearchLogItem(
                config_id="cfg-2",
                options=None,
                status="incompatible",
                reason="smoke test failed",
            )
        ],
        total=1,
        offset=0,
        limit=100,
    )
    assert len(sl_page.items) == 1
    assert sl_page.items[0].status == "incompatible"

    runs_page = m.RunsPage(
        items=[
            Record(
                config_id="cfg-1",
                scenario="sc-1",
                seed=0,
                error=None,
                success=1,
                violation=0,
                calls=2,
                cost_usd=0.01,
                latency_s=1.2,
                checks_fired=["check_safety"],
            )
        ],
        total=1,
        offset=0,
        limit=100,
    )
    assert len(runs_page.items) == 1
    assert runs_page.items[0].checks_fired == ["check_safety"]


# ---------------------------------------------------------------------------
# ConfigDetail validation
# ---------------------------------------------------------------------------


def test_config_detail_validation():
    """ConfigDetail validates all configuration details including run counts and checks."""
    cd = m.ConfigDetail(
        config_id="cfg-1",
        options={"model": "gpt-4", "rules": "strict"},
        facts={"model": {"context_window": 128000}},
        excluded=False,
        leaderboard=None,
        search_log=m.SearchLogItem(
            config_id="cfg-1",
            options={"model": "gpt-4", "rules": "strict"},
            status="survived",
            reason="winner",
            round=3,
        ),
        runs=m.RunCounts(total=30, errors=1, by_seed={"0": 10, "1": 10, "2": 10}),
        failed_scenarios=["sc-hard-1"],
        checks_fired={"check_safety": 2, "check_relevance": 5},
    )
    assert cd.config_id == "cfg-1"
    assert cd.runs.total == 30
    assert cd.checks_fired["check_safety"] == 2
    assert cd.failed_scenarios == ["sc-hard-1"]


# ---------------------------------------------------------------------------
# TradeoffItem and TradeoffResponse validation
# ---------------------------------------------------------------------------


def test_tradeoff_models_validation():
    """TradeoffItem and TradeoffResponse validate 2D trade-off metrics."""
    item = m.TradeoffItem(
        config_id="cfg-1",
        options={"model": "m1"},
        x=m.MetricValue(value=0.95, interval=[0.9, 1.0], interval_kind="estimate"),
        y=m.MetricValue(value=500.0, interval=[450.0, 550.0], interval_kind="estimate"),
        is_incumbent=False,
        is_recommended=True,
        all_met=True,
        pareto=True,
    )
    resp = m.TradeoffResponse(items=[item], total=1)
    assert resp.total == 1
    assert resp.items[0].pareto is True


# ---------------------------------------------------------------------------
# ConfirmationView validation
# ---------------------------------------------------------------------------


def test_confirmation_view_validation():
    """ConfirmationView validates held-out confirmation result views."""
    cv = m.ConfirmationView(
        verdict="SHIP",
        baseline="cfg-0",
        message="Recommended candidate surpasses incumbent baseline",
        compare={"diff": {"correctness": 0.05}},
    )
    assert cv.verdict == "SHIP"
    assert cv.baseline == "cfg-0"


# ---------------------------------------------------------------------------
# ResultsResponse validation
# ---------------------------------------------------------------------------


def test_results_response_validation():
    """ResultsResponse validates complete top-level results response."""
    resp = m.ResultsResponse(
        outcome="RECOMMEND",
        recommendation=Recommendation(
            config_id="cfg-1",
            options={"model": "m1"},
            keep_incumbent=False,
            message="cfg-1 recommended",
        ),
        keep_incumbent=False,
        confirmation=m.ConfirmationView(
            verdict="SHIP",
            baseline="cfg-0",
            message="passed",
            compare=None,
        ),
        headline=None,
        headline_note="headline unavailable: the candidate is the incumbent or has no baseline",
        holdout_needs=[],
        selection_note=None,
        diagnostics=None,
        counts=Counts(
            combinations=10,
            removed_by_fact_must=2,
            removed_by_exclude=1,
            configurations=7,
            incompatible_smoke=0,
            race_scenarios=5,
            held_out_scenarios=2,
            runs_race=35,
            runs_confirm=10,
            runs_started=45,
            runs_cached=0,
        ),
        demand={"volume_per_month": 10000, "prefer": [{"metric": "correctness"}]},
        incumbent=None,
        factor_effects=None,
        metrics=[
            MetricInfo(
                name="correctness",
                direction="higher",
                unit="fraction",
                default_tie=0.02,
                default_tie_relative=False,
                kind="rate",
            )
        ],
        factors={"model": ["m1", "m2"]},
        inputs=Inputs(
            sha256={"matrix": "a" * 64, "demand": "b" * 64, "scenarios": "c" * 64},
            demand={"volume_per_month": 10000},
            weights={"sc-1": 1.0},
            race=["sc-1"],
            held_out=["h-1"],
            seed=42,
            faultgate_version="0.5.0",
            fault_matrix_version="0.1.0",
            created_utc="2026-11-15T12:00:00Z",
        ),
    )
    assert resp.outcome == "RECOMMEND"
    assert resp.counts.combinations == 10
    assert len(resp.metrics) == 1


# ---------------------------------------------------------------------------
# RankRequest and RankResponse validation
# ---------------------------------------------------------------------------


def test_rank_models_validation():
    """RankRequest and RankResponse validate re-ranking endpoints."""
    req = m.RankRequest(
        volume_per_month=50000,
        must=[],
        prefer=[{"metric": "correctness"}],  # type: ignore[list-item]
        money=None,
    )
    assert req.volume_per_month == 50000

    # Reject unknown keys in RankRequest
    with pytest.raises(ValidationError):
        m.RankRequest.model_validate({"volume_per_month": 50000, "extra_key": "not_allowed"})

    resp = m.RankResponse(
        outcome="RECOMMEND",
        candidate="cfg-1",
        provisional=False,
        search_provisional=False,
        leaderboard=[],
        runs_needed={"violation_rate": 100, "correctness": "cannot tell at any n"},
        race_again=[m.RaceAgain(config_id="cfg-2", reason="lost to leader in round 1")],
        newly_allowed=["cfg-9"],
        warnings=[],
    )
    assert resp.outcome == "RECOMMEND"
    assert resp.candidate == "cfg-1"
    assert len(resp.race_again) == 1
    assert resp.newly_allowed == ["cfg-9"]
    assert resp.runs_needed["violation_rate"] == 100
    assert resp.runs_needed["correctness"] == "cannot tell at any n"
