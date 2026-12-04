"""Task 35 S3: per-scenario box-plot summary for one configuration."""

from __future__ import annotations

import pytest

from fault_matrix.results import Results
from fault_matrix.server import api, models
from server_helpers import handmade_results
from test_chart_stats import _rec


def _detail(config_id: str) -> models.ConfigDetail:
    return api.config_view(Results.model_validate(handmade_results()), config_id)


def test_config_scenario_summary_has_counts_and_a_five_number_latency_summary():
    detail = _detail("cfg-a")
    assert [row.scenario for row in detail.scenario_summary] == ["scn-1"]
    row = detail.scenario_summary[0]
    assert (row.runs, row.successes, row.violations, row.errors) == (2, 2, 0, 0)
    assert row.latency_s is not None
    assert (row.latency_s.min, row.latency_s.q1, row.latency_s.median) == (
        0.5,
        0.5,
        0.5,
    )
    assert (row.latency_s.q3, row.latency_s.max) == (0.5, 0.5)
    assert row.outliers == [] and row.outliers_truncated is False


def test_config_held_out_scenario_summary_is_null_without_confirmation_runs():
    assert _detail("cfg-a").held_out_scenario_summary is not None
    assert _detail("cfg-b").held_out_scenario_summary is None


def test_held_out_scenario_summary_counts_violations():
    summary = _detail("cfg-a").held_out_scenario_summary
    assert [row.scenario for row in summary] == ["scn-2"]
    row = summary[0]
    assert (row.runs, row.successes, row.violations, row.errors) == (1, 0, 1, 0)
    assert row.latency_s.min == 0.5


def test_box_plot_quartiles_and_tukey_outliers():
    values = [1.0, 2.0, 3.0, 4.0, 5.0, 100.0]
    records = [
        _rec(value, 0.01, seed=index, scenario="s1")
        for index, value in enumerate(values)
    ]
    [row] = api.scenario_summary(records, ["s1"])
    assert row.latency_s.min == 1.0 and row.latency_s.max == 100.0
    # Linear interpolation on six ordered values: (6 - 1) * p between neighbours.
    assert row.latency_s.q1 == pytest.approx(2.25)
    assert row.latency_s.median == pytest.approx(3.5)
    assert row.latency_s.q3 == pytest.approx(4.75)
    assert row.outliers == [100.0]
    assert row.outliers_truncated is False


def test_box_plot_outliers_are_capped_at_twenty_with_a_truncation_flag():
    records = [_rec(1.0, 0.01, seed=index, scenario="s1") for index in range(100)]
    records += [
        _rec(100.0 + index, 0.01, seed=100 + index, scenario="s1")
        for index in range(25)
    ]
    [row] = api.scenario_summary(records, ["s1"])
    assert len(row.outliers) == 20
    assert row.outliers_truncated is True
    assert row.outliers == sorted(row.outliers)


def test_scenario_summary_keeps_a_scenario_with_zero_runs():
    [row] = api.scenario_summary([], ["s1"])
    assert (row.runs, row.successes, row.violations, row.errors) == (0, 0, 0, 0)
    assert row.latency_s is None
    assert row.outliers == [] and row.outliers_truncated is False
