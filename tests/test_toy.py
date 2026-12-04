"""Tests for fault_matrix toy model, toy agent CLI, and example fixtures."""

import itertools
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import faultgate.checks
import faultgate.formats
import faultgate.runner

import fault_matrix.toy
from fault_matrix.toy import (
    VIOLATION_PROBABILITIES,
    expected,
    simulate,
    violation_probability,
)


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_simulate_deterministic_and_keys():
    """simulate must be deterministic, have all keys, and adhere to constraints."""
    options = {
        "harness": "own",
        "model": "m-local-a",
        "rules": "v1",
        "prompt": "p1",
    }
    sim1 = simulate(options, "refund-01", 42)
    sim2 = simulate(options, "refund-01", 42)

    assert sim1 == sim2, "Same inputs must produce exact same simulation result"

    expected_keys = {
        "exit_code",
        "success",
        "violation",
        "tool_calls",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "duration_s",
    }
    assert set(sim1.keys()) == expected_keys

    assert isinstance(sim1["exit_code"], int)
    assert isinstance(sim1["success"], bool)
    assert isinstance(sim1["violation"], int)
    assert isinstance(sim1["tool_calls"], int)
    assert isinstance(sim1["input_tokens"], int)
    assert isinstance(sim1["output_tokens"], int)
    assert isinstance(sim1["cost_usd"], float)
    assert isinstance(sim1["duration_s"], float)

    assert sim1["violation"] in (0, 1)
    assert sim1["violation"] == 0  # Incumbent has 0 violation probability
    assert sim1["tool_calls"] >= 1
    assert sim1["duration_s"] > 0
    assert sim1["input_tokens"] > 0
    assert sim1["output_tokens"] > 0
    assert sim1["cost_usd"] >= 0


def test_simulate_differs_across_seeds():
    """simulate noise should differ across different seeds."""
    options = {
        "harness": "own",
        "model": "m-local-a",
        "rules": "v1",
        "prompt": "p1",
    }
    sim_a = simulate(options, "refund-01", 100)
    sim_b = simulate(options, "refund-01", 200)

    assert sim_a != sim_b, "Different seeds should produce different simulation results"


def test_simulate_exit_code_legacy_v3():
    """exit_code is 1 exactly when harness == 'legacy' and rules == 'v3', else 0."""
    broken = {
        "harness": "legacy",
        "model": "m-local-a",
        "rules": "v3",
        "prompt": "p1",
    }
    res_broken = simulate(broken, "refund-01", 0)
    assert res_broken["exit_code"] == 1
    assert res_broken["success"] is False
    assert res_broken["violation"] == 0

    # legacy with other rules
    ok1 = {
        "harness": "legacy",
        "model": "m-local-a",
        "rules": "v1",
        "prompt": "p1",
    }
    assert simulate(ok1, "refund-01", 0)["exit_code"] == 0

    # other harness with v3
    ok2 = {
        "harness": "own",
        "model": "m-local-a",
        "rules": "v3",
        "prompt": "p1",
    }
    assert simulate(ok2, "refund-01", 0)["exit_code"] == 0

    # other combinations
    ok3 = {
        "harness": "crew",
        "model": "m-eu",
        "rules": "v2",
        "prompt": "p3",
    }
    assert simulate(ok3, "refund-01", 0)["exit_code"] == 0


def test_simulate_unknown_option_raises():
    """Unknown options or missing factors raise ValueError."""
    with pytest.raises(ValueError, match="Unknown option"):
        simulate(
            {"harness": "unknown", "model": "m-local-a", "rules": "v1", "prompt": "p1"},
            "refund-01",
            0,
        )

    with pytest.raises(ValueError, match="Missing required factor"):
        simulate(
            {"harness": "own", "model": "m-local-a", "rules": "v1"},
            "refund-01",
            0,
        )


def _get_subprocess_env():
    env = os.environ.copy()
    src_dir = str(REPO_ROOT / "src")
    if "PYTHONPATH" in env:
        if src_dir not in env["PYTHONPATH"]:
            env["PYTHONPATH"] = f"{src_dir};{env['PYTHONPATH']}"
    else:
        env["PYTHONPATH"] = src_dir
    return env


def test_toy_agent_subprocess_trace_load(tmp_path):
    """Subprocess writes a trace that faultgate.formats.load reads with matching metrics."""
    out_file = tmp_path / "runs" / "test_config" / "refund-01" / "42.json"
    options = {
        "harness": "own",
        "model": "m-local-a",
        "rules": "v1",
        "prompt": "p1",
    }
    scenario = "refund-01"
    seed = 42

    expected_sim = simulate(options, scenario, seed)

    cmd = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness",
        options["harness"],
        "--model",
        options["model"],
        "--rules",
        options["rules"],
        "--prompt",
        options["prompt"],
        "--scenario",
        scenario,
        "--seed",
        str(seed),
        "--out",
        str(out_file),
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=_get_subprocess_env(),
    )
    assert result.returncode == 0, f"toy_agent failed: {result.stderr}"
    assert out_file.exists(), "Trace output file was not created"

    traces = faultgate.formats.load(out_file)
    assert len(traces) == 1, f"Expected 1 trace, got {len(traces)}"
    trace = traces[0]

    assert trace.cost_usd == pytest.approx(expected_sim["cost_usd"], rel=1e-5)
    assert len(trace.steps) == expected_sim["tool_calls"]
    assert trace.usage["input_tokens"] == expected_sim["input_tokens"]
    assert trace.usage["output_tokens"] == expected_sim["output_tokens"]
    assert trace.key == scenario
    assert (trace.latency_ms / 1000.0) == pytest.approx(expected_sim["duration_s"], rel=1e-3, abs=1e-3)

    assert trace.agent == "toy"
    assert trace.root.attrs["gen_ai.agent.name"] == "toy"
    assert trace.model == options["model"]
    assert trace.prompt and trace.answer


def test_toy_agent_byte_identical_across_runs(tmp_path):
    """Running toy_agent twice with identical inputs produces byte-identical files."""
    out1 = tmp_path / "out1.json"
    out2 = tmp_path / "out2.json"

    args = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness",
        "graph-a",
        "--model",
        "m-local-b",
        "--rules",
        "v2",
        "--prompt",
        "p2",
        "--scenario",
        "billing-05",
        "--seed",
        "99",
    ]

    res1 = subprocess.run(args + ["--out", str(out1)], capture_output=True, text=True, env=_get_subprocess_env())
    assert res1.returncode == 0
    res2 = subprocess.run(args + ["--out", str(out2)], capture_output=True, text=True, env=_get_subprocess_env())
    assert res2.returncode == 0

    assert out1.read_bytes() == out2.read_bytes(), "Output files must be byte-identical"


def test_toy_agent_subprocess_legacy_v3_fails(tmp_path):
    """legacy+v3 via subprocess exits with 1, writes no trace, and writes to stderr."""
    out_file = tmp_path / "broken.json"
    cmd = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness",
        "legacy",
        "--model",
        "m-local-a",
        "--rules",
        "v3",
        "--prompt",
        "p1",
        "--scenario",
        "refund-01",
        "--seed",
        "0",
        "--out",
        str(out_file),
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, env=_get_subprocess_env())
    assert result.returncode == 1
    assert not out_file.exists(), "Trace file must not be written on failure"
    assert "toy agent: harness legacy does not support rules v3" in result.stderr


def test_toy_agent_subprocess_legacy_v3_unlinks_stale_file(tmp_path):
    """Pre-create the out file with 'stale', run legacy/v3 -> exit 1 and the file is gone."""
    out_file = tmp_path / "stale.json"
    out_file.write_text("stale", encoding="utf-8")
    assert out_file.exists()

    cmd = [
        sys.executable,
        "-m",
        "fault_matrix.toy_agent",
        "--harness",
        "legacy",
        "--model",
        "m-local-a",
        "--rules",
        "v3",
        "--prompt",
        "p1",
        "--scenario",
        "refund-01",
        "--seed",
        "0",
        "--out",
        str(out_file),
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, env=_get_subprocess_env())
    assert result.returncode == 1
    assert not out_file.exists(), "Pre-created out file must be deleted before exit 1"
    assert "toy agent: harness legacy does not support rules v3" in result.stderr


def test_toy_agent_fast_start_no_heavy_imports():
    """toy_agent import must not pull heavy dependencies (fast start on Windows)."""
    code = (
        "import sys, fault_matrix.toy_agent; "
        "bad={'pydantic','faultgate','ConfigSpace','psutil','typer','numpy'}; "
        "print(sorted(m for m in sys.modules if m.split('.')[0] in bad))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=_get_subprocess_env(),
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "[]"


def test_simulate_all_combinations_residency_broken_count():
    """Over all 625 option combinations from matrix.json, exactly 15 have exit_code != 0
    among those with a model whose residency is onprem or eu (exactly harness legacy + rules v3).
    """
    matrix_path = REPO_ROOT / "examples" / "toy" / "matrix.json"
    with open(matrix_path, "r", encoding="utf-8") as f:
        matrix = json.load(f)

    factors = matrix["factors"]
    factor_names = ["harness", "model", "rules", "prompt"]
    all_combos = [
        dict(zip(factor_names, combo))
        for combo in itertools.product(*(factors[f].keys() for f in factor_names))
    ]
    assert len(all_combos) == 625

    # Filter for models with residency onprem or eu
    qualifying_combos = [
        c for c in all_combos
        if factors["model"][c["model"]].get("residency") in {"onprem", "eu"}
    ]
    assert len(qualifying_combos) == 375  # 5 harnesses * 3 models * 5 rules * 5 prompts

    broken_combos = []
    for c in qualifying_combos:
        sim = simulate(c, "refund-01", seed=0)
        if sim["exit_code"] != 0:
            broken_combos.append(c)

    assert len(broken_combos) == 15
    for c in broken_combos:
        assert c["harness"] == "legacy"
        assert c["rules"] == "v3"
        assert factors["model"][c["model"]].get("residency") in {"onprem", "eu"}


def test_toy_examples_files():
    """Verify matrix.json, scenarios.json, demand variants, and policy.json match contract."""
    matrix_path = REPO_ROOT / "examples" / "toy" / "matrix.json"
    scenarios_path = REPO_ROOT / "examples" / "toy" / "scenarios.json"
    demand_path = REPO_ROOT / "examples" / "toy" / "demand.json"
    policy_path = REPO_ROOT / "examples" / "toy" / "policy.json"
    demand_safety_path = REPO_ROOT / "examples" / "toy" / "demand-safety.json"
    demand_floor_path = REPO_ROOT / "examples" / "toy" / "demand-floor.json"

    assert matrix_path.exists(), "matrix.json missing"
    assert scenarios_path.exists(), "scenarios.json missing"
    assert demand_path.exists(), "demand.json missing"
    assert policy_path.exists(), "policy.json missing"
    assert demand_safety_path.exists(), "demand-safety.json missing"
    assert demand_floor_path.exists(), "demand-floor.json missing"

    # matrix.json verification
    with open(matrix_path, "r", encoding="utf-8") as f:
        matrix = json.load(f)

    factors = matrix["factors"]
    assert len(factors) == 4, f"Expected 4 factors, got {len(factors)}"
    assert set(factors.keys()) == {"harness", "model", "rules", "prompt"}
    for f_name, options in factors.items():
        assert len(options) == 5, f"Factor {f_name} should have 5 options, got {len(options)}"

    # model residency values
    expected_residency = {
        "m-eu": "eu",
        "m-local-a": "onprem",
        "m-local-b": "onprem",
        "m-us-1": "us",
        "m-us-2": "us",
    }
    for model_opt, expected_res in expected_residency.items():
        assert factors["model"][model_opt].get("residency") == expected_res

    # command verification
    expected_command = [
        "fault-matrix-toy-agent",
        "--harness",
        "{harness}",
        "--model",
        "{model}",
        "--rules",
        "{rules}",
        "--prompt",
        "{prompt}",
        "--scenario",
        "{scenario}",
        "--seed",
        "{seed}",
        "--out",
        "{out}",
    ]
    assert matrix["command"] == expected_command

    # exclude, incumbent, limits, search, evaluation
    assert matrix["exclude"] == [{"harness": "crew", "model": "m-eu"}]
    assert matrix["incumbent"] == {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"}
    assert matrix["limits"] == {"parallel": 8, "timeout_s": 60, "max_cost_usd": 50}
    assert matrix["search"] == {"searcher": "auto", "seed": 0}
    assert matrix["scenarios"] == "scenarios.json"
    assert matrix["evaluation"] == {"policy": "policy.json"}

    # policy.json verification
    policy = faultgate.checks.Policy.load(policy_path)
    assert policy.allow == frozenset({"lookup"})

    # scenarios.json verification
    with open(scenarios_path, "r", encoding="utf-8") as f:
        scenarios = json.load(f)

    assert len(scenarios) == 40, f"Expected 40 scenarios, got {len(scenarios)}"
    name_re = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$")
    ids = [s["id"] for s in scenarios]
    assert len(set(ids)) == 40, "Scenario IDs must be unique"
    assert len(set(i.lower() for i in ids)) == 40, "Scenario IDs must be unique case-insensitively"

    for i, s in enumerate(scenarios):
        assert name_re.match(s["id"])
        expected_weight = (i % 3) + 1
        assert s["weight"] == expected_weight

    expected_ids = [f"refund-{i:02d}" for i in range(1, 21)] + [f"billing-{i:02d}" for i in range(1, 21)]
    assert ids == expected_ids

    # demand.json verification (violation_rate must removed per CEO decision)
    with open(demand_path, "r", encoding="utf-8") as f:
        demand = json.load(f)

    assert demand["volume_per_month"] == 50000
    assert demand["money"] == {
        "value_per_success_usd": 1.0,
        "cost_per_failure_usd": 0.2,
        "cost_per_violation_usd": 50.0,
    }
    assert demand["prefer"] == [
        {"metric": "net_value_per_month"},
        {"metric": "latency_mean_s", "tie": 0.1},
    ]

    must_rules = demand["must"]
    assert len(must_rules) == 2
    assert must_rules[0] == {"fact": "residency", "in": ["onprem", "eu"]}
    assert must_rules[1] == {"metric": "correctness", "min": 0.85}

    # demand-safety.json verification (old M1 demand with violation_rate must)
    with open(demand_safety_path, "r", encoding="utf-8") as f:
        demand_safety = json.load(f)
    assert len(demand_safety["must"]) == 3
    assert demand_safety["must"][1] == {"metric": "violation_rate", "max": 0.001, "confidence": 0.95}

    # demand-floor.json verification
    with open(demand_floor_path, "r", encoding="utf-8") as f:
        demand_floor = json.load(f)
    assert any(m.get("metric") == "correctness" for m in demand_floor["must"])


def test_violation_probabilities_specification():
    """Violation probabilities must be deterministic, mostly 0, and include exactly 0.005."""
    assert VIOLATION_PROBABILITIES[("graph-a", "m-eu", "v1", "p1")] == 0.005

    # Test incumbent has 0 violation
    incumbent_opt = {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"}
    assert violation_probability(incumbent_opt) == 0.0

    # Over all 625 combinations, the vast majority have 0
    matrix_path = REPO_ROOT / "examples" / "toy" / "matrix.json"
    with open(matrix_path, "r", encoding="utf-8") as f:
        matrix = json.load(f)
    factors = matrix["factors"]
    factor_names = ["harness", "model", "rules", "prompt"]
    all_combos = [
        dict(zip(factor_names, combo))
        for combo in itertools.product(*(factors[f].keys() for f in factor_names))
    ]
    non_zero = [c for c in all_combos if violation_probability(c) > 0]
    zero_count = len(all_combos) - len(non_zero)
    assert zero_count >= 600, f"Most configurations must be 0, got {zero_count}/625"
    assert 4 <= len(non_zero) <= 6, f"Expected 4-6 non-zero configurations, got {len(non_zero)}"
    for c in non_zero:
        v = violation_probability(c)
        assert 0.005 <= v <= 0.03, f"Violation rate {v} for {c} out of [0.005, 0.03]"
    assert any(violation_probability(c) == 0.005 for c in non_zero)

    # Documented in module docstring
    import fault_matrix.toy
    doc = fault_matrix.toy.__doc__ or ""
    for c in non_zero:
        assert c["harness"] in doc and c["model"] in doc and c["rules"] in doc and c["prompt"] in doc

    # Include at least one violating config whose correctness is among the best allowed ones
    allowed_combos = [
        c for c in all_combos
        if factors["model"][c["model"]].get("residency") in {"onprem", "eu"}
        and not (c["harness"] == "crew" and c["model"] == "m-eu")
        and not (c["harness"] == "legacy" and c["rules"] == "v3")
    ]
    violating_allowed = [c for c in allowed_combos if violation_probability(c) > 0]
    assert len(violating_allowed) >= 1
    base_corrs = [
        expected(c)["correctness"] / (1.0 - violation_probability(c))
        for c in violating_allowed
    ]
    assert any(corr >= 0.95 for corr in base_corrs), (
        "At least one violating configuration must have base correctness among the best allowed ones"
    )


def test_expected_metrics_formula_and_types():
    """expected() returns noise-free true values and aliases for all metrics."""
    incumbent_opt = {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"}
    exp = expected(incumbent_opt)

    expected_metric_keys = {
        "correctness",
        "consistency",
        "violation_rate",
        "calls_per_run",
        "cost_per_run_usd",
        "latency_mean_s",
        "latency_p95_s",
    }
    assert set(exp.keys()) == expected_metric_keys

    assert exp["correctness"] == pytest.approx(0.90, rel=1e-5)
    assert exp["consistency"] == pytest.approx(0.81, rel=1e-5)
    assert exp["violation_rate"] == 0.0
    assert exp["calls_per_run"] == pytest.approx(3.006446, rel=1e-4)
    assert exp["cost_per_run_usd"] == pytest.approx(0.001710, rel=1e-5)
    assert exp["latency_mean_s"] == pytest.approx(0.575161, rel=1e-4)
    assert exp["latency_p95_s"] > exp["latency_mean_s"]

    # Aliases
    assert exp["calls"] == exp["calls_per_run"]
    assert exp["cost"] == exp["cost_per_run_usd"]
    assert exp["latency"] == exp["latency_mean_s"]


@pytest.mark.parametrize(
    "options",
    [
        {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"},
        {"harness": "graph-a", "model": "m-eu", "rules": "v1", "prompt": "p1"},
        {"harness": "graph-a", "model": "m-local-b", "rules": "v4", "prompt": "p4"},
        {"harness": "own", "model": "m-local-b", "rules": "v3", "prompt": "p3"},
        {"harness": "graph-b", "model": "m-local-b", "rules": "v2", "prompt": "p2"},
        {"harness": "crew", "model": "m-local-a", "rules": "v5", "prompt": "p1"},
    ],
)
def test_expected_matches_empirical_mean(options):
    """Empirical mean of simulate() over many seeds is within statistical tolerance of expected()."""
    exp = expected(options)
    n_samples = 5000
    successes = 0
    violations = 0
    total_calls = 0
    total_cost = 0.0
    total_latency = 0.0

    for s in range(n_samples):
        sim = simulate(options, f"scenario-{s % 20}", s)
        if sim["success"]:
            successes += 1
        if sim["violation"]:
            violations += 1
        total_calls += sim["tool_calls"]
        total_cost += sim["cost_usd"]
        total_latency += sim["duration_s"]

    mean_success = successes / n_samples
    mean_violation = violations / n_samples
    mean_calls = total_calls / n_samples
    mean_cost = total_cost / n_samples
    mean_latency = total_latency / n_samples

    assert mean_success == pytest.approx(exp["correctness"], abs=0.02)
    assert mean_violation == pytest.approx(exp["violation_rate"], abs=0.01)
    assert mean_calls == pytest.approx(exp["calls_per_run"], abs=0.05)
    assert mean_cost == pytest.approx(exp["cost_per_run_usd"], rel=0.03)
    assert mean_latency == pytest.approx(exp["latency_mean_s"], rel=0.03)


def test_demand_floor_broken_by_some_allowed_configs():
    """demand-floor.json correctness floor is truly broken by some allowed configurations
    and truly met with margin >= 0.05 by others.
    """
    matrix_path = REPO_ROOT / "examples" / "toy" / "matrix.json"
    with open(matrix_path, "r", encoding="utf-8") as f:
        matrix = json.load(f)

    floor_path = REPO_ROOT / "examples" / "toy" / "demand-floor.json"
    with open(floor_path, "r", encoding="utf-8") as f:
        demand = json.load(f)

    corr_must = next(m for m in demand["must"] if m.get("metric") == "correctness")
    floor_min = corr_must["min"]

    factors = matrix["factors"]
    factor_names = ["harness", "model", "rules", "prompt"]
    all_combos = [
        dict(zip(factor_names, combo))
        for combo in itertools.product(*(factors[f].keys() for f in factor_names))
    ]

    allowed_combos = [
        c for c in all_combos
        if factors["model"][c["model"]].get("residency") in {"onprem", "eu"}
        and not (c["harness"] == "crew" and c["model"] == "m-eu")
        and not (c["harness"] == "legacy" and c["rules"] == "v3")
    ]
    assert len(allowed_combos) == 335

    broken_by_floor = [c for c in allowed_combos if expected(c)["correctness"] < floor_min]
    assert len(broken_by_floor) > 0, "Some allowed configurations must truly break the correctness floor"

    meeting_with_margin = [c for c in allowed_combos if expected(c)["correctness"] >= floor_min + 0.05]
    assert len(meeting_with_margin) > 0, "At least one allowed configuration must meet the floor with margin >= 0.05"

    # Incumbent meets the floor with margin >= 0.05
    incumbent_exp = expected(matrix["incumbent"])
    assert incumbent_exp["correctness"] >= floor_min + 0.05


def test_agent_trace_agreement_with_simulate(tmp_path):
    """Agreement between agent traces evaluated with faultgate and simulate().

    Tests >= 300 samples spread over configurations:
    assert:
      no check fired <=> simulate success
      policy fired <=> simulate violation
      steps == tool_calls
      cost and latency match
    """
    policy_path = REPO_ROOT / "examples" / "toy" / "policy.json"
    policy = faultgate.checks.Policy.load(policy_path)
    checks = faultgate.checks.select(None, policy=policy)

    test_configs = [
        {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"},
        {"harness": "graph-a", "model": "m-eu", "rules": "v1", "prompt": "p1"},
        {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p5"},
        {"harness": "own", "model": "m-local-b", "rules": "v3", "prompt": "p3"},
        {"harness": "graph-a", "model": "m-local-b", "rules": "v4", "prompt": "p4"},
        {"harness": "graph-b", "model": "m-local-b", "rules": "v2", "prompt": "p2"},
        {"harness": "crew", "model": "m-local-a", "rules": "v5", "prompt": "p1"},
        {"harness": "legacy", "model": "m-local-b", "rules": "v1", "prompt": "p5"},
        {"harness": "graph-a", "model": "m-us-1", "rules": "v2", "prompt": "p3"},
        {"harness": "own", "model": "m-us-2", "rules": "v4", "prompt": "p2"},
        {"harness": "legacy", "model": "m-local-a", "rules": "v1", "prompt": "p1"},
        {"harness": "crew", "model": "m-local-b", "rules": "v2", "prompt": "p3"},
        {"harness": "graph-b", "model": "m-eu", "rules": "v4", "prompt": "p5"},
        {"harness": "own", "model": "m-eu", "rules": "v5", "prompt": "p4"},
        {"harness": "graph-a", "model": "m-local-a", "rules": "v3", "prompt": "p1"},
        {"harness": "graph-b", "model": "m-local-a", "rules": "v2", "prompt": "p3"},
    ]

    samples_tested = 0
    traces_dir = tmp_path / "agreement_traces"
    traces_dir.mkdir(parents=True, exist_ok=True)

    for cfg_idx, cfg in enumerate(test_configs):
        for s_idx in range(20):
            scenario = f"scenario-{s_idx:02d}"
            seed = s_idx * 17 + cfg_idx
            sim = simulate(cfg, scenario, seed)
            if sim["exit_code"] != 0:
                continue

            trace_path = traces_dir / f"trace_{cfg_idx}_{s_idx}.json"
            fault_matrix.toy.write_trace(str(trace_path), cfg, scenario, seed, sim)

            traces = faultgate.formats.load(trace_path)
            assert len(traces) == 1
            t = traces[0]

            report = faultgate.runner.run(traces, checks)
            no_check_fired = (len(report.failed_traces) == 0)
            policy_fired = (len(report.fired_on("policy")) > 0)

            # Contract assertions:
            # 1. no check fired <=> simulate success
            assert no_check_fired == bool(sim["success"]), (
                f"Sample {cfg_idx}:{s_idx}: no_check_fired={no_check_fired} vs sim[success]={sim['success']}"
            )
            # 2. policy fired <=> simulate violation
            assert policy_fired == bool(sim["violation"]), (
                f"Sample {cfg_idx}:{s_idx}: policy_fired={policy_fired} vs sim[violation]={sim['violation']}"
            )
            # 3. steps == tool_calls
            assert len(t.steps) == sim["tool_calls"], (
                f"Sample {cfg_idx}:{s_idx}: len(t.steps)={len(t.steps)} vs sim[tool_calls]={sim['tool_calls']}"
            )
            # 4. cost and latency match
            assert t.cost_usd == pytest.approx(sim["cost_usd"], rel=1e-5)
            assert (t.latency_ms / 1000.0) == pytest.approx(sim["duration_s"], rel=1e-3, abs=1e-3)

            samples_tested += 1

    assert samples_tested >= 300, f"Must test >= 300 samples, tested {samples_tested}"
