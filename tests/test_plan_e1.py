"""Tests for Fault-Matrix E1 plan command: sample sizing lines and JSON output.

Covers PROMPT-E1 requirement 5, acceptance 11-12, and CTO decisions D3, D4, D8.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import time

import pytest
from typer.testing import CliRunner

from fault_matrix.bounds import SCOPE_LABELS
from fault_matrix.cli import _build_rate_needs_data, _load, _plan_lines, app
from fault_matrix.demand import MetricMust
from fault_matrix.sizing import best_possible, size_for_power, zero_failure_n

TOY_DIR = Path(__file__).resolve().parents[1] / "examples" / "toy"


class _PopulationMust(MetricMust):
    """Stub for the population key (demand.py gains it on another branch)."""

    scope: str = "population"


def _write_json(path: Path, data: dict | list) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _line_and_next(lines: list[str], prefix: str, start: int = 0) -> tuple[str, str]:
    index = next(i for i in range(start, len(lines)) if lines[i].startswith(prefix))
    return lines[index], lines[index + 1]


def _need_index(lines: list[str], metric: str) -> int:
    return next(
        i for i, line in enumerate(lines) if line.startswith(f"rate need: {metric} (")
    )


def _set_line(info: dict, unit: str, n0: int, p_2_3: int, p_1_3: int, name: str) -> str:
    text = f"{name} ({info['n']} {unit}): zero-failure need {n0}; "
    text += f"best possible {info['best_possible']:.4f}"
    if info["factor_up"] > 1.0:
        text += f" (weighted {info['best_possible_weighted']:.4f})"
    return text + (
        f"; 80% power: about {p_2_3} at 2/3 limit, about {p_1_3} at 1/3 limit"
    )


# ---------------------------------------------------------------------------
# Acceptance 11: sizing function numbers
# ---------------------------------------------------------------------------


def test_acceptance_11_sizing_numbers():
    """Acceptance 11: plan numbers at alpha 0.05."""
    # Zero-failure n
    assert zero_failure_n(0.15, 0.05) == 19
    assert zero_failure_n(0.05, 0.05) == 59
    assert zero_failure_n(0.001, 0.05) == 2995

    # 80% power
    assert size_for_power(0.15, 0.10, 0.05) == 318
    assert size_for_power(0.15, 0.05, 0.05) == 59
    assert size_for_power(0.05, (2 / 3) * 0.05, 0.05) == 900
    assert size_for_power(0.05, (1 / 3) * 0.05, 0.05) == 181
    assert size_for_power(0.001, (2 / 3) * 0.001, 0.05) == 53457
    assert size_for_power(0.001, (1 / 3) * 0.001, 0.05) == 9221

    # Best possible with 36 clean runs
    val = best_possible(36, 0.05)
    assert round(val, 4) == 0.0798


# ---------------------------------------------------------------------------
# Acceptance 12: toy plan stdout requirements
# ---------------------------------------------------------------------------


def test_plan_toy_default_demand_all_lines(tmp_path: Path):
    """Test plan on examples/toy/matrix.json with examples/toy/demand.json."""
    runner = CliRunner()
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(TOY_DIR / "demand.json"),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")
    lines = stdout.splitlines()

    # ASCII only
    assert res.stdout.isascii()

    # Scope explanations printed once
    assert (
        f'scope "{SCOPE_LABELS["scenario_set"]}": pools runs across your scenario set'
        in stdout
    )
    assert (
        f'scope "{SCOPE_LABELS["population"]}": treats each scenario as one unit to generalize to tasks like these'
        in stdout
    )
    assert (
        "more seeds improve only 'on your scenario set'; only more scenarios improve 'on tasks like these'"
        in stdout
    )
    assert stdout.count("scope \"on your scenario set\"") == 1
    assert stdout.count("scope \"on tasks like these\"") == 1

    # Correctness rate need lines
    assert (
        "rate need: correctness (limit 0.15, alpha 0.05, deciding scope: on your scenario set)"
        in stdout
    )
    race_line, race_verdict = _line_and_next(lines, "race set (56 runs)")
    assert race_line == (
        "race set (56 runs): zero-failure need 19; best possible 0.0521 (weighted 0.0781); "
        "80% power: about 318 at 2/3 limit, about 59 at 1/3 limit"
    )
    assert race_verdict == "can be certified at this size"

    held_line, held_verdict = _line_and_next(lines, "held-out set (36 runs)")
    assert held_line == (
        "held-out set (36 runs): zero-failure need 19; best possible 0.0798 (weighted 0.1250); "
        "80% power: about 318 at 2/3 limit, about 59 at 1/3 limit"
    )
    assert held_verdict == "can be certified at this size"


def test_plan_says_decidable_when_both_sets_certify_but_the_power_size_is_larger():
    """Both sets certify at this size: the 80%-power gap must not say "not enough tests"."""
    res = CliRunner().invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(TOY_DIR / "demand.json"),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")

    assert stdout.count("can be certified at this size") == 2
    assert "not enough tests to decide" not in stdout
    # demand.json: correctness limit 0.15, alpha 0.05 -> 318 runs -> 159 tests, 28 race
    needed = -(-size_for_power(0.15, (2 / 3) * 0.15, 0.05) // 2)
    assert (
        "decidable, but only a clearly better option will pass: "
        f"about {needed} tests give an 80% chance when it is close"
    ) in stdout


def test_plan_still_says_not_enough_tests_when_a_set_cannot_be_certified():
    """A set that cannot be certified keeps the strong line and no soft one."""
    res = CliRunner().invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(TOY_DIR / "demand-safety.json"),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")

    assert "cannot be certified at this size" in stdout
    assert "not enough tests to decide: violation_rate at most 0.001" in stdout
    assert "not enough tests to decide: correctness at least 0.85" in stdout
    assert "decidable, but only a clearly better option will pass" not in stdout


def test_plan_toy_demand_safety_verdict_per_set(tmp_path: Path):
    """Every set gets its own verdict; the verdict uses the weighted bound."""
    runner = CliRunner()
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(TOY_DIR / "demand-safety.json"),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")
    lines = stdout.splitlines()

    # Violation rate: alpha 0.05, limit 0.001 -> neither set can be certified
    assert (
        "rate need: violation_rate (limit 0.001, alpha 0.05, deciding scope: on your scenario set)"
        in stdout
    )
    vr_start = _need_index(lines, "violation_rate")
    assert _line_and_next(lines, "race set (56 runs)", vr_start)[1] == (
        "cannot be certified at this size: best possible 0.0781 (weighted), limit 0.001"
    )
    assert _line_and_next(lines, "held-out set (36 runs)", vr_start)[1] == (
        "cannot be certified at this size: best possible 0.1250 (weighted), limit 0.001"
    )

    # Correctness: alpha = 0.05 / 2 = 0.025; weighted held-out bound 0.1524 > 0.15
    assert (
        "rate need: correctness (limit 0.15, alpha 0.025, deciding scope: on your scenario set)"
        in stdout
    )
    corr_start = _need_index(lines, "correctness")
    race_line, race_verdict = _line_and_next(lines, "race set (56 runs)", corr_start)
    assert race_line == (
        "race set (56 runs): zero-failure need 23; best possible 0.0638 (weighted 0.0956); "
        "80% power: about 388 at 2/3 limit, about 78 at 1/3 limit"
    )
    assert race_verdict == "can be certified at this size"
    held_line, held_verdict = _line_and_next(lines, "held-out set (36 runs)", corr_start)
    assert held_line == (
        "held-out set (36 runs): zero-failure need 23; best possible 0.0974 (weighted 0.1524); "
        "80% power: about 388 at 2/3 limit, about 78 at 1/3 limit"
    )
    assert held_verdict == (
        "cannot be certified at this size: best possible 0.1524 (weighted), limit 0.15"
    )
    assert stdout.count("cannot be certified at this size") == 3


def test_plan_two_runs_byte_identical():
    """Verify that plan output is deterministic and byte-identical across runs."""
    runner = CliRunner()

    for demand_file in ["demand.json", "demand-safety.json"]:
        res1 = runner.invoke(
            app,
            ["plan", str(TOY_DIR / "matrix.json"), "--demand", str(TOY_DIR / demand_file)],
        )
        res2 = runner.invoke(
            app,
            ["plan", str(TOY_DIR / "matrix.json"), "--demand", str(TOY_DIR / demand_file)],
        )
        assert res1.exit_code == 0
        assert res2.exit_code == 0
        assert res1.stdout == res2.stdout


def test_plan_json_numbers_equal_printed_numbers(tmp_path: Path):
    """Verify that --json numbers equal the printed numbers."""
    runner = CliRunner()
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(TOY_DIR / "demand-safety.json"),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")
    lines = stdout.splitlines()

    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert "rate_needs" in data
    rate_needs = data["rate_needs"]
    assert len(rate_needs) == 2

    for rn in rate_needs:
        assert rn["alpha"] == pytest.approx(0.05 if rn["metric"] == "violation_rate" else 0.025)
        assert (
            f"rate need: {rn['metric']} (limit {rn['limit']:g}, alpha {rn['alpha']:g}, "
            f"deciding scope: {rn['scope_label']})"
        ) in stdout
        need_start = _need_index(lines, rn["metric"])
        for name, key in (("race set", "race"), ("held-out set", "held_out")):
            line, verdict = _line_and_next(lines, name, need_start)
            assert line == _set_line(
                rn[key],
                rn["unit"],
                rn["zero_failure_n"],
                rn["power_80_two_thirds"],
                rn["power_80_one_third"],
                name,
            )
            if rn[key]["can_certify"]:
                assert verdict == "can be certified at this size"
            else:
                assert verdict.startswith(
                    "cannot be certified at this size: best possible "
                    f"{rn[key]['best_possible_weighted']:.4f}"
                )


def test_plan_execution_time_under_three_seconds(tmp_path: Path):
    """Contract: plan < 3 s on the toy."""
    runner = CliRunner()
    json_path = tmp_path / "plan.json"

    start = time.perf_counter()
    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(TOY_DIR / "demand-safety.json"),
            "--json",
            str(json_path),
        ],
    )
    elapsed = time.perf_counter() - start

    assert res.exit_code == 0
    assert elapsed < 3.0, f"plan took {elapsed:.3f} s (must be < 3.0 s)"


# ---------------------------------------------------------------------------
# Scope switching: population vs scenario_set
# ---------------------------------------------------------------------------


def test_plan_population_scope():
    """Population scope sizes in scenarios instead of runs."""
    matrix_obj, scenarios, _, space_plan, race, held_out = _load(
        TOY_DIR / "matrix.json", TOY_DIR / "demand.json"
    )
    demand = SimpleNamespace(must=[_PopulationMust(metric="correctness", min=0.85)])

    data = _build_rate_needs_data(demand, scenarios, race, held_out)
    assert len(data) == 1
    rn = data[0]
    assert rn["scope"] == "population"
    assert rn["scope_label"] == SCOPE_LABELS["population"]
    assert rn["unit"] == "scenarios"
    assert rn["race"]["n"] == 28
    assert rn["held_out"]["n"] == 12

    lines = _plan_lines(matrix_obj, space_plan, scenarios, race, held_out, demand)
    output = "\n".join(lines)
    assert (
        "rate need: correctness (limit 0.15, alpha 0.05, deciding scope: on tasks like these)"
        in output
    )
    assert "race set (28 scenarios)" in output
    assert "held-out set (12 scenarios)" in output


def test_plan_equal_weights_no_weighted_factor_in_output(tmp_path: Path):
    """When scenario weights are equal, factor_up is 1.0 and no '(weighted ...)' is printed."""
    runner = CliRunner()

    # Create 10 scenarios with equal weight (1)
    scenarios_path = _write_json(
        tmp_path / "scenarios.json",
        [{"id": f"sc-{i:02d}", "weight": 1} for i in range(10)],
    )
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["fault-matrix-toy-agent"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.90}],
        },
    )
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(matrix_path),
            "--demand",
            str(demand_path),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")

    # No "(weighted" should appear
    assert "(weighted" not in stdout

    data = json.loads(json_path.read_text(encoding="utf-8"))
    rn = data["rate_needs"][0]
    assert rn["race"]["factor_up"] == 1.0
    assert rn["held_out"]["factor_up"] == 1.0
    assert rn["race"]["best_possible_weighted"] == rn["race"]["best_possible"]
    assert rn["held_out"]["best_possible_weighted"] == rn["held_out"]["best_possible"]


def test_plan_latency_p95_rate_need(tmp_path: Path):
    """Test D3: latency_p95_s max is recognized as a rate need (limit 0.05)."""
    runner = CliRunner()
    demand_path = _write_json(
        tmp_path / "demand_p95.json",
        {
            "volume_per_month": 50000,
            "must": [{"metric": "latency_p95_s", "max": 0.50}],
        },
    )
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(demand_path),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")

    # limit is 0.05, alpha is 0.05; the cap itself is 0.50 s (FIX5: seconds, not a rate)
    assert (
        "rate need: latency_p95_s at most 0.5 s (95th percentile) "
        "(limit 0.05, alpha 0.05, deciding scope: on your scenario set)" in stdout
    )
    assert "not enough tests to decide: latency_p95_s failure rate at most 0.05 (latency above 0.5 s)" in stdout
    # limit 0.05 sizing: zero_failure_n 59, power 900 at 2/3, 181 at 1/3
    assert "zero-failure need 59" in stdout
    assert "about 900 at 2/3 limit, about 181 at 1/3 limit" in stdout

    data = json.loads(json_path.read_text(encoding="utf-8"))
    rn = data["rate_needs"][0]
    assert rn["metric"] == "latency_p95_s"
    assert rn["limit"] == 0.05
    assert rn["zero_failure_n"] == 59


def test_plan_power_sizes_show_the_cap_label(tmp_path: Path):
    """G1: when no practical size reaches 80% power, plan prints the label, not 'None'."""
    runner = CliRunner()
    demand_path = _write_json(
        tmp_path / "demand_tiny.json",
        {
            "volume_per_month": 50000,
            "must": [{"metric": "violation_rate", "max": 0.0001, "confidence": 0.95}],
        },
    )
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(demand_path),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")

    assert "80% power: cannot tell at a practical size (over 100000) at 2/3 limit" in stdout
    assert "about None" not in stdout


def test_plan_demand_without_rate_needs(tmp_path: Path):
    """Test plan with fact musts only; rate_needs should be empty and scopes not printed."""
    runner = CliRunner()
    demand_path = _write_json(
        tmp_path / "demand_fact_only.json",
        {
            "volume_per_month": 50000,
            "must": [{"fact": "residency", "in": ["onprem", "eu"]}],
        },
    )
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(demand_path),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")

    # Scope explanations should not be printed when there are no rate needs
    assert 'scope "on your scenario set"' not in stdout
    assert "rate need:" not in stdout

    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["rate_needs"] == []


# ---------------------------------------------------------------------------
# G2 / G3 quality gate fixes
# ---------------------------------------------------------------------------


def test_plan_rate_need_limit_zero_cannot_be_certified(tmp_path: Path):
    """G2: limit 0 (correctness min 1.0) does not crash; prints cannot be certified; json has null sizes."""
    runner = CliRunner()
    demand_path = _write_json(
        tmp_path / "demand_min_1.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 1.0}],
        },
    )
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(demand_path),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0, f"plan failed with min 1.0:\n{res.stdout}\n{res.stderr}"
    stdout = res.stdout.replace("\r\n", "\n")

    assert (
        "rate need: correctness (limit 0, alpha 0.05, deciding scope: on your scenario set)"
        in stdout
    )
    assert (
        "cannot be certified by testing: limit 0 (no bound from a finite sample reaches 0)"
        in stdout
    )

    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert len(data["rate_needs"]) == 1
    rn = data["rate_needs"][0]
    assert rn["metric"] == "correctness"
    assert rn["limit"] == 0.0
    assert rn["zero_failure_n"] is None
    assert rn["power_80_two_thirds"] is None
    assert rn["power_80_one_third"] is None
    assert (
        rn["note"]
        == "cannot be certified by testing: limit 0 (no bound from a finite sample reaches 0)"
    )


def test_plan_rate_need_limit_one_always_met(tmp_path: Path):
    """G2: limit 1 (correctness min 0.0) does not crash; prints always met; json has null sizes."""
    runner = CliRunner()
    demand_path = _write_json(
        tmp_path / "demand_min_0.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.0}],
        },
    )
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(demand_path),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0, f"plan failed with min 0.0:\n{res.stdout}\n{res.stderr}"
    stdout = res.stdout.replace("\r\n", "\n")

    assert (
        "rate need: correctness (limit 1, alpha 0.05, deciding scope: on your scenario set)"
        in stdout
    )
    assert "always met (limit 1)" in stdout

    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert len(data["rate_needs"]) == 1
    rn = data["rate_needs"][0]
    assert rn["metric"] == "correctness"
    assert rn["limit"] == 1.0
    assert rn["zero_failure_n"] is None
    assert rn["power_80_two_thirds"] is None
    assert rn["power_80_one_third"] is None
    assert rn["note"] == "always met (limit 1)"


def test_plan_correctness_with_min_and_max_not_rate_need(tmp_path: Path):
    """G3: correctness must with both min and max is not a rate need (keeps M2 path)."""
    runner = CliRunner()
    demand_path = _write_json(
        tmp_path / "demand_corr_range.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.85, "max": 0.99}],
        },
    )
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(demand_path),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")

    assert "rate need: correctness" not in stdout
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["rate_needs"] == []


def test_plan_latency_p95_with_min_and_max_not_rate_need(tmp_path: Path):
    """G3: latency_p95_s with both min and max is not a rate need (keeps M2 path)."""
    runner = CliRunner()
    demand_path = _write_json(
        tmp_path / "demand_p95_range.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "latency_p95_s", "min": 0.1, "max": 0.5}],
        },
    )
    json_path = tmp_path / "plan.json"

    res = runner.invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(demand_path),
            "--json",
            str(json_path),
        ],
    )
    assert res.exit_code == 0
    stdout = res.stdout.replace("\r\n", "\n")

    assert "rate need: latency_p95_s" not in stdout
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["rate_needs"] == []
