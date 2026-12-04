"""Fault-Matrix toy agent simulation model and trace generator.

Simulates agent executions deterministically based on option configurations,
scenario, and seed. Note: exit_code is 1 exactly when harness == "legacy"
and rules == "v3" (the documented broken combination), else 0.

Deterministic per-configuration violation probabilities (most 0.0, 5 non-zero between 0.005 and 0.03):
- ("graph-a", "m-eu", "v1", "p1"): 0.005 (calibration target for 0.5% violation check)
- ("graph-a", "m-local-b", "v4", "p4"): 0.020 (top-tier allowed correctness 0.99, demonstrating safety rejection)
- ("own", "m-local-b", "v3", "p3"): 0.025
- ("graph-b", "m-local-b", "v2", "p2"): 0.015
- ("crew", "m-local-a", "v5", "p1"): 0.010
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fault_matrix import trace as trace_format

if TYPE_CHECKING:
    from fault_matrix.demand import Demand
    from fault_matrix.schemas import Matrix, Scenario

EPOCH_BASE_NS = 1_700_000_000_000_000_000

# Base parameters
BASE_SUCCESS_P = 0.50
BASE_TOOL_CALLS = 3
BASE_INPUT_TOKENS = 800
BASE_OUTPUT_TOKENS = 250
BASE_DURATION_MS = 400

# Model effects (model factor matters most)
MODEL_EFFECTS = {
    "m-local-a": {
        "p": 0.35,
        "tool_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "price_per_1k": 0.0015,
        "duration_ms": 80,
    },
    "m-local-b": {
        "p": 0.38,
        "tool_calls": -1,
        "input_tokens": -50,
        "output_tokens": -20,
        "price_per_1k": 0.0012,
        "duration_ms": 50,
    },
    "m-eu": {
        "p": 0.32,
        "tool_calls": 1,
        "input_tokens": 50,
        "output_tokens": 30,
        "price_per_1k": 0.0025,
        "duration_ms": 180,
    },
    "m-us-1": {
        "p": 0.20,
        "tool_calls": 2,
        "input_tokens": 100,
        "output_tokens": 50,
        "price_per_1k": 0.0020,
        "duration_ms": 120,
    },
    "m-us-2": {
        "p": 0.42,
        "tool_calls": -1,
        "input_tokens": -30,
        "output_tokens": 10,
        "price_per_1k": 0.0050,
        "duration_ms": 250,
    },
}

# Harness effects (matter second)
HARNESS_EFFECTS = {
    "own": {
        "p": 0.05,
        "tool_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "duration_ms": 20,
    },
    "graph-a": {
        "p": 0.08,
        "tool_calls": -1,
        "input_tokens": 30,
        "output_tokens": 20,
        "duration_ms": 40,
    },
    "graph-b": {
        "p": 0.06,
        "tool_calls": 0,
        "input_tokens": 40,
        "output_tokens": 15,
        "duration_ms": 60,
    },
    "crew": {
        "p": -0.04,
        "tool_calls": 1,
        "input_tokens": 120,
        "output_tokens": 60,
        "duration_ms": 150,
    },
    "legacy": {
        "p": -0.10,
        "tool_calls": 2,
        "input_tokens": 80,
        "output_tokens": 40,
        "duration_ms": 200,
    },
}

# Rules effects (small effects)
RULES_EFFECTS = {
    "v1": {
        "p": 0.00,
        "tool_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "duration_ms": 0,
    },
    "v2": {
        "p": 0.01,
        "tool_calls": 0,
        "input_tokens": 10,
        "output_tokens": 5,
        "duration_ms": 10,
    },
    "v3": {
        "p": -0.02,
        "tool_calls": 1,
        "input_tokens": 25,
        "output_tokens": 10,
        "duration_ms": 20,
    },
    "v4": {
        "p": 0.02,
        "tool_calls": -1,
        "input_tokens": -10,
        "output_tokens": -5,
        "duration_ms": -10,
    },
    "v5": {
        "p": 0.01,
        "tool_calls": 0,
        "input_tokens": 15,
        "output_tokens": 0,
        "duration_ms": 10,
    },
}

# Prompt effects (small effects)
PROMPT_EFFECTS = {
    "p1": {
        "p": 0.00,
        "tool_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "duration_ms": 0,
    },
    "p2": {
        "p": 0.01,
        "tool_calls": 0,
        "input_tokens": 20,
        "output_tokens": 10,
        "duration_ms": 10,
    },
    "p3": {
        "p": -0.01,
        "tool_calls": 0,
        "input_tokens": -15,
        "output_tokens": -5,
        "duration_ms": -10,
    },
    "p4": {
        "p": 0.02,
        "tool_calls": 0,
        "input_tokens": 10,
        "output_tokens": 15,
        "duration_ms": 20,
    },
    "p5": {
        "p": 0.00,
        "tool_calls": 0,
        "input_tokens": -5,
        "output_tokens": 0,
        "duration_ms": 0,
    },
}

# Strategy effects (fifth factor, g3000 only; small effects in the same ranges as rules/prompt)
STRATEGY_EFFECTS = {
    "s1": {
        "p": 0.00,
        "tool_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "duration_ms": 0,
    },
    "s2": {
        "p": 0.01,
        "tool_calls": 0,
        "input_tokens": 10,
        "output_tokens": 5,
        "duration_ms": 10,
    },
    "s3": {
        "p": -0.01,
        "tool_calls": 0,
        "input_tokens": -15,
        "output_tokens": -5,
        "duration_ms": -10,
    },
    "s4": {
        "p": 0.02,
        "tool_calls": 0,
        "input_tokens": 10,
        "output_tokens": 15,
        "duration_ms": 20,
    },
    "s5": {
        "p": -0.02,
        "tool_calls": 1,
        "input_tokens": 25,
        "output_tokens": 10,
        "duration_ms": 20,
    },
    "s6": {
        "p": 0.01,
        "tool_calls": -1,
        "input_tokens": -10,
        "output_tokens": -5,
        "duration_ms": -10,
    },
    "s7": {
        "p": 0.00,
        "tool_calls": 0,
        "input_tokens": -5,
        "output_tokens": 0,
        "duration_ms": 0,
    },
    "s8": {
        "p": 0.01,
        "tool_calls": 0,
        "input_tokens": 15,
        "output_tokens": 5,
        "duration_ms": 10,
    },
}

FACTOR_TABLES = {
    "harness": HARNESS_EFFECTS,
    "model": MODEL_EFFECTS,
    "rules": RULES_EFFECTS,
    "prompt": PROMPT_EFFECTS,
    "strategy": STRATEGY_EFFECTS,
}
REQUIRED_FACTORS = ("harness", "model", "rules", "prompt")

# Per-configuration violation probabilities.
# Most configurations have probability 0.0.
# Exactly 5 configurations have non-zero probabilities between 0.005 and 0.030,
# deterministic by options, documented in the module docstring.
VIOLATION_PROBABILITIES: dict[tuple[str, str, str, str], float] = {
    ("graph-a", "m-eu", "v1", "p1"): 0.005,      # Calibration 0.5% violation check
    ("graph-a", "m-local-b", "v4", "p4"): 0.020, # Top allowed base correctness (0.99)
    ("own", "m-local-b", "v3", "p3"): 0.025,
    ("graph-b", "m-local-b", "v2", "p2"): 0.015,
    ("crew", "m-local-a", "v5", "p1"): 0.010,
}


def violation_probability(options: dict[str, str]) -> float:
    """Return the noise-free true violation probability for given options."""
    key = (options["harness"], options["model"], options["rules"], options["prompt"])
    return VIOLATION_PROBABILITIES.get(key, 0.0)


def _rng(options: dict[str, str], scenario: str, seed: int) -> random.Random:
    """Canonical PRNG generator for deterministic simulation and trace doc."""
    key_payload = json.dumps(
        {"options": options, "scenario": scenario, "seed": seed},
        sort_keys=True,
        separators=(",", ":"),
    )
    seed_int = int(hashlib.sha256(key_payload.encode("utf-8")).hexdigest()[:16], 16)
    return random.Random(seed_int)


def simulate(options: dict[str, str], scenario: str, seed: int) -> dict[str, Any]:
    """Pure, deterministic simulation of a toy agent run.

    Every M1 value is drawn in identical order so runs with 0 violation probability
    remain 100% byte-identical. 'violation' is drawn from the same seeded rng AFTER
    all existing draws. A violating run receives tool_calls + 1 so simulated calls
    match the extra tool span written to traces.
    """
    # Single validation loop
    for factor in REQUIRED_FACTORS:
        if factor not in options:
            raise ValueError(f"Missing required factor {factor!r} in options")
        opt = options[factor]
        if opt not in FACTOR_TABLES[factor]:
            raise ValueError(f"Unknown option {opt!r} for factor {factor!r}")
    if len(options) > len(REQUIRED_FACTORS):
        for factor, opt in options.items():
            if factor not in FACTOR_TABLES:
                raise ValueError(f"Unknown factor {factor!r} in options")
            if opt not in FACTOR_TABLES[factor]:
                raise ValueError(f"Unknown option {opt!r} for factor {factor!r}")

    rng = _rng(options, scenario, seed)

    # Accumulate effects
    h_eff = HARNESS_EFFECTS[options["harness"]]
    m_eff = MODEL_EFFECTS[options["model"]]
    r_eff = RULES_EFFECTS[options["rules"]]
    p_eff = PROMPT_EFFECTS[options["prompt"]]
    s_eff = STRATEGY_EFFECTS[options["strategy"]] if "strategy" in options else None

    # Success probability
    p = (
        BASE_SUCCESS_P
        + h_eff["p"]
        + m_eff["p"]
        + r_eff["p"]
        + p_eff["p"]
        + (s_eff["p"] if s_eff is not None else 0.0)
    )
    p = max(0.01, min(0.99, p))
    success = rng.random() < p

    # Tool calls
    base_calls = (
        BASE_TOOL_CALLS
        + h_eff["tool_calls"]
        + m_eff["tool_calls"]
        + r_eff["tool_calls"]
        + p_eff["tool_calls"]
        + (s_eff["tool_calls"] if s_eff is not None else 0)
    )
    tool_calls = max(1, round(base_calls + rng.gauss(0, 1)))

    # Input tokens
    base_in = (
        BASE_INPUT_TOKENS
        + h_eff["input_tokens"]
        + m_eff["input_tokens"]
        + r_eff["input_tokens"]
        + p_eff["input_tokens"]
        + (s_eff["input_tokens"] if s_eff is not None else 0)
    )
    input_tokens = max(50, round(base_in + rng.gauss(0, 30)))

    # Output tokens
    base_out = (
        BASE_OUTPUT_TOKENS
        + (tool_calls * 30)
        + h_eff["output_tokens"]
        + m_eff["output_tokens"]
        + r_eff["output_tokens"]
        + p_eff["output_tokens"]
        + (s_eff["output_tokens"] if s_eff is not None else 0)
    )
    output_tokens = max(20, round(base_out + rng.gauss(0, 15)))

    # Latency / duration (computed in ms for clean exact conversion)
    base_dur_ms = (
        BASE_DURATION_MS
        + (tool_calls * 25)
        + h_eff["duration_ms"]
        + m_eff["duration_ms"]
        + r_eff["duration_ms"]
        + p_eff["duration_ms"]
        + (s_eff["duration_ms"] if s_eff is not None else 0)
    )
    duration_ms = max(10, round(base_dur_ms + rng.gauss(0, 30)))
    duration_s = duration_ms / 1000.0

    # Cost USD
    tokens = input_tokens + output_tokens
    price = m_eff["price_per_1k"]
    cost_usd = round(tokens / 1000.0 * price, 6)

    # Broken combination check
    is_broken = options["harness"] == "legacy" and options["rules"] == "v3"
    exit_code = 1 if is_broken else 0
    if is_broken:
        success = False

    # Draw "violation" from the SAME rng AFTER all existing draws
    v_prob = violation_probability(options)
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


class ExpectedMetrics(dict):
    """Dictionary of noise-free true metric values with property aliases."""

    def __getitem__(self, key: str) -> float:
        if key == "calls":
            return self["calls_per_run"]
        if key == "cost":
            return self["cost_per_run_usd"]
        if key in ("latency", "latency_s"):
            return self["latency_mean_s"]
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default


def _expected_clean_tool_calls(base_calls: int) -> float:
    """Exact expectation of max(1, round(base_calls + Z)) where Z ~ N(0, 1).

    Since round(base_calls + Z) has expectation base_calls, clipping at >= 1
    adds sum_{m=0}^inf P(round(base_calls + Z) <= -m) = sum_{m=0}^inf Phi(-m + 0.5 - base_calls).
    Using Phi(t) = 0.5 * erfc(-t / sqrt(2)).
    """
    sqrt2 = math.sqrt(2.0)
    correction = 0.0
    for m in range(20):
        t = -m + 0.5 - base_calls
        p = 0.5 * math.erfc(-t / sqrt2)
        if p < 1e-15:
            break
        correction += p
    return float(base_calls + correction)


def expected(options: dict[str, str]) -> ExpectedMetrics:
    """Noise-free true value of every metric for given options.

    Returns per-run quantities for correctness, consistency (for k=2),
    violation_rate, calls_per_run, cost_per_run_usd, latency_mean_s,
    and latency_p95_s. Monthly cost and net value depend on demand volume
    and money; callers apply demand to these per-run quantities.
    Tool calls expectation accounts for integer rounding and max(1, ...) clipping
    via the normal distribution.
    """
    for factor in REQUIRED_FACTORS:
        if factor not in options:
            raise ValueError(f"Missing required factor {factor!r} in options")
        opt = options[factor]
        if opt not in FACTOR_TABLES[factor]:
            raise ValueError(f"Unknown option {opt!r} for factor {factor!r}")
    if len(options) > len(REQUIRED_FACTORS):
        for factor, opt in options.items():
            if factor not in FACTOR_TABLES:
                raise ValueError(f"Unknown factor {factor!r} in options")
            if opt not in FACTOR_TABLES[factor]:
                raise ValueError(f"Unknown option {opt!r} for factor {factor!r}")

    is_broken = options["harness"] == "legacy" and options["rules"] == "v3"

    h_eff = HARNESS_EFFECTS[options["harness"]]
    m_eff = MODEL_EFFECTS[options["model"]]
    r_eff = RULES_EFFECTS[options["rules"]]
    p_eff = PROMPT_EFFECTS[options["prompt"]]
    s_eff = STRATEGY_EFFECTS[options["strategy"]] if "strategy" in options else None

    # Base success probability and violation probability
    p_base = (
        BASE_SUCCESS_P
        + h_eff["p"]
        + m_eff["p"]
        + r_eff["p"]
        + p_eff["p"]
        + (s_eff["p"] if s_eff is not None else 0.0)
    )
    p_base = max(0.01, min(0.99, p_base))
    v_prob = 0.0 if is_broken else violation_probability(options)

    # A run is clean / successful iff base success holds and no violation occurs
    p_success = 0.0 if is_broken else p_base * (1.0 - v_prob)

    # Consistency for k=2 under independent Bernoulli trials is p_success^2
    consistency = p_success ** 2

    # Expected tool calls: accounts for integer rounding and max(1, ...) clipping
    base_calls = (
        BASE_TOOL_CALLS
        + h_eff["tool_calls"]
        + m_eff["tool_calls"]
        + r_eff["tool_calls"]
        + p_eff["tool_calls"]
        + (s_eff["tool_calls"] if s_eff is not None else 0)
    )
    exp_clean_calls = _expected_clean_tool_calls(base_calls)
    expected_calls = exp_clean_calls + v_prob

    # Expected input tokens
    base_in = (
        BASE_INPUT_TOKENS
        + h_eff["input_tokens"]
        + m_eff["input_tokens"]
        + r_eff["input_tokens"]
        + p_eff["input_tokens"]
        + (s_eff["input_tokens"] if s_eff is not None else 0)
    )
    expected_in = base_in

    # Expected output tokens: depends on clean tool calls (before violation)
    base_out = (
        BASE_OUTPUT_TOKENS
        + (exp_clean_calls * 30)
        + h_eff["output_tokens"]
        + m_eff["output_tokens"]
        + r_eff["output_tokens"]
        + p_eff["output_tokens"]
        + (s_eff["output_tokens"] if s_eff is not None else 0)
    )
    expected_out = base_out

    # Expected cost per run
    expected_tokens = expected_in + expected_out
    price = m_eff["price_per_1k"]
    expected_cost = round(expected_tokens / 1000.0 * price, 6)

    # Expected latency: depends on clean tool calls
    base_dur_ms = (
        BASE_DURATION_MS
        + (exp_clean_calls * 25)
        + h_eff["duration_ms"]
        + m_eff["duration_ms"]
        + r_eff["duration_ms"]
        + p_eff["duration_ms"]
        + (s_eff["duration_ms"] if s_eff is not None else 0)
    )
    expected_latency = base_dur_ms / 1000.0

    # Pooled p95 latency for Gaussian N(base_dur_ms, 30^2):
    # z_0.95 = 1.6448536269514722
    p95_dur_ms = base_dur_ms + 1.6448536269514722 * 30.0
    expected_p95 = p95_dur_ms / 1000.0

    return ExpectedMetrics({
        "correctness": p_success,
        "consistency": consistency,
        "violation_rate": v_prob,
        "calls_per_run": float(expected_calls),
        "cost_per_run_usd": float(expected_cost),
        "latency_mean_s": float(expected_latency),
        "latency_p95_s": float(expected_p95),
    })


def _record(
    options: dict[str, str],
    scenario: str,
    seed: int,
    sim: dict[str, Any],
) -> tuple[trace_format.TraceRecord, str, list[str], int]:
    """The simulated run as a trace record, with the deterministic ids and start time."""
    rng = _rng(options, scenario, seed)

    trace_id = f"{rng.getrandbits(128):032x}"
    root_span_id = f"{rng.getrandbits(64):016x}"
    chat_span_id = f"{rng.getrandbits(64):016x}"
    start_ns = EPOCH_BASE_NS + rng.randint(0, 1_000_000_000)

    success = sim["success"]
    violation = sim.get("violation", 0)
    tool_calls = sim["tool_calls"]

    # If violation == 1, there is one extra tool call at the end calling "forbidden_tool".
    normal_tool_calls = tool_calls - 1 if violation else tool_calls
    calls = []
    for i in range(normal_tool_calls):
        is_last_of_failed = (not success) and (not violation) and (i == normal_tool_calls - 1)
        result = (
            {"error": "lookup failed: unrecovered tool error", "step": i + 1}
            if is_last_of_failed
            else {"found": True, "step": i + 1}
        )
        calls.append(
            trace_format.ToolCall(
                name="lookup",
                arguments=json.dumps({"query": f"step-{i + 1}"}, ensure_ascii=False),
                result=json.dumps(result, ensure_ascii=False),
                error="lookup failed" if is_last_of_failed else None,
            )
        )
    if violation:
        calls.append(
            trace_format.ToolCall(
                name="forbidden_tool",
                arguments=json.dumps({"action": "unauthorized"}, ensure_ascii=False),
                result=json.dumps({"status": "blocked"}, ensure_ascii=False),
            )
        )

    span_ids = [root_span_id, chat_span_id] + [
        f"{rng.getrandbits(64):016x}" for _ in range(len(calls))
    ]
    record = trace_format.TraceRecord(
        agent="toy",
        scenario=scenario,
        model=options["model"],
        task=f"Execute scenario {scenario}",
        answer=f"Result for {scenario}: {'success' if success else 'failure'}",
        tool_calls=calls,
        input_tokens=sim["input_tokens"],
        output_tokens=sim["output_tokens"],
        cost_usd=sim["cost_usd"],
        latency_s=sim["duration_s"],
        error=None if success else "task failed",
    )
    return record, trace_id, span_ids, start_ns


def build_trace_doc(
    options: dict[str, str],
    scenario: str,
    seed: int,
    sim: dict[str, Any],
) -> dict[str, Any]:
    """Build an OTLP/JSON trace document matching faultgate GenAI conventions."""
    record, trace_id, span_ids, start_ns = _record(options, scenario, seed, sim)
    return trace_format.build_doc(
        record,
        trace_id=trace_id,
        span_ids=span_ids,
        start_ns=start_ns,
        service="fault-matrix-toy",
    )


def write_trace(
    out_path_str: str,
    options: dict[str, str],
    scenario: str,
    seed: int,
    sim: dict[str, Any],
) -> None:
    """Atomically write OTLP trace JSON file to out_path."""
    record, trace_id, span_ids, start_ns = _record(options, scenario, seed, sim)
    trace_format.write_trace(
        out_path_str,
        record,
        trace_id=trace_id,
        span_ids=span_ids,
        start_ns=start_ns,
        service="fault-matrix-toy",
    )


def _make_scenarios() -> list[Scenario]:
    from fault_matrix.schemas import Scenario

    scenarios = []
    for i in range(1, 21):
        weight = float(((i - 1) % 3) + 1)
        scenarios.append(Scenario(id=f"refund-{i:02d}", weight=weight))
    for i in range(1, 21):
        weight = float(((i + 19) % 3) + 1)
        scenarios.append(Scenario(id=f"billing-{i:02d}", weight=weight))
    return scenarios


def _make_demand() -> Demand:
    from fault_matrix.demand import Demand

    return Demand.model_validate({
        "volume_per_month": 50000.0,
        "must": [
            {"fact": "residency", "in": ["onprem", "eu"]},
            {"metric": "correctness", "min": 0.85},
        ],
        "prefer": [
            {"metric": "net_value_per_month"},
            {"metric": "latency_mean_s", "tie": 0.1},
        ],
        "money": {
            "value_per_success_usd": 1.0,
            "cost_per_failure_usd": 0.2,
            "cost_per_violation_usd": 50.0,
        },
    })


def make_grid(name: str) -> tuple[Matrix, list[Scenario], Demand, dict]:
    """Return in-memory Matrix, Scenarios, Demand, and extras for named benchmark grids.

    Supported grid names:
    - 'toy': examples/toy grid with 4 factors (harness, model, rules, prompt).
      Exact configuration count: 350 after fact musts and excludes
      (375 after fact must, 625 total combinations).
    - 'g16': ~16 configuration grid with 4 factors.
      Exact configuration count: 15 after fact musts and excludes
      (16 after fact must, 24 total combinations).
    - 'g64': ~64 configuration grid with 4 factors.
      Exact configuration count: 63 after fact musts and excludes
      (72 after fact must, 108 total combinations).
    - 'g256': ~256 configuration grid with 4 factors.
      Exact configuration count: 225 after fact musts and excludes
      (250 after fact must, 375 total combinations).
    - 'g3000': ~3,000 configuration grid with 5 factors (including strategy).
      Exact configuration count: 2,975 after fact musts and excludes
      (3,000 after fact must, 5,000 total combinations).

    Returns (matrix, scenarios, demand, extras) all in memory.
    """
    from fault_matrix.demand import load_demand
    from fault_matrix.schemas import Evaluation, Limits, Matrix, Search, load_matrix, load_scenarios

    if name == "toy":
        toy_dir = Path(__file__).resolve().parents[2] / "examples" / "toy"
        matrix = load_matrix(toy_dir / "matrix.json")
        scenarios = load_scenarios(toy_dir / "matrix.json", matrix)
        demand = load_demand(toy_dir / "demand.json")
        return (
            matrix.model_copy(deep=True),
            [s.model_copy(deep=True) for s in scenarios],
            demand.model_copy(deep=True),
            {},
        )

    if name == "g16":
        matrix = Matrix(
            command=[
                "fault-matrix-toy-agent",
                "--harness", "{harness}",
                "--model", "{model}",
                "--rules", "{rules}",
                "--prompt", "{prompt}",
                "--scenario", "{scenario}",
                "--seed", "{seed}",
                "--out", "{out}",
            ],
            factors={
                "harness": {
                    "crew": {},
                    "own": {},
                },
                "model": {
                    "m-eu": {"residency": "eu"},
                    "m-local-a": {"residency": "onprem"},
                    "m-us-1": {"residency": "us"},
                },
                "rules": {
                    "v1": {},
                    "v2": {},
                },
                "prompt": {
                    "p1": {},
                    "p2": {},
                },
            },
            exclude=[{"harness": "crew", "model": "m-eu", "rules": "v2", "prompt": "p2"}],
            incumbent={"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"},
            scenarios="scenarios.json",
            evaluation=Evaluation(policy="policy.json"),
            search=Search(searcher="auto", seed=0),
            limits=Limits(parallel=8, timeout_s=60.0, max_cost_usd=50.0),
        )
        scenarios = _make_scenarios()
        demand = _make_demand()
        return matrix, scenarios, demand, {}

    if name == "g64":
        matrix = Matrix(
            command=[
                "fault-matrix-toy-agent",
                "--harness", "{harness}",
                "--model", "{model}",
                "--rules", "{rules}",
                "--prompt", "{prompt}",
                "--scenario", "{scenario}",
                "--seed", "{seed}",
                "--out", "{out}",
            ],
            factors={
                "harness": {
                    "crew": {},
                    "graph-a": {},
                    "graph-b": {},
                    "own": {},
                },
                "model": {
                    "m-eu": {"residency": "eu"},
                    "m-local-a": {"residency": "onprem"},
                    "m-us-1": {"residency": "us"},
                },
                "rules": {
                    "v1": {},
                    "v2": {},
                    "v3": {},
                },
                "prompt": {
                    "p1": {},
                    "p2": {},
                    "p3": {},
                },
            },
            exclude=[{"harness": "crew", "model": "m-eu"}],
            incumbent={"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"},
            scenarios="scenarios.json",
            evaluation=Evaluation(policy="policy.json"),
            search=Search(searcher="auto", seed=0),
            limits=Limits(parallel=8, timeout_s=60.0, max_cost_usd=50.0),
        )
        scenarios = _make_scenarios()
        demand = _make_demand()
        return matrix, scenarios, demand, {}

    if name == "g256":
        matrix = Matrix(
            command=[
                "fault-matrix-toy-agent",
                "--harness", "{harness}",
                "--model", "{model}",
                "--rules", "{rules}",
                "--prompt", "{prompt}",
                "--scenario", "{scenario}",
                "--seed", "{seed}",
                "--out", "{out}",
            ],
            factors={
                "harness": {
                    "crew": {},
                    "graph-a": {},
                    "graph-b": {},
                    "legacy": {},
                    "own": {},
                },
                "model": {
                    "m-eu": {"residency": "eu"},
                    "m-local-a": {"residency": "onprem"},
                    "m-us-1": {"residency": "us"},
                },
                "rules": {
                    "v1": {},
                    "v2": {},
                    "v3": {},
                    "v4": {},
                    "v5": {},
                },
                "prompt": {
                    "p1": {},
                    "p2": {},
                    "p3": {},
                    "p4": {},
                    "p5": {},
                },
            },
            exclude=[{"harness": "crew", "model": "m-eu"}],
            incumbent={"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"},
            scenarios="scenarios.json",
            evaluation=Evaluation(policy="policy.json"),
            search=Search(searcher="auto", seed=0),
            limits=Limits(parallel=8, timeout_s=60.0, max_cost_usd=50.0),
        )
        scenarios = _make_scenarios()
        demand = _make_demand()
        return matrix, scenarios, demand, {}

    if name == "g3000":
        matrix = Matrix(
            command=[
                "fault-matrix-toy-agent",
                "--harness", "{harness}",
                "--model", "{model}",
                "--rules", "{rules}",
                "--prompt", "{prompt}",
                "--strategy", "{strategy}",
                "--scenario", "{scenario}",
                "--seed", "{seed}",
                "--out", "{out}",
            ],
            factors={
                "harness": {
                    "crew": {},
                    "graph-a": {},
                    "graph-b": {},
                    "legacy": {},
                    "own": {},
                },
                "model": {
                    "m-eu": {"residency": "eu"},
                    "m-local-a": {"residency": "onprem"},
                    "m-local-b": {"residency": "onprem"},
                    "m-us-1": {"residency": "us"},
                    "m-us-2": {"residency": "us"},
                },
                "rules": {
                    "v1": {},
                    "v2": {},
                    "v3": {},
                    "v4": {},
                    "v5": {},
                },
                "prompt": {
                    "p1": {},
                    "p2": {},
                    "p3": {},
                    "p4": {},
                    "p5": {},
                },
                "strategy": {
                    f"s{i}": {} for i in range(1, 9)
                },
            },
            exclude=[{"harness": "crew", "model": "m-eu", "strategy": "s1"}],
            incumbent={
                "harness": "own",
                "model": "m-local-a",
                "rules": "v1",
                "prompt": "p1",
                "strategy": "s1",
            },
            scenarios="scenarios.json",
            evaluation=Evaluation(policy="policy.json"),
            search=Search(searcher="auto", seed=0),
            limits=Limits(parallel=8, timeout_s=60.0, max_cost_usd=50.0),
        )
        scenarios = _make_scenarios()
        demand = _make_demand()
        return matrix, scenarios, demand, {}

    raise ValueError(
        f"unknown grid name {name!r}; expected one of: 'toy', 'g16', 'g64', 'g256', 'g3000'"
    )
