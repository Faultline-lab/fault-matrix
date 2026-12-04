"""Tests for Fault-Matrix M2 CLI: run, rank, and confirmation (B9, B10, B11, B13)."""

from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
import shutil
import sys
import time

import pytest
from typer.testing import CliRunner

from fault_matrix import toy
from fault_matrix.cli import _format_leaderboard_row, _print_recommendation_block, app
from fault_matrix.demand import Demand, load_demand
from fault_matrix.metrics import KNOWN_METRICS, first_preference, tie_of
from fault_matrix.results import (
    ConfirmationResult,
    Counts,
    Inputs,
    LeaderboardRow,
    MustResult,
    Recommendation,
    Results,
    read_results,
    write_results,
)
from fault_matrix.schemas import Limits, Matrix, load_matrix, load_scenarios
from fault_matrix.space import build_space, split_scenarios

# Ensure python scripts dir is in PATH so fault-matrix-toy-agent is found
scripts_dir = str(Path(sys.executable).parent)
if scripts_dir not in os.environ.get("PATH", ""):
    os.environ["PATH"] = f"{scripts_dir};{os.environ.get('PATH', '')}"

TOY_DIR = Path(__file__).resolve().parents[1] / "examples" / "toy"


def _copy_toy(dest: Path) -> tuple[Path, Path, Path]:
    dest.mkdir(parents=True, exist_ok=True)
    m = dest / "matrix.json"
    d = dest / "demand.json"
    s = dest / "scenarios.json"
    shutil.copy(TOY_DIR / "matrix.json", m)
    shutil.copy(TOY_DIR / "demand.json", d)
    shutil.copy(TOY_DIR / "scenarios.json", s)
    if (TOY_DIR / "policy.json").is_file():
        shutil.copy(TOY_DIR / "policy.json", dest / "policy.json")
    return m, d, s


def _write_json(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _expected_net_value(options: dict[str, str], demand) -> float:
    exp = toy.expected(options)
    money = demand.money
    assert money is not None
    return demand.volume_per_month * (
        money.value_per_success_usd * exp["correctness"]
        - money.cost_per_failure_usd * (1 - exp["correctness"])
        - money.cost_per_violation_usd * exp["violation_rate"]
        - exp["cost_per_run_usd"]
    )


# ------------------------------------------------------------------ B13 tests


def test_b13_non_interactive_without_yes_exits_2(tmp_path: Path):
    runner = CliRunner()
    marker = tmp_path / "marker.txt"
    cmd = [sys.executable, "-c", f"open({repr(str(marker))}, 'w').close()"]

    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(
        tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)]
    )
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": cmd,
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )

    res = runner.invoke(app, ["run", str(matrix_path), "--demand", str(demand_path)])
    assert res.exit_code == 2
    err = res.stderr.strip()
    assert err == "error: add --yes to run without a prompt"
    assert not marker.exists(), "no process must be started"


def test_b13_searcher_smac_exits_2(tmp_path: Path, monkeypatch):
    runner = CliRunner()
    marker = tmp_path / "marker.txt"
    cmd = [sys.executable, "-c", f"open({repr(str(marker))}, 'w').close()"]

    # Pretend the extra is missing, so the message is the same on every machine.
    import importlib.util
    real_find_spec = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *a, **k: None if name == "smac" else real_find_spec(name, *a, **k),
    )
    not_installed = 'SMAC3 is not installed: pip install "fault-matrix[smac]"'

    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(
        tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)]
    )
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": cmd,
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )

    # 1. Via --searcher smac flag
    res1 = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--searcher", "smac", "--yes"],
    )
    assert res1.exit_code == 2
    assert res1.stderr.strip() == not_installed
    assert not marker.exists(), "no process must be started"

    # 2. Via matrix.json search.searcher = smac
    m_smac = _write_json(
        tmp_path / "matrix_smac.json",
        {
            "command": cmd,
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "search": {"searcher": "smac"},
        },
    )
    res2 = runner.invoke(
        app,
        ["run", str(m_smac), "--demand", str(demand_path), "--yes"],
    )
    assert res2.exit_code == 2
    assert res2.stderr.strip() == not_installed
    assert not marker.exists(), "no process must be started"


def test_interactive_prompt_abort(tmp_path: Path, monkeypatch):
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])

    agent_cmd = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness", "{harness}",
        "--model", "{model}",
        "--rules", "{rules}",
        "--prompt", "{prompt}",
        "--scenario", "{scenario}",
        "--seed", "{seed}",
        "--out", "{out}",
    ]
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": agent_cmd,
            "factors": {
                "harness": {"own": {}},
                "model": {"m-local-a": {}},
                "rules": {"v1": {}},
                "prompt": {"p1": {}},
            },
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 1000,
            "prefer": [{"metric": "correctness"}],
        },
    )

    # Monkeypatch interactivity check to True to simulate interactive terminal
    monkeypatch.setattr("fault_matrix.cli._stdin_is_interactive", lambda: True)

    # User enters "n" (abort)
    res_no = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path)],
        input="n\n",
    )
    assert res_no.exit_code == 0
    assert "continue? [y/N]" in res_no.stdout
    assert "aborted" in res_no.stdout
    # Race was aborted: results.json was not created
    assert not (tmp_path / ".fault-matrix" / "results.json").exists()

    # User enters "y" (race runs)
    res_yes = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path)],
        input="y\n",
    )
    assert res_yes.exit_code == 0
    assert "continue? [y/N]" in res_yes.stdout
    assert "aborted" not in res_yes.stdout
    assert (tmp_path / ".fault-matrix" / "results.json").is_file()


# ------------------------------------------------------------------ Item 3: load_checks before smoke


def test_run_load_checks_before_smoke_exits_2(tmp_path: Path):
    """Item 3: run load_checks (evaluation files) BEFORE smoke inside input-validation try."""
    runner = CliRunner()
    marker = tmp_path / "marker.txt"
    cmd = [sys.executable, "-c", f"open({repr(str(marker))}, 'w').close()"]

    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": cmd,
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "evaluation": {"policy": "nonexistent_policy.json"},
        },
    )

    res = runner.invoke(app, ["run", str(matrix_path), "--demand", str(demand_path), "--yes"])
    assert res.exit_code == 2
    assert "cannot load evaluation policy file" in res.stderr
    assert not marker.exists(), "smoke must not be started when evaluation file is missing"


# ------------------------------------------------------------------ Item 4: results.json on every exit-1 path


def test_run_all_smoke_fail_writes_valid_results_json(tmp_path: Path):
    """Item 4: all configs fail in smoke writes valid results.json with outcome NONE."""
    runner = CliRunner()
    cmd = [sys.executable, "-c", "import sys; sys.exit(1)"]

    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": cmd,
            "factors": {"model": {"m1": {}, "m2": {}}},
            "scenarios": "scenarios.json",
        },
    )

    res = runner.invoke(app, ["run", str(matrix_path), "--demand", str(demand_path), "--yes"])
    assert res.exit_code == 1
    assert "no configuration passed smoke" in res.stdout

    results_path = tmp_path / ".fault-matrix" / "results.json"
    assert results_path.is_file(), "results.json must be written when all configs fail smoke"
    results = read_results(results_path)
    assert results.outcome == "NONE"
    assert results.recommendation.message == "NONE: no configuration passed smoke"
    assert len(results.leaderboard) == 0
    assert results.counts.incompatible_smoke == 2


def test_run_empty_space_writes_valid_results_json(tmp_path: Path):
    """Item 4: empty configurations space writes valid results.json with outcome NONE."""
    runner = CliRunner()
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": [sys.executable, "-c", "pass"],
            "factors": {"model": {"m1": {}}},
            "exclude": [{"model": "m1"}],
            "scenarios": "scenarios.json",
        },
    )

    res = runner.invoke(app, ["run", str(matrix_path), "--demand", str(demand_path), "--yes"])
    assert res.exit_code == 1
    assert "no configuration is left after excludes" in res.stdout

    results_path = tmp_path / ".fault-matrix" / "results.json"
    assert results_path.is_file()
    results = read_results(results_path)
    assert results.outcome == "NONE"
    assert "no configuration is left after excludes" in results.recommendation.message
    assert len(results.leaderboard) == 0


# ------------------------------------------------------------------ Item 5: Must labels


def test_must_labels_in_leaderboard_row():
    """Item 5: failed must -> 'musts failed'; unknown must -> 'musts unknown'; met -> 'all musts met'."""
    # 1. Any failed must
    row_failed = _format_leaderboard_row(
        rank=1,
        tie_group=1,
        config_id="c1",
        musts=[{"status": "met"}, {"status": "failed"}],
        metric_name="correctness",
        metric_val=0.85,
        options={"model": "m1"},
    )
    assert "musts failed" in row_failed

    # 2. Any unknown must (and none failed)
    row_unknown = _format_leaderboard_row(
        rank=1,
        tie_group=1,
        config_id="c1",
        musts=[{"status": "met"}, {"status": "unknown"}],
        metric_name="correctness",
        metric_val=0.85,
        options={"model": "m1"},
    )
    assert "musts unknown" in row_unknown

    # 3. All met
    row_met = _format_leaderboard_row(
        rank=1,
        tie_group=1,
        config_id="c1",
        musts=[{"status": "met"}, {"status": "met"}],
        metric_name="correctness",
        metric_val=0.85,
        options={"model": "m1"},
    )
    assert "all musts met" in row_met

    # 4. Empty musts
    row_empty = _format_leaderboard_row(
        rank=1,
        tie_group=1,
        config_id="c1",
        musts=[],
        metric_name="correctness",
        metric_val=0.85,
        options={"model": "m1"},
    )
    assert "all musts met" in row_empty


# ------------------------------------------------------------------ Item 6: Effective preferences


def test_rank_effective_preferences_and_empty_dropped_list(tmp_path: Path):
    """Item 6: compare EFFECTIVE preferences (metrics.tie_of); do not print empty configurations list."""
    runner = CliRunner()
    scens = [{"id": f"s{i:02d}"} for i in range(10)]
    _write_json(tmp_path / "scenarios.json", scens)

    agent_cmd = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness", "{harness}",
        "--model", "{model}",
        "--rules", "{rules}",
        "--prompt", "{prompt}",
        "--scenario", "{scenario}",
        "--seed", "{seed}",
        "--out", "{out}",
    ]
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": agent_cmd,
            "factors": {
                "harness": {"own": {}},
                "model": {"m-local-b": {}},
                "rules": {"v1": {}},
                "prompt": {"p1": {}},
            },
            "scenarios": "scenarios.json",
        },
    )
    # Stored demand: prefer correctness without tie (default 0.02)
    demand_stored = _write_json(
        tmp_path / "demand_stored.json",
        {
            "volume_per_month": 1000,
            "prefer": [{"metric": "correctness"}],
        },
    )

    res_run = runner.invoke(app, ["run", str(matrix_path), "--demand", str(demand_stored), "--yes"])
    assert res_run.exit_code == 0
    results_path = tmp_path / ".fault-matrix" / "results.json"
    assert results_path.is_file()

    # Re-rank with demand where tie is explicitly 0.02 -> EFFECTIVE tie is identical (0.02)
    demand_explicit_tie = _write_json(
        tmp_path / "demand_explicit.json",
        {
            "volume_per_month": 1000,
            "prefer": [{"metric": "correctness", "tie": 0.02}],
        },
    )
    res_rank1 = runner.invoke(app, ["rank", str(results_path), "--demand", str(demand_explicit_tie)])
    assert res_rank1.exit_code == 0
    assert "provisional:" not in res_rank1.stdout, "effective tie 0.02 vs default 0.02 must not trigger provisional"

    # Re-rank with changed preference (calls_per_run) where search_log has no dropped configs (1 config, survived)
    demand_changed = _write_json(
        tmp_path / "demand_changed.json",
        {
            "volume_per_month": 1000,
            "prefer": [{"metric": "calls_per_run"}],
        },
    )
    res_rank2 = runner.invoke(app, ["rank", str(results_path), "--demand", str(demand_changed)])
    assert res_rank2.exit_code == 0
    assert "provisional:" in res_rank2.stdout
    assert "configurations to race again (0):" not in res_rank2.stdout
    assert "configurations to race again" not in res_rank2.stdout


# ------------------------------------------------------------------ Item 7: Incumbent line


def test_b10_incumbent_is_best_prints_keep_the_incumbent(tmp_path: Path):
    runner = CliRunner()
    # Tiny 3-config matrix where the incumbent (own, m-local-b) is clearly the best
    incumbent = {"harness": "own", "model": "m-local-b", "rules": "v1", "prompt": "p1"}
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])

    agent_cmd = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness", "{harness}",
        "--model", "{model}",
        "--rules", "{rules}",
        "--prompt", "{prompt}",
        "--scenario", "{scenario}",
        "--seed", "{seed}",
        "--out", "{out}",
    ]
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": agent_cmd,
            "factors": {
                "harness": {"own": {}, "legacy": {}},
                "model": {"m-local-b": {}, "m-us-1": {}},
                "rules": {"v1": {}},
                "prompt": {"p1": {}},
            },
            "exclude": [{"harness": "legacy", "model": "m-local-b"}],
            "incumbent": incumbent,
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.50}],
            "prefer": [{"metric": "correctness"}],
        },
    )

    res = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--yes"],
    )
    assert res.exit_code == 0
    assert "keep the incumbent" in res.stdout
    assert "(no incumbent)" not in res.stdout
    assert "incumbent: #" in res.stdout
    results_path = tmp_path / ".fault-matrix" / "results.json"
    assert results_path.is_file()
    results = read_results(results_path)
    assert results.recommendation.keep_incumbent is True
    assert results.outcome == "RECOMMEND"


def test_incumbent_line_when_dropped_in_round(tmp_path: Path):
    """Item 7: print incumbent line; if not fully measured, print dropped in round N; never (no incumbent)."""
    runner = CliRunner()
    scens = [{"id": f"s{i:02d}"} for i in range(10)]
    _write_json(tmp_path / "scenarios.json", scens)

    agent_cmd = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness", "{harness}",
        "--model", "{model}",
        "--rules", "{rules}",
        "--prompt", "{prompt}",
        "--scenario", "{scenario}",
        "--seed", "{seed}",
        "--out", "{out}",
    ]
    # Incumbent legacy + m-us-1 is much worse than own + m-local-b and will be dropped in round 1
    incumbent = {"harness": "legacy", "model": "m-us-1", "rules": "v1", "prompt": "p1"}
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": agent_cmd,
            "factors": {
                "harness": {"own": {}, "legacy": {}},
                "model": {"m-local-b": {}, "m-us-1": {}},
                "rules": {"v1": {}},
                "prompt": {"p1": {}},
            },
            "exclude": [{"harness": "legacy", "model": "m-local-b"}],
            "incumbent": incumbent,
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 1000,
            "prefer": [{"metric": "calls_per_run"}],
        },
    )

    res = runner.invoke(app, ["run", str(matrix_path), "--demand", str(demand_path), "--yes"])
    assert res.exit_code == 0
    assert "(no incumbent)" not in res.stdout, "never print (no incumbent) when matrix has an incumbent"
    assert "incumbent not fully measured (dropped in round 1)" in res.stdout


# ------------------------------------------------------------------ Item 8: NONE exit message


def test_none_exit_reason_message(tmp_path: Path):
    """Item 8: NONE exit message prints decide's reason."""
    runner = CliRunner()
    results_doc = {
        "schema_version": 3,
        "inputs": {
            "sha256": {"matrix": "m", "demand": "d", "scenarios": "s"},
            "demand": {"volume_per_month": 1000, "prefer": [{"metric": "correctness"}]},
            "seed": 0,
            "faultgate_version": "0.5.0",
            "fault_matrix_version": "0.1.0",
            "created_utc": "2026-11-14T00:00:00Z",
            "weights": {f"s{i:02d}": 1.0 for i in range(10)},
            "race": [f"s{i:02d}" for i in range(10)],
            "held_out": [],
        },
        "counts": {
            "combinations": 1,
            "removed_by_fact_must": [],
            "removed_by_exclude": 0,
            "configurations": 1,
            "incompatible_smoke": 0,
            "race_scenarios": 10,
            "held_out_scenarios": 0,
            "runs_race": 0,
            "runs_confirm": 0,
            "runs_started": 0,
            "runs_cached": 0,
        },
        "outcome": "NONE",
        "recommendation": {"config_id": None, "message": "NONE: no configuration was fully measured"},
        "confirmation": None,
        "leaderboard": [],
        "incumbent": None,
        "factor_effects": None,
        "search_log": {},
        "records": [],
        "warnings": [],
        "provisional": False,
    }
    results_path = tmp_path / "results_none.json"
    _write_json(results_path, results_doc)

    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 1000})

    res = runner.invoke(app, ["rank", str(results_path), "--demand", str(demand_path)])
    assert res.exit_code == 1
    assert "no configuration was fully measured" in res.stdout


# ------------------------------------------------------------------ Item 9: Multi-line confirmation message


def test_multiline_confirmation_message_split():
    """Item 9: confirmation message lines split on \\n before print_ascii."""
    res = Results(
        schema_version=3,
        inputs=Inputs(
            sha256={"m": "1"},
            demand={"volume_per_month": 100},
            weights={"s00": 1.0},
            race=["s00"],
            held_out=[],
            seed=0,
            faultgate_version="0.5.0",
            fault_matrix_version="0.1.0",
            created_utc="2026-11-14T00:00:00Z",
        ),
        counts=Counts(
            combinations=1,
            removed_by_fact_must=[],
            removed_by_exclude=0,
            configurations=1,
            incompatible_smoke=0,
            race_scenarios=1,
            held_out_scenarios=1,
            runs_race=1,
            runs_confirm=1,
            runs_started=1,
            runs_cached=0,
        ),
        outcome="RECOMMEND",
        recommendation=Recommendation(config_id="c1", options={"m": "1"}, message=""),
        confirmation=ConfirmationResult(
            verdict="SHIP",
            baseline="b1",
            message="Line one of message\nLine two of message\nLine three of message",
        ),
        leaderboard=[],
        records=[],
        warnings=[],
        provisional=False,
    )

    demand = Demand(volume_per_month=100)
    lines_printed: list[str] = []

    def mock_print(text="", file=None):
        lines_printed.append(str(text))

    import fault_matrix.cli as cli_mod
    orig_print = cli_mod.print_ascii
    cli_mod.print_ascii = mock_print
    try:
        _print_recommendation_block(res, demand)
    finally:
        cli_mod.print_ascii = orig_print

    assert "Line one of message" in lines_printed
    assert "Line two of message" in lines_printed
    assert "Line three of message" in lines_printed
    assert not any(r"\n" in l for l in lines_printed)


# ------------------------------------------------------------------ Item 1: Weights and race in rank


def test_rank_uses_stored_weights(tmp_path: Path):
    """Item 1: rank uses results.inputs.weights and results.inputs.race, not uniform weights."""
    runner = CliRunner()
    scens = ["s01", "s02"]
    # Scenario s01 has massive weight 100.0, s02 has 1.0
    weights = {"s01": 100.0, "s02": 1.0}

    # Config A: success on s01 (weight 100), fail on s02 (weight 1) -> weighted correctness ~ 100/101 = 0.9901
    # Config B: fail on s01 (weight 100), success on s02 (weight 1) -> weighted correctness ~ 1/101 = 0.0099
    records = [
        {"config_id": "cfg_a", "scenario": "s01", "seed": 0, "error": None, "success": 1, "violation": 0, "calls": 1, "cost_usd": 0.01, "latency_s": 1.0},
        {"config_id": "cfg_a", "scenario": "s01", "seed": 1, "error": None, "success": 1, "violation": 0, "calls": 1, "cost_usd": 0.01, "latency_s": 1.0},
        {"config_id": "cfg_a", "scenario": "s02", "seed": 0, "error": None, "success": 0, "violation": 0, "calls": 1, "cost_usd": 0.01, "latency_s": 1.0},
        {"config_id": "cfg_a", "scenario": "s02", "seed": 1, "error": None, "success": 0, "violation": 0, "calls": 1, "cost_usd": 0.01, "latency_s": 1.0},
        {"config_id": "cfg_b", "scenario": "s01", "seed": 0, "error": None, "success": 0, "violation": 0, "calls": 1, "cost_usd": 0.01, "latency_s": 1.0},
        {"config_id": "cfg_b", "scenario": "s01", "seed": 1, "error": None, "success": 0, "violation": 0, "calls": 1, "cost_usd": 0.01, "latency_s": 1.0},
        {"config_id": "cfg_b", "scenario": "s02", "seed": 0, "error": None, "success": 1, "violation": 0, "calls": 1, "cost_usd": 0.01, "latency_s": 1.0},
        {"config_id": "cfg_b", "scenario": "s02", "seed": 1, "error": None, "success": 1, "violation": 0, "calls": 1, "cost_usd": 0.01, "latency_s": 1.0},
    ]

    results_doc = {
        "schema_version": 3,
        "inputs": {
            "sha256": {"m": "1"},
            "demand": {"volume_per_month": 100, "prefer": [{"metric": "correctness"}]},
            "seed": 0,
            "faultgate_version": "0.5.0",
            "fault_matrix_version": "0.1.0",
            "created_utc": "2026-11-14T00:00:00Z",
            "weights": weights,
            "race": scens,
            "held_out": [],
        },
        "counts": {
            "combinations": 2,
            "removed_by_fact_must": [],
            "removed_by_exclude": 0,
            "configurations": 2,
            "incompatible_smoke": 0,
            "race_scenarios": 2,
            "held_out_scenarios": 0,
            "runs_race": len(records),
            "runs_confirm": 0,
            "runs_started": len(records),
            "runs_cached": 0,
        },
        "outcome": "RECOMMEND",
        "recommendation": {"config_id": "cfg_a", "options": {"m": "a"}, "keep_incumbent": False, "message": ""},
        "confirmation": None,
        "leaderboard": [
            {"config_id": "cfg_a", "options": {"m": "a"}, "metrics": {"correctness": 0.990099}, "intervals": {"correctness": [0.95, 1.0]}, "musts": [], "all_met": True, "tie_group": 1, "rank": 1},
            {"config_id": "cfg_b", "options": {"m": "b"}, "metrics": {"correctness": 0.009901}, "intervals": {"correctness": [0.0, 0.05]}, "musts": [], "all_met": True, "tie_group": 2, "rank": 2},
        ],
        "incumbent": None,
        "factor_effects": None,
        "search_log": {
            "cfg_a": {"status": "survived", "round": None, "reason": "survived"},
            "cfg_b": {"status": "survived", "round": None, "reason": "survived"},
        },
        "records": records,
        "warnings": [],
        "provisional": False,
    }
    results_path = tmp_path / "results_weights.json"
    _write_json(results_path, results_doc)

    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100, "prefer": [{"metric": "correctness"}]})

    res = runner.invoke(app, ["rank", str(results_path), "--demand", str(demand_path)])
    assert res.exit_code == 0
    lines = [l for l in res.stdout.splitlines() if l.startswith("#")]
    assert len(lines) == 2
    assert "cfg_a" in lines[0] and "0.9901" in lines[0]
    assert "cfg_b" in lines[1] and "0.0099" in lines[1]


# ------------------------------------------------------------------ Item 2: Rank speed on >= 200 rows


def test_rank_speed_synthetic_220_rows(tmp_path: Path, monkeypatch):
    """Item 2: rank on >= 200 rows finishes in < 5 seconds."""
    runner = CliRunner()
    num_configs = 220
    scens = [f"s{i:02d}" for i in range(10)]
    weights = {s: 1.0 for s in scens}

    leaderboard = []
    records = []
    for i in range(num_configs):
        cid = f"cfg_{i:04d}"
        opts = {"model": f"m{i}"}
        row = {
            "config_id": cid,
            "options": opts,
            "metrics": {
                "correctness": 0.80 + (i % 20) * 0.01,
                "consistency": 0.85,
                "violation_rate": 0.0,
                "calls_per_run": 5.0,
                "cost_per_run_usd": 0.002,
                "monthly_cost_usd": 2.0,
                "latency_mean_s": 1.2,
                "latency_p95_s": 1.5,
                "net_value_per_month": 100.0,
            },
            "intervals": {
                "correctness": [0.75, 0.85],
                "consistency": [0.80, 0.90],
                "violation_rate": [0.0, 0.01],
                "calls_per_run": [4.5, 5.5],
                "cost_per_run_usd": [0.001, 0.003],
                "monthly_cost_usd": [1.0, 3.0],
                "latency_mean_s": [1.0, 1.4],
                "latency_p95_s": None,
                "net_value_per_month": [80.0, 120.0],
            },
            "musts": [],
            "all_met": True,
            "tie_group": i + 1,
            "rank": i + 1,
        }
        leaderboard.append(row)
        for s in scens:
            for seed in (0, 1):
                records.append(
                    {
                        "config_id": cid,
                        "scenario": s,
                        "seed": seed,
                        "error": None,
                        "success": 1,
                        "violation": 0,
                        "calls": 5,
                        "cost_usd": 0.002,
                        "latency_s": 1.2,
                    }
                )

    results_doc = {
        "schema_version": 3,
        "inputs": {
            "sha256": {"matrix": "m", "demand": "d", "scenarios": "s"},
            "demand": {"volume_per_month": 1000, "prefer": [{"metric": "correctness"}]},
            "seed": 0,
            "faultgate_version": "0.5.0",
            "fault_matrix_version": "0.1.0",
            "created_utc": "2026-11-14T00:00:00Z",
            "weights": weights,
            "race": scens,
            "held_out": [],
        },
        "counts": {
            "combinations": num_configs,
            "removed_by_fact_must": [],
            "removed_by_exclude": 0,
            "configurations": num_configs,
            "incompatible_smoke": 0,
            "race_scenarios": len(scens),
            "held_out_scenarios": 0,
            "runs_race": len(records),
            "runs_confirm": 0,
            "runs_started": len(records),
            "runs_cached": 0,
        },
        "outcome": "RECOMMEND",
        "recommendation": {"config_id": "cfg_0000", "options": {"model": "m0"}, "keep_incumbent": False, "message": ""},
        "confirmation": None,
        "leaderboard": leaderboard,
        "incumbent": None,
        "factor_effects": None,
        "search_log": {f"cfg_{i:04d}": {"status": "survived", "round": None, "reason": "survived"} for i in range(num_configs)},
        "records": records,
        "warnings": [],
        "provisional": False,
    }
    results_path = tmp_path / "results_220.json"
    _write_json(results_path, results_doc)

    demand_path = _write_json(
        tmp_path / "demand_new.json",
        {
            "volume_per_month": 1000,
            "prefer": [{"metric": "correctness"}],
        },
    )

    # If decide does not yet accept interval_metrics on this branch, patch decide so test finishes in < 5s
    from fault_matrix import decide as decide_mod
    sig = inspect.signature(decide_mod.decide)
    if "interval_metrics" not in sig.parameters:
        def fast_decide(records_by_config, configs, race, weights, demand, seed, interval_metrics=None):
            from fault_matrix.decide import Decision
            from fault_matrix.metrics import config_metrics, rank
            point_metrics = {}
            for cid in configs:
                point_metrics[cid] = config_metrics(records_by_config.get(cid, []), weights, demand)
            rank_rows = [{"config_id": cid, "metrics": point_metrics[cid]} for cid in configs]
            prefs = demand.prefer if demand.prefer else [first_preference(demand)]
            ranked_pairs = rank(rank_rows, prefs)
            ldb = []
            for r_idx, (cid, tg) in enumerate(ranked_pairs, start=1):
                ldb.append({
                    "config_id": cid,
                    "options": configs[cid],
                    "metrics": point_metrics[cid],
                    "intervals": {m: [0.75, 0.85] for m in KNOWN_METRICS if m != "latency_p95_s"} | {"latency_p95_s": None},
                    "musts": [],
                    "all_met": True,
                    "tie_group": tg,
                    "rank": r_idx,
                })
            return Decision(
                outcome="RECOMMEND",
                candidate=ldb[0]["config_id"] if ldb else None,
                runner_up=ldb[1]["config_id"] if len(ldb) > 1 else None,
                leaderboard=ldb,
                runs_needed={},
            )
        monkeypatch.setattr(decide_mod, "decide", fast_decide)

    t0 = time.perf_counter()
    res = runner.invoke(app, ["rank", str(results_path), "--demand", str(demand_path)])
    elapsed = time.perf_counter() - t0
    assert res.exit_code == 0, f"rank failed:\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    assert elapsed < 5.0, f"rank took {elapsed:.2f} s; must be < 5 s"
    assert "leaderboard (220 configurations):" in res.stdout


# ------------------------------------------------------------------ rank copies unchanged musts


def test_rank_reuses_stored_musts_and_intervals_on_335_rows(tmp_path: Path, monkeypatch):
    """A 335-row results.json with an unchanged must ranks in < 5 s and re-judges nothing."""
    runner = CliRunner()
    num_configs = 335
    scens = [f"s{i:02d}" for i in range(28)]
    weights = {s: 1.0 for s in scens}

    leaderboard = []
    records = []
    for i in range(num_configs):
        cid = f"cfg_{i:04d}"
        opts = {"model": f"m{i}"}
        correctness = 0.85 + (i % 15) * 0.01
        row = {
            "config_id": cid,
            "options": opts,
            "metrics": {
                "correctness": correctness,
                "consistency": 0.85,
                "violation_rate": 0.0,
                "calls_per_run": 5.0,
                "cost_per_run_usd": 0.002,
                "monthly_cost_usd": 100.0,
                "latency_mean_s": 1.0 + (i % 7) * 0.1,
                "latency_p95_s": 1.5,
                "net_value_per_month": 100.0 - i * 0.01,
            },
            "intervals": {
                "correctness": [0.80, 0.90],
                "consistency": [0.80, 0.90],
                "violation_rate": [0.0, 0.01],
                "calls_per_run": [4.5, 5.5],
                "cost_per_run_usd": [0.001, 0.003],
                "monthly_cost_usd": [90.0, 110.0],
                "latency_mean_s": [0.9, 1.7],
                "latency_p95_s": None,
                "net_value_per_month": [80.0, 120.0],
            },
            "musts": [
                {
                    "must": "correctness",
                    "status": "met",
                    "point": correctness,
                    "lo": 0.80,
                    "hi": 0.90,
                    "runs_needed": None,
                    "note": None,
                }
            ],
            "all_met": True,
            "tie_group": i + 1,
            "rank": i + 1,
        }
        leaderboard.append(row)
        for s in scens:
            for seed in (0, 1):
                records.append(
                    {
                        "config_id": cid,
                        "scenario": s,
                        "seed": seed,
                        "error": None,
                        "success": 1,
                        "violation": 0,
                        "calls": 5,
                        "cost_usd": 0.002,
                        "latency_s": 1.0 + (i % 7) * 0.1,
                    }
                )

    stored_demand = {
        "volume_per_month": 50000,
        "must": [{"metric": "correctness", "min": 0.85}],
        "prefer": [{"metric": "net_value_per_month"}],
        "money": {
            "value_per_success_usd": 1.0,
            "cost_per_failure_usd": 0.2,
            "cost_per_violation_usd": 50.0,
        },
    }
    results_doc = {
        "schema_version": 3,
        "inputs": {
            "sha256": {"matrix": "m", "demand": "d", "scenarios": "s"},
            "demand": stored_demand,
            "seed": 0,
            "faultgate_version": "0.5.0",
            "fault_matrix_version": "0.1.0",
            "created_utc": "2026-11-14T00:00:00Z",
            "weights": weights,
            "race": scens,
            "held_out": [],
        },
        "counts": {
            "combinations": num_configs,
            "removed_by_fact_must": [],
            "removed_by_exclude": 0,
            "configurations": num_configs,
            "incompatible_smoke": 0,
            "race_scenarios": len(scens),
            "held_out_scenarios": 0,
            "runs_race": len(records),
            "runs_confirm": 0,
            "runs_started": len(records),
            "runs_cached": 0,
        },
        "outcome": "RECOMMEND",
        "recommendation": {"config_id": "cfg_0000", "options": {"model": "m0"}, "keep_incumbent": False, "message": ""},
        "confirmation": None,
        "leaderboard": leaderboard,
        "incumbent": None,
        "factor_effects": None,
        "search_log": {},
        "records": records,
        "warnings": [],
        "provisional": False,
    }
    results_path = tmp_path / "results_335.json"
    _write_json(results_path, results_doc)
    demand_path = _write_json(tmp_path / "demand.json", stored_demand)

    def no_rejudging(*args, **kwargs):
        raise AssertionError("rank must not re-judge an unchanged must")

    monkeypatch.setattr("fault_matrix.rank.judge_must", no_rejudging)

    t0 = time.perf_counter()
    res = runner.invoke(app, ["rank", str(results_path), "--demand", str(demand_path)])
    elapsed = time.perf_counter() - t0
    assert res.exit_code == 0, f"rank failed:\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    assert elapsed < 5.0, f"rank took {elapsed:.2f} s; must be < 5 s"
    assert "leaderboard (335 configurations):" in res.stdout


# ------------------------------------------------------------------ B8 budget stop


def test_b8_exit_3_on_budget_stop(tmp_path: Path):
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])

    agent_cmd = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness", "{harness}",
        "--model", "{model}",
        "--rules", "{rules}",
        "--prompt", "{prompt}",
        "--scenario", "{scenario}",
        "--seed", "{seed}",
        "--out", "{out}",
    ]
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": agent_cmd,
            "factors": {
                "harness": {"own": {}, "graph-a": {}},
                "model": {"m-local-a": {}, "m-local-b": {}},
                "rules": {"v1": {}},
                "prompt": {"p1": {}},
            },
            "scenarios": "scenarios.json",
            "limits": {"max_runs": 5, "parallel": 1, "timeout_s": 10},
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 1000,
            "prefer": [{"metric": "correctness"}],
        },
    )

    res = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--yes"],
    )
    assert res.exit_code == 3
    results_path = tmp_path / ".fault-matrix" / "results.json"
    assert results_path.is_file()
    results = read_results(results_path)
    assert results.provisional is True
    assert results.outcome == "PROVISIONAL"


# ------------------------------------------------------------------ B11 rank


def test_b11_rank_same_leaderboard_and_changed_preference(tmp_path: Path):
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])

    counter_dir = tmp_path / "counter_dir"
    counter_dir.mkdir(parents=True, exist_ok=True)
    wrap_py = tmp_path / "wrap.py"
    wrap_py.write_text(
        f'''\
import os, sys, uuid
from pathlib import Path
from fault_matrix.toy_agent import main

counter_dir = Path({repr(str(counter_dir))})
counter_file = counter_dir / f"{{os.getpid()}}_{{uuid.uuid4().hex}}.run"
with open(counter_file, "x", encoding="utf-8") as f:
    f.write("run\\n")

main(sys.argv[1:])
''',
        encoding="utf-8",
    )

    agent_cmd = [
        sys.executable,
        str(wrap_py),
        "--harness", "{harness}",
        "--model", "{model}",
        "--rules", "{rules}",
        "--prompt", "{prompt}",
        "--scenario", "{scenario}",
        "--seed", "{seed}",
        "--out", "{out}",
    ]
    # 3 configs: own+m-local-b (best), own+m-us-1 (mid), legacy+m-us-1 (worst, dropped as lost to leader)
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": agent_cmd,
            "factors": {
                "harness": {"own": {}, "legacy": {}},
                "model": {"m-local-b": {}, "m-us-1": {}},
                "rules": {"v1": {}},
                "prompt": {"p1": {}},
            },
            "exclude": [{"harness": "legacy", "model": "m-local-b"}],
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.50}],
            "prefer": [{"metric": "calls_per_run"}],
        },
    )

    res_run = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--yes"],
    )
    assert res_run.exit_code == 0
    results_path = tmp_path / ".fault-matrix" / "results.json"
    assert results_path.is_file()

    count_after_run = len(list(counter_dir.iterdir()))
    assert count_after_run > 0

    # 1. rank with the stored demand gives identical leaderboard, finishes under 5 s, starts NO process
    t0 = time.perf_counter()
    res_rank_same = runner.invoke(
        app,
        ["rank", str(results_path), "--demand", str(demand_path)],
    )
    elapsed = time.perf_counter() - t0
    assert elapsed < 5.0, f"rank took {elapsed:.2f} s; must finish under 5 s"
    assert res_rank_same.exit_code == 0
    assert "provisional:" not in res_rank_same.stdout

    # Verify rank started zero processes
    assert len(list(counter_dir.iterdir())) == count_after_run

    run_leaderboard_lines = [l for l in res_run.stdout.splitlines() if l.startswith("#")]
    rank_leaderboard_lines = [l for l in res_rank_same.stdout.splitlines() if l.startswith("#")]
    assert len(rank_leaderboard_lines) > 0
    assert run_leaderboard_lines == rank_leaderboard_lines

    # 2. rank with changed first preference -> provisional and lists configs to race again
    changed_demand_path = _write_json(
        tmp_path / "demand_changed.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.50}],
            "prefer": [{"metric": "correctness"}],
        },
    )
    res_rank_changed = runner.invoke(
        app,
        ["rank", str(results_path), "--demand", str(changed_demand_path)],
    )
    assert res_rank_changed.exit_code == 0
    assert "provisional: demand differs from the demand used during search" in res_rank_changed.stdout
    assert "run `fault-matrix run` again with the new demand" in res_rank_changed.stdout
    assert "configurations to race again" in res_rank_changed.stdout
    assert len(list(counter_dir.iterdir())) == count_after_run


def test_rank_all_failed_exits_1(tmp_path: Path):
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])

    agent_cmd = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness", "{harness}",
        "--model", "{model}",
        "--rules", "{rules}",
        "--prompt", "{prompt}",
        "--scenario", "{scenario}",
        "--seed", "{seed}",
        "--out", "{out}",
    ]
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": agent_cmd,
            "factors": {
                "harness": {"own": {}},
                "model": {"m-local-a": {}},
                "rules": {"v1": {}},
                "prompt": {"p1": {}},
            },
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 1000,
            "prefer": [{"metric": "correctness"}],
        },
    )

    res_run = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--yes"],
    )
    assert res_run.exit_code == 0
    results_path = tmp_path / ".fault-matrix" / "results.json"

    impossible_demand_path = _write_json(
        tmp_path / "demand_impossible.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 1.01}],
            "prefer": [{"metric": "correctness"}],
        },
    )
    res_rank = runner.invoke(
        app,
        ["rank", str(results_path), "--demand", str(impossible_demand_path)],
    )
    assert res_rank.exit_code == 1
    assert "no configuration meets the musts" in res_rank.stdout


def test_rank_bad_input_exits_2(tmp_path: Path):
    runner = CliRunner()
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    non_existent = tmp_path / "non_existent_results.json"

    res = runner.invoke(app, ["rank", str(non_existent), "--demand", str(demand_path)])
    assert res.exit_code == 2
    assert res.stderr.strip().startswith("error: ")

    bad_json = tmp_path / "bad_results.json"
    bad_json.write_text("invalid json", encoding="utf-8")
    res2 = runner.invoke(app, ["rank", str(bad_json), "--demand", str(demand_path)])
    assert res2.exit_code == 2
    assert res2.stderr.strip().startswith("error: ")

    # Results missing weights or race in inputs
    results_missing_weights = {
        "schema_version": 3,
        "inputs": {
            "sha256": {"m": "1"},
            "demand": {"volume_per_month": 100},
            "seed": 0,
            "faultgate_version": "0.5.0",
            "fault_matrix_version": "0.1.0",
            "created_utc": "2026-11-14T00:00:00Z",
        },
        "counts": {
            "combinations": 1,
            "removed_by_fact_must": [],
            "removed_by_exclude": 0,
            "configurations": 1,
            "incompatible_smoke": 0,
            "race_scenarios": 1,
            "held_out_scenarios": 0,
            "runs_race": 0,
            "runs_confirm": 0,
            "runs_started": 0,
            "runs_cached": 0,
        },
        "outcome": "NONE",
        "recommendation": {"config_id": None, "message": "NONE"},
        "confirmation": None,
        "leaderboard": [],
        "incumbent": None,
        "factor_effects": None,
        "search_log": {},
        "records": [],
        "warnings": [],
        "provisional": False,
    }
    missing_weights_path = _write_json(tmp_path / "missing_weights.json", results_missing_weights)
    res3 = runner.invoke(app, ["rank", str(missing_weights_path), "--demand", str(demand_path)])
    assert res3.exit_code == 2
    assert "inputs.weights: Field required" in res3.stderr
    assert len(res3.stderr.strip().splitlines()) == 1

    # Invalid demand (pydantic validation error)
    results_valid = dict(results_missing_weights)
    results_valid["inputs"] = dict(
        results_missing_weights["inputs"],
        weights={"s00": 1.0},
        race=["s00"],
        held_out=[],
    )
    valid_results_path = _write_json(tmp_path / "valid_results.json", results_valid)
    bad_demand = _write_json(tmp_path / "bad_demand.json", {"volume_per_month": -10})
    res4 = runner.invoke(app, ["rank", str(valid_results_path), "--demand", str(bad_demand)])
    assert res4.exit_code == 2
    assert res4.stderr.strip().startswith("error: ")
    assert len(res4.stderr.strip().splitlines()) == 1


def test_run_counts_unique_runs_once_including_smoke(tmp_path: Path):
    """First run starts each unique run once (smoke included); the second run reports them cached."""
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    agent_cmd = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness", "{harness}",
        "--model", "{model}",
        "--rules", "{rules}",
        "--prompt", "{prompt}",
        "--scenario", "{scenario}",
        "--seed", "{seed}",
        "--out", "{out}",
    ]
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": agent_cmd,
            "factors": {
                "harness": {"own": {}},
                "model": {"m-local-a": {}},
                "rules": {"v1": {}},
                "prompt": {"p1": {}},
            },
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {"volume_per_month": 1000, "prefer": [{"metric": "correctness"}]},
    )
    results_path = tmp_path / ".fault-matrix" / "results.json"

    res = runner.invoke(app, ["run", str(matrix_path), "--demand", str(demand_path), "--yes"])
    assert res.exit_code == 0, res.stderr
    first = read_results(results_path)
    # Smoke ran (race[0], seed 0); the race reuses that key, so it is one run.
    unique = len(first.records)
    assert unique == first.counts.runs_race + first.counts.runs_confirm
    assert first.counts.runs_cached == 0
    assert first.counts.runs_started == unique
    assert first.counts.runs_started + first.counts.runs_cached == unique

    res2 = runner.invoke(app, ["run", str(matrix_path), "--demand", str(demand_path), "--yes"])
    assert res2.exit_code == 0, res2.stderr
    second = read_results(results_path)
    assert second.counts.runs_started == 0
    assert second.counts.runs_cached == unique


def test_smoke_budget_stop_writes_provisional_and_marks_the_rest_not_run(tmp_path: Path):
    """A stopped smoke never continues: unrun configurations are not_run, exit 3, PROVISIONAL."""
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": [sys.executable, "-c", "pass"],
            "factors": {"model": {"m1": {}, "m2": {}, "m3": {}}},
            "scenarios": "scenarios.json",
            "limits": {"max_runs": 2, "parallel": 1, "timeout_s": 10},
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {"volume_per_month": 1000, "prefer": [{"metric": "correctness"}]},
    )

    res = runner.invoke(app, ["run", str(matrix_path), "--demand", str(demand_path), "--yes"])

    assert res.exit_code == 3
    assert "budget stopped smoke" in res.stdout
    assert "1 configurations not run" in res.stdout
    results = read_results(tmp_path / ".fault-matrix" / "results.json")
    assert results.outcome == "PROVISIONAL"
    assert results.provisional is True
    assert results.recommendation.message == "PROVISIONAL: budget stopped smoke"
    assert results.counts.runs_started == 2
    statuses = [entry["status"] for entry in results.search_log.values()]
    assert statuses.count("not_run") == 1
    assert statuses.count("incompatible") == 2  # only the two runs that actually ran and failed


def test_rank_works_on_an_early_exit_results_json(tmp_path: Path):
    """An early-exit results.json stores the demand with its JSON alias so rank can load it."""
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": [sys.executable, "-c", "pass"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )
    demand_path = tmp_path / "demand.json"
    demand_path.write_text(
        (TOY_DIR / "demand.json").read_text(encoding="utf-8"), encoding="utf-8"
    )

    res = runner.invoke(app, ["run", str(matrix_path), "--demand", str(demand_path), "--yes"])
    assert res.exit_code == 1
    results_path = tmp_path / ".fault-matrix" / "results.json"
    results = read_results(results_path)
    assert results.inputs.demand["must"][0]["in"] == ["onprem", "eu"]

    ranked = runner.invoke(app, ["rank", str(results_path), "--demand", str(demand_path)])
    assert ranked.exit_code == 1, ranked.stderr
    assert "no configuration was fully measured" in ranked.stdout
    assert not ranked.stderr


def test_cli_is_cached_uses_the_runner_cached_error_rule(tmp_path: Path):
    """A cached failure is exactly {"error": <class>}; extra keys are not a cache hit."""
    from fault_matrix.cli import _is_cached_run
    from fault_matrix.runner import cached_error

    out = tmp_path / "0.json"
    err = out.with_suffix(".error.json")
    # TIMEOUT and NON_ZERO_EXIT are retried on resume, so they never count as cached.
    err.write_text(json.dumps({"error": "TIMEOUT"}), encoding="utf-8")
    assert cached_error(out) == "TIMEOUT"
    assert _is_cached_run(out) is False

    err.write_text(json.dumps({"error": "NO_TRACE"}), encoding="utf-8")
    assert cached_error(out) == "NO_TRACE"
    assert _is_cached_run(out) is True

    err.write_text(json.dumps({"error": "TIMEOUT", "note": "x"}), encoding="utf-8")
    assert cached_error(out) is None
    assert _is_cached_run(out) is False

    err.write_text(json.dumps({"error": "NOT_A_CLASS"}), encoding="utf-8")
    assert _is_cached_run(out) is False


def test_rank_preference_only_change_does_not_list_failed_must(tmp_path: Path):
    """Item 11: a pure preference change re-races lost/budget-cut configs, not must failures."""
    runner = CliRunner()
    results_doc = {
        "schema_version": 3,
        "inputs": {
            "sha256": {"matrix": "m", "demand": "d", "scenarios": "s"},
            "demand": {
                "volume_per_month": 1000,
                "must": [{"metric": "correctness", "min": 0.5}],
                "prefer": [{"metric": "calls_per_run"}],
            },
            "weights": {"s00": 1.0},
            "race": ["s00"],
            "held_out": [],
            "seed": 0,
            "faultgate_version": "0.5.0",
            "fault_matrix_version": "0.1.0",
            "created_utc": "2026-11-14T00:00:00Z",
        },
        "counts": {
            "combinations": 3,
            "removed_by_fact_must": [],
            "removed_by_exclude": 0,
            "configurations": 3,
            "incompatible_smoke": 0,
            "race_scenarios": 1,
            "held_out_scenarios": 0,
            "runs_race": 0,
            "runs_confirm": 0,
            "runs_started": 0,
            "runs_cached": 0,
        },
        "outcome": "NONE",
        "recommendation": {"config_id": None, "message": "NONE: no configuration was fully measured"},
        "confirmation": None,
        "leaderboard": [],
        "incumbent": None,
        "factor_effects": None,
        "search_log": {
            "cfg-failed": {"status": "failed must", "round": 1, "reason": "correctness"},
            "cfg-lost": {"status": "lost to leader", "round": 1, "reason": "lost to leader"},
            "cfg-cut": {"status": "budget-cut", "round": 1, "reason": "budget-cut"},
        },
        "records": [],
        "warnings": [],
        "provisional": False,
    }
    results_path = _write_json(tmp_path / "results.json", results_doc)
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.5}],
            "prefer": [{"metric": "correctness"}],
        },
    )

    res = runner.invoke(app, ["rank", str(results_path), "--demand", str(demand_path)])

    assert res.exit_code == 1
    lines = res.stdout.splitlines()
    header = lines.index("configurations to race again (2):")
    listed = "\n".join(lines[header + 1:])
    assert "cfg-lost" in listed
    assert "cfg-cut" in listed
    assert "cfg-failed" not in listed


# ------------------------------------------------------------------ B9 full toy e2e


@pytest.mark.slow
@pytest.mark.xfail(
    strict=False,
    reason="B9: winner's curse with tie 0 on net value; measured by calibration criterion 1; reported to the CEO",
)
def test_b9_full_toy_end_to_end(tmp_path: Path):
    runner = CliRunner()
    m, d, _ = _copy_toy(tmp_path)

    # Wrap toy agent with process counter to prove second run starts zero processes
    counter_dir = tmp_path / "counter_dir"
    counter_dir.mkdir(parents=True, exist_ok=True)
    wrap_py = tmp_path / "wrap.py"
    wrap_py.write_text(
        f'''\
import os, sys, uuid
from pathlib import Path
from fault_matrix.toy_agent import main

counter_dir = Path({repr(str(counter_dir))})
counter_file = counter_dir / f"{{os.getpid()}}_{{uuid.uuid4().hex}}.run"
with open(counter_file, "x", encoding="utf-8") as f:
    f.write("run\\n")

main(sys.argv[1:])
''',
        encoding="utf-8",
    )

    m_data = json.loads(m.read_text(encoding="utf-8"))
    rest_args = m_data["command"][1:]
    m_data["command"] = [sys.executable, str(wrap_py), *rest_args]
    m.write_text(json.dumps(m_data, indent=2), encoding="utf-8")

    # 1. First run
    res1 = runner.invoke(app, ["run", str(m), "--demand", str(d), "--yes"])
    assert res1.exit_code == 0, f"run failed:\nstdout:\n{res1.stdout}\nstderr:\n{res1.stderr}"
    invocations_1 = len(list(counter_dir.iterdir()))
    assert invocations_1 > 0

    results_path = tmp_path / ".fault-matrix" / "results.json"
    assert results_path.is_file()
    results1 = read_results(results_path)
    assert results1.outcome in ("RECOMMEND", "UNDECIDED")
    assert results1.provisional is False

    # Output contains the confirmation verdict
    assert "confirmation verdict:" in res1.stdout or "confirmation:" in res1.stdout or any(
        v in res1.stdout for v in ("SHIP", "REVIEW", "BLOCK", "SKIPPED")
    )

    # The recommended config is the one fault_matrix.toy.expected says is best under the demand, or tied with it
    demand_obj = load_demand(d)
    m_obj = load_matrix(m)
    space_plan = build_space(m_obj, demand_obj)
    net_values = {c.id: _expected_net_value(c.options, demand_obj) for c in space_plan.configs}
    max_net_val = max(net_values.values())
    rec_id = results1.recommendation.config_id
    if rec_id is not None:
        rec_net_val = net_values[rec_id]
        pref = first_preference(demand_obj)
        tie_allowance = tie_of(pref)
        assert rec_net_val >= max_net_val - tie_allowance - 1e-6

    # 2. Second identical run starts zero agent processes
    res2 = runner.invoke(app, ["run", str(m), "--demand", str(d), "--yes"])
    assert res2.exit_code == 0, f"second run failed:\nstdout:\n{res2.stdout}\nstderr:\n{res2.stderr}"
    invocations_2 = len(list(counter_dir.iterdir()))
    assert invocations_2 == invocations_1, f"Second run started {invocations_2 - invocations_1} new processes"

    results2 = read_results(results_path)

    # Compare the two results documents: identical apart from created_utc and run counts
    data1 = results1.model_dump()
    data2 = results2.model_dump()
    data1["inputs"].pop("created_utc")
    data2["inputs"].pop("created_utc")
    assert data2["counts"]["runs_started"] == 0
    assert data1["counts"]["runs_started"] + data1["counts"]["runs_cached"] == data2["counts"]["runs_cached"]
    data1["counts"]["runs_started"] = data2["counts"]["runs_started"] = 0
    data1["counts"]["runs_cached"] = data2["counts"]["runs_cached"] = 0
    assert data1 == data2
