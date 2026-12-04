"""The results fixture script writes every variant through the real decision layer."""

from __future__ import annotations

import contextlib
import importlib.util
import json
from pathlib import Path

import pytest

from fault_matrix.results import read_results
from server_helpers import TEST_TOKEN, LiveServer

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "make_results_fixture.py"
XSS_IMG = "<img src=x onerror=window.__xss=1>"
XSS_SCRIPT = "<script>window.__xss=1</script>"


def _load_script():
    spec = importlib.util.spec_from_file_location("make_results_fixture", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FIXTURE = _load_script()


def build(tmp_path: Path, variant: str, *, grid: str = "g16", seed: int = 1) -> Path:
    """Build a variant into tmp_path; the read-only tests share the session builds instead."""
    out = tmp_path / f"{variant}.json"
    code = FIXTURE.main(
        [
            "--grid",
            grid,
            "--variant",
            variant,
            "--out",
            str(out),
            "--seed",
            str(seed),
        ]
    )
    assert code == 0
    assert out.is_file(), f"{variant} wrote no file"
    return out


@contextlib.contextmanager
def serving(path: Path):
    live = LiveServer(path)
    try:
        yield live
    finally:
        live.stop()


def test_plain_loads_and_serves_the_leaderboard(plain_g16):
    path = plain_g16
    results = read_results(path)
    assert results.schema_version == 3
    assert results.leaderboard
    with serving(path) as live:
        body = live.request("/api/leaderboard?limit=1000", cookie=TEST_TOKEN).json()
        assert body["total"] == len(results.leaderboard) > 0


def test_null_cost_row_comes_from_runs_without_cost(tmp_path):
    path = build(tmp_path, "null-cost")
    results = read_results(path)
    row = next(row for row in results.leaderboard if row.metrics["monthly_cost_usd"] is None)
    assert row.metrics["cost_per_run_usd"] is None
    assert any(
        record.config_id == row.config_id and record.error is None and record.cost_usd is None
        for record in results.records
    ), "the null cost must come from a run whose cost is None"
    with serving(path) as live:
        items = live.request("/api/leaderboard?limit=1000", cookie=TEST_TOKEN).json()["items"]
        listed = next(item for item in items if item["config_id"] == row.config_id)
        assert listed["metrics"]["monthly_cost_usd"]["value"] is None


def test_provisional_is_a_budget_stop_with_a_leaderboard(tmp_path):
    path = build(tmp_path, "provisional", grid="toy")
    results = read_results(path)
    assert results.provisional is True
    assert results.outcome == "PROVISIONAL"
    assert results.leaderboard, "a provisional fixture should still carry the measured rows"
    with serving(path) as live:
        status = live.request("/api/status", cookie=TEST_TOKEN).json()
        assert status["provisional"] is True
        assert status["provisional_reason"] == "budget_stop"


def test_zero_violation_recommendation(tmp_path):
    path = build(tmp_path, "zero-violation")
    with serving(path) as live:
        body = live.request("/api/results", cookie=TEST_TOKEN).json()
        assert body["safety"] is not None
        assert body["safety"]["violations"] == 0


def test_holdout_failed_warning(tmp_path):
    # Seed 4795 is the first seed whose held-out correctness bound fails.
    path = build(tmp_path, "holdout-failed", grid="toy", seed=4795)
    results = read_results(path)
    assert any(
        warning.startswith("held-out runs fail correctness (")
        for warning in results.warnings
    ), results.warnings
    with serving(path) as live:
        status = live.request("/api/status", cookie=TEST_TOKEN).json()
        assert any(
            warning.startswith("held-out runs fail correctness (")
            for warning in status["warnings"]
        )


def test_xss_payloads_survive_in_facts_reasons_and_scenarios(tmp_path):
    path = build(tmp_path, "xss")
    results = read_results(path)
    assert any(
        XSS_IMG in json.dumps(entry.facts) or XSS_SCRIPT in json.dumps(entry.facts)
        for entry in results.configurations
    )
    assert any(
        entry["reason"] in (XSS_IMG, XSS_SCRIPT) for entry in results.search_log.values()
    )
    record = next(
        record for record in results.records if record.scenario in (XSS_IMG, XSS_SCRIPT)
    )

    with serving(path) as live:
        log = live.request("/api/search-log?limit=1000", cookie=TEST_TOKEN).json()
        assert any(item["reason"] in (XSS_IMG, XSS_SCRIPT) for item in log["items"])

        runs = live.request(
            f"/api/runs?config_id={record.config_id}&limit=1000", cookie=TEST_TOKEN
        ).json()
        assert any(item["scenario"] in (XSS_IMG, XSS_SCRIPT) for item in runs["items"])

        known = next(
            entry.config_id
            for entry in results.configurations
            if XSS_IMG in json.dumps(entry.facts) or XSS_SCRIPT in json.dumps(entry.facts)
        )
        detail = live.request(f"/api/config/{known}", cookie=TEST_TOKEN).json()
        assert XSS_IMG in json.dumps(detail["facts"]) or XSS_SCRIPT in json.dumps(detail["facts"])


def test_same_seed_writes_the_same_bytes(plain_g16, tmp_path):
    first = plain_g16
    second = build(tmp_path / "b", "plain")
    assert first.read_bytes() == second.read_bytes()


@pytest.mark.slow
def test_g3000_plain_measures_about_three_thousand_configurations(tmp_path):
    path = build(tmp_path, "plain", grid="g3000")
    with serving(path) as live:
        body = live.request("/api/leaderboard?limit=1", cookie=TEST_TOKEN).json()
        assert 2800 <= body["total"] <= 3200, body["total"]
