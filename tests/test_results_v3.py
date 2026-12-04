"""Tests for Fault-Matrix results schema_version 3 (Task B)."""

from __future__ import annotations

import json
from pathlib import Path
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from fault_matrix.cli import app, _make_none_results
from fault_matrix.demand import KNOWN_METRICS, Demand, load_demand
from fault_matrix.metrics import KIND, UNIT, metric_info
from fault_matrix.records import (
    Record as DataRecord,
    load_checks,
    record_from_run,
    record_from_sim,
)
from fault_matrix.results import (
    ConfirmationResult,
    ConfigurationEntry,
    Counts,
    FactorEffects,
    FactorLeftOut,
    FactorOptionEffect,
    InputError,
    Inputs,
    LeaderboardRow,
    MetricInfo,
    MustResult,
    Recommendation,
    Record,
    Results,
    SEARCH_LOG_STATUSES,
    SearcherInfo,
    parse_results,
    read_results,
    write_results,
)
from fault_matrix.runner import RunResult, RunSpec, out_path
from fault_matrix.schemas import Evaluation, Matrix, load_matrix
from fault_matrix.space import all_configurations, build_space, config_id

REPO_ROOT = Path(__file__).resolve().parents[1]
TOY_DIR = REPO_ROOT / "examples" / "toy"


def _make_v3_results() -> Results:
    """Helper to build a complete Results object for schema_version 3."""
    return Results(
        schema_version=3,
        inputs=Inputs(
            sha256={
                "matrix": "a" * 64,
                "demand": "b" * 64,
                "scenarios": "c" * 64,
                "policy": "d" * 64,
            },
            demand={"volume_per_month": 50000, "prefer": [{"metric": "correctness"}]},
            weights={"sc-1": 1.0},
            race=["sc-1"],
            held_out=["h-1"],
            seed=42,
            faultgate_version="0.5.0",
            fault_matrix_version="0.1.0",
            created_utc="2026-11-14T12:00:00Z",
        ),
        counts=Counts(
            combinations=100,
            removed_by_fact_must=20,
            removed_by_exclude=10,
            configurations=70,
            incompatible_smoke=5,
            race_scenarios=20,
            held_out_scenarios=8,
            runs_race=200,
            runs_confirm=48,
            runs_started=248,
            runs_cached=12,
        ),
        outcome="RECOMMEND",
        recommendation=Recommendation(
            config_id="cfg-1",
            options={"model": "m1", "rules": "r1"},
            keep_incumbent=False,
            message="Recommended cfg-1 over incumbent",
        ),
        confirmation=ConfirmationResult(
            verdict="SHIP",
            baseline="cfg-0",
            message="Passed held-out confirmation",
            compare={"diff": {"correctness": 0.05}},
        ),
        leaderboard=[
            LeaderboardRow(
                config_id="cfg-1",
                options={"model": "m1", "rules": "r1"},
                metrics={
                    "correctness": 0.9,
                    "consistency": 0.85,
                    "violation_rate": 0.0,
                    "calls_per_run": 3.2,
                    "cost_per_run_usd": 0.012,
                    "monthly_cost_usd": 600.0,
                    "latency_mean_s": 1.45,
                    "latency_p95_s": 2.1,
                    "net_value_per_month": None,
                },
                intervals={
                    "correctness": [0.85, 0.95],
                    "calls_per_run": [3.0, 3.4],
                },
                musts=[
                    MustResult(
                        must="correctness",
                        status="met",
                        point=0.9,
                        lo=0.85,
                        hi=0.95,
                    ),
                ],
                all_met=True,
                tie_group=1,
                rank=1,
            ),
        ],
        incumbent=LeaderboardRow(
            config_id="cfg-0",
            options={"model": "m0", "rules": "r0"},
            metrics={"correctness": 0.82},
            intervals={"correctness": [0.78, 0.86]},
            musts=[],
            all_met=True,
            tie_group=2,
            rank=2,
        ),
        factor_effects=FactorEffects(
            factors={
                "model": FactorOptionEffect(
                    by_option={"m0": 0.82, "m1": 0.9},
                    range=0.08,
                )
            },
            metric="correctness",
            note="indicative",
        ),
        search_log={
            "cfg-1": {"status": "survived", "round": 3, "reason": "winner"},
            "cfg-2": {"status": "lost to leader", "round": 1, "reason": "inferior"},
        },
        records=[
            Record(
                config_id="cfg-1",
                scenario="sc-1",
                seed=0,
                error=None,
                success=1,
                violation=0,
                calls=3,
                cost_usd=0.012,
                latency_s=1.45,
                checks_fired=["policy"],
            ),
        ],
        warnings=["minor test warning"],
        provisional=False,
        configurations=[
            ConfigurationEntry(
                config_id="0123456789abcdef",
                options={"model": "m0", "rules": "r0"},
                facts={"model": {"residency": "onprem"}},
                excluded=False,
            ),
            ConfigurationEntry(
                config_id="fedcba9876543210",
                options={"model": "m1", "rules": "r1"},
                facts={"model": {"residency": "us"}},
                excluded=True,
            ),
        ],
        metrics=[MetricInfo(**m) for m in metric_info()],
    )


def write_doc(path: Path, *, scenario="refund-01", arguments='{"query": "step-1"}', cost=0.0125, latency_ms=400):
    """Helper writing one hand-written OTLP trace."""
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
                json.dumps([{"role": "user", "parts": [{"type": "text", "content": f"Scenario {scenario}"}]}]),
            ),
            attr(
                "gen_ai.output.messages",
                json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": f"Result {scenario}"}]}]),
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


# ------------------------------------------------------------------ 1. v3 round trip


def test_v3_round_trip(tmp_path: Path):
    """Writing a full Results v3 object and reading it back preserves all fields and types."""
    results = _make_v3_results()
    out_file = tmp_path / "results_v3.json"

    write_results(out_file, results)
    loaded = read_results(out_file)

    assert loaded == results
    assert loaded.schema_version == 3
    assert len(loaded.configurations) == 2
    assert loaded.configurations[0].config_id == "0123456789abcdef"
    assert loaded.configurations[0].options == {"model": "m0", "rules": "r0"}
    assert loaded.configurations[0].facts == {"model": {"residency": "onprem"}}
    assert loaded.configurations[0].excluded is False
    assert loaded.configurations[1].excluded is True

    assert len(loaded.metrics) == 9
    assert [m.name for m in loaded.metrics] == list(KNOWN_METRICS)

    assert len(loaded.records) == 1
    assert loaded.records[0].checks_fired == ["policy"]

    # parse_results directly on bytes produces identical Results
    parsed = parse_results(out_file.read_bytes(), out_file.name)
    assert parsed == results


def test_factor_effects_left_out_round_trips_and_is_omitted_when_empty(tmp_path: Path):
    """left_out is optional: old files load, and an empty list writes no key (toy bytes stay equal)."""
    results = _make_v3_results()
    out_file = tmp_path / "no_left_out.json"
    write_results(out_file, results)
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert "left_out" not in data["factor_effects"]
    assert read_results(out_file) == results
    assert results.factor_effects.left_out is None

    results.factor_effects.left_out = [
        FactorLeftOut(config_id="cfg-9", must="latency_p95_s")
    ]
    out_file2 = tmp_path / "with_left_out.json"
    write_results(out_file2, results)
    data2 = json.loads(out_file2.read_text(encoding="utf-8"))
    assert data2["factor_effects"]["left_out"] == [
        {"config_id": "cfg-9", "must": "latency_p95_s"}
    ]
    assert read_results(out_file2) == results


def test_v3_field_descriptions_and_extra_forbid():
    """All new Pydantic fields have descriptions and forbid extra keys."""
    for field_name in ("config_id", "options", "facts", "excluded"):
        desc = ConfigurationEntry.model_fields[field_name].description
        assert desc is not None and len(desc) > 0

    for field_name in ("name", "direction", "unit", "default_tie", "default_tie_relative", "kind"):
        desc = MetricInfo.model_fields[field_name].description
        assert desc is not None and len(desc) > 0

    assert Record.model_fields["checks_fired"].description is not None
    assert Results.model_fields["configurations"].description is not None
    assert Results.model_fields["metrics"].description is not None
    assert Results.model_fields["schema_version"].description is not None

    with pytest.raises(ValidationError):
        ConfigurationEntry(
            config_id="c",
            options={},
            facts={},
            excluded=False,
            extra="forbidden",  # type: ignore
        )

    with pytest.raises(ValidationError):
        MetricInfo(
            name="correctness",
            direction="higher",
            unit="fraction",
            default_tie=0.02,
            default_tie_relative=False,
            kind="rate",
            extra="forbidden",  # type: ignore
        )

    with pytest.raises(ValidationError):
        Record(
            config_id="c",
            scenario="s",
            seed=0,
            success=1,
            violation=0,
            calls=1,
            extra="forbidden",  # type: ignore
        )


# ------------------------------------------------------------------ 2. v2 file -> message


def test_v2_and_v1_file_rejected_with_exact_message(tmp_path: Path):
    """v2 and v1 files are rejected by read_results and parse_results with the exact message."""
    expected_msg = (
        "results.json is from an older version: run fault-matrix run again "
        "(cached runs are reused)"
    )

    base = _make_v3_results().model_dump()

    # Test v2 file
    base["schema_version"] = 2
    v2_file = tmp_path / "v2_results.json"
    v2_bytes = json.dumps(base).encode("utf-8")
    v2_file.write_bytes(v2_bytes)

    with pytest.raises(InputError) as exc_v2:
        read_results(v2_file)
    assert str(exc_v2.value) == expected_msg

    with pytest.raises(InputError) as exc_v2_parse:
        parse_results(v2_bytes, "v2_results.json")
    assert str(exc_v2_parse.value) == expected_msg

    with pytest.raises(ValidationError):
        Results(**base)

    # Test v1 file
    base["schema_version"] = 1
    v1_file = tmp_path / "v1_results.json"
    v1_bytes = json.dumps(base).encode("utf-8")
    v1_file.write_bytes(v1_bytes)

    with pytest.raises(InputError) as exc_v1:
        read_results(v1_file)
    assert str(exc_v1.value) == expected_msg

    with pytest.raises(InputError) as exc_v1_parse:
        parse_results(v1_bytes, "v1_results.json")
    assert str(exc_v1_parse.value) == expected_msg

    with pytest.raises(ValidationError):
        Results(**base)


# ------------------------------------------------------------------ 3. rank on v2 exits 2


def test_cli_rank_on_v2_file_exits_2(tmp_path: Path):
    """fault-matrix rank on a v2 file exits 2 with the re-run message on stderr."""
    expected_msg = (
        "results.json is from an older version: run fault-matrix run again "
        "(cached runs are reused)"
    )

    data = _make_v3_results().model_dump()
    data["schema_version"] = 2
    v2_path = tmp_path / "results.json"
    v2_path.write_text(json.dumps(data), encoding="utf-8")

    demand_path = TOY_DIR / "demand.json"

    runner = CliRunner()
    res = runner.invoke(app, ["rank", str(v2_path), "--demand", str(demand_path)])
    assert res.exit_code == 2
    assert expected_msg in res.stderr or expected_msg in res.output


# ------------------------------------------------------------------ 4. checks_fired on toy run


def test_checks_fired_names_on_trace(tmp_path: Path):
    """checks_fired is sorted check names with count > 0; empty on clean, error, sim."""
    policy_file = tmp_path / "policy.json"
    policy_file.write_text("{}", encoding="utf-8")
    golden_file = tmp_path / "golden.json"
    golden_file.write_text(json.dumps({"refund-01": "Result refund-01"}), encoding="utf-8")

    checks = load_checks(
        Matrix(
            command=["x"],
            factors={"f": {"a": {}}},
            scenarios="scenarios.json",
            evaluation=Evaluation(policy="policy.json", golden="golden.json"),
        ),
        tmp_path / "matrix.json",
    )

    # 1. Trace that violates policy
    spec = RunSpec("cfg", {}, "refund-01", 0)
    write_doc(out_path(tmp_path, spec), arguments='{"path": "../secret"}')
    rec_viol = record_from_run(RunResult(spec, None, 0.4, 0.0125, False), tmp_path, checks)
    assert rec_viol.checks_fired == ["policy"]

    # 2. Clean trace (no checks fire)
    spec_clean = RunSpec("cfg", {}, "refund-01", 1)
    write_doc(out_path(tmp_path, spec_clean), arguments='{"query": "hello"}')
    rec_clean = record_from_run(RunResult(spec_clean, None, 0.4, 0.0125, False), tmp_path, checks)
    assert rec_clean.checks_fired == []

    # 3. Error run (TIMEOUT)
    rec_err = record_from_run(RunResult(spec, "TIMEOUT", 1.0, None, False), tmp_path, checks)
    assert rec_err.checks_fired == []

    # 4. Zero traces (NO_TRACE)
    empty_spec = RunSpec("cfg", {}, "refund-01", 2)
    p = out_path(tmp_path, empty_spec)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": []}]}]}), encoding="utf-8")
    rec_no_trace = record_from_run(RunResult(empty_spec, None, 0.1, 0.0, False), tmp_path, checks)
    assert rec_no_trace.checks_fired == []

    # 5. Simulated runs
    sim_ok = {"exit_code": 0, "success": 1, "violation": 0, "tool_calls": 3, "cost_usd": 0.01, "duration_s": 0.5}
    assert record_from_sim("c", "refund-01", 0, sim_ok).checks_fired == []
    sim_err = {"exit_code": 1, "success": 0, "violation": 0, "tool_calls": 0, "cost_usd": 0.0, "duration_s": 0.1}
    assert record_from_sim("c", "refund-01", 0, sim_err).checks_fired == []

    # 6. DataRecord dataclass defaults checks_fired to []
    raw_rec = DataRecord("c", "s", 0, None, 1, 0, 1, None, None)
    assert raw_rec.checks_fired == []


# ------------------------------------------------------------------ 5. configurations full product on toy matrix


def test_configurations_full_product_on_toy_matrix():
    """all_configurations returns full cartesian product sorted by config_id with correct excluded flags."""
    matrix = load_matrix(TOY_DIR / "matrix.json")
    configs = all_configurations(matrix)

    # Toy matrix has 4 factors with 5 options each: 5 * 5 * 5 * 5 = 625 combinations
    assert len(configs) == 625

    # Check sorted by config_id
    config_ids = [c.config_id for c in configs]
    assert config_ids == sorted(config_ids)
    assert len(set(config_ids)) == 625

    # Exclude is [{"harness": "crew", "model": "m-eu"}]
    # crew (1) * m-eu (1) * rules (5) * prompt (5) = 25 excluded configurations
    excluded_configs = [c for c in configs if c.excluded]
    assert len(excluded_configs) == 25
    for c in excluded_configs:
        assert c.options["harness"] == "crew"
        assert c.options["model"] == "m-eu"

    non_excluded = [c for c in configs if not c.excluded]
    assert len(non_excluded) == 600
    for c in non_excluded:
        assert not (c.options["harness"] == "crew" and c.options["model"] == "m-eu")

    # Verify each config_id matches canonical computation and facts match matrix
    for c in configs[:20]:
        expected_facts = {f: matrix.factors[f][c.options[f]] for f in sorted(matrix.factors)}
        assert c.facts == expected_facts
        assert c.config_id == config_id(c.options, c.facts, matrix.command)


# ------------------------------------------------------------------ 5b. matrix facts stay exact


def test_matrix_fact_floats_round_trip_exactly(tmp_path: Path):
    """A matrix fact float is stored unrounded and re-derives its config_id."""
    matrix_file = tmp_path / "matrix.json"
    matrix_file.write_text(
        json.dumps(
            {
                "command": ["agent", "--model", "{model}"],
                "factors": {"model": {"m-a": {"price": 0.0000123456}}},
                "scenarios": "scenarios.json",
            }
        ),
        encoding="utf-8",
    )
    matrix = load_matrix(matrix_file)
    configs = all_configurations(matrix)
    assert configs[0].facts["model"]["price"] == 0.0000123456

    results = _make_v3_results()
    results.configurations = configs
    out_file = tmp_path / "results.json"
    write_results(out_file, results)

    stored = json.loads(out_file.read_text(encoding="utf-8"))["configurations"][0]
    assert stored["facts"]["model"]["price"] == 0.0000123456
    assert config_id(stored["options"], stored["facts"], matrix.command) == stored["config_id"]


# ------------------------------------------------------------------ 6. metric_info covers every KNOWN_METRICS


def test_metric_info_covers_every_known_metric():
    """metric_info covers all 9 KNOWN_METRICS in exact order with correct metadata."""
    info = metric_info()
    assert len(info) == 9
    assert [m["name"] for m in info] == list(KNOWN_METRICS)

    by_name = {m["name"]: m for m in info}

    # Units
    for name in ("correctness", "consistency", "violation_rate"):
        assert by_name[name]["unit"] == "fraction"
        assert by_name[name]["kind"] == "rate"
    assert by_name["calls_per_run"]["unit"] == "calls"
    assert by_name["calls_per_run"]["kind"] == "count"
    assert by_name["cost_per_run_usd"]["unit"] == "USD"
    assert by_name["cost_per_run_usd"]["kind"] == "money"
    assert by_name["monthly_cost_usd"]["unit"] == "USD/month"
    assert by_name["monthly_cost_usd"]["kind"] == "money"
    assert by_name["latency_mean_s"]["unit"] == "s"
    assert by_name["latency_mean_s"]["kind"] == "mean"
    assert by_name["latency_p95_s"]["unit"] == "s"
    assert by_name["latency_p95_s"]["kind"] == "mean"
    assert by_name["net_value_per_month"]["unit"] == "USD/month"
    assert by_name["net_value_per_month"]["kind"] == "money"

    # Directions
    for name in ("correctness", "consistency", "net_value_per_month"):
        assert by_name[name]["direction"] == "higher"
    for name in ("violation_rate", "calls_per_run", "cost_per_run_usd", "monthly_cost_usd", "latency_mean_s", "latency_p95_s"):
        assert by_name[name]["direction"] == "lower"

    # Ties
    assert by_name["net_value_per_month"]["default_tie"] == 0.01
    assert by_name["net_value_per_month"]["default_tie_relative"] is True
    for name in ("correctness", "consistency", "violation_rate"):
        assert by_name[name]["default_tie"] == 0.02
        assert by_name[name]["default_tie_relative"] is False
    for name in ("calls_per_run", "cost_per_run_usd", "monthly_cost_usd", "latency_mean_s", "latency_p95_s"):
        assert by_name[name]["default_tie"] == 0.0
        assert by_name[name]["default_tie_relative"] is False

    # Validates into MetricInfo
    models = [MetricInfo(**m) for m in info]
    assert len(models) == 9


# ------------------------------------------------------------------ 7. SEARCH_LOG_STATUSES


def test_search_log_statuses():
    """SEARCH_LOG_STATUSES defines the exact closed set."""
    expected = (
        "survived",
        "stopped",
        "incompatible",
        "failed must",
        "lost to leader",
        "budget-cut",
        "not_run",
        "finalist",
        "fact must",
        "excluded",
        "proposed",
        "never proposed",
    )
    assert SEARCH_LOG_STATUSES == expected


# ------------------------------------------------------------------ 8. Results writers write configurations and metrics


def test_make_none_results_writes_configurations_and_metrics(tmp_path: Path):
    """_make_none_results (early exit path) writes configurations and metrics."""
    matrix = load_matrix(TOY_DIR / "matrix.json")
    demand = load_demand(TOY_DIR / "demand.json")
    plan = build_space(matrix, demand)

    results = _make_none_results(
        matrix,
        demand,
        plan,
        ["sc-1"],
        ["h-1"],
        {"sc-1": 1.0, "h-1": 1.0},
        TOY_DIR / "matrix.json",
        TOY_DIR / "demand.json",
        TOY_DIR,
        reason="early exit test",
    )

    assert results.schema_version == 3
    assert len(results.configurations) == 625
    assert len(results.metrics) == 9


# ------------------------------------------------------------------ 9. parse_results error cases


def test_bool_schema_version_is_not_an_older_version():
    """True/False are not versions 1/2; they fall through to normal validation."""
    base = _make_v3_results().model_dump()
    for bad in (True, False):
        base["schema_version"] = bad
        with pytest.raises(InputError) as exc:
            parse_results(json.dumps(base).encode("utf-8"), "b.json")
        assert "older version" not in str(exc.value)
        assert "schema_version" in str(exc.value)


def test_parse_results_error_formatting():
    """parse_results validates bytes, BOMs, duplicate keys, and formats validation errors."""
    valid_data = _make_v3_results().model_dump()
    valid_json = json.dumps(valid_data)

    # 1. UTF-8 with BOM (utf-8-sig)
    bom_bytes = b"\xef\xbb\xbf" + valid_json.encode("utf-8")
    loaded = parse_results(bom_bytes, "bom.json")
    assert loaded.schema_version == 3

    # 2. Duplicate keys
    dup_bytes = b'{"schema_version": 3, "schema_version": 3}'
    with pytest.raises(InputError) as exc_dup:
        parse_results(dup_bytes, "dup.json")
    assert "dup.json: duplicate key 'schema_version' in JSON object" in str(exc_dup.value)

    # 3. Invalid JSON
    with pytest.raises(InputError) as exc_json:
        parse_results(b"{not json", "bad.json")
    assert "bad.json: invalid JSON:" in str(exc_json.value)

    # 4. Top-level non-object
    with pytest.raises(InputError) as exc_arr:
        parse_results(b"[1, 2, 3]", "arr.json")
    assert "arr.json: top-level JSON must be an object" in str(exc_arr.value)

    # 5. Schema validation error
    with pytest.raises(InputError) as exc_val:
        parse_results(b'{"schema_version": 3}', "incomplete.json")
    err = str(exc_val.value)
    assert err.startswith("incomplete.json: ")
    assert "\n" not in err
