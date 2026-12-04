"""Tests for the M4a API app: token flow, static app, read endpoints and trade-off.

Standard library only. One real uvicorn server per module (see server_helpers).
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
from pathlib import Path
from typing import get_args

import pytest

import fault_matrix
from fault_matrix.metrics import metric_info
from fault_matrix.results import FactorLeftOut, SEARCH_LOG_STATUSES, Results
from fault_matrix.server import models
from fault_matrix.server.api import pareto_front, results_view
from server_helpers import (
    TEST_TOKEN,
    LiveServer,
    entry_script,
    handmade_results,
    write_handmade,
)

INDEX_BODY = (
    "<!doctype html><title>Fault-Matrix</title>"
    "<p>open the URL printed by fault-matrix serve</p>"
)

@pytest.fixture(scope="module")
def server(tmp_path_factory):
    path = tmp_path_factory.mktemp("api") / "results.json"
    write_handmade(path)
    # The Windows registry can map .js to text/plain; register that first so the
    # test proves build_app wins over it.
    mimetypes.add_type("text/plain", ".js")
    live = LiveServer(path)
    yield live
    live.stop()


@pytest.fixture(scope="module")
def stored(server):
    return json.loads(server.path.read_text(encoding="utf-8"))


def get(server: LiveServer, path: str, **kwargs):
    kwargs.setdefault("cookie", TEST_TOKEN)
    return server.request(path, **kwargs)


def _page(server: LiveServer, path: str) -> list[dict]:
    """Fetch every page of a list endpoint with limit=2 and return all items."""
    items: list[dict] = []
    offset = 0
    total = None
    joiner = "&" if "?" in path else "?"
    while total is None or offset < total:
        page = get(server, f"{path}{joiner}offset={offset}&limit=2").json()
        total = page["total"]
        items.extend(page["items"])
        assert page["items"], "a page came back empty before the total was reached"
        offset += len(page["items"])
        assert offset <= total
    return items


# ---------------------------------------------------------------------------
# Token flow
# ---------------------------------------------------------------------------


def test_good_token_redirects_with_exact_cookie(server):
    reply = server.request(f"/?token={TEST_TOKEN}")
    assert reply.status == 303
    assert reply.header("location") == "/"
    assert reply.headers_named("set-cookie") == [
        f"fm_session={TEST_TOKEN}; HttpOnly; SameSite=Strict; Path=/"
    ]


@pytest.mark.parametrize("query", ["token=wrong-token", "token="])
def test_bad_or_empty_token_is_401_html_with_no_cookie(server, query):
    reply = server.request("/?" + query)
    assert reply.status == 401
    assert reply.header("set-cookie") is None
    assert reply.header("location") is None
    assert reply.header("content-type").startswith("text/html")
    assert reply.text == INDEX_BODY


def test_index_with_cookie_serves_the_app(server):
    reply = get(server, "/")
    assert reply.status == 200
    assert reply.header("content-type").startswith("text/html")
    assert entry_script().lstrip("/").encode() in reply.body


ROUTES = [
    "/",
    "/api/status",
    "/api/results",
    "/api/leaderboard",
    "/api/search-log",
    "/api/config/cfg-a",
    "/api/runs?config_id=cfg-a",
    "/api/scenario-matrix",
    "/api/tradeoff",
    "/api/nope",
    entry_script(),
    "/some/spa/route",
]


@pytest.mark.parametrize("path", ROUTES)
def test_every_route_rejects_missing_wrong_cookie_and_wrong_bearer(server, path):
    for kwargs in (
        {},
        {"cookie": "wrong-token"},
        {"bearer": "wrong-token"},
    ):
        reply = server.request(path, **kwargs)
        assert reply.status == 401, (path, kwargs)
        assert reply.json()["error"]["code"] == "unauthorized"
        assert TEST_TOKEN not in reply.text


def test_bearer_only_works_without_a_cookie(server):
    api = server.request("/api/status", bearer=TEST_TOKEN)
    assert api.status == 200
    index = server.request("/", bearer=TEST_TOKEN)
    assert index.status == 200
    assert entry_script().lstrip("/").encode() in index.body


def test_a_wrong_cookie_does_not_hide_a_valid_bearer(server):
    reply = server.request("/api/status", cookie="wrong-token", bearer=TEST_TOKEN)
    assert reply.status == 200
    assert reply.json()["schema_version"] == 3


def test_wrong_cookie_and_wrong_bearer_is_401(server):
    reply = server.request("/api/status", cookie="wrong-token", bearer="wrong-token")
    assert reply.status == 401
    assert reply.json()["error"]["code"] == "unauthorized"


def test_missing_routes_are_json_404(server):
    for path in ("/docs", "/docs/", "/redoc", "/openapi.json", "/api", "/api/", "/api/nope"):
        reply = get(server, path)
        assert reply.status == 404, path
        assert reply.json()["error"]["code"] == "not_found"


def test_missing_routes_are_json_404_in_any_case(server):
    for path in ("/Docs", "/DOCS/", "/Redoc", "/OpenAPI.json", "/API/status"):
        reply = get(server, path)
        assert reply.status == 404, path
        assert reply.json()["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# Static app and headers
# ---------------------------------------------------------------------------


def test_entry_script_is_served_as_text_javascript(server):
    reply = get(server, entry_script())
    assert reply.status == 200
    assert reply.header("content-type").startswith("text/javascript")


def test_unknown_path_outside_api_falls_back_to_index(server):
    reply = get(server, "/runs/cfg-a")
    assert reply.status == 200
    assert reply.header("content-type").startswith("text/html")
    assert entry_script().lstrip("/").encode() in reply.body


def test_security_headers_on_every_response(server):
    for path in ("/", entry_script(), "/api/status", "/api/nope"):
        reply = get(server, path)
        assert reply.header("x-content-type-options") == "nosniff", path
        assert reply.header("referrer-policy") == "no-referrer", path
        assert "default-src 'self'" in reply.header("content-security-policy"), path
    for path in ("/", "/api/status", "/api/nope"):
        assert get(server, path).header("cache-control") == "no-store", path


# ---------------------------------------------------------------------------
# /api/status
# ---------------------------------------------------------------------------


def test_status_matches_the_file(server, stored):
    body = get(server, "/api/status").json()
    assert set(body) == {
        "fault_matrix_version",
        "schema_version",
        "sha256",
        "modified_utc",
        "provisional",
        "provisional_reason",
        "searcher",
        "warnings",
        "reload_warning",
    }
    assert body["fault_matrix_version"] == fault_matrix.__version__
    assert body["schema_version"] == stored["schema_version"] == 3
    assert body["sha256"] == hashlib.sha256(server.path.read_bytes()).hexdigest()
    assert body["provisional"] is stored["provisional"]
    assert body["provisional_reason"] == "budget_stop"
    assert body["searcher"] == stored["searcher"]
    assert body["warnings"] == stored["warnings"]
    assert body["reload_warning"] is None
    assert body["modified_utc"].endswith("Z")
    assert str(server.path) not in json.dumps(body)


# ---------------------------------------------------------------------------
# /api/results
# ---------------------------------------------------------------------------


def test_results_view_names_the_left_out_configurations():
    """FIX4: the API carries the writer's left-out list and the one-line note."""
    results = Results.model_validate(handmade_results())
    results.factor_effects.left_out = [
        FactorLeftOut(config_id="cfg-z", must="latency_p95_s")
    ]
    view = results_view(results)

    assert view.factor_effects.left_out[0].config_id == "cfg-z"
    assert view.factor_effects.left_out_note == (
        "left out: 1 configuration dropped for failing a must (e.g. latency_p95_s)"
    )


def test_results_view_names_the_leading_stack_when_nothing_is_proven():
    """FIX5: an unproven outcome carries the rank-1 stack for the header."""
    data = handmade_results()
    data["outcome"] = "UNDECIDED"
    data["confirmation"] = None
    data["recommendation"] = {
        "config_id": "cfg-inc",
        "options": {"harness": "legacy", "model": "m-inc"},
        "keep_incumbent": True,
        "message": "UNDECIDED: no configuration has every must met",
    }
    view = results_view(Results.model_validate(data))

    assert view.leading is not None
    assert view.leading.config_id == "cfg-a"
    assert view.leading.options == {"harness": "own", "model": "m-a"}


def test_results_view_has_no_leading_stack_when_a_setup_ships():
    view = results_view(Results.model_validate(handmade_results()))
    assert view.leading is None


def test_results_view_has_no_leading_stack_when_the_incumbent_leads():
    data = handmade_results()
    data["outcome"] = "UNDECIDED"
    data["confirmation"] = None
    data["recommendation"] = {
        "config_id": "cfg-inc",
        "options": {"harness": "legacy", "model": "m-inc"},
        "keep_incumbent": True,
        "message": "UNDECIDED: no configuration has every must met",
    }
    data["leaderboard"][0] = data["incumbent"]
    view = results_view(Results.model_validate(data))

    assert view.leading is None


def test_results_matches_the_file(server, stored):
    body = get(server, "/api/results").json()
    assert body["outcome"] == stored["outcome"]
    assert body["recommendation"] == stored["recommendation"]
    assert body["keep_incumbent"] == stored["recommendation"]["keep_incumbent"]
    assert body["confirmation"] == stored["confirmation"]
    stored_headline = dict(stored["headline"])
    headline_distribution = body["headline"].pop("distribution")
    assert body["headline"] == stored_headline
    assert set(headline_distribution) == {"latency_s", "cost_usd"}
    assert headline_distribution["latency_s"]["n"] == 1
    assert headline_distribution["latency_s"]["p95"] == 0.5
    assert headline_distribution["cost_usd"]["p95"] == 0.003
    assert body["racing_rounds"] is None
    assert body["headline_note"] == stored["headline_note"]
    assert body["holdout_needs"] == stored["holdout_needs"]
    assert body["selection_note"] == stored["selection_note"]
    assert body["diagnostics"] == stored["diagnostics"]
    assert body["counts"] == stored["counts"]
    assert body["demand"] == stored["inputs"]["demand"]
    assert body["factor_effects"] == {
        **stored["factor_effects"],
        "left_out": [],
        "left_out_note": None,
    }
    assert body["metrics"] == stored["metrics"]
    assert body["metrics"] == metric_info()
    assert body["inputs"] == stored["inputs"]
    assert body["factors"] == {
        "harness": ["legacy", "own"],
        "model": ["m-a", "m-b", "m-c", "m-d", "m-e", "m-inc"],
    }
    assert body["incumbent"]["config_id"] == stored["incumbent"]["config_id"]
    assert body["incumbent"]["metrics"]["correctness"]["value"] == 0.9


# ---------------------------------------------------------------------------
# /api/leaderboard
# ---------------------------------------------------------------------------


def test_leaderboard_matches_the_stored_rows(server, stored):
    body = get(server, "/api/leaderboard?limit=1000").json()
    assert body["total"] == len(stored["leaderboard"]) == 4
    assert body["offset"] == 0 and body["limit"] == 1000
    for item, row in zip(body["items"], stored["leaderboard"], strict=True):
        assert item["config_id"] == row["config_id"]
        assert item["options"] == row["options"]
        assert item["rank"] == row["rank"]
        assert item["tie_group"] == row["tie_group"]
        assert item["all_met"] == row["all_met"]
        assert item["musts"] == row["musts"]
        assert set(item["metrics"]) == set(row["metrics"])
        for name, value in row["metrics"].items():
            assert item["metrics"][name]["value"] == value
            assert item["metrics"][name]["interval"] == row["intervals"][name]


def test_rate_bounds_keep_their_scope_label(server):
    body = get(server, "/api/leaderboard?limit=1000").json()
    row = body["items"][0]
    assert row["metrics"]["correctness"]["interval_kind"] == "rate_bound"
    assert row["metrics"]["correctness"]["scope"] == "scenario_set"
    assert row["metrics"]["correctness"]["scope_label"] == "on your scenario set"
    assert row["metrics"]["consistency"]["interval_kind"] == "estimate"
    assert row["metrics"]["consistency"]["scope"] is None
    assert row["metrics"]["latency_p95_s"]["interval_kind"] is None
    for item in body["items"]:
        for name, metric in item["metrics"].items():
            if metric["interval_kind"] == "rate_bound":
                assert metric["scope_label"], (item["config_id"], name)


def test_leaderboard_pages_cover_every_row_once(server, stored):
    items = _page(server, "/api/leaderboard")
    assert [item["config_id"] for item in items] == [
        row["config_id"] for row in stored["leaderboard"]
    ]


def test_sort_reorders_without_changing_rank_or_tie_group(server):
    base = {item["config_id"]: item for item in get(server, "/api/leaderboard?limit=1000").json()["items"]}
    lowest_cost = get(
        server, "/api/leaderboard?sort=monthly_cost_usd&order=asc&limit=1000"
    ).json()["items"]
    assert [item["config_id"] for item in lowest_cost] == ["cfg-b", "cfg-a", "cfg-d", "cfg-c"]
    by_default = get(server, "/api/leaderboard?sort=monthly_cost_usd&limit=1000").json()["items"]
    assert [item["config_id"] for item in by_default] == ["cfg-b", "cfg-a", "cfg-d", "cfg-c"]
    highest_cost = get(
        server, "/api/leaderboard?sort=monthly_cost_usd&order=desc&limit=1000"
    ).json()["items"]
    assert [item["config_id"] for item in highest_cost] == ["cfg-d", "cfg-a", "cfg-b", "cfg-c"]
    for item in lowest_cost + by_default + highest_cost:
        assert item["rank"] == base[item["config_id"]]["rank"]
        assert item["tie_group"] == base[item["config_id"]]["tie_group"]


def test_sort_ties_keep_the_stored_order(server):
    items = get(server, "/api/leaderboard?sort=calls_per_run&limit=1000").json()["items"]
    assert [item["config_id"] for item in items] == ["cfg-a", "cfg-b", "cfg-c", "cfg-d"]


# ---------------------------------------------------------------------------
# /api/search-log
# ---------------------------------------------------------------------------


def test_search_log_matches_the_file(server, stored):
    body = get(server, "/api/search-log?limit=1000").json()
    assert body["total"] == len(stored["search_log"]) == 6
    assert [item["config_id"] for item in body["items"]] == sorted(stored["search_log"])
    options = {entry["config_id"]: entry["options"] for entry in stored["configurations"]}
    for item in body["items"]:
        entry = stored["search_log"][item["config_id"]]
        assert item["status"] == entry["status"]
        assert item["reason"] == entry["reason"]
        assert item["round"] == entry["round"]
        assert item["trials"] == entry.get("trials")
        assert item["options"] == options.get(item["config_id"])


def test_search_log_status_filter(server):
    body = get(server, "/api/search-log?status=survived&limit=1000").json()
    assert body["total"] == 1
    assert [item["config_id"] for item in body["items"]] == ["cfg-a"]


def test_search_log_pages_cover_every_entry_once(server, stored):
    items = _page(server, "/api/search-log")
    assert [item["config_id"] for item in items] == sorted(stored["search_log"])


# ---------------------------------------------------------------------------
# /api/config/{config_id}
# ---------------------------------------------------------------------------


def test_config_detail_matches_the_file(server, stored):
    body = get(server, "/api/config/cfg-a").json()
    entry = next(e for e in stored["configurations"] if e["config_id"] == "cfg-a")
    assert body["config_id"] == "cfg-a"
    assert body["options"] == entry["options"]
    assert body["facts"] == entry["facts"]
    assert body["excluded"] is False
    assert body["leaderboard"]["rank"] == 1
    assert body["leaderboard"]["metrics"]["correctness"]["interval_kind"] == "rate_bound"
    assert body["search_log"] == {
        "config_id": "cfg-a",
        "options": entry["options"],
        "status": "survived",
        "reason": "survived",
        "round": 2,
        "trials": None,
    }
    assert body["runs"] == {"total": 3, "errors": 0, "by_seed": {"0": 2, "1": 1}}
    assert body["failed_scenarios"] == ["scn-2"]
    assert body["checks_fired"] == {"abstention": 2, "policy": 2}


def test_config_detail_for_a_configuration_never_measured(server):
    body = get(server, "/api/config/cfg-e").json()
    assert body["leaderboard"] is None
    assert body["search_log"]["status"] == "proposed"
    assert body["search_log"]["trials"] == 3
    assert body["runs"] == {"total": 1, "errors": 0, "by_seed": {"0": 1}}
    assert body["failed_scenarios"] == []
    assert body["checks_fired"] == {}


def test_config_detail_for_an_excluded_configuration(server):
    body = get(server, "/api/config/cfg-c").json()
    assert body["excluded"] is True
    assert body["search_log"]["status"] == "excluded"


def test_config_detail_for_the_incumbent_outside_the_leaderboard(server):
    body = get(server, "/api/config/cfg-inc").json()
    assert body["leaderboard"]["config_id"] == "cfg-inc"
    assert body["leaderboard"]["metrics"]["correctness"]["value"] == 0.9


def test_config_detail_counts_errors_and_failed_scenarios(server):
    body = get(server, "/api/config/cfg-b").json()
    assert body["runs"] == {"total": 1, "errors": 1, "by_seed": {"0": 1}}
    assert body["failed_scenarios"] == ["scn-1"]


def test_search_log_statuses_match_the_results_contract():
    assert set(get_args(models.SearchLogStatus)) == set(SEARCH_LOG_STATUSES)
    assert len(get_args(models.SearchLogStatus)) == len(SEARCH_LOG_STATUSES)


def test_config_detail_unknown_id_is_404(server):
    reply = get(server, "/api/config/nope")
    assert reply.status == 404
    assert reply.json()["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# /api/runs
# ---------------------------------------------------------------------------


def _as_view(record: dict) -> dict:
    """A response record always carries every field; no stored judge map means null."""
    return {**record, "judge": record.get("judge")}


def test_runs_match_the_file(server, stored):
    body = get(server, "/api/runs?config_id=cfg-a&limit=1000").json()
    expected = [_as_view(record) for record in stored["records"] if record["config_id"] == "cfg-a"]
    assert body["items"] == expected
    assert body["total"] == len(expected) == 3


def test_runs_filtered_by_scenario(server):
    body = get(server, "/api/runs?config_id=cfg-a&scenario=scn-2").json()
    assert body["total"] == 1
    assert body["items"][0]["scenario"] == "scn-2"
    assert body["items"][0]["success"] == 0


def test_runs_pages_cover_every_record_once(server, stored):
    items = _page(server, "/api/runs?config_id=cfg-a")
    expected = [_as_view(record) for record in stored["records"] if record["config_id"] == "cfg-a"]
    assert items == expected


def test_runs_unknown_config_id_is_404(server):
    reply = get(server, "/api/runs?config_id=nope")
    assert reply.status == 404
    assert reply.json()["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# /api/tradeoff
# ---------------------------------------------------------------------------


def test_tradeoff_default_axes_and_pareto(server, stored):
    body = get(server, "/api/tradeoff").json()
    assert body["total"] == len(body["items"]) == 5
    assert [item["config_id"] for item in body["items"]] == [
        "cfg-a",
        "cfg-b",
        "cfg-c",
        "cfg-d",
        "cfg-inc",
    ]
    assert {item["config_id"] for item in body["items"] if item["pareto"]} == {
        "cfg-a",
        "cfg-b",
    }
    assert [item["config_id"] for item in body["items"] if item["is_incumbent"]] == ["cfg-inc"]
    assert [item["config_id"] for item in body["items"] if item["is_recommended"]] == ["cfg-a"]
    row_a = body["items"][0]
    assert row_a["x"] == {
        "value": 0.98,
        "interval": [0.9, 1.0],
        "interval_kind": "rate_bound",
        "scope": "scenario_set",
        "scope_label": "on your scenario set",
    }
    assert row_a["y"]["value"] == 30.0
    assert row_a["y"]["interval"] == [29.0, 31.0]


def test_tradeoff_null_y_for_a_configuration_without_cost(server, stored):
    body = get(server, "/api/tradeoff?x=correctness&y=monthly_cost_usd").json()
    no_cost = next(item for item in body["items"] if item["config_id"] == "cfg-c")
    assert no_cost["y"] == {
        "value": None,
        "interval": None,
        "interval_kind": None,
        "scope": None,
        "scope_label": None,
    }
    assert no_cost["pareto"] is False
    stored_c = next(row for row in stored["leaderboard"] if row["config_id"] == "cfg-c")
    assert stored_c["metrics"]["monthly_cost_usd"] is None
    assert no_cost["x"]["value"] == stored_c["metrics"]["correctness"]


def test_tradeoff_swapped_axes(server):
    body = get(server, "/api/tradeoff?x=monthly_cost_usd&y=correctness").json()
    assert [item["config_id"] for item in body["items"]][:2] == ["cfg-a", "cfg-b"]
    assert {item["config_id"] for item in body["items"] if item["pareto"]} == {
        "cfg-a",
        "cfg-b",
    }


# ---------------------------------------------------------------------------
# Invalid requests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/leaderboard?limit=0",
        "/api/leaderboard?limit=1001",
        "/api/leaderboard?offset=-1",
        "/api/leaderboard?sort=nope",
        "/api/leaderboard?sort=correctness&order=sideways",
        "/api/search-log?status=nope",
        "/api/search-log?limit=0",
        "/api/leaderboard?offset=abc",
        "/api/runs",
        "/api/runs?config_id=cfg-a&limit=0",
        "/api/tradeoff?x=nope",
        "/api/tradeoff?y=nope",
    ],
)
def test_invalid_queries_are_422(server, path):
    reply = get(server, path)
    assert reply.status == 422, path
    assert reply.json()["error"]["code"] == "invalid_request"


def test_pagination_defaults(server):
    body = get(server, "/api/leaderboard").json()
    assert body["offset"] == 0
    assert body["limit"] == 100


# ---------------------------------------------------------------------------
# Pareto front (pure function)
# ---------------------------------------------------------------------------


def test_pareto_front_higher_is_better_on_both_axes():
    points = [("a", 0.9, 10.0), ("b", 0.8, 20.0), ("c", 0.7, 5.0)]
    assert pareto_front(points, True, True) == ["a", "b"]


def test_pareto_front_higher_x_lower_y():
    # c has the lowest y, so it keeps its place when a lower y is better.
    points = [("a", 0.9, 10.0), ("b", 0.8, 20.0), ("c", 0.7, 5.0)]
    assert pareto_front(points, True, False) == ["a", "c"]


def test_pareto_front_lower_x_higher_y():
    points = [("a", 0.9, 10.0), ("b", 0.8, 20.0), ("c", 0.7, 5.0)]
    assert pareto_front(points, False, True) == ["b", "c"]


def test_pareto_front_lower_is_better_on_both_axes():
    points = [("a", 0.9, 10.0), ("b", 0.8, 20.0), ("c", 0.7, 5.0)]
    # c is smallest on both axes, so it alone is left on the front.
    assert pareto_front(points, False, False) == ["c"]


def test_pareto_front_drops_null_points_and_keeps_ties():
    points = [("a", 0.9, 10.0), ("b", None, 1.0), ("c", 0.9, 10.0), ("d", 0.5, None)]
    assert pareto_front([p for p in points], True, False) == ["a", "c"]


def test_pareto_front_is_a_list_of_keys():
    assert pareto_front([], True, True) == []
