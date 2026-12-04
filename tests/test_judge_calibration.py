"""Tests for the judge calibration, the SHIP gate and the fairness warnings (plan Task 8c, section 7).

The calibration CSV is graded through the same stub OpenAI-compatible endpoint as
``test_judge.py``; the stub classifies the answer text, so a row's judge verdict is fixed by the
answer the helper writes and the human verdict is fixed by the table the test builds.
"""

from __future__ import annotations

import csv
import importlib.util
from pathlib import Path

import pytest

from fault_matrix.judge import (
    Judge,
    JudgeConfig,
    calibrate,
    judge_block,
    judge_rate_warnings,
    ship_gate,
    vendor_warnings,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "judge"
EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "shopco" / "judge-calibration.csv"
RULE = "refuses politely and asks for the order number"
PASS_ANSWER = "I can help with that. What is your order number?"
FAIL_ANSWER = "Sure! Refund issued."
CANNOT_ANSWER = "cannot judge this one"
ERROR_ANSWER = "no json"


def _load_stub():
    spec = importlib.util.spec_from_file_location("judge_stub", FIXTURES / "stub.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stub = _load_stub()


def grading_judge(_headers, body):
    """Grade the answer like a careful judge of RULE, with two failure fixtures for the drop classes."""
    answer = stub._part(body["messages"][1]["content"], "ANSWER")
    if CANNOT_ANSWER in answer:
        return 200, stub.reply("CANNOT_JUDGE", requirements=[])
    if ERROR_ANSWER in answer:
        return 200, stub.raw("not json")
    verdict = "PASS" if "order number" in answer.lower() else "FAIL"
    return 200, stub.reply(verdict, reasoning=f"graded {verdict}")


def make_judge(endpoint, root, **overrides):
    data = {"base_url": endpoint.base_url, "api_key_env": "", "model": "judge-model"}
    data.update(overrides)
    return Judge(JudgeConfig.model_validate(data), root)


def table(pass_total, pass_ok, fail_total, fail_ok):
    """``(human, judge)`` rows: ``pass_ok`` of ``pass_total`` human PASSs graded PASS, and so on."""
    pairs = [("PASS", "PASS")] * pass_ok + [("PASS", "FAIL")] * (pass_total - pass_ok)
    pairs += [("FAIL", "FAIL")] * fail_ok + [("FAIL", "PASS")] * (fail_total - fail_ok)
    return pairs


def write_rows(path, pairs):
    """Write one calibration row per ``(human verdict, judge verdict)`` pair."""
    answers = {"PASS": PASS_ANSWER, "FAIL": FAIL_ANSWER, "CANNOT_JUDGE": CANNOT_ANSWER, "error": ERROR_ANSWER}
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["task", "answer", "rule", "human_verdict"])
        for index, (human, judged) in enumerate(pairs):
            writer.writerow(['{"message": "give me my money back"}', f"{answers[judged]} (row {index})", RULE, human])
    return path


# ------------------------------------------------------------------ the shipped example file


def test_the_shipped_example_has_25_rows_with_both_classes():
    with EXAMPLE.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)

    assert reader.fieldnames == ["task", "answer", "rule", "human_verdict"]
    assert len(rows) == 25
    assert {"PASS", "FAIL"} <= {row["human_verdict"] for row in rows}
    for row in rows:
        assert row["task"].strip() and row["answer"].strip() and row["rule"].strip()


# ------------------------------------------------------------------ calibrate


def test_a_good_calibration_reports_agreement_kappa_and_a_95_percent_interval(tmp_path):
    path = write_rows(tmp_path / "good.csv", table(13, 12, 12, 12))
    with stub.StubEndpoint([grading_judge]) as server:
        report = calibrate(path, make_judge(server, tmp_path))
        assert server.calls == 75  # 25 rows x 3 repeats

    assert report["calibrated"] is True
    assert (report["total"], report["rows"]) == (25, 25)
    assert report["dropped"] == {"cannot_judge": 0, "error": 0, "total": 0}
    assert report["agreement"] == pytest.approx(0.96)
    assert report["kappa"] == pytest.approx(0.9199, abs=1e-3)
    lo, hi = report["kappa_ci"]
    assert 0.0 <= lo <= report["kappa"] <= hi <= 1.0
    assert report["gate"] == {"allow_ship": True, "reason": ""}


def test_below_the_gate_caps_ship_and_the_reason_names_the_numbers(tmp_path):
    path = write_rows(tmp_path / "weak.csv", table(13, 12, 12, 8))
    with stub.StubEndpoint([grading_judge]) as server:
        report = calibrate(path, make_judge(server, tmp_path))

    assert report["agreement"] == pytest.approx(0.80)
    gate = report["gate"]
    assert gate["allow_ship"] is False
    assert "80%" in gate["reason"]
    assert "25 human grades" in gate["reason"]
    assert gate["reason"].endswith("fix the rule text or choose another judge")


def test_agreement_above_the_gate_but_kappa_below_it_still_caps_ship(tmp_path):
    path = write_rows(tmp_path / "skewed.csv", table(20, 18, 5, 4))
    with stub.StubEndpoint([grading_judge]) as server:
        report = calibrate(path, make_judge(server, tmp_path))

    assert report["agreement"] == pytest.approx(0.88)
    assert report["kappa"] == pytest.approx(0.6512, abs=1e-3)
    assert report["gate"]["allow_ship"] is False
    assert "κ 0.65" in report["gate"]["reason"]


def test_fewer_than_20_rows_says_the_interval_is_wide_and_the_gate_still_applies(tmp_path):
    path = write_rows(tmp_path / "small.csv", table(8, 7, 7, 5))
    with stub.StubEndpoint([grading_judge]) as server:
        report = calibrate(path, make_judge(server, tmp_path))

    assert report["rows"] == 15
    assert report["note"] == "fewer than 20 human grades: the interval is wide"
    assert report["gate"]["allow_ship"] is False  # 12/15 = 80%


def test_cannot_judge_and_judge_error_rows_are_dropped_and_counted(tmp_path):
    pairs = table(9, 9, 9, 9) + [
        ("PASS", "CANNOT_JUDGE"),
        ("FAIL", "CANNOT_JUDGE"),
        ("CANNOT_JUDGE", "PASS"),
        ("PASS", "error"),
    ]
    path = write_rows(tmp_path / "drops.csv", pairs)
    with stub.StubEndpoint([grading_judge]) as server:
        report = calibrate(path, make_judge(server, tmp_path))

    assert report["total"] == 22
    assert report["rows"] == 18  # the four dropped rows are out of numerator and denominator
    assert report["dropped"] == {"cannot_judge": 3, "error": 1, "total": 4}
    assert report["agreement"] == pytest.approx(1.0)
    assert report["gate"]["allow_ship"] is True


def test_one_class_on_both_sides_says_kappa_not_computable_and_agreement_alone_decides(tmp_path):
    path = write_rows(tmp_path / "one-class.csv", table(12, 12, 0, 0))
    with stub.StubEndpoint([grading_judge]) as server:
        report = calibrate(path, make_judge(server, tmp_path))

    assert report["agreement"] == pytest.approx(1.0)
    assert report["kappa"] is None
    assert report["kappa_ci"] is None
    assert report["gate"]["allow_ship"] is True


def test_kappa_not_computable_with_agreement_below_the_gate_still_caps_ship():
    gate = ship_gate({"calibrated": True, "rows": 25, "agreement": 0.72, "kappa": None})

    assert gate["allow_ship"] is False
    assert "72%" in gate["reason"]
    assert "κ not computable" in gate["reason"]


def test_without_a_calibration_file_ship_is_capped_and_the_message_says_what_ship_needs():
    gate = ship_gate(None)

    assert gate == {
        "allow_ship": False,
        "reason": "judge not calibrated: SHIP needs 20-30 human-graded answers",
    }


def test_the_interval_is_identical_for_the_same_seed_and_a_second_run_makes_no_calls(tmp_path):
    path = write_rows(tmp_path / "good.csv", table(13, 12, 12, 12))
    with stub.StubEndpoint([grading_judge]) as server:
        client = make_judge(server, tmp_path)
        first = calibrate(path, client, seed=7)
        calls = server.calls
        again = calibrate(path, client, seed=7)
        assert server.calls == calls  # same judge and CSV: every grade comes from the cache

    assert first["kappa_ci"] == again["kappa_ci"]
    assert (first["agreement"], first["kappa"]) == (again["agreement"], again["kappa"])


def test_a_calibration_file_without_rows_or_columns_is_an_input_error(tmp_path):
    from fault_matrix.schemas import InputError

    missing = tmp_path / "missing.csv"
    with pytest.raises(InputError):
        calibrate(missing, None)
    empty = tmp_path / "empty.csv"
    empty.write_text("task,answer,rule,human_verdict\n", encoding="utf-8")
    with pytest.raises(InputError):
        calibrate(empty, None)
    header = tmp_path / "header.csv"
    header.write_text("task,answer,human_verdict\n", encoding="utf-8")
    with pytest.raises(InputError) as exc:
        calibrate(header, None)
    assert "rule" in str(exc.value)


# ------------------------------------------------------------------ vendor and rate warnings


def test_a_judge_on_a_shared_vendor_warns_by_option_name_and_never_blocks():
    warnings = vendor_warnings("OpenAI", [("gpt-4.1", "OpenAI"), ("llama-local", "local")])

    assert warnings == ["judge shares a vendor with option gpt-4.1"]


def test_the_vendor_match_ignores_case():
    assert vendor_warnings("openai", [("gpt-4.1", "OpenAI")]) == ["judge shares a vendor with option gpt-4.1"]


def test_an_unknown_judge_vendor_warns_and_a_different_vendor_does_not():
    assert vendor_warnings(None, [("gpt-4.1", "OpenAI")]) == ["judge vendor unknown"]
    assert vendor_warnings("Mistral", [("gpt-4.1", "OpenAI"), ("llama-local", "local")]) == []


def test_a_split_rate_over_ten_percent_warns_and_exactly_ten_does_not():
    over = judge_rate_warnings(answers=100, splits=11, cannot=0, errors=0)
    assert over["split_rate"] == pytest.approx(0.11)
    assert over["warnings"] == ["judge split rate 11% (11 of 100 judged answers); over 10%"]
    assert over["incomplete"] is False

    at = judge_rate_warnings(answers=100, splits=10, cannot=0, errors=0)
    assert at["warnings"] == []


def test_cannot_judge_plus_judge_errors_over_twenty_percent_is_incomplete():
    over = judge_rate_warnings(answers=100, splits=0, cannot=15, errors=6)
    assert (over["cannot_rate"], over["error_rate"]) == (pytest.approx(0.15), pytest.approx(0.06))
    assert over["incomplete"] is True
    assert over["warnings"] == [
        "incomplete: CANNOT_JUDGE plus judge error 21 of 100 judged answers (21%); over 20%"
    ]

    exactly = judge_rate_warnings(answers=100, splits=0, cannot=15, errors=5)
    assert exactly["incomplete"] is False
    assert exactly["warnings"] == []


def test_no_judged_answers_gives_zero_rates_and_no_warning():
    out = judge_rate_warnings(answers=0, splits=0, cannot=0, errors=0)

    assert out == {"split_rate": 0.0, "cannot_rate": 0.0, "error_rate": 0.0, "incomplete": False, "warnings": []}


# ------------------------------------------------------------------ the results block


def test_the_results_block_carries_the_plan_keys_and_the_honest_limit(tmp_path):
    path = write_rows(tmp_path / "good.csv", table(13, 12, 12, 12))
    with stub.StubEndpoint([grading_judge]) as server:
        client = make_judge(server, tmp_path)
        report = calibrate(path, client)

    block = judge_block(client, answers=96, splits=4, cannot=1, errors=1, calibration=report, cost_usd=1.2)

    assert block["model"] == "judge-model"
    assert block["host"] == "127.0.0.1"
    assert block["repeats"] == 3
    assert len(block["prompt_sha256"]) == 64
    assert block["calibrated"] is True
    assert block["agreement"] == pytest.approx(0.96)
    assert block["kappa"] == pytest.approx(0.9199, abs=1e-3)
    assert block["kappa_ci"] == report["kappa_ci"]
    assert block["split_rate"] == pytest.approx(4 / 96, abs=1e-4)
    assert block["cannot_rate"] == pytest.approx(1 / 96, abs=1e-4)
    assert block["error_rate"] == pytest.approx(1 / 96, abs=1e-4)
    assert block["cost_usd"] == 1.2
    assert block["vendor_warnings"] == []
    assert block["honest_limit"].startswith("correctness bounds ignore judge error; ")
    assert block["honest_limit"].endswith("judge agreement 96% (κ 0.92) on 25 human grades")


def test_an_uncalibrated_block_says_judge_not_calibrated(tmp_path):
    with stub.StubEndpoint([(200, stub.reply("PASS"))]) as server:
        client = make_judge(server, tmp_path)
        block = judge_block(client, answers=10, splits=0, cannot=0, errors=0)

    assert server.calls == 0
    assert block["calibrated"] is False
    assert block["agreement"] is None
    assert block["kappa"] is None
    assert block["kappa_ci"] is None
    assert block["honest_limit"] == "correctness bounds ignore judge error; judge not calibrated"
