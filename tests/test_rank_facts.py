"""POST /api/rank's all_met must include fact musts (D4 finding 1).

The stored-preference path (``_rank_from_stored``) and the full ``decide`` path
are both covered, plus the real endpoint on the toy run.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from fault_matrix.demand import Demand
from fault_matrix.rank import rerank
from fault_matrix.results import Results, read_results

from server_helpers import TEST_TOKEN, LiveServer

DATA = Path(__file__).resolve().parent / "data" / "rerank" / "results.json"


def _residency_values(facts: dict) -> list:
    return [
        value
        for per_factor in facts.values()
        for key, value in per_factor.items()
        if key == "residency"
    ]


@pytest.fixture(scope="module")
def toy_server(plain_toy):
    live = LiveServer(plain_toy)
    yield live
    live.stop()


def _post_rank(server: LiveServer, demand: dict) -> dict:
    """POST /api/rank as the dashboard does: cookie, JSON body, local Origin."""
    reply = server.request(
        "/api/rank",
        method="POST",
        body=json.dumps(demand),
        headers={"Content-Type": "application/json", "Origin": f"http://{server.host}"},
        cookie=TEST_TOKEN,
    )
    assert reply.status == 200, reply.text
    return reply.json()


def test_toy_eu_only_fact_must_removes_the_onprem_winner(plain_toy):
    """The exact reproduction: an EU-only rule still recommended onprem."""
    res = read_results(plain_toy)
    demand = copy.deepcopy(res.inputs.demand)
    assert demand["must"][0]["fact"] == "residency"
    demand["must"][0] = {"fact": "residency", "in": ["eu"]}

    result = rerank(res, Demand.model_validate(demand))
    entries = {entry.config_id: entry.facts for entry in res.configurations}
    eligible = [row for row in result.rows if row["all_met"]]
    assert eligible
    for row in eligible:
        assert _residency_values(entries[row["config_id"]]) == ["eu"]

    onprem = next(row for row in result.rows if row["config_id"] == "04f9a508d0b8946c")
    # Its metric musts are met; only the fact must removes it.
    assert all(must["status"] == "met" for must in onprem["musts"])
    assert onprem["all_met"] is False
    assert result.candidate != "04f9a508d0b8946c"


def test_the_endpoint_reports_the_fact_must(plain_toy, toy_server):
    """The same reproduction through POST /api/rank: the payload must agree."""
    doc = json.loads(plain_toy.read_text(encoding="utf-8"))
    demand = copy.deepcopy(doc["inputs"]["demand"])
    demand["must"][0] = {"fact": "residency", "in": ["eu"]}

    onprem = {
        entry["config_id"]
        for entry in doc["configurations"]
        if _residency_values(entry["facts"]) == ["onprem"]
    }
    assert "04f9a508d0b8946c" in onprem

    payload = _post_rank(toy_server, demand)
    for row in payload["leaderboard"]:
        if row["config_id"] in onprem:
            assert row["all_met"] is False
    assert payload["candidate"] is not None
    assert payload["candidate"] not in onprem
    assert payload["outcome"] == "RECOMMEND"


def test_endpoint_reports_nested_fact_must_by_json_type(tmp_path, plain_toy):
    """Round 5: /api/rank's row rejects {'enabled': true} for in:[{'enabled': 1}]."""
    doc = json.loads(plain_toy.read_text(encoding="utf-8"))
    demand = copy.deepcopy(doc["inputs"]["demand"])
    demand["must"] = [{"fact": "settings", "in": [{"enabled": 1}]}]

    bool_id = doc["leaderboard"][0]["config_id"]
    number_id = doc["leaderboard"][1]["config_id"]
    for config_id, value in ((bool_id, {"enabled": True}), (number_id, {"enabled": 1})):
        config = next(
            entry for entry in doc["configurations"] if entry["config_id"] == config_id
        )
        config["facts"] = {"model": {"settings": value}}

    path = tmp_path / "results.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    server = LiveServer(path)
    try:
        payload = _post_rank(server, demand)
    finally:
        server.stop()

    rows = {row["config_id"]: row for row in payload["leaderboard"]}
    assert rows[bool_id]["all_met"] is False
    assert rows[number_id]["all_met"] is True


def _typed_results() -> Results:
    doc = json.loads(DATA.read_text(encoding="utf-8"))
    facts = {
        "cfg_aaa": {},  # does not declare the fact at all
        "cfg_bbb": {"model": {"vendor": True}},
        "cfg_ccc": {"model": {"vendor": "x"}},
        "cfg_ddd": {"model": {"vendor": True}},
    }
    for entry in doc["configurations"]:
        entry["facts"] = facts[entry["config_id"]]
    return Results.model_validate(doc)


def _typed_demand(fact_rule: dict) -> Demand:
    return Demand.model_validate(
        {
            "volume_per_month": 1000,
            "must": [fact_rule],
            "prefer": [{"metric": "correctness"}],
        }
    )


def test_rank_all_met_compares_fact_values_by_json_type():
    """D4: in:[true] accepts true; a missing fact under not_in passes."""
    res = _typed_results()
    by_id = {
        row["config_id"]: row
        for row in rerank(res, _typed_demand({"fact": "vendor", "in": [True]})).rows
    }
    assert by_id["cfg_bbb"]["all_met"] is True
    assert by_id["cfg_ddd"]["all_met"] is True
    assert by_id["cfg_aaa"]["all_met"] is False  # missing fails `in`
    assert by_id["cfg_ccc"]["all_met"] is False  # "x" is not true

    not_in = {
        row["config_id"]: row
        for row in rerank(res, _typed_demand({"fact": "vendor", "not_in": [True]})).rows
    }
    assert not_in["cfg_bbb"]["all_met"] is False
    assert not_in["cfg_ddd"]["all_met"] is False
    assert not_in["cfg_ccc"]["all_met"] is True
    assert not_in["cfg_aaa"]["all_met"] is True  # missing passes `not_in`
