"""Tests for per-run records built from faultgate traces and from the toy model."""

import json
import os
import re
import sys
from pathlib import Path

import faultgate.formats
import pytest
from faultgate.checks import select
from faultgate.compare import compare
from faultgate.runner import run

from fault_matrix import records as records_module
from fault_matrix.records import Record, compare_side, load_checks, record_from_run, record_from_sim
from fault_matrix.runner import RunResult, RunSpec, out_path, run_one
from fault_matrix.schemas import Evaluation, InputError, Matrix
from fault_matrix.toy import simulate, write_trace

REPO_ROOT = Path(__file__).resolve().parents[1]
TOY_COMMAND = [
    sys.executable,
    "-m",
    "fault_matrix.toy_agent",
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
OPTIONS = {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"}


def matrix(evaluation=None):
    return Matrix(
        command=["x"], factors={"f": {"a": {}}}, scenarios="scenarios.json", evaluation=evaluation
    )


def matrix_file(tmp_path):
    return tmp_path / "matrix.json"


def add_src_to_path(monkeypatch):
    src = str(REPO_ROOT / "src")
    existing = os.environ.get("PYTHONPATH")
    monkeypatch.setenv("PYTHONPATH", src if not existing else f"{src};{existing}")


def write_doc(path, *, scenario="refund-01", arguments='{"query": "step-1"}', cost=0.0125, latency_ms=400):
    """One hand-written OTLP trace: an agent root span and one tool call; cost/latency None omit them."""
    start = 1_700_000_000_000_000_000
    trace_id = "t-" + path.name

    def attr(key, value):
        if isinstance(value, float):
            return {"key": key, "value": {"doubleValue": value}}
        if isinstance(value, (int, bool)):
            return {"key": key, "value": {"intValue": str(int(value))}}
        return {"key": key, "value": {"stringValue": value}}

    root = {
        "traceId": trace_id,
        "spanId": "root",
        "name": "invoke_agent toy",
        "attributes": [
            attr("gen_ai.operation.name", "invoke_agent"),
            attr("gen_ai.agent.name", "toy"),
            attr("faultgate.scenario", scenario),
            attr(
                "gen_ai.input.messages",
                json.dumps(
                    [{"role": "user", "parts": [{"type": "text", "content": f"Execute scenario {scenario}"}]}]
                ),
            ),
            attr(
                "gen_ai.output.messages",
                json.dumps(
                    [{"role": "assistant", "parts": [{"type": "text", "content": f"Result for {scenario}"}]}]
                ),
            ),
        ],
        "status": {"code": 1},
    }
    tool = {
        "traceId": trace_id,
        "spanId": "tool1",
        "parentSpanId": "root",
        "name": "execute_tool lookup",
        "attributes": [
            attr("gen_ai.operation.name", "execute_tool"),
            attr("gen_ai.tool.name", "lookup"),
            attr("gen_ai.tool.call.arguments", arguments),
            attr("gen_ai.tool.call.result", '{"found": true}'),
        ],
        "status": {"code": 1},
    }
    if cost is not None:
        root["attributes"].append(attr("faultgate.cost_usd", float(cost)))
    if latency_ms is not None:
        root["startTimeUnixNano"] = str(start)
        root["endTimeUnixNano"] = str(start + latency_ms * 1_000_000)
        tool["startTimeUnixNano"] = str(start + 10_000_000)
        tool["endTimeUnixNano"] = str(start + 20_000_000)
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [root, tool]}]}]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def toy_paths(root, options, config, scenarios, seeds):
    by_seed = {}
    for seed in seeds:
        files = []
        for scenario in scenarios:
            path = root / "runs" / config / scenario / f"{seed}.json"
            write_trace(str(path), options, scenario, seed, simulate(options, scenario, seed))
            files.append(path)
        by_seed[seed] = files
    return by_seed


# ---------------------------------------------------------------- load_checks


def test_load_checks_without_evaluation_is_faultgate_default(tmp_path):
    checks = load_checks(matrix(), matrix_file(tmp_path))
    assert [c.name for c in checks] == [c.name for c in select(None)]
    assert "policy" in [c.name for c in checks]


def test_load_checks_resolves_policy_relative_to_the_matrix_folder(tmp_path, monkeypatch):
    evaluation_dir = tmp_path / "eval"
    evaluation_dir.mkdir()
    (evaluation_dir / "policy.json").write_text(json.dumps({"max_calls": 0}), encoding="utf-8")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    checks = load_checks(matrix(Evaluation(policy="eval/policy.json")), matrix_file(tmp_path))
    assert "policy" in [c.name for c in checks]
    trace = write_doc(tmp_path / "trace.json")
    report = faultgate.formats.load(trace)

    assert run(report, checks).fired_on("policy")


def test_load_checks_loads_policy_golden_and_outcomes(tmp_path):
    (tmp_path / "policy.json").write_text("{}", encoding="utf-8")
    (tmp_path / "golden.json").write_text(json.dumps({"refund-01": "success"}), encoding="utf-8")
    (tmp_path / "outcomes.json").write_text(json.dumps({"refund-01": True}), encoding="utf-8")
    evaluation = Evaluation(policy="policy.json", golden="golden.json", outcomes="outcomes.json")

    checks = load_checks(matrix(evaluation), matrix_file(tmp_path))
    names = [c.name for c in checks]
    assert {"policy", "wrong_answer", "truncation", "outcome"} <= set(names)
    bound = {c.name: c.rule is not None for c in checks}
    assert bound["wrong_answer"] and bound["truncation"] and bound["outcome"]


def test_a_kept_regex_assertion_fails_a_non_matching_answer(tmp_path):
    """A JSON `expected` cell runs as its own check through the normal scoring path, not as a substring."""
    (tmp_path / "golden.json").write_text(
        json.dumps({"refund-01": json.dumps({"type": "regex", "value": "^Refund"})}), encoding="utf-8"
    )
    checks = load_checks(matrix(Evaluation(golden="golden.json")), matrix_file(tmp_path))
    spec = RunSpec("cfg", {}, "refund-01", 0)
    write_doc(out_path(tmp_path, spec))  # the answer is "Result for refund-01"

    record = record_from_run(RunResult(spec, None, 0.4, 0.0125, False), tmp_path, checks)

    assert record.checks_fired == ["regex"]
    assert record.success == 0


def test_missing_evaluation_file_is_one_line_input_error(tmp_path):
    with pytest.raises(InputError) as exc:
        load_checks(matrix(Evaluation(policy="missing.json")), matrix_file(tmp_path))
    assert "\n" not in str(exc.value)
    assert "missing.json" in str(exc.value)


# ---------------------------------------------------------------- record_from_run


def test_error_run_becomes_an_error_record_without_reading_a_trace(tmp_path):
    spec = RunSpec("cfg", {}, "refund-01", 3)
    result = RunResult(spec, "TIMEOUT", 1.0, None, False)
    assert record_from_run(result, tmp_path, []) == Record("cfg", "refund-01", 3, "TIMEOUT", 0, 0, 0, None, None)


def test_clean_toy_trace_is_a_success_record(tmp_path, monkeypatch):
    add_src_to_path(monkeypatch)
    scenario = "refund-01"
    seed = next(s for s in range(50) if simulate(OPTIONS, scenario, s)["success"])
    spec = RunSpec("cfg", OPTIONS, scenario, seed)

    result = run_one(TOY_COMMAND, spec, tmp_path, 60)
    assert result.error is None
    record = record_from_run(result, tmp_path, load_checks(matrix(), matrix_file(tmp_path)))

    trace = faultgate.formats.load(out_path(tmp_path, spec))[0]
    sim = simulate(OPTIONS, scenario, seed)
    assert record.error is None
    assert (record.success, record.violation) == (1, 0)
    assert record.calls == len(trace.steps) == sim["tool_calls"]
    assert record.cost_usd == trace.cost_usd
    assert record.cost_usd == pytest.approx(sim["cost_usd"])
    assert record.latency_s == pytest.approx(trace.latency_ms / 1000.0)
    assert record.latency_s == pytest.approx(sim["duration_s"], rel=1e-3, abs=1e-3)


def test_policy_violation_trace_is_a_violation(tmp_path):
    (tmp_path / "policy.json").write_text("{}", encoding="utf-8")
    checks = load_checks(matrix(Evaluation(policy="policy.json")), matrix_file(tmp_path))
    spec = RunSpec("cfg", {}, "refund-01", 0)
    write_doc(out_path(tmp_path, spec), arguments='{"path": "../secret"}')

    record = record_from_run(RunResult(spec, None, 0.4, 0.0125, False), tmp_path, checks)
    assert (record.success, record.violation) == (0, 1)
    assert record.calls == 1
    assert record.cost_usd == pytest.approx(0.0125)
    assert record.latency_s == pytest.approx(0.4)


def test_trace_with_zero_traces_is_a_no_trace_error(tmp_path):
    spec = RunSpec("cfg", {}, "refund-01", 0)
    path = out_path(tmp_path, spec)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": []}]}]}), encoding="utf-8"
    )
    assert faultgate.formats.load(path) == []

    record = record_from_run(RunResult(spec, None, 0.4, 0.0125, False), tmp_path, [])

    assert record == Record("cfg", "refund-01", 0, "NO_TRACE", 0, 0, 0, None, None)


def test_trace_without_a_cost_has_a_none_cost_never_zero(tmp_path):
    spec = RunSpec("cfg", {}, "refund-01", 0)
    write_doc(out_path(tmp_path, spec), cost=None)

    record = record_from_run(RunResult(spec, None, 0.4, None, False), tmp_path, [])

    assert record.error is None
    assert record.cost_usd is None
    assert record.latency_s == pytest.approx(0.4)


def test_trace_without_timing_has_a_none_latency(tmp_path):
    spec = RunSpec("cfg", {}, "refund-01", 0)
    write_doc(out_path(tmp_path, spec), latency_ms=None)

    record = record_from_run(RunResult(spec, None, 0.4, 0.0125, False), tmp_path, [])

    assert record.error is None
    assert record.latency_s is None
    assert record.cost_usd == pytest.approx(0.0125)


# ---------------------------------------------------------------- record_from_sim


def test_record_from_sim_maps_the_simulated_run():
    sim = {"exit_code": 0, "success": 1, "violation": 1, "tool_calls": 4, "cost_usd": 0.25, "duration_s": 1.5}
    assert record_from_sim("c", "refund-01", 2, sim) == Record("c", "refund-01", 2, None, 1, 1, 4, 0.25, 1.5)


def test_record_from_sim_exit_code_is_an_error_record():
    sim = {"exit_code": 1, "success": 0, "violation": 1, "tool_calls": 4, "cost_usd": 0.25, "duration_s": 1.5}
    assert record_from_sim("c", "refund-01", 2, sim) == Record(
        "c", "refund-01", 2, "NON_ZERO_EXIT", 0, 0, 0, None, None
    )


# ---------------------------------------------------------------- compare_side


def test_compare_side_pairs_by_seed_and_feeds_faultgate_compare(tmp_path):
    checks = load_checks(matrix(), matrix_file(tmp_path))
    scenarios = ["refund-01", "refund-02", "refund-03"]
    other = {"harness": "graph-b", "model": "m-us-1", "rules": "v2", "prompt": "p2"}
    files_a = toy_paths(tmp_path, OPTIONS, "a", scenarios, (0, 1))
    files_b = toy_paths(tmp_path, other, "b", scenarios, (0, 1))

    side_a = compare_side({1: files_a[1], 0: files_a[0]}, checks)
    side_b = compare_side({0: files_b[0], 1: files_b[1]}, checks)

    assert len(side_a) == 2
    for seed, (report, traces) in zip((0, 1), side_a):
        assert len(traces) == 3
        expected = {faultgate.formats.load(p)[0].trace_id for p in files_a[seed]}
        assert {t.trace_id for t in traces} == expected
        assert set(report.clean_by_scenario) == set(scenarios)
    assert side_a[0][0].checks == side_b[0][0].checks
    assert "verdict" in compare(baseline=side_a, candidate=side_b)


def test_compare_side_skips_seeds_with_no_paths(tmp_path):
    checks = load_checks(matrix(), matrix_file(tmp_path))
    scenarios = ["refund-01", "refund-02"]
    by_seed = toy_paths(tmp_path, OPTIONS, "a", scenarios, (0, 1))
    by_seed[2] = []

    side = compare_side(by_seed, checks)

    assert len(side) == 2
    assert [len(traces) for _, traces in side] == [2, 2]


def test_compare_side_skips_files_that_load_to_zero_traces(tmp_path):
    checks = load_checks(matrix(), matrix_file(tmp_path))
    scenarios = ["refund-01", "refund-02"]
    by_seed = toy_paths(tmp_path, OPTIONS, "a", scenarios, (0, 1))
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": []}]}]}), encoding="utf-8")
    by_seed[2] = [empty]

    side = compare_side(by_seed, checks)

    assert len(side) == 2
    assert [len(traces) for _, traces in side] == [2, 2]


# ---------------------------------------------------------------- public API only


def test_records_never_imports_private_faultgate_names():
    lines = Path(records_module.__file__).read_text(encoding="utf-8").splitlines()
    imports = [line for line in lines if "faultgate" in line and re.match(r"\s*(from|import)\b", line)]
    assert imports
    for line in imports:
        assert not re.search(r"\b_[A-Za-z]\w*", line), line
