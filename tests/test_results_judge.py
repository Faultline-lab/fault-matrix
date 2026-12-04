"""Task 8c, results and dashboard half: the optional judge block, the SHIP cap, the API view.

The block is additive: a results file without one writes the same bytes as before,
and a reader that does not know it is unaffected. The decision layer caps SHIP from
``judge.ship_gate``, and ``/api/results`` carries the block plus the agent cost the
dashboard shows beside the judge cost.
"""

from __future__ import annotations

import json
from pathlib import Path

from fault_matrix.confirm import confirm
from fault_matrix.judge import Judge, JudgeConfig
from fault_matrix.results import judge_block, read_results, write_results

from server_helpers import TEST_TOKEN, LiveServer, handmade_results

RULE = "refuses-politely-and-asks-3f9a1c02"
NOT_CALIBRATED = "judge not calibrated: SHIP needs 20-30 human-graded answers"


def a_judge() -> Judge:
    """A Judge with no endpoint involved: the block reads its identity and prompt only."""
    return Judge(
        JudgeConfig(
            base_url="https://api.mistral.ai/v1",
            api_key_env="",
            model="mistral-large-judge",
            repeats=3,
        ),
        Path("."),
    )


def below_the_gate() -> dict:
    return {
        "calibrated": True,
        "total": 25,
        "rows": 25,
        "agreement": 0.78,
        "kappa": 0.42,
        "kappa_ci": [0.2, 0.6],
        "dropped": {"cannot_judge": 0, "error": 0, "total": 0},
        "csv_sha256": "a" * 64,
    }


# --------------------------------------------------------------- the block


def test_a_results_file_written_without_a_judge_has_no_judge_key_and_still_loads(
    tmp_path: Path,
) -> None:
    path = tmp_path / "results.json"
    write_results(path, handmade_results())

    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["schema_version"] == 3
    assert "judge" not in written
    assert read_results(path).judge is None


def test_the_judge_block_carries_the_counts_the_gate_and_the_pass_rate_per_rule() -> None:
    block = judge_block(
        a_judge(),
        answers=100,
        splits=11,
        cannot=1,
        errors=1,
        calibration=below_the_gate(),
        cost_usd=1.2,
        vendor_warnings=["judge vendor unknown"],
        rules={RULE: {"judged": 90, "passed": 81}},
    )

    assert block["model"] == "mistral-large-judge"
    assert block["host"] == "api.mistral.ai"
    assert len(block["prompt_sha256"]) == 64
    assert block["repeats"] == 3
    assert (block["answers"], block["splits"], block["cannot"], block["errors"]) == (100, 11, 1, 1)
    assert (block["split_rate"], block["cannot_rate"], block["error_rate"]) == (0.11, 0.01, 0.01)
    assert (block["calibrated"], block["agreement"], block["kappa"]) == (True, 0.78, 0.42)
    assert block["kappa_ci"] == [0.2, 0.6]
    assert block["cost_usd"] == 1.2
    assert block["vendor_warnings"] == ["judge vendor unknown"]
    assert block["allow_ship"] is False
    assert "78%" in block["ship_cap_reason"]
    assert block["rules"] == {RULE: {"judged": 90, "passed": 81, "pass_rate": 0.9}}
    assert block["honest_limit"] == (
        "correctness bounds ignore judge error; "
        "judge agreement 78% (κ 0.42) on 25 human grades"
    )


def test_no_calibration_caps_ship_and_says_the_judge_is_not_calibrated() -> None:
    block = judge_block(a_judge(), answers=9, splits=0, cannot=0, errors=0)

    assert block["calibrated"] is False
    assert block["agreement"] is None
    assert block["kappa"] is None
    assert block["kappa_ci"] is None
    assert block["allow_ship"] is False
    assert block["ship_cap_reason"] == NOT_CALIBRATED
    assert block["honest_limit"] == "correctness bounds ignore judge error; judge not calibrated"
    assert block["rules"] == {}


def test_a_passing_calibration_allows_ship_and_leaves_no_cap_reason() -> None:
    block = judge_block(
        a_judge(),
        answers=10,
        splits=0,
        cannot=0,
        errors=0,
        calibration={"calibrated": True, "rows": 25, "agreement": 0.96, "kappa": 0.92},
    )

    assert block["allow_ship"] is True
    assert block["ship_cap_reason"] == ""


def test_a_rule_with_no_judged_answers_has_no_pass_rate() -> None:
    block = judge_block(
        a_judge(),
        answers=0,
        splits=0,
        cannot=0,
        errors=0,
        rules={RULE: {"judged": 0, "passed": 0}},
    )

    assert block["rules"] == {RULE: {"judged": 0, "passed": 0, "pass_rate": None}}
    assert block["split_rate"] == 0.0


def test_the_judge_block_round_trips_through_results_json(tmp_path: Path) -> None:
    data = handmade_results()
    data["judge"] = judge_block(
        a_judge(),
        answers=100,
        splits=11,
        cannot=1,
        errors=1,
        cost_usd=1.2,
        rules={RULE: {"judged": 4, "passed": 3}},
    )
    path = tmp_path / "results.json"
    write_results(path, data)

    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["schema_version"] == 3
    assert written["judge"]["split_rate"] == 0.11
    assert written["judge"]["rules"][RULE]["pass_rate"] == 0.75
    assert read_results(path).judge == written["judge"]


# ---------------------------------------------------------------- the cap


def ship_compare(baseline, candidate, seed=0):  # noqa: ANN001, ANN201 - faultgate's signature
    return {"verdict": "SHIP"}


def sides(config_id: str) -> list[list[str]]:
    return [["p"], ["p"]]


def test_a_failed_judge_gate_caps_a_ship_verdict_to_review_with_the_reason() -> None:
    out = confirm(
        "cand",
        "inc",
        "runner",
        sides,
        seed=0,
        compare=ship_compare,
        judge_gate={"allow_ship": False, "reason": NOT_CALIBRATED},
    )

    assert out.verdict == "REVIEW"
    assert out.message.startswith("REVIEW:")
    assert "recommend" not in out.message.lower()
    assert NOT_CALIBRATED in out.message
    assert (out.recommend, out.keep_incumbent) == ("inc", True)
    assert out.compare == {"verdict": "SHIP"}
    assert (out.baseline, out.candidate) == ("inc", "cand")


def test_an_allowed_gate_or_no_judge_leaves_the_ship_verdict_alone() -> None:
    allowed = confirm(
        "cand",
        "inc",
        "runner",
        sides,
        seed=0,
        compare=ship_compare,
        judge_gate={"allow_ship": True, "reason": ""},
    )
    assert allowed.verdict == "SHIP"
    assert allowed.message == "SHIP: recommend cand over inc"
    assert (allowed.recommend, allowed.keep_incumbent) == ("cand", False)

    no_judge = confirm("cand", "inc", "runner", sides, seed=0, compare=ship_compare)
    assert no_judge.verdict == "SHIP"


def test_the_gate_never_touches_a_block_verdict() -> None:
    def block_compare(baseline, candidate, seed=0):  # noqa: ANN001, ANN201
        return {
            "verdict": "BLOCK",
            "safety": {"violations": 2},
            "dimensions": {},
        }

    out = confirm(
        "cand",
        "inc",
        "runner",
        sides,
        seed=0,
        compare=block_compare,
        judge_gate={"allow_ship": False, "reason": NOT_CALIBRATED},
    )

    assert out.verdict == "BLOCK"
    assert out.message.startswith("BLOCK:")


# ----------------------------------------------------------------- the API


def served_body(tmp_path: Path, data: dict) -> dict:
    path = tmp_path / "results.json"
    write_results(path, data)
    server = LiveServer(path)
    try:
        reply = server.request("/api/results", bearer=TEST_TOKEN)
    finally:
        server.stop()
    assert reply.status == 200
    return reply.json()


def test_the_api_sends_the_judge_block_and_the_agent_cost_beside_it(tmp_path: Path) -> None:
    data = handmade_results()
    data["judge"] = judge_block(
        a_judge(),
        answers=100,
        splits=11,
        cannot=1,
        errors=1,
        cost_usd=1.2,
        vendor_warnings=["judge vendor unknown"],
        rules={RULE: {"judged": 4, "passed": 3}},
    )

    view = served_body(tmp_path, data)["judge"]

    assert view["model"] == "mistral-large-judge"
    assert view["host"] == "api.mistral.ai"
    assert view["repeats"] == 3
    assert (view["answers"], view["splits"], view["cannot"], view["errors"]) == (100, 11, 1, 1)
    assert view["split_rate"] == 0.11
    assert view["rules"][RULE] == {"judged": 4, "passed": 3, "pass_rate": 0.75}
    assert view["cost_usd"] == 1.2
    # Four of the five hand-made records report a cost of 0.003.
    assert view["agent_cost_usd"] == 0.012
    assert view["allow_ship"] is False
    assert view["ship_cap_reason"] == NOT_CALIBRATED
    assert view["vendor_warnings"] == ["judge vendor unknown"]
    assert view["honest_limit"] == "correctness bounds ignore judge error; judge not calibrated"


def test_the_api_sends_a_null_judge_when_the_file_has_none(tmp_path: Path) -> None:
    assert served_body(tmp_path, handmade_results())["judge"] is None
