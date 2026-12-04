"""The sweet-spot Python reference: the CEO's tests 1-4, the golden file and the
leaderboard facts the view needs.

Test 1 goes through the real FastAPI app. The ticket asked for `TestClient`; that
needs httpx, which this project does not depend on, so it uses the repo's own
standard-library harness (a real uvicorn server in a thread, see server_helpers).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from fault_matrix import sweetspot
from fault_matrix.results import read_results
from server_helpers import TEST_TOKEN, LiveServer

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sweetspot"
RESULTS = FIXTURES / "results.json"
GOLDEN = FIXTURES / "golden.json"


def _fixture() -> tuple[dict, dict]:
    """The small results document and the demand it was searched with."""
    doc = json.loads(RESULTS.read_text(encoding="utf-8"))
    return doc, doc["inputs"]["demand"]


def _by_id(result: dict) -> dict[str, dict]:
    return {setup["configId"]: setup for setup in result["setups"]}


@pytest.fixture(scope="module")
def small_server():
    live = LiveServer(RESULTS)
    yield live
    live.stop()


@pytest.fixture(scope="module")
def toy_server(plain_toy):
    live = LiveServer(plain_toy)
    yield live
    live.stop()


def post_rank(server: LiveServer, demand: dict) -> dict:
    """POST /api/rank as the dashboard does: cookie, JSON body, local Origin."""
    reply = server.request(
        "/api/rank",
        method="POST",
        body=json.dumps(demand),
        headers={
            "Content-Type": "application/json",
            "Origin": f"http://{server.host}",
        },
        cookie=TEST_TOKEN,
    )
    assert reply.status == 200, reply.text
    return reply.json()


# ---------------------------------------------------------------------------
# CEO test 1
# ---------------------------------------------------------------------------


def _browser_net(row: dict, demand: dict) -> float:
    """SPEC's net formula from one leaderboard row's measured numbers."""
    metrics = {name: entry["value"] for name, entry in row["metrics"].items()}
    volume = demand["volume_per_month"]
    money = demand["money"]
    running = volume * metrics["cost_per_run_usd"]
    poor = volume * (1 - metrics["correctness"]) * money["cost_per_failure_usd"]
    poor += volume * metrics["violation_rate"] * money["cost_per_violation_usd"]
    return volume * metrics["correctness"] * money["value_per_success_usd"] - running - poor


def test_1_toy_sweet_spot_is_the_rank_top(plain_toy, toy_server):
    """D2/CEO 1: the untouched toy demand, net first, top is the max-net row."""
    doc = json.loads(plain_toy.read_text(encoding="utf-8"))
    demand = copy.deepcopy(doc["inputs"]["demand"])
    assert demand["money"], "the toy demand must carry a money model"
    assert demand["prefer"][0]["metric"] == "net_value_per_month"

    result = sweetspot.compute_results(doc, demand)
    allowed = [setup for setup in result["setups"] if not setup["excluded"]]
    best = _by_id(result)[result["sweetSpot"]]
    assert best["netValue"] == max(setup["netValue"] for setup in allowed)

    payload = post_rank(toy_server, demand)
    eligible = [item for item in payload["leaderboard"] if item["all_met"]]
    assert eligible, "the toy run must have server-eligible rows"
    top = max(eligible, key=lambda item: _browser_net(item, demand))
    assert payload["candidate"] == top["config_id"]
    assert top["config_id"] == result["sweetSpot"]
    assert top["metrics"]["net_value_per_month"]["value"] == pytest.approx(
        best["netValue"], abs=0.01
    )


# ---------------------------------------------------------------------------
# CEO tests 2-4
# ---------------------------------------------------------------------------


def test_2_raising_cost_per_failure_never_lowers_correctness():
    """D1/CEO 2, unconditional: the budget caps running cost, not failure losses."""
    doc, demand = _fixture()
    setups = sweetspot.setups_from_results(doc)
    inputs = sweetspot.inputs_from_demand(demand)
    # A cap that removes only the $200-to-run setup: eligibility never moves
    # when the failure cost changes, because running cost does not include it.
    inputs["limits"] = {**inputs["limits"], "maxMonthlyCost": 150}
    previous = None
    previous_excluded = None
    for cost in (0.0, 0.1, 0.4, 1.0, 5.0, 20.0):
        changed = copy.deepcopy(demand)
        changed["money"]["cost_per_failure_usd"] = cost
        result = sweetspot.compute_sweet_spot(
            setups, {**inputs, "money": sweetspot.inputs_from_demand(changed)["money"]}
        )
        spot = _by_id(result)[result["sweetSpot"]]
        excluded = sorted(setup["configId"] for setup in result["setups"] if setup["excluded"])
        if previous is not None:
            assert spot["correctness"] >= previous, (cost, spot["configId"])
            assert excluded == previous_excluded, (cost, excluded)
        previous = spot["correctness"]
        previous_excluded = excluded


def _running_setup(config_id, correctness, cost_per_run):
    return {
        "configId": config_id,
        "facts": {},
        "correctness": correctness,
        "violationRate": 0.0,
        "costPerRun": cost_per_run,
        "latencyP95": 1.0,
        "consistency": 1.0,
    }


def test_2b_budget_caps_running_cost_not_total_cost():
    """D1 finding 2: $950 running + $100 failures meets a $1,000 cap."""
    setups = [
        _running_setup("high", 0.9, 0.95),
        _running_setup("low", 0.8, 0.7),
    ]
    base = {
        "volume": 1000,
        "money": {"valuePerSuccess": 10, "costPerFailure": 0, "costPerViolation": 0},
        "limits": {"maxMonthlyCost": 1000},
        "factMusts": [],
    }
    free = sweetspot.compute_sweet_spot(setups, base)
    assert free["sweetSpot"] == "high"

    costly = sweetspot.compute_sweet_spot(
        setups, {**base, "money": {**base["money"], "costPerFailure": 1}}
    )
    by_id = _by_id(costly)
    assert by_id["high"]["totalCost"] > 1000  # all-in cost exceeds the cap
    assert by_id["high"]["runningCost"] <= 1000
    assert by_id["high"]["excludedBy"] == []
    assert costly["sweetSpot"] == "high"


def test_3_volume_never_changes_which_setups_break_a_fact_must():
    doc, demand = _fixture()
    setups = sweetspot.setups_from_results(doc)
    inputs = sweetspot.inputs_from_demand(demand)
    inputs["factMusts"] = [{"fact": "residency", "allowed": ["eu", "onprem"]}]

    breaks: list[dict[str, list[str]]] = []
    for volume in (1, 10_000, 10**9):
        result = sweetspot.compute_sweet_spot(setups, {**inputs, "volume": volume})
        breaks.append(
            {
                setup["configId"]: [
                    reason for reason in setup["excludedBy"] if reason == "residency"
                ]
                for setup in result["setups"]
            }
        )
    assert breaks[0] == breaks[1] == breaks[2]
    assert any(reasons for reasons in breaks[0].values())


def test_4_an_excluded_setup_is_never_the_sweet_spot():
    doc, demand = _fixture()
    setups = sweetspot.setups_from_results(doc)
    inputs = sweetspot.inputs_from_demand(demand)
    inputs["factMusts"] = [{"fact": "residency", "allowed": ["eu", "onprem"]}]
    inputs["limits"] = {
        "maxMonthlyCost": 100,
        "maxLatencyP95": 1.1,
        "minCorrectness": 0.97,
    }

    result = sweetspot.compute_sweet_spot(setups, inputs)
    by_id = _by_id(result)
    excluded = {setup["configId"] for setup in result["setups"] if setup["excluded"]}
    assert excluded
    assert result["sweetSpot"] not in excluded
    assert by_id[result["sweetSpot"]]["excludedBy"] == []
    assert "residency" in by_id["cfg-eco"]["excludedBy"]
    # D1: the budget compares running cost, so cfg-eco ($10 a month) is under the
    # $100 cap even though its all-in cost is $810; cfg-premium runs for $200.
    assert "max monthly budget" not in by_id["cfg-eco"]["excludedBy"]
    assert "max monthly budget" in by_id["cfg-premium"]["excludedBy"]

    everything = sweetspot.compute_sweet_spot(
        setups, {**inputs, "limits": {"minCorrectness": 0.995}}
    )
    assert everything["sweetSpot"] is None


# ---------------------------------------------------------------------------
# Golden file (the web ticket's test 5 reuses it)
# ---------------------------------------------------------------------------


def test_golden_numbers_match_hand_arithmetic():
    """The fixture's numbers are small enough to check with a calculator."""
    doc, demand = _fixture()
    by_id = _by_id(sweetspot.compute_results(doc, demand))
    # volume 10000, money 0.02 / 0.40 / 2.00
    assert round(by_id["cfg-eco"]["runningCost"], 2) == 10.0
    assert round(by_id["cfg-eco"]["failureCost"], 2) == 400.0
    assert round(by_id["cfg-eco"]["violationCost"], 2) == 400.0
    assert round(by_id["cfg-eco"]["totalCost"], 2) == 810.0
    assert round(by_id["cfg-eco"]["netValue"], 2) == -630.0
    # cfg-twin and cfg-twin2 tie on net value; the lower total cost wins.
    assert round(by_id["cfg-twin"]["netValue"], 2) == 16.0
    assert round(by_id["cfg-twin2"]["netValue"], 2) == 16.0
    assert by_id["cfg-twin"]["totalCost"] < by_id["cfg-twin2"]["totalCost"]


def test_golden_file_matches_the_reference():
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    doc, demand = _fixture()
    setups = sweetspot.setups_from_results(doc)
    inputs = sweetspot.inputs_from_demand(demand)
    assert golden["inputs"] == inputs

    result = sweetspot.compute_sweet_spot(setups, inputs)
    assert golden["sweetSpot"] == result["sweetSpot"]
    by_id = _by_id(result)
    assert set(golden["setups"]) == set(by_id)
    for config_id, numbers in golden["setups"].items():
        for key, expected in numbers.items():
            assert round(by_id[config_id][key], 2) == expected, (config_id, key)


def test_exact_budget_setup_qualifies():
    """Finding 5: 180.00000000000006 against a $180 budget is $180."""
    setup = {
        "configId": "cfg-twin",
        "facts": {},
        "correctness": 0.98,
        "latencyP95": 0.8,
    }
    reasons = sweetspot.excluded_by(
        setup,
        {"runningCost": 180.00000000000006},
        {"limits": {"maxMonthlyCost": 180.0}},
    )
    assert reasons == []
    over = sweetspot.excluded_by(
        setup,
        {"runningCost": 180.02},
        {"limits": {"maxMonthlyCost": 180.0}},
    )
    assert over == ["max monthly budget"]


def test_half_cent_budget_is_decided_like_javascript():
    """D3: cents(x) = floor(x*100 + 0.5), so $0.125 is over a $0.12 cap."""
    setup = {"configId": "c", "facts": {}, "correctness": 0.98, "latencyP95": 0.8}
    over = sweetspot.excluded_by(
        setup, {"runningCost": 0.125}, {"limits": {"maxMonthlyCost": 0.12}}
    )
    assert over == ["max monthly budget"]
    exact = sweetspot.excluded_by(
        setup, {"runningCost": 0.125}, {"limits": {"maxMonthlyCost": 0.125}}
    )
    assert exact == []
    under = sweetspot.excluded_by(
        setup, {"runningCost": 0.125}, {"limits": {"maxMonthlyCost": 0.13}}
    )
    assert under == []


def test_non_money_limits_compare_exactly():
    """D3 (CTO): correctness and latency compare raw, not at the cent."""
    near = _running_setup("near", 0.945, 0.001)
    near["latencyP95"] = 0.3
    exact = _running_setup("exact", 0.946, 0.001)
    exact["latencyP95"] = 0.296
    result = sweetspot.compute_sweet_spot(
        [near, exact],
        {
            "volume": 1000,
            "money": {"valuePerSuccess": 1, "costPerFailure": 0, "costPerViolation": 0},
            "limits": {"minCorrectness": 0.946, "maxLatencyP95": 0.296},
            "factMusts": [],
        },
    )
    by_id = _by_id(result)
    assert by_id["near"]["excludedBy"] == ["max p95 latency", "min correctness"]
    assert by_id["exact"]["excludedBy"] == []
    assert result["sweetSpot"] == "exact"


def test_violation_rate_metric_must_compares_exactly():
    """Round 4: the Python reference applies a stored violation_rate max."""
    def row(config_id: str, rate: float) -> dict:
        return {
            "configId": config_id,
            "facts": {},
            "correctness": 0.99,
            "violationRate": rate,
            "costPerRun": 0.001,
            "latencyP95": 0.5,
            "consistency": 1.0,
        }

    inputs = {
        "volume": 1000,
        "money": {"valuePerSuccess": 1, "costPerFailure": 0, "costPerViolation": 0},
        "limits": {},
        "factMusts": [],
        "metricMusts": [{"metric": "violation_rate", "max": 0.296}],
    }
    result = sweetspot.compute_sweet_spot([row("over", 0.3), row("exact", 0.296)], inputs)
    by_id = _by_id(result)
    assert by_id["over"]["excludedBy"] == ["violation_rate"]
    assert by_id["exact"]["excludedBy"] == []
    assert result["sweetSpot"] == "exact"


def test_missing_money_leaves_every_setup_unpriced():
    """D6: no money model means no failure/net numbers, never a zero rate."""
    doc, demand = _fixture()
    demand = copy.deepcopy(demand)
    del demand["money"]

    inputs = sweetspot.inputs_from_demand(demand)
    assert inputs["money"] == {
        "valuePerSuccess": None,
        "costPerFailure": None,
        "costPerViolation": None,
    }
    result = sweetspot.compute_results(doc, demand)
    assert result["setups"] == []
    assert result["sweetSpot"] is None
    assert len(result["notMeasured"]) == len(doc["leaderboard"])


def test_net_ordering_is_by_cents_not_relative_epsilon():
    """D3: $900,000,000.10 beats $900,000,000.00; equal cents fall to cost/id."""
    winner = sweetspot.sweet_spot(
        [
            {"configId": "a", "netValue": 900_000_000.00, "totalCost": 0.0, "excluded": False},
            {"configId": "b", "netValue": 900_000_000.10, "totalCost": 0.0, "excluded": False},
        ]
    )
    assert winner == "b"
    # 1.0700003 and 1.07 are the same number of cents; configId decides.
    tie = sweetspot.sweet_spot(
        [
            {"configId": "a", "netValue": 1.07, "totalCost": 0.0, "excluded": False},
            {"configId": "b", "netValue": 1.0700003, "totalCost": 0.0, "excluded": False},
        ]
    )
    assert tie == "a"


def test_frontier_is_computed_among_eligible_setups():
    """Finding 7: an excluded point must not hide an eligible trade-off."""
    def setup(config_id, correctness, cost_per_run, residency):
        return {
            "configId": config_id,
            "facts": {"residency": [residency]},
            "correctness": correctness,
            "violationRate": 0.0,
            "costPerRun": cost_per_run,
            "latencyP95": 1.0,
            "consistency": 1.0,
        }

    result = sweetspot.compute_sweet_spot(
        [
            setup("us", 0.9, 0.001, "us"),
            setup("eu-cheap", 0.8, 0.002, "eu"),
            setup("eu-good", 0.95, 0.003, "eu"),
        ],
        {
            "volume": 10_000,
            "money": {"valuePerSuccess": 0, "costPerFailure": 0, "costPerViolation": 0},
            "limits": {},
            "factMusts": [{"fact": "residency", "allowed": ["eu"]}],
        },
    )
    by_id = _by_id(result)
    assert by_id["us"]["excluded"] is True
    assert by_id["eu-cheap"]["onFrontier"] is True
    assert by_id["eu-good"]["onFrontier"] is True
    assert by_id["us"]["onFrontier"] is False


def test_frontier_keeps_only_undominated_points():
    points = [
        {"id": "a", "cost": 10.0, "quality": 0.8},
        {"id": "b", "cost": 10.0, "quality": 0.9},
        {"id": "c", "cost": 5.0, "quality": 0.8},
        {"id": "d", "cost": 20.0, "quality": 0.95},
    ]
    assert sweetspot.frontier(points) == ["b", "c", "d"]


# ---------------------------------------------------------------------------
# Facts for the must toggles
# ---------------------------------------------------------------------------


def test_leaderboard_items_expose_configuration_facts(small_server):
    stored = json.loads(RESULTS.read_text(encoding="utf-8"))
    assert stored["schema_version"] == 3
    assert read_results(RESULTS).schema_version == 3

    # Every declaring factor's value, with its JSON type, in declaration order.
    every_value: dict[str, dict[str, list[Any]]] = {}
    for entry in stored["configurations"]:
        values: dict[str, list[Any]] = {}
        for per_factor in entry["facts"].values():
            for key, value in per_factor.items():
                values.setdefault(key, []).append(value)
        every_value[entry["config_id"]] = values
    reply = small_server.request("/api/leaderboard", cookie=TEST_TOKEN)
    assert reply.status == 200, reply.text
    items = reply.json()["items"]
    assert items
    for item in items:
        assert item["facts"] == every_value[item["config_id"]]
    eco = next(item for item in items if item["config_id"] == "cfg-eco")
    assert eco["facts"]["residency"] == ["us"]
    # D4: the real API keeps each fact's JSON type: true stays true, 4 stays 4.
    no_cost = next(item for item in items if item["config_id"] == "cfg-no-cost")
    assert no_cost["facts"]["runs_locally"] == [True]
    assert no_cost["facts"]["gpu"] == [4]


def test_catalogue_price_map_is_served_with_its_json_shape(tmp_path, plain_toy):
    """B1: a real catalogue model's price map must not break the API."""
    doc = json.loads(plain_toy.read_text(encoding="utf-8"))
    demand = doc["inputs"]["demand"]
    price = {"input_per_m": 2.0, "output_per_m": 8.0}
    config_id = doc["leaderboard"][0]["config_id"]
    config = next(
        entry for entry in doc["configurations"] if entry["config_id"] == config_id
    )
    config["facts"].setdefault("model", {})["price"] = price
    path = tmp_path / "results.json"
    path.write_text(json.dumps(doc), encoding="utf-8")

    server = LiveServer(path)
    try:
        reply = server.request("/api/leaderboard", cookie=TEST_TOKEN)
        assert reply.status == 200, reply.text
        item = next(row for row in reply.json()["items"] if row["config_id"] == config_id)
        assert item["facts"]["price"] == [price]

        ranked = post_rank(server, demand)
        row = next(
            candidate
            for candidate in ranked["leaderboard"]
            if candidate["config_id"] == config_id
        )
        assert row["facts"]["price"] == [price]

        detail = server.request(f"/api/config/{config_id}", cookie=TEST_TOKEN)
        assert detail.status == 200, detail.text
        assert detail.json()["leaderboard"]["facts"]["price"] == [price]
    finally:
        server.stop()


def test_two_factors_declaring_one_fact_both_count(tmp_path):
    """Finding 4: model says onprem and harness says us; both are exposed,
    and a must allowing only onprem does not pass."""
    stored = json.loads(RESULTS.read_text(encoding="utf-8"))
    twin = next(
        entry for entry in stored["configurations"] if entry["config_id"] == "cfg-twin"
    )
    twin["facts"]["harness"]["residency"] = "us"
    twin["facts"]["model"]["local"] = True

    server = LiveServer(RESULTS)
    try:
        # The same document is served as is; the in-memory edit is checked below.
        reply = server.request("/api/leaderboard", cookie=TEST_TOKEN)
        assert reply.status == 200, reply.text
    finally:
        server.stop()

    facts = sweetspot._flat_facts(twin)
    assert facts["residency"] == ["us", "onprem"]
    # D4: a boolean fact keeps its JSON type end to end.
    assert facts["local"] == ["yes", True]

    # A must passes only when every declared value is allowed.
    setup = {
        "configId": "cfg-twin",
        "facts": facts,
        "correctness": 0.98,
        "latencyP95": 0.8,
    }
    reasons = sweetspot.excluded_by(
        setup,
        {"runningCost": 0.0},
        {"factMusts": [{"fact": "residency", "allowed": ["onprem"]}], "limits": {}},
    )
    assert reasons == ["residency"]


def test_typed_fact_values_compare_by_json_type():
    """D4 finding 4: in:[true] accepts true, not_in:[true] rejects it."""
    base = {
        "configId": "b",
        "facts": {"flag": [True], "gpu": [4]},
        "correctness": 0.98,
        "latencyP95": 0.8,
    }
    assert (
        sweetspot.excluded_by(
            base, {"runningCost": 0.0}, {"factMusts": [{"fact": "flag", "allowed": [True]}]}
        )
        == []
    )
    assert sweetspot.excluded_by(
        base, {"runningCost": 0.0}, {"factMusts": [{"fact": "flag", "not_in": [True]}]}
    ) == ["flag"]
    # A number stays a number: 4 matches 4 and never the string "4".
    assert (
        sweetspot.excluded_by(
            base, {"runningCost": 0.0}, {"factMusts": [{"fact": "gpu", "allowed": [4]}]}
        )
        == []
    )
    assert sweetspot.excluded_by(
        base, {"runningCost": 0.0}, {"factMusts": [{"fact": "gpu", "allowed": ["4"]}]}
    ) == ["gpu"]

    # A missing fact fails `in` but passes `not_in`, as the server predicate does.
    missing = {**base, "facts": {}}
    assert sweetspot.excluded_by(
        missing, {"runningCost": 0.0}, {"factMusts": [{"fact": "flag", "allowed": [True]}]}
    ) == ["flag"]
    assert (
        sweetspot.excluded_by(
            missing, {"runningCost": 0.0}, {"factMusts": [{"fact": "flag", "not_in": [True]}]}
        )
        == []
    )


def test_nested_fact_values_compare_by_json_type():
    """Round 5: a nested true never matches the stored number 1 (or [true] vs [1])."""
    setup = {
        "configId": "nested",
        "facts": {
            "settings": [{"enabled": True}],
            "flags": [[True]],
            "numbers": [{"count": 1}],
        },
        "correctness": 0.98,
        "latencyP95": 0.8,
    }
    assert sweetspot.excluded_by(
        setup,
        {"runningCost": 0.0},
        {"factMusts": [{"fact": "settings", "allowed": [{"enabled": 1}]}], "limits": {}},
    ) == ["settings"]
    assert sweetspot.excluded_by(
        setup,
        {"runningCost": 0.0},
        {"factMusts": [{"fact": "flags", "allowed": [[1]]}], "limits": {}},
    ) == ["flags"]
    # 1 equals 1.0 at any depth.
    assert (
        sweetspot.excluded_by(
            setup,
            {"runningCost": 0.0},
            {"factMusts": [{"fact": "numbers", "allowed": [{"count": 1.0}]}], "limits": {}},
        )
        == []
    )


def test_demand_reader_keeps_the_cap_scope_and_confidence():
    """D5 finding 3: the reader imports the running-cost cap and the musts as-is."""
    demand = {
        "volume_per_month": 1000,
        "money": {
            "value_per_success_usd": 1.0,
            "cost_per_failure_usd": 0.0,
            "cost_per_violation_usd": 0.0,
        },
        "must": [
            {"fact": "local", "not_in": [True]},
            {"metric": "monthly_cost_usd", "max": 500},
            {
                "metric": "correctness",
                "min": 0.99,
                "scope": "population",
                "confidence": 0.99,
            },
            {"metric": "latency_p95_s", "min": 0.4, "max": 0.6},
        ],
        "prefer": [],
    }
    inputs = sweetspot.inputs_from_demand(demand)
    assert inputs["limits"]["maxMonthlyCost"] == 500
    assert inputs["limits"]["minCorrectness"] == 0.99
    # Both sides of the latency bound survive.
    assert inputs["limits"]["minLatencyP95"] == 0.4
    assert inputs["limits"]["maxLatencyP95"] == 0.6
    # not_in survives as not_in, so a setup that does not declare the fact passes.
    assert inputs["factMusts"] == [{"fact": "local", "not_in": [True]}]
    correctness = next(
        must for must in inputs["metricMusts"] if must["metric"] == "correctness"
    )
    assert correctness["scope"] == "population"
    assert correctness["confidence"] == 0.99
    assert any(must["metric"] == "monthly_cost_usd" for must in inputs["metricMusts"])

    setup = {
        "configId": "c",
        "facts": {},
        "correctness": 0.995,
        "violationRate": 0.0,
        "costPerRun": 0.4,
        "latencyP95": 0.5,
        "consistency": 0.99,
    }
    result = sweetspot.compute_sweet_spot([setup], inputs)
    by_id = _by_id(result)
    assert by_id["c"]["excludedBy"] == []
    assert by_id["c"]["runningCost"] == 400.0

    # A setup below the stored latency minimum breaks it.
    fast = {**setup, "latencyP95": 0.3}
    below = _by_id(sweetspot.compute_sweet_spot([fast], inputs))
    assert below["c"]["excludedBy"] == ["min p95 latency"]
