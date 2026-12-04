"""Task 35 S2: the scenario outcome matrix endpoint."""

from __future__ import annotations

import json

import pytest

from fault_matrix.results import Results
from fault_matrix.server import api, models
from server_helpers import TEST_TOKEN, LiveServer, handmade_results
from test_chart_stats import real_results  # noqa: F401  (pytest fixture)


def test_scenario_matrix_follows_the_leaderboard_default_order_and_stored_scenarios(
    real_results,
):
    page = api.scenario_matrix_view(real_results, "race", 0, 7)
    assert page.scenarios == list(real_results.inputs.race)
    assert page.total == len(real_results.leaderboard)
    assert [item.config_id for item in page.items] == [
        row.config_id for row in real_results.leaderboard[:7]
    ]
    first = page.items[0]
    assert set(first.cells) == set(page.scenarios)
    cell = first.cells[page.scenarios[0]]
    records = [
        record
        for record in real_results.records
        if record.config_id == first.config_id
        and record.scenario == page.scenarios[0]
        and record.seed in (0, 1)
    ]
    valid = [record for record in records if record.error is None]
    assert cell.runs == len(records)
    assert cell.errors == len(records) - len(valid)
    assert cell.successes == sum(record.success for record in records)
    if valid:
        assert cell.success_rate == pytest.approx(
            cell.successes / len(valid)
        ), first.config_id
    else:
        assert cell.success_rate is None


def test_scenario_matrix_held_out_only_lists_configurations_with_held_out_runs(
    real_results,
):
    page = api.scenario_matrix_view(real_results, "held_out", 0, 100)
    assert page.scenarios == list(real_results.inputs.held_out)
    with_held_out = {
        record.config_id
        for record in real_results.records
        if record.scenario in set(real_results.inputs.held_out)
        and record.seed in (0, 1, 2)
    }
    assert {item.config_id for item in page.items} == with_held_out & {
        row.config_id for row in real_results.leaderboard
    }
    order = [row.config_id for row in real_results.leaderboard]
    positions = [order.index(item.config_id) for item in page.items]
    assert positions == sorted(positions)


@pytest.fixture(scope="module")
def handmade_server(tmp_path_factory):
    path = tmp_path_factory.mktemp("matrix") / "results.json"
    path.write_text(json.dumps(handmade_results()), encoding="utf-8")
    live = LiveServer(path)
    yield live
    live.stop()


def test_scenario_matrix_matches_the_leaderboard_order(handmade_server):
    matrix = handmade_server.request(
        "/api/scenario-matrix?limit=100", cookie=TEST_TOKEN
    ).json()
    board = handmade_server.request(
        "/api/leaderboard?limit=1000", cookie=TEST_TOKEN
    ).json()
    assert matrix["total"] == board["total"] == 4
    assert [item["config_id"] for item in matrix["items"]] == [
        item["config_id"] for item in board["items"]
    ]
    assert matrix["scenarios"] == ["scn-1"]


def test_scenario_matrix_pages_and_counts_cells(handmade_server):
    first = handmade_server.request(
        "/api/scenario-matrix?offset=0&limit=2", cookie=TEST_TOKEN
    ).json()
    second = handmade_server.request(
        "/api/scenario-matrix?offset=2&limit=2", cookie=TEST_TOKEN
    ).json()
    assert len(first["items"]) == 2 and len(second["items"]) == 2
    assert [item["config_id"] for item in first["items"] + second["items"]] == [
        "cfg-a",
        "cfg-b",
        "cfg-c",
        "cfg-d",
    ]
    cell = first["items"][0]["cells"]["scn-1"]
    assert cell == {
        "runs": 2,
        "successes": 2,
        "violations": 0,
        "errors": 0,
        "success_rate": 1.0,
    }
    empty = first["items"][1]["cells"]["scn-1"]
    assert empty == {
        "runs": 1,
        "successes": 0,
        "violations": 0,
        "errors": 1,
        "success_rate": None,
    }
    never = second["items"][0]["cells"]["scn-1"]
    assert never["runs"] == 0 and never["success_rate"] is None


def test_scenario_matrix_held_out_phase(handmade_server):
    body = handmade_server.request(
        "/api/scenario-matrix?phase=held_out", cookie=TEST_TOKEN
    ).json()
    assert body["scenarios"] == ["scn-2"]
    assert [item["config_id"] for item in body["items"]] == ["cfg-a"]
    cell = body["items"][0]["cells"]["scn-2"]
    assert (cell["runs"], cell["successes"], cell["violations"], cell["errors"]) == (
        1,
        0,
        1,
        0,
    )


def test_scenario_success_rate_keeps_errors_out_of_the_denominator():
    """1 success + 1 runner error: runs 2, successes 1, errors 1, success_rate 1.0."""
    raw = handmade_results()
    raw["records"].append(
        {
            "config_id": "cfg-b",
            "scenario": "scn-1",
            "seed": 1,
            "error": None,
            "success": 1,
            "violation": 0,
            "calls": 2,
            "cost_usd": 0.003,
            "latency_s": 0.5,
            "checks_fired": [],
        }
    )
    page = api.scenario_matrix_view(Results.model_validate(raw), "race", 0, 100)
    [row] = [item for item in page.items if item.config_id == "cfg-b"]
    cell = row.cells["scn-1"]
    assert (cell.runs, cell.successes, cell.violations, cell.errors) == (2, 1, 0, 1)
    assert cell.success_rate == 1.0


def test_success_rate_description_names_the_error_treatment_and_the_weights():
    """Correctness is a weighted mean across scenarios, so the share must say so."""
    text = models.ScenarioMatrixCell.model_fields["success_rate"].description or ""
    assert "runner error" in text
    assert "weighted mean" in text


def test_scenario_matrix_needs_a_session(handmade_server):
    assert handmade_server.request("/api/scenario-matrix").status == 401


def test_scenario_matrix_rejects_a_foreign_origin(handmade_server):
    reply = handmade_server.request(
        "/api/scenario-matrix",
        cookie=TEST_TOKEN,
        headers={"Origin": "http://evil.example"},
    )
    assert reply.status == 403
    assert reply.json()["error"]["code"] == "bad_origin"


@pytest.mark.parametrize("limit", ["0", "101", "abc"])
def test_scenario_matrix_rejects_a_bad_limit(handmade_server, limit):
    reply = handmade_server.request(
        f"/api/scenario-matrix?limit={limit}", cookie=TEST_TOKEN
    )
    assert reply.status == 422
    assert reply.json()["error"]["code"] == "invalid_request"


def test_scenario_matrix_rejects_a_bad_phase(handmade_server):
    reply = handmade_server.request(
        "/api/scenario-matrix?phase=other", cookie=TEST_TOKEN
    )
    assert reply.status == 422
