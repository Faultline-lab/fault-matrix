"""Tests for Fault-Matrix benchmark grids (toy.make_grid), 5-factor simulation, and pinned regression tests."""

from __future__ import annotations

import hashlib
import importlib.util
import itertools
import json
import math
import random
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fault_matrix.demand import FactMust, MetricMust, load_demand
from fault_matrix.schemas import load_matrix, load_scenarios
from fault_matrix.space import build_space
from fault_matrix.toy import (
    FACTOR_TABLES,
    STRATEGY_EFFECTS,
    VIOLATION_PROBABILITIES,
    build_trace_doc,
    expected,
    make_grid,
    simulate,
    violation_probability,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
TOY_DIR = REPO_ROOT / "examples" / "toy"
SAMPLE_COUNT = 300


def _simulate_frozen(options: dict[str, str], scenario: str, seed: int) -> dict[str, Any]:
    """Frozen reference implementation of simulate() for 4-factor options."""
    key_payload = json.dumps(
        {"options": options, "scenario": scenario, "seed": seed},
        sort_keys=True,
        separators=(",", ":"),
    )
    seed_int = int(hashlib.sha256(key_payload.encode("utf-8")).hexdigest()[:16], 16)
    rng = random.Random(seed_int)

    h_eff = {
        "own": {"p": 0.05, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "duration_ms": 20},
        "graph-a": {"p": 0.08, "tool_calls": -1, "input_tokens": 30, "output_tokens": 20, "duration_ms": 40},
        "graph-b": {"p": 0.06, "tool_calls": 0, "input_tokens": 40, "output_tokens": 15, "duration_ms": 60},
        "crew": {"p": -0.04, "tool_calls": 1, "input_tokens": 120, "output_tokens": 60, "duration_ms": 150},
        "legacy": {"p": -0.10, "tool_calls": 2, "input_tokens": 80, "output_tokens": 40, "duration_ms": 200},
    }[options["harness"]]

    m_eff = {
        "m-local-a": {"p": 0.35, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "price_per_1k": 0.0015, "duration_ms": 80},
        "m-local-b": {"p": 0.38, "tool_calls": -1, "input_tokens": -50, "output_tokens": -20, "price_per_1k": 0.0012, "duration_ms": 50},
        "m-eu": {"p": 0.32, "tool_calls": 1, "input_tokens": 50, "output_tokens": 30, "price_per_1k": 0.0025, "duration_ms": 180},
        "m-us-1": {"p": 0.20, "tool_calls": 2, "input_tokens": 100, "output_tokens": 50, "price_per_1k": 0.0020, "duration_ms": 120},
        "m-us-2": {"p": 0.42, "tool_calls": -1, "input_tokens": -30, "output_tokens": 10, "price_per_1k": 0.0050, "duration_ms": 250},
    }[options["model"]]

    r_eff = {
        "v1": {"p": 0.00, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "duration_ms": 0},
        "v2": {"p": 0.01, "tool_calls": 0, "input_tokens": 10, "output_tokens": 5, "duration_ms": 10},
        "v3": {"p": -0.02, "tool_calls": 1, "input_tokens": 25, "output_tokens": 10, "duration_ms": 20},
        "v4": {"p": 0.02, "tool_calls": -1, "input_tokens": -10, "output_tokens": -5, "duration_ms": -10},
        "v5": {"p": 0.01, "tool_calls": 0, "input_tokens": 15, "output_tokens": 0, "duration_ms": 10},
    }[options["rules"]]

    p_eff = {
        "p1": {"p": 0.00, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "duration_ms": 0},
        "p2": {"p": 0.01, "tool_calls": 0, "input_tokens": 20, "output_tokens": 10, "duration_ms": 10},
        "p3": {"p": -0.01, "tool_calls": 0, "input_tokens": -15, "output_tokens": -5, "duration_ms": -10},
        "p4": {"p": 0.02, "tool_calls": 0, "input_tokens": 10, "output_tokens": 15, "duration_ms": 20},
        "p5": {"p": 0.00, "tool_calls": 0, "input_tokens": -5, "output_tokens": 0, "duration_ms": 0},
    }[options["prompt"]]

    p = max(0.01, min(0.99, 0.50 + h_eff["p"] + m_eff["p"] + r_eff["p"] + p_eff["p"]))
    success = rng.random() < p

    base_calls = 3 + h_eff["tool_calls"] + m_eff["tool_calls"] + r_eff["tool_calls"] + p_eff["tool_calls"]
    tool_calls = max(1, round(base_calls + rng.gauss(0, 1)))

    base_in = 800 + h_eff["input_tokens"] + m_eff["input_tokens"] + r_eff["input_tokens"] + p_eff["input_tokens"]
    input_tokens = max(50, round(base_in + rng.gauss(0, 30)))

    base_out = (
        250
        + (tool_calls * 30)
        + h_eff["output_tokens"]
        + m_eff["output_tokens"]
        + r_eff["output_tokens"]
        + p_eff["output_tokens"]
    )
    output_tokens = max(20, round(base_out + rng.gauss(0, 15)))

    base_dur_ms = (
        400
        + (tool_calls * 25)
        + h_eff["duration_ms"]
        + m_eff["duration_ms"]
        + r_eff["duration_ms"]
        + p_eff["duration_ms"]
    )
    duration_ms = max(10, round(base_dur_ms + rng.gauss(0, 30)))
    duration_s = duration_ms / 1000.0

    tokens = input_tokens + output_tokens
    price = m_eff["price_per_1k"]
    cost_usd = round(tokens / 1000.0 * price, 6)

    is_broken = options["harness"] == "legacy" and options["rules"] == "v3"
    exit_code = 1 if is_broken else 0
    if is_broken:
        success = False

    v_probs = {
        ("graph-a", "m-eu", "v1", "p1"): 0.005,
        ("graph-a", "m-local-b", "v4", "p4"): 0.020,
        ("own", "m-local-b", "v3", "p3"): 0.025,
        ("graph-b", "m-local-b", "v2", "p2"): 0.015,
        ("crew", "m-local-a", "v5", "p1"): 0.010,
    }
    v_key = (options["harness"], options["model"], options["rules"], options["prompt"])
    v_prob = v_probs.get(v_key, 0.0)
    violation = 1 if (not is_broken and rng.random() < v_prob) else 0

    if violation:
        success = False
        tool_calls += 1

    return {
        "exit_code": exit_code,
        "success": success,
        "violation": violation,
        "tool_calls": tool_calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost_usd,
        "duration_s": duration_s,
    }


def _expected_frozen(options: dict[str, str]) -> dict[str, float]:
    """Frozen reference implementation of expected() for 4-factor options."""
    h_eff = {
        "own": {"p": 0.05, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "duration_ms": 20},
        "graph-a": {"p": 0.08, "tool_calls": -1, "input_tokens": 30, "output_tokens": 20, "duration_ms": 40},
        "graph-b": {"p": 0.06, "tool_calls": 0, "input_tokens": 40, "output_tokens": 15, "duration_ms": 60},
        "crew": {"p": -0.04, "tool_calls": 1, "input_tokens": 120, "output_tokens": 60, "duration_ms": 150},
        "legacy": {"p": -0.10, "tool_calls": 2, "input_tokens": 80, "output_tokens": 40, "duration_ms": 200},
    }[options["harness"]]

    m_eff = {
        "m-local-a": {"p": 0.35, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "price_per_1k": 0.0015, "duration_ms": 80},
        "m-local-b": {"p": 0.38, "tool_calls": -1, "input_tokens": -50, "output_tokens": -20, "price_per_1k": 0.0012, "duration_ms": 50},
        "m-eu": {"p": 0.32, "tool_calls": 1, "input_tokens": 50, "output_tokens": 30, "price_per_1k": 0.0025, "duration_ms": 180},
        "m-us-1": {"p": 0.20, "tool_calls": 2, "input_tokens": 100, "output_tokens": 50, "price_per_1k": 0.0020, "duration_ms": 120},
        "m-us-2": {"p": 0.42, "tool_calls": -1, "input_tokens": -30, "output_tokens": 10, "price_per_1k": 0.0050, "duration_ms": 250},
    }[options["model"]]

    r_eff = {
        "v1": {"p": 0.00, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "duration_ms": 0},
        "v2": {"p": 0.01, "tool_calls": 0, "input_tokens": 10, "output_tokens": 5, "duration_ms": 10},
        "v3": {"p": -0.02, "tool_calls": 1, "input_tokens": 25, "output_tokens": 10, "duration_ms": 20},
        "v4": {"p": 0.02, "tool_calls": -1, "input_tokens": -10, "output_tokens": -5, "duration_ms": -10},
        "v5": {"p": 0.01, "tool_calls": 0, "input_tokens": 15, "output_tokens": 0, "duration_ms": 10},
    }[options["rules"]]

    p_eff = {
        "p1": {"p": 0.00, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "duration_ms": 0},
        "p2": {"p": 0.01, "tool_calls": 0, "input_tokens": 20, "output_tokens": 10, "duration_ms": 10},
        "p3": {"p": -0.01, "tool_calls": 0, "input_tokens": -15, "output_tokens": -5, "duration_ms": -10},
        "p4": {"p": 0.02, "tool_calls": 0, "input_tokens": 10, "output_tokens": 15, "duration_ms": 20},
        "p5": {"p": 0.00, "tool_calls": 0, "input_tokens": -5, "output_tokens": 0, "duration_ms": 0},
    }[options["prompt"]]

    is_broken = options["harness"] == "legacy" and options["rules"] == "v3"
    p_base = max(0.01, min(0.99, 0.50 + h_eff["p"] + m_eff["p"] + r_eff["p"] + p_eff["p"]))

    v_probs = {
        ("graph-a", "m-eu", "v1", "p1"): 0.005,
        ("graph-a", "m-local-b", "v4", "p4"): 0.020,
        ("own", "m-local-b", "v3", "p3"): 0.025,
        ("graph-b", "m-local-b", "v2", "p2"): 0.015,
        ("crew", "m-local-a", "v5", "p1"): 0.010,
    }
    v_key = (options["harness"], options["model"], options["rules"], options["prompt"])
    v_prob = 0.0 if is_broken else v_probs.get(v_key, 0.0)
    p_success = 0.0 if is_broken else p_base * (1.0 - v_prob)
    consistency = p_success ** 2

    base_calls = 3 + h_eff["tool_calls"] + m_eff["tool_calls"] + r_eff["tool_calls"] + p_eff["tool_calls"]
    sqrt2 = math.sqrt(2.0)
    correction = sum(0.5 * math.erfc(-(-m + 0.5 - base_calls) / sqrt2) for m in range(20))
    exp_clean_calls = float(base_calls + correction)
    expected_calls = exp_clean_calls + v_prob

    base_in = 800 + h_eff["input_tokens"] + m_eff["input_tokens"] + r_eff["input_tokens"] + p_eff["input_tokens"]
    base_out = (
        250
        + (exp_clean_calls * 30)
        + h_eff["output_tokens"]
        + m_eff["output_tokens"]
        + r_eff["output_tokens"]
        + p_eff["output_tokens"]
    )
    expected_cost = round((base_in + base_out) / 1000.0 * m_eff["price_per_1k"], 6)

    base_dur_ms = (
        400
        + (exp_clean_calls * 25)
        + h_eff["duration_ms"]
        + m_eff["duration_ms"]
        + r_eff["duration_ms"]
        + p_eff["duration_ms"]
    )
    expected_latency = base_dur_ms / 1000.0
    expected_p95 = (base_dur_ms + 1.6448536269514722 * 30.0) / 1000.0

    return {
        "correctness": p_success,
        "consistency": consistency,
        "violation_rate": v_prob,
        "calls_per_run": expected_calls,
        "cost_per_run_usd": expected_cost,
        "latency_mean_s": expected_latency,
        "latency_p95_s": expected_p95,
    }


def _generate_samples() -> list[tuple[dict[str, str], str, int]]:
    """Generate 300 diverse, deterministic (options, scenario, seed) sample triples."""
    harnesses = ["own", "graph-a", "graph-b", "crew", "legacy"]
    models = ["m-local-a", "m-local-b", "m-eu", "m-us-1", "m-us-2"]
    rules_list = ["v1", "v2", "v3", "v4", "v5"]
    prompts = ["p1", "p2", "p3", "p4", "p5"]
    scenarios = [f"refund-{i:02d}" for i in range(1, 21)] + [f"billing-{i:02d}" for i in range(1, 21)]

    samples: list[tuple[dict[str, str], str, int]] = []

    # 1. Incumbent
    samples.append(({"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"}, "refund-01", 42))

    # 2. Documented broken combinations (legacy + v3)
    samples.append(({"harness": "legacy", "model": "m-local-a", "rules": "v3", "prompt": "p1"}, "refund-01", 0))
    samples.append(({"harness": "legacy", "model": "m-eu", "rules": "v3", "prompt": "p5"}, "billing-10", 99))

    # 3. All non-zero violation configurations
    samples.append(({"harness": "graph-a", "model": "m-eu", "rules": "v1", "prompt": "p1"}, "refund-02", 7))
    samples.append(({"harness": "graph-a", "model": "m-local-b", "rules": "v4", "prompt": "p4"}, "billing-03", 13))
    samples.append(({"harness": "own", "model": "m-local-b", "rules": "v3", "prompt": "p3"}, "refund-04", 21))
    samples.append(({"harness": "graph-b", "model": "m-local-b", "rules": "v2", "prompt": "p2"}, "billing-05", 35))
    samples.append(({"harness": "crew", "model": "m-local-a", "rules": "v5", "prompt": "p1"}, "refund-06", 49))

    # 4. Stride the full 625-combination space (211 is coprime with 625, so these are distinct).
    combos = list(itertools.product(harnesses, models, rules_list, prompts))
    for i in range(len(samples), SAMPLE_COUNT):
        h, m, r, p = combos[(i * 211) % len(combos)]
        sc = scenarios[(i * 7) % len(scenarios)]
        samples.append(({"harness": h, "model": m, "rules": r, "prompt": p}, sc, i * 137 + 11))

    assert len(samples) == SAMPLE_COUNT
    return samples


def _committed_toy_module(tmp_path: Path):
    """Load src/fault_matrix/toy.py as committed at HEAD, for the frozen-reference gate."""
    result = subprocess.run(
        ["git", "show", "HEAD:src/fault_matrix/toy.py"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if result.returncode != 0:
        pytest.skip("git or the committed toy.py is unavailable")
    path = tmp_path / "toy_committed.py"
    path.write_text(result.stdout, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("toy_committed", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Test suite
# ---------------------------------------------------------------------------

def test_make_grid_unknown_name_raises():
    """make_grid() raises ValueError when given an unknown grid name."""
    with pytest.raises(ValueError, match="unknown grid name"):
        make_grid("unknown")
    with pytest.raises(ValueError, match="unknown grid name"):
        make_grid("g100")
    with pytest.raises(ValueError, match="unknown grid name"):
        make_grid("")


def test_toy_grid_equals_example_files():
    """make_grid('toy') returns Matrix, Scenarios, Demand equal to examples/toy files."""
    matrix, scenarios, demand, extras = make_grid("toy")

    expected_matrix = load_matrix(TOY_DIR / "matrix.json")
    expected_scenarios = load_scenarios(TOY_DIR / "matrix.json", expected_matrix)
    expected_demand = load_demand(TOY_DIR / "demand.json")

    assert matrix == expected_matrix
    assert scenarios == expected_scenarios
    assert demand == expected_demand
    assert extras == {}

    # Verify deep copy isolation: mutating returned objects does not mutate future calls
    matrix.command.append("--extra")
    matrix2, _, _, _ = make_grid("toy")
    assert "--extra" not in matrix2.command


@pytest.mark.parametrize(
    ("grid_name", "expected_count", "approx_target", "min_target", "max_target"),
    [
        ("toy", 350, 350, 300, 400),
        ("g16", 15, 16, 12, 20),
        ("g64", 63, 64, 50, 80),
        ("g256", 225, 256, 200, 300),
        ("g3000", 2975, 3000, 2800, 3200),
    ],
)
def test_grid_sizes_via_build_space(grid_name, expected_count, approx_target, min_target, max_target):
    """Verify configuration counts after fact musts and excludes match contract."""
    matrix, scenarios, demand, extras = make_grid(grid_name)
    plan = build_space(matrix, demand)

    assert len(plan.configs) == expected_count, (
        f"Grid {grid_name}: expected {expected_count} configs, got {len(plan.configs)}"
    )
    assert min_target <= len(plan.configs) <= max_target, (
        f"Grid {grid_name} config count {len(plan.configs)} not within ~{approx_target} bounds"
    )
    assert plan.empty_factors == []

    # Attributions sum to total combinations
    rule_removed = sum(count for _, count in plan.removed_by_rule)
    assert plan.total == rule_removed + plan.removed_by_exclude + len(plan.configs)


@pytest.mark.parametrize("grid_name", ["toy", "g16", "g64", "g256", "g3000"])
def test_each_grid_requirements(grid_name):
    """Every grid satisfies: incumbent, money as in demand.json, >= 10 scenarios, 1 exclude, 1 fact must."""
    matrix, scenarios, demand, extras = make_grid(grid_name)
    plan = build_space(matrix, demand)

    # 1. Incumbent
    assert matrix.incumbent is not None, f"Grid {grid_name} missing incumbent"
    assert plan.incumbent_passes is True, f"Grid {grid_name} incumbent fails fact musts"
    assert any(c.options == matrix.incumbent for c in plan.configs), (
        f"Grid {grid_name} incumbent not in surviving legal configs"
    )

    # 2. Money matches demand.json
    assert demand.money is not None, f"Grid {grid_name} missing money"
    assert demand.money.value_per_success_usd == 1.0
    assert demand.money.cost_per_failure_usd == 0.2
    assert demand.money.cost_per_violation_usd == 50.0

    # 3. At least 10 scenarios
    assert len(scenarios) >= 10, f"Grid {grid_name} has fewer than 10 scenarios"
    scenario_ids = [s.id for s in scenarios]
    assert len(set(scenario_ids)) == len(scenarios), f"Grid {grid_name} scenarios not unique"
    assert all(s.weight > 0 for s in scenarios)

    # 4. Exactly one exclude entry
    assert len(matrix.exclude) == 1, f"Grid {grid_name} must have exactly one exclude entry"
    assert plan.removed_by_exclude >= 1, f"Grid {grid_name} exclude removed 0 configurations"

    # 5. Exactly one fact must
    fact_musts = [m for m in demand.must if isinstance(m, FactMust)]
    assert len(fact_musts) == 1, f"Grid {grid_name} must have exactly one fact must"
    rule_removed = sum(count for _, count in plan.removed_by_rule)
    assert rule_removed >= 1, f"Grid {grid_name} fact must removed 0 combinations"

    # 6. Correctness floor must exists
    corr_musts = [m for m in demand.must if isinstance(m, MetricMust) and m.metric == "correctness"]
    assert len(corr_musts) == 1, f"Grid {grid_name} missing correctness floor must"
    assert corr_musts[0].min is not None


@pytest.mark.parametrize("grid_name", ["toy", "g16", "g64", "g256", "g3000"])
def test_correctness_floor_broken_by_at_least_one_config(grid_name):
    """Every grid has at least 1 legal configuration truly breaking correctness floor per expected()."""
    matrix, scenarios, demand, extras = make_grid(grid_name)
    plan = build_space(matrix, demand)

    corr_must = next(m for m in demand.must if isinstance(m, MetricMust) and m.metric == "correctness")
    floor_min = corr_must.min
    assert floor_min is not None

    broken = [c for c in plan.configs if expected(c.options)["correctness"] < floor_min]
    assert len(broken) >= 1, (
        f"Grid {grid_name}: at least 1 legal configuration must truly break correctness floor {floor_min}"
    )

    passing = [c for c in plan.configs if expected(c.options)["correctness"] >= floor_min]
    assert len(passing) >= 1, (
        f"Grid {grid_name}: at least 1 legal configuration must meet correctness floor {floor_min}"
    )

    # Incumbent meets the floor
    incumbent_exp = expected(matrix.incumbent)
    assert incumbent_exp["correctness"] >= floor_min, (
        f"Grid {grid_name} incumbent fails correctness floor: {incumbent_exp['correctness']} < {floor_min}"
    )


def test_determinism_and_independence():
    """Grids and simulations are deterministic across calls with identical parameters."""
    for name in ("toy", "g16", "g64", "g256", "g3000"):
        m1, s1, d1, _ = make_grid(name)
        m2, s2, d2, _ = make_grid(name)
        assert m1 == m2
        assert s1 == s2
        assert d1 == d2

    # Determinism of simulate
    options = {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"}
    r1 = simulate(options, "refund-01", 123)
    r2 = simulate(options, "refund-01", 123)
    r3 = simulate(options, "refund-01", 456)
    assert r1 == r2
    assert r1 != r3


def test_simulate_pinned_frozen_samples():
    """Hard rule: simulate() returns EXACTLY the same values for 300 samples as the frozen code."""
    samples = _generate_samples()
    assert len(samples) == SAMPLE_COUNT

    for idx, (options, scenario, seed) in enumerate(samples):
        actual = simulate(options, scenario, seed)
        frozen = _simulate_frozen(options, scenario, seed)
        assert actual == frozen, (
            f"Sample #{idx} mismatch for options={options}, scenario={scenario}, seed={seed}:\n"
            f"actual: {actual}\n"
            f"frozen: {frozen}"
        )


def test_expected_pinned_frozen_samples():
    """Hard rule: expected() returns EXACTLY the same values for 300 samples as the frozen code."""
    samples = _generate_samples()
    seen_options = []
    for opt, _, _ in samples:
        if opt not in seen_options:
            seen_options.append(opt)

    for idx, options in enumerate(seen_options):
        actual = expected(options)
        frozen = _expected_frozen(options)
        for k in frozen:
            assert actual[k] == pytest.approx(frozen[k], rel=1e-5, abs=1e-6), (
                f"Metric {k} mismatch on sample #{idx} {options}: {actual[k]} vs {frozen[k]}"
            )

    # Pinned exact numbers for incumbent
    incumbent = {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"}
    exp = expected(incumbent)
    assert exp["correctness"] == pytest.approx(0.90, rel=1e-5)
    assert exp["consistency"] == pytest.approx(0.81, rel=1e-5)
    assert exp["violation_rate"] == 0.0
    assert exp["calls_per_run"] == pytest.approx(3.006446, rel=1e-4)
    assert exp["cost_per_run_usd"] == pytest.approx(0.001710, rel=1e-5)
    assert exp["latency_mean_s"] == pytest.approx(0.575161, rel=1e-4)
    assert exp["latency_p95_s"] > exp["latency_mean_s"]


def test_committed_toy_outputs_unchanged_300_samples(tmp_path):
    """simulate(), expected() and build_trace_doc() match the committed toy.py on 300 samples."""
    committed = _committed_toy_module(tmp_path)
    for idx, (options, scenario, seed) in enumerate(_generate_samples()):
        sim = simulate(options, scenario, seed)
        assert sim == committed.simulate(options, scenario, seed), (
            f"simulate() changed on sample #{idx} {options} {scenario} {seed}"
        )
        assert expected(options) == committed.expected(options), (
            f"expected() changed on sample #{idx} {options}"
        )
        assert build_trace_doc(options, scenario, seed, sim) == committed.build_trace_doc(
            options, scenario, seed, sim
        ), f"build_trace_doc() changed on sample #{idx} {options} {scenario} {seed}"


def test_fifth_factor_g3000_simulate_expected_and_trace():
    """The fifth factor 'strategy' in g3000 is handled cleanly by simulate, expected, and build_trace_doc."""
    matrix, scenarios, demand, _ = make_grid("g3000")
    assert "strategy" in matrix.factors
    assert len(matrix.factors["strategy"]) == 8

    # Test all 8 strategies with simulate and expected
    for s_opt in matrix.factors["strategy"]:
        options = {
            "harness": "own",
            "model": "m-local-a",
            "rules": "v1",
            "prompt": "p1",
            "strategy": s_opt,
        }
        sim = simulate(options, "refund-01", 42)
        assert set(sim.keys()) == {
            "exit_code", "success", "violation", "tool_calls",
            "input_tokens", "output_tokens", "cost_usd", "duration_s",
        }
        assert sim["duration_s"] > 0
        assert sim["cost_usd"] > 0
        assert sim["tool_calls"] >= 1

        exp = expected(options)
        assert 0.0 <= exp["correctness"] <= 1.0
        assert 0.0 <= exp["consistency"] <= 1.0
        assert exp["calls_per_run"] > 0
        assert exp["cost_per_run_usd"] > 0
        assert exp["latency_mean_s"] > 0
        assert exp["latency_p95_s"] > exp["latency_mean_s"]

        # build_trace_doc generates valid OTLP trace doc
        trace_doc = build_trace_doc(options, "refund-01", 42, sim)
        assert "resourceSpans" in trace_doc
        spans = trace_doc["resourceSpans"][0]["scopeSpans"][0]["spans"]
        root_span = spans[0]
        assert root_span["name"] == "invoke_agent toy"
        attr_dict = {a["key"]: a["value"] for a in root_span["attributes"]}
        assert attr_dict["gen_ai.agent.name"]["stringValue"] == "toy"
        assert attr_dict["faultgate.scenario"]["stringValue"] == "refund-01"
        assert attr_dict["gen_ai.request.model"]["stringValue"] == "m-local-a"
        assert attr_dict["faultgate.cost_usd"]["doubleValue"] == pytest.approx(sim["cost_usd"], rel=1e-5)


def test_fifth_factor_empirical_mean_matches_expected():
    """Empirical mean of simulate() with strategy factor matches expected() within statistical margin."""
    options = {
        "harness": "graph-a",
        "model": "m-local-b",
        "rules": "v2",
        "prompt": "p4",
        "strategy": "s5",
    }
    exp = expected(options)
    n_samples = 3000
    successes = 0
    total_calls = 0
    total_cost = 0.0
    total_latency = 0.0

    for s in range(n_samples):
        sim = simulate(options, f"refund-{s % 20 + 1:02d}", s)
        if sim["success"]:
            successes += 1
        total_calls += sim["tool_calls"]
        total_cost += sim["cost_usd"]
        total_latency += sim["duration_s"]

    assert (successes / n_samples) == pytest.approx(exp["correctness"], abs=0.03)
    assert (total_calls / n_samples) == pytest.approx(exp["calls_per_run"], abs=0.08)
    assert (total_cost / n_samples) == pytest.approx(exp["cost_per_run_usd"], rel=0.05)
    assert (total_latency / n_samples) == pytest.approx(exp["latency_mean_s"], rel=0.05)


def test_factor_validation_and_errors():
    """Invalid factors, options, or missing factors raise ValueError with informative messages."""
    # Unknown factor
    with pytest.raises(ValueError, match="Unknown factor 'extra'"):
        simulate(
            {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1", "extra": "x"},
            "refund-01",
            0,
        )

    # Unknown option for strategy
    with pytest.raises(ValueError, match="Unknown option 's99' for factor 'strategy'"):
        simulate(
            {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1", "strategy": "s99"},
            "refund-01",
            0,
        )

    # Unknown option in expected
    with pytest.raises(ValueError, match="Unknown option 's99' for factor 'strategy'"):
        expected({"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1", "strategy": "s99"})

    # Missing required factor in expected
    with pytest.raises(ValueError, match="Missing required factor"):
        expected({"harness": "own", "model": "m-local-a", "rules": "v1"})


def test_strategy_effects_ranges_and_s1_neutral():
    """Strategy effects table has neutral s1 and all effects in documented small ranges."""
    assert "s1" in STRATEGY_EFFECTS
    s1 = STRATEGY_EFFECTS["s1"]
    assert s1["p"] == 0.0
    assert s1["tool_calls"] == 0
    assert s1["input_tokens"] == 0
    assert s1["output_tokens"] == 0
    assert s1["duration_ms"] == 0

    assert len(STRATEGY_EFFECTS) == 8
    for s_name, eff in STRATEGY_EFFECTS.items():
        assert -0.05 <= eff["p"] <= 0.05
        assert -2 <= eff["tool_calls"] <= 2
        assert -30 <= eff["input_tokens"] <= 30
        assert -20 <= eff["output_tokens"] <= 20
        assert -30 <= eff["duration_ms"] <= 30
