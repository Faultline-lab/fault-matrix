"""M4b dashboard fields: runner-up, provisional reason, safety bound, 422 fields.

Standard library only. One real uvicorn server per stored document (see
server_helpers); tests that hand over an identical document share one.
Every stored document starts from `handmade_results`, whose numbers are known
by hand, and a raw write keeps the bytes of an older file (no new fields).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fault_matrix.results import read_results, write_results
from server_helpers import TEST_TOKEN, LiveServer, handmade_results


@pytest.fixture(scope="module")
def serve(tmp_path_factory):
    """One server per stored document; every server is stopped at the end of the module."""
    servers: dict[str, LiveServer] = {}

    def make(doc: dict, raw: bool = False) -> LiveServer:
        key = f"{raw}:{json.dumps(doc, sort_keys=True)}"
        live = servers.get(key)
        if live is None:
            path = tmp_path_factory.mktemp("m4b") / f"results-{len(servers)}.json"
            if raw:
                path.write_text(json.dumps(doc), encoding="utf-8")
            else:
                write_results(path, doc)
            live = servers[key] = LiveServer(path)
        return live

    yield make
    for live in servers.values():
        live.stop()


def get(server: LiveServer, path: str, **kwargs):
    kwargs.setdefault("cookie", TEST_TOKEN)
    return server.request(path, **kwargs)


def post_json(server: LiveServer, payload: dict):
    return server.request(
        "/api/rank",
        method="POST",
        body=json.dumps(payload),
        headers={
            "Content-Type": "application/json",
            "Origin": f"http://{server.host}",
            "Cookie": f"fm_session={TEST_TOKEN}",
        },
    )


def _record(config_id: str, scenario: str, seed: int, violation: int = 0) -> dict:
    return {
        "config_id": config_id,
        "scenario": scenario,
        "seed": seed,
        "error": None,
        "success": 1 - violation,
        "violation": violation,
        "calls": 2,
        "cost_usd": 0.003,
        "latency_s": 0.5,
        "checks_fired": [],
    }


def two_clean_rows() -> dict:
    """handmade, but cfg-b is fully measured on the race too, so it can be the runner-up."""
    doc = handmade_results()
    doc["records"] = [r for r in doc["records"] if r["config_id"] != "cfg-b"]
    doc["records"].append(_record("cfg-b", "scn-1", 0))
    doc["records"].append(_record("cfg-b", "scn-1", 1))
    return doc


# ---------------------------------------------------------------------------
# A. Runner-up stack
# ---------------------------------------------------------------------------


def test_runner_up_is_null_when_the_file_has_none(serve):
    live = serve(handmade_results())
    assert get(live, "/api/results").json()["runner_up"] is None


def test_a_v3_file_written_before_this_change_still_loads(serve, tmp_path: Path):
    """Raw bytes, never through the new writer: no runner_up key at all."""
    doc = handmade_results()
    assert "runner_up" not in doc
    live = serve(doc, raw=True)
    reply = get(live, "/api/results")
    assert reply.status == 200
    assert reply.json()["runner_up"] is None


def test_runner_up_is_the_second_all_musts_met_configuration(serve):
    doc = handmade_results()
    doc["runner_up"] = "cfg-b"
    live = serve(doc)
    body = get(live, "/api/results").json()
    assert body["runner_up"] == {
        "config_id": "cfg-b",
        "options": {"harness": "own", "model": "m-b"},
    }


def test_rank_returns_the_runner_up_of_the_re_ranked_rows(serve):
    live = serve(two_clean_rows())
    reply = post_json(live, {"volume_per_month": 10000})
    assert reply.status == 200, reply.text
    body = reply.json()
    assert body["candidate"] == "cfg-a"
    assert body["runner_up"] is not None
    assert body["runner_up"]["config_id"] == body["leaderboard"][1]["config_id"]
    assert body["runner_up"]["options"] == body["leaderboard"][1]["options"]


# ---------------------------------------------------------------------------
# B. Why a result is provisional
# ---------------------------------------------------------------------------


def test_provisional_reason_is_null_when_nothing_is_provisional(serve):
    doc = handmade_results()
    doc["provisional"] = False
    doc["searcher"]["stop_reason"] = None
    live = serve(doc)
    assert get(live, "/api/status").json()["provisional_reason"] is None
    assert get(live, "/api/results").json()["provisional_reason"] is None
    body = post_json(live, {"volume_per_month": 10000}).json()
    assert body["provisional"] is False and body["search_provisional"] is False
    assert body["provisional_reason"] is None


def test_budget_stop_is_the_stored_stop_reason(serve):
    live = serve(handmade_results())  # provisional, searcher.stop_reason "budget"
    assert get(live, "/api/status").json()["provisional_reason"] == "budget_stop"
    assert get(live, "/api/results").json()["provisional_reason"] == "budget_stop"


@pytest.mark.parametrize(
    "stop_reason",
    ["max_runs", "max_cost_usd", "runner stop (max_runs) in confirmation"],
)
def test_every_stored_provisional_stop_is_a_budget_stop(serve, stop_reason):
    """The runner's only stops (runner.py) are the two budget limits."""
    doc = handmade_results()
    doc["searcher"]["stop_reason"] = stop_reason
    live = serve(doc)
    assert get(live, "/api/status").json()["provisional_reason"] == "budget_stop"
    assert get(live, "/api/results").json()["provisional_reason"] == "budget_stop"


def test_a_smoke_budget_stop_without_a_searcher_is_a_budget_stop(serve):
    """The CLI writes this provisional file before any searcher exists."""
    doc = handmade_results()
    doc["searcher"] = None
    doc["recommendation"]["message"] = "PROVISIONAL: budget stopped smoke"
    live = serve(doc)
    assert get(live, "/api/status").json()["provisional_reason"] == "budget_stop"


def test_rank_reason_is_changed_demand_and_it_wins_over_the_stored_reason(serve):
    live = serve(handmade_results())  # the stored search is provisional too
    body = post_json(
        live, {"volume_per_month": 10000, "prefer": [{"metric": "consistency"}]}
    ).json()
    assert body["provisional"] is True
    assert body["search_provisional"] is True
    assert body["provisional_reason"] == "changed_demand"


def test_rank_reason_is_the_stored_reason_when_only_the_search_was_provisional(serve):
    live = serve(handmade_results())
    body = post_json(live, {"volume_per_month": 10000}).json()
    assert body["provisional"] is False
    assert body["search_provisional"] is True
    assert body["provisional_reason"] == "budget_stop"


# ---------------------------------------------------------------------------
# C. Safety (violation) bound
# ---------------------------------------------------------------------------


def test_safety_is_computed_on_the_held_out_runs(serve):
    live = serve(handmade_results())  # cfg-a has one held-out run, seed 0
    safety = get(live, "/api/results").json()["safety"]
    assert safety["config_id"] == "cfg-a"
    assert safety["basis"] == "held_out"
    assert (safety["violations"], safety["runs"], safety["scenarios"]) == (1, 1, 1)
    assert safety["confidence"] == 0.95
    assert safety["deciding_scope"] == "scenario_set"
    assert safety["scenario_set"]["n"] == 1
    assert safety["scenario_set"]["k"] == 1.0
    assert safety["scenario_set"]["upper"] == 1.0
    assert safety["population"]["n"] == 1


def test_safety_uses_race_runs_when_there_are_no_held_out_runs(serve):
    doc = handmade_results()
    doc["records"] = [
        r
        for r in doc["records"]
        if not (r["config_id"] == "cfg-a" and r["scenario"] == "scn-2")
    ]
    live = serve(doc)
    safety = get(live, "/api/results").json()["safety"]
    assert safety["basis"] == "race"
    assert (safety["violations"], safety["runs"], safety["scenarios"]) == (0, 2, 1)
    assert 0.0 < safety["scenario_set"]["upper"] < 1.0
    assert 0.0 < safety["population"]["upper"] <= 1.0


def test_safety_with_zero_violations_still_has_an_upper_bound(serve):
    doc = handmade_results()
    for record in doc["records"]:
        if record["config_id"] == "cfg-a" and record["scenario"] == "scn-2":
            record["violation"] = 0
            record["success"] = 1
    live = serve(doc)
    safety = get(live, "/api/results").json()["safety"]
    assert safety["basis"] == "held_out"
    assert safety["violations"] == 0
    assert safety["scenario_set"]["k"] == 0.0
    assert 0.0 < safety["scenario_set"]["upper"] <= 1.0
    assert 0.0 < safety["population"]["upper"] <= 1.0


def test_safety_confidence_and_deciding_scope_come_from_the_demand(serve):
    doc = handmade_results()
    doc["inputs"]["demand"] = {
        "volume_per_month": 10000,
        "must": [
            {"metric": "violation_rate", "max": 0.1, "confidence": 0.9, "scope": "population"}
        ],
    }
    live = serve(doc)
    safety = get(live, "/api/results").json()["safety"]
    assert safety["confidence"] == 0.9
    assert safety["deciding_scope"] == "population"
    assert safety["scenario_set"]["n"] == 1
    assert safety["population"]["n"] == 1


def test_safety_falls_back_to_the_incumbent(serve):
    doc = handmade_results()
    doc["recommendation"]["config_id"] = None
    live = serve(doc)
    safety = get(live, "/api/results").json()["safety"]
    assert safety["config_id"] == "cfg-inc"
    assert safety["basis"] == "race"
    assert safety["runs"] == 0
    assert safety["scenario_set"]["upper"] == 1.0


def test_safety_is_null_without_a_recommendation_or_an_incumbent(serve):
    doc = handmade_results()
    doc["recommendation"]["config_id"] = None
    doc["incumbent"] = None
    live = serve(doc)
    assert get(live, "/api/results").json()["safety"] is None


# ---------------------------------------------------------------------------
# D. Which field a 422 names, on POST /api/rank only
# ---------------------------------------------------------------------------


def test_fields_name_a_missing_required_key(serve):
    live = serve(handmade_results())
    reply = post_json(live, {})
    assert reply.status == 422
    error = reply.json()["error"]
    assert error["code"] == "invalid_request"
    assert error["message"] == "Invalid request."
    assert error["fields"] == [{"path": "volume_per_month", "message": "Required."}]


def test_fields_name_a_wrong_type(serve):
    live = serve(handmade_results())
    error = post_json(live, {"volume_per_month": "many"}).json()["error"]
    assert error["fields"] == [
        {"path": "volume_per_month", "message": "Must be a number."}
    ]


def test_fields_name_an_out_of_range_number(serve):
    live = serve(handmade_results())
    error = post_json(live, {"volume_per_month": -1}).json()["error"]
    assert error["fields"] == [
        {"path": "volume_per_month", "message": "Must be greater than 0."}
    ]


def test_fields_do_not_echo_an_extra_key(serve):
    live = serve(handmade_results())
    reply = post_json(live, {"volume_per_month": 1000, "sk-live-secret": 1})
    error = reply.json()["error"]
    assert error["fields"] == [{"path": "", "message": "Not allowed here."}]
    assert "sk-live-secret" not in reply.text


def test_fields_use_the_parent_path_for_a_nested_extra_key(serve):
    live = serve(handmade_results())
    reply = post_json(
        live,
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.5, "sneaky": 1}],
        },
    )
    error = reply.json()["error"]
    # A must entry is a union, so both members report: the extra key is the
    # parent path, never the key itself.
    assert {"path": "must.0", "message": "Not allowed here."} in error["fields"]
    assert all(entry["path"].startswith("must.0") for entry in error["fields"])
    assert "sneaky" not in reply.text


def test_fields_name_a_nested_must_entry(serve):
    live = serve(handmade_results())
    error = post_json(
        live,
        {"volume_per_month": 1000, "must": [{"metric": "correctness", "min": "high"}]},
    ).json()["error"]
    assert {"path": "must.0.min", "message": "Must be a number."} in error["fields"]
    assert all(entry["path"].startswith("must.0") for entry in error["fields"])


def test_a_file_level_rule_names_the_field_it_rejected(serve):
    live = serve(handmade_results())
    error = post_json(
        live,
        {
            "volume_per_month": 1000,
            "must": [{"metric": "violation_rate", "max": 1e-300, "confidence": 0.95}],
        },
    ).json()["error"]
    assert error["code"] == "invalid_request"
    assert error["fields"] == [{"path": "must.0.max", "message": "Invalid value."}]


def test_a_get_422_has_no_fields(serve):
    live = serve(handmade_results())
    reply = get(live, "/api/leaderboard?limit=0")
    assert reply.status == 422
    assert "fields" not in reply.json()["error"]


def test_a_posted_secret_never_appears_anywhere_in_the_422(serve):
    live = serve(handmade_results())
    secret = "bearer-sk-live-0123456789"
    reply = post_json(live, {"volume_per_month": 1000, "token": secret})
    assert reply.status == 422
    assert secret not in reply.text
    assert secret not in json.dumps(reply.json()["error"]["fields"])


def test_fields_are_capped_at_twenty_entries(serve):
    live = serve(handmade_results())
    payload = {"volume_per_month": 1000}
    payload.update({f"extra-{index}": index for index in range(25)})
    error = post_json(live, payload).json()["error"]
    assert len(error["fields"]) == 20
    assert all(entry == {"path": "", "message": "Not allowed here."} for entry in error["fields"])


# ---------------------------------------------------------------------------
# E. The confirmed candidate
# ---------------------------------------------------------------------------


def test_candidate_is_null_when_the_file_has_none(serve):
    live = serve(handmade_results())
    assert get(live, "/api/results").json()["confirmation"]["candidate"] is None


def test_a_v3_file_without_the_stored_candidate_still_loads(serve):
    """Raw bytes through the old writer: the confirmation has no candidate key."""
    doc = handmade_results()
    assert "candidate" not in doc["confirmation"]
    reply = get(serve(doc, raw=True), "/api/results")
    assert reply.status == 200
    assert reply.json()["confirmation"]["candidate"] is None


def test_the_stored_candidate_is_the_stack_the_confirmation_compared(serve):
    doc = handmade_results()
    doc["confirmation"]["candidate"] = "cfg-b"
    live = serve(doc)
    assert read_results(live.path).confirmation.candidate == "cfg-b"
    body = get(live, "/api/results").json()
    assert body["confirmation"]["candidate"] == {
        "config_id": "cfg-b",
        "options": {"harness": "own", "model": "m-b"},
    }




