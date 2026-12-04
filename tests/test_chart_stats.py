"""Task 35: additive chart statistics (percentiles, scenario matrix, scenario summary).

Standard library only for the server tests: one real uvicorn server in a thread
(see server_helpers) and one results fixture built through the real decision
layer (scripts/make_results_fixture.py, built once per session by conftest).
"""

from __future__ import annotations

import json

import pytest

from fault_matrix.results import Record, Results, read_results
from fault_matrix.server import api, models
from server_helpers import TEST_TOKEN, LiveServer, handmade_results


def _rec(
    latency: float | None = 0.5,
    cost: float | None = 0.01,
    *,
    error: str | None = None,
    config: str = "cfg-a",
    scenario: str = "scn-1",
    seed: int = 0,
    success: int = 1,
    violation: int = 0,
) -> Record:
    return Record(
        config_id=config,
        scenario=scenario,
        seed=seed,
        error=error,
        success=success,
        violation=violation,
        calls=1,
        cost_usd=cost,
        latency_s=latency,
    )


# ---------------------------------------------------------------------------
# S1: percentiles and distribution
# ---------------------------------------------------------------------------


def test_percentiles_one_value_has_every_quantile_at_that_value():
    p = api.percentiles_view([5.0])
    assert (p.n, p.min, p.p50, p.p90, p.p95, p.p99, p.max) == (1, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0)


def test_percentiles_two_values_interpolate_linearly():
    p = api.percentiles_view([1.0, 2.0])
    assert p.n == 2
    assert p.min == p.p50 - 0.5 == 1.0
    assert p.p50 == 1.5
    assert p.p90 == pytest.approx(1.9)
    assert p.p95 == pytest.approx(1.95)
    assert p.p99 == pytest.approx(1.99)
    assert p.max == 2.0


def test_percentiles_five_values_use_the_metrics_percentile_method():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    p = api.percentiles_view(values)
    assert p.p50 == pytest.approx(3.0)
    assert p.p90 == pytest.approx(4.6)
    assert p.p95 == pytest.approx(4.8)
    assert p.p99 == pytest.approx(4.96)
    assert p.min == 1.0 and p.max == 5.0


def test_percentiles_ties_and_empty():
    p = api.percentiles_view([2.0, 2.0, 2.0])
    assert (p.min, p.p50, p.p90, p.p95, p.p99, p.max) == (2.0,) * 6
    assert api.percentiles_view([]) is None


def test_distribution_keeps_n_for_three_runs_and_ignores_errors():
    records = [
        _rec(0.1, 0.01, seed=0),
        _rec(0.2, 0.02, seed=1),
        _rec(0.3, None, seed=2),
        _rec(9.0, 9.0, seed=3, error="boom"),
    ]
    d = api.distribution_view(records)
    assert d.latency_s.n == 3
    assert d.latency_s.min == 0.1 and d.latency_s.max == 0.3
    assert d.latency_s.p50 == pytest.approx(0.2)
    # 0.01 and 0.02 are the only usable costs; the error run is not data.
    assert d.cost_usd.n == 2
    assert d.cost_usd.min == 0.01 and d.cost_usd.max == 0.02


def test_distribution_is_null_when_there_are_no_usable_values():
    d = api.distribution_view([])
    assert d.latency_s is None and d.cost_usd is None
    d = api.distribution_view([_rec(0.5, None)])
    assert d.latency_s is not None and d.cost_usd is None


def test_latency_percentiles_are_null_when_any_non_error_run_has_no_latency():
    """metrics.config_metrics does the same, so p95 can never disagree."""
    d = api.distribution_view([_rec(0.5, 0.01, seed=0), _rec(None, 0.01, seed=1)])
    assert d.latency_s is None
    assert d.cost_usd.n == 2


@pytest.fixture(scope="module")
def real_results(plain_toy) -> Results:
    """The session's plain/toy build: the same seed writes the same bytes."""
    return read_results(plain_toy)


def test_p95_equals_the_stored_latency_p95_on_every_configuration(real_results):
    grouped = api.race_records_by_config(real_results)
    assert real_results.leaderboard
    for row in real_results.leaderboard:
        distribution = api.distribution_view(grouped.get(row.config_id, []))
        stored = row.metrics["latency_p95_s"]
        if stored is None:
            assert distribution.latency_s is None, row.config_id
        else:
            assert distribution.latency_s is not None, row.config_id
            assert distribution.latency_s.p95 == stored, row.config_id


def test_leaderboard_and_config_expose_the_distribution(real_results, tmp_path):
    from fault_matrix.results import write_results

    real_results_path = tmp_path / "results.json"
    write_results(real_results_path, real_results)
    live = LiveServer(real_results_path)
    try:
        items = live.request("/api/leaderboard?limit=1000", cookie=TEST_TOKEN).json()["items"]
        assert len(items) == len(real_results.leaderboard)
        for item in items:
            stored = item["metrics"]["latency_p95_s"]["value"]
            if stored is None:
                assert item["distribution"]["latency_s"] is None, item["config_id"]
            else:
                assert item["distribution"]["latency_s"]["p95"] == stored, item["config_id"]
            assert item["distribution"]["cost_usd"] is not None
        detail = live.request(
            f"/api/config/{items[0]['config_id']}", cookie=TEST_TOKEN
        ).json()
        assert detail["distribution"] == items[0]["distribution"]
    finally:
        live.stop()


def test_headline_distribution_comes_from_held_out_runs(plain_toy, tmp_path):
    from fault_matrix.results import write_results

    path = tmp_path / "results.json"
    # The plain/toy fixture is byte-identical to a build in tmp_path (same seed, fixed clock).
    write_results(path, read_results(plain_toy))
    results = read_results(path)
    live = LiveServer(path)
    try:
        body = live.request("/api/results", cookie=TEST_TOKEN).json()
        headline = body["headline"]
        if headline is None:
            pytest.skip("this fixture has no held-out headline")
        held = [
            record
            for record in results.records
            if record.config_id == headline["config_id"]
            and record.scenario in set(results.inputs.held_out)
            and record.seed in (0, 1, 2)
            and record.error is None
        ]
        assert headline["distribution"] is not None
        if held and any(record.latency_s is None for record in held):
            assert headline["distribution"]["latency_s"] is None
        elif held:
            assert headline["distribution"]["latency_s"]["n"] == len(held)
        costs = [record.cost_usd for record in held if record.cost_usd is not None]
        assert (headline["distribution"]["cost_usd"] is None) == (not costs)
    finally:
        live.stop()


def test_headline_is_null_without_a_headline():
    raw = handmade_results()
    raw["headline"] = None
    view = api.results_view(Results.model_validate(raw))
    assert view.headline is None


def test_new_field_descriptions_name_the_estimate_basis():
    assert "search estimate (optimistic)" in (
        models.LeaderboardItem.model_fields["distribution"].description or ""
    )
    assert "held-out" in (models.Headline.model_fields["distribution"].description or "")
    assert "held-out" in (
        models.ConfigDetail.model_fields["held_out_scenario_summary"].description or ""
    )
    for name in ("latency_s", "cost_usd"):
        assert models.Distribution.model_fields[name].description
    for name in ("n", "min", "p50", "p90", "p95", "p99", "max"):
        assert models.Percentiles.model_fields[name].description


# ---------------------------------------------------------------------------
# S4: old files and non-racing searchers
# ---------------------------------------------------------------------------


def test_old_results_file_without_racing_rounds_loads(tmp_path):
    raw = handmade_results()
    assert "racing_rounds" not in raw
    path = tmp_path / "old.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert read_results(path).racing_rounds is None


def test_fixture_generated_by_a_searcher_has_no_racing_rounds(plain_g16):
    results = read_results(plain_g16)
    assert results.racing_rounds is None

