"""Tests for Fault-Matrix results.py schema, serialization, and round-trip."""

from __future__ import annotations

import json
from pathlib import Path
import pytest
from pydantic import ValidationError

from fault_matrix.results import (
    ConfirmationResult,
    Counts,
    FactorEffects,
    FactorOptionEffect,
    InputError,
    Inputs,
    LeaderboardRow,
    MustResult,
    Recommendation,
    Record,
    Results,
    SearcherInfo,
    read_results,
    write_results,
)


def _make_full_results() -> Results:
    """Helper to build a complete Results object with all fields populated."""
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
                        runs_needed=None,
                        note=None,
                    ),
                    MustResult(
                        must="violation_rate",
                        status="met",
                        point=0.0,
                        lo=0.0,
                        hi=0.001,
                        runs_needed=0,
                        note=None,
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
            ),
        ],
        warnings=["minor test warning"],
        provisional=False,
    )


def test_round_trip(tmp_path: Path):
    """Writing a full Results object and reading it back preserves all data."""
    results = _make_full_results()
    out_file = tmp_path / "results.json"

    write_results(out_file, results)
    loaded = read_results(out_file)

    assert loaded == results
    assert loaded.schema_version == 3
    assert loaded.outcome == "RECOMMEND"
    assert loaded.recommendation.config_id == "cfg-1"
    assert loaded.recommendation.keep_incumbent is False
    assert loaded.confirmation is not None
    assert loaded.confirmation.verdict == "SHIP"
    assert loaded.confirmation.baseline == "cfg-0"
    assert loaded.leaderboard[0].config_id == "cfg-1"
    assert loaded.leaderboard[0].metrics["correctness"] == 0.9
    assert loaded.leaderboard[0].musts[0].status == "met"
    assert loaded.incumbent is not None
    assert loaded.incumbent.config_id == "cfg-0"
    assert loaded.records[0].config_id == "cfg-1"
    assert loaded.search_log["cfg-1"]["status"] == "survived"
    assert loaded.warnings == ["minor test warning"]
    assert loaded.provisional is False


def test_e1_fields_round_trip(tmp_path: Path):
    """E1 headline, holdout needs, diagnostics and selection note survive write/read."""
    results = _make_full_results()
    results.headline = {
        "config_id": "cfg-1",
        "label": "held-out (confirmation runs only)",
        "scenarios": 8,
        "runs": 24,
        "metrics": {"correctness": 0.9, "latency_p95_s": None},
        "rate_needs": {
            "correctness": {
                "limit": 0.15,
                "alpha": 0.05,
                "deciding_scope": "scenario_set",
                "scope_label": "on your scenario set",
                "status": "met",
                "scenario_set": {
                    "label": "on your scenario set",
                    "lower": 0.0,
                    "upper": 0.12,
                    "n": 24,
                    "k": 1.0,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
                "population": {
                    "label": "on tasks like these",
                    "lower": 0.0,
                    "upper": 0.3,
                    "n": 8,
                    "k": 1.0,
                    "factor_up": 1.0,
                    "factor_low": 1.0,
                },
            }
        },
    }
    results.holdout_needs = [
        {
            "metric": "correctness",
            "limit": 0.15,
            "alpha": 0.05,
            "scope": "scenario_set",
            "scope_label": "on your scenario set",
            "status": "met",
            "lower": 0.0,
            "upper": 0.12,
            "needed": None,
            "unit": "runs",
            "note": None,
        }
    ]
    results.diagnostics = {
        "recommended": {"race": None, "held_out": None},
        "incumbent": None,
        "pairing": None,
    }
    results.selection_note = {"optimism": 0.03, "z_K": 1.5, "K": 4, "label": "indicative"}
    out_file = tmp_path / "e1.json"

    write_results(out_file, results)
    loaded = read_results(out_file)

    assert loaded == results
    assert loaded.headline["rate_needs"]["correctness"]["scope_label"] == (
        "on your scenario set"
    )
    assert loaded.holdout_needs[0]["unit"] == "runs"
    assert loaded.diagnostics["pairing"] is None
    assert loaded.selection_note["label"] == "indicative"


def test_inputs_store_scenario_weights_and_the_race_split(tmp_path: Path):
    """rank can reproduce run's ranking: weights for every scenario and the split are stored."""
    results = _make_full_results()
    results.inputs.weights = {"sc-1": 1.0, "sc-2": 2.5, "h-1": 1.0}
    results.inputs.race = ["sc-1", "sc-2"]
    results.inputs.held_out = ["h-1"]
    out_file = tmp_path / "split.json"

    write_results(out_file, results)
    loaded = read_results(out_file)

    assert loaded.inputs.weights == {"sc-1": 1.0, "sc-2": 2.5, "h-1": 1.0}
    assert loaded.inputs.race == ["sc-1", "sc-2"]
    assert loaded.inputs.held_out == ["h-1"]


def test_inputs_coerces_a_demand_model_with_aliases():
    """A Demand instance is stored with the JSON alias `in`, not the field name `in_`."""
    from fault_matrix.demand import Demand

    demand = Demand.model_validate(
        {"volume_per_month": 10, "must": [{"fact": "residency", "in": ["onprem"]}]}
    )
    raw = _make_full_results().inputs.model_dump()
    raw["demand"] = demand
    inputs = Inputs.model_validate(raw)
    assert inputs.demand["must"][0]["in"] == ["onprem"]
    assert "in_" not in inputs.demand["must"][0]


def test_write_dict_and_read_results(tmp_path: Path):
    """write_results accepts a valid dictionary as well as a Results instance."""
    results = _make_full_results()
    out_file = tmp_path / "dict_results.json"

    write_results(out_file, results.model_dump())
    loaded = read_results(out_file)
    assert loaded == results


def test_unknown_key_rejected(tmp_path: Path):
    """Unknown keys at top-level or inside nested objects are rejected with one-line InputError naming the file."""
    base_data = _make_full_results().model_dump()

    # 1. Unknown key at top level
    data_top = dict(base_data)
    data_top["unknown_field"] = "bad"
    file_top = tmp_path / "unknown_top.json"
    file_top.write_text(json.dumps(data_top), encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_results(file_top)
    err = str(exc_info.value)
    assert "unknown_top.json" in err
    assert "unknown_field" in err
    assert "\n" not in err

    # 2. Unknown key in counts
    data_counts = dict(base_data)
    data_counts["counts"] = dict(data_counts["counts"])
    data_counts["counts"]["extra_count"] = 42
    file_counts = tmp_path / "unknown_counts.json"
    file_counts.write_text(json.dumps(data_counts), encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_results(file_counts)
    err = str(exc_info.value)
    assert "unknown_counts.json" in err
    assert "counts.extra_count" in err
    assert "\n" not in err

    # 3. Unknown key in recommendation
    data_rec = dict(base_data)
    data_rec["recommendation"] = dict(data_rec["recommendation"])
    data_rec["recommendation"]["extra_field"] = "bad"
    file_rec = tmp_path / "unknown_rec.json"
    file_rec.write_text(json.dumps(data_rec), encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_results(file_rec)
    err = str(exc_info.value)
    assert "unknown_rec.json" in err
    assert "recommendation.extra_field" in err
    assert "\n" not in err

    # 4. Unknown key in records
    data_records = dict(base_data)
    data_records["records"] = [dict(data_records["records"][0])]
    data_records["records"][0]["extra_record_field"] = 999
    file_records = tmp_path / "unknown_records.json"
    file_records.write_text(json.dumps(data_records), encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_results(file_records)
    err = str(exc_info.value)
    assert "unknown_records.json" in err
    assert "records.0.extra_record_field" in err
    assert "\n" not in err

    # 5. Direct instantiation rejects unknown key
    with pytest.raises(ValidationError):
        Results(**data_top)


def test_schema_version_1_rejected(tmp_path: Path):
    """A schema 1 file is rejected with exactly the re-run message, without the file prefix."""
    data = _make_full_results().model_dump()
    data["schema_version"] = 1
    out_file = tmp_path / "v1_results.json"
    out_file.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_results(out_file)
    assert str(exc_info.value) == (
        "results.json is from an older version: run fault-matrix run again "
        "(cached runs are reused)"
    )

    # Direct instantiation rejects schema_version=1
    with pytest.raises(ValidationError):
        Results(**data)


def test_writing_twice_gives_byte_identical_files(tmp_path: Path):
    """Writing identical results twice produces byte-identical files."""
    results = _make_full_results()
    p1 = tmp_path / "first.json"
    p2 = tmp_path / "second.json"

    write_results(p1, results)
    write_results(p2, results)

    assert p1.read_bytes() == p2.read_bytes()

    # Reading and re-writing also produces byte-identical output
    loaded = read_results(p1)
    p3 = tmp_path / "third.json"
    write_results(p3, loaded)
    assert p1.read_bytes() == p3.read_bytes()


def test_floats_rounded(tmp_path: Path):
    """Floats are rounded to 6 decimal places in the written JSON."""
    results = _make_full_results()
    # Insert floats with more than 6 decimal places
    results.records[0].cost_usd = 0.1234567891
    results.records[0].latency_s = 1.987654321
    results.leaderboard[0].metrics["correctness"] = 0.87654321
    results.leaderboard[0].intervals["correctness"] = [0.111111111, 0.222222222]
    results.leaderboard[0].musts[0].point = 0.333333333

    out_file = tmp_path / "rounded.json"
    write_results(out_file, results)

    # Inspect the raw JSON text directly
    raw = json.loads(out_file.read_text(encoding="utf-8"))
    assert raw["records"][0]["cost_usd"] == 0.123457
    assert raw["records"][0]["latency_s"] == 1.987654
    assert raw["leaderboard"][0]["metrics"]["correctness"] == 0.876543
    assert raw["leaderboard"][0]["intervals"]["correctness"] == [0.111111, 0.222222]
    assert raw["leaderboard"][0]["musts"][0]["point"] == 0.333333

    # Reading back also gives the rounded values
    loaded = read_results(out_file)
    assert loaded.records[0].cost_usd == 0.123457
    assert loaded.records[0].latency_s == 1.987654
    assert loaded.leaderboard[0].metrics["correctness"] == 0.876543
    assert loaded.leaderboard[0].intervals["correctness"] == [0.111111, 0.222222]
    assert loaded.leaderboard[0].musts[0].point == 0.333333


def test_lists_keep_order(tmp_path: Path):
    """Lists keep the exact order they were given; sorting is the caller's job."""
    r1 = Record(config_id="cfg-z", scenario="sc-3", seed=2, success=1, violation=0, calls=1)
    r2 = Record(config_id="cfg-a", scenario="sc-1", seed=0, success=0, violation=1, calls=2)
    r3 = Record(config_id="cfg-m", scenario="sc-2", seed=1, success=1, violation=0, calls=3)

    row1 = LeaderboardRow(
        config_id="cfg-5",
        options={"m": "5"},
        metrics={"correctness": 0.5},
        intervals={"correctness": [0.4, 0.6]},
        musts=[],
        all_met=True,
        tie_group=3,
        rank=5,
    )
    row2 = LeaderboardRow(
        config_id="cfg-1",
        options={"m": "1"},
        metrics={"correctness": 0.9},
        intervals={"correctness": [0.8, 1.0]},
        musts=[],
        all_met=True,
        tie_group=1,
        rank=1,
    )

    results = _make_full_results()
    results.records = [r1, r2, r3]
    results.leaderboard = [row1, row2]
    results.warnings = ["warn-b", "warn-a"]

    out_file = tmp_path / "ordered.json"
    write_results(out_file, results)
    loaded = read_results(out_file)

    # Check order is preserved exactly as supplied
    assert [r.config_id for r in loaded.records] == ["cfg-z", "cfg-a", "cfg-m"]
    assert [r.rank for r in loaded.leaderboard] == [5, 1]
    assert loaded.warnings == ["warn-b", "warn-a"]

    # Check docstring documents that sorting is caller's job
    assert "sorting" in write_results.__doc__.lower()
    assert "caller" in write_results.__doc__.lower()


def test_intervals_allow_null_for_point_only_metrics(tmp_path: Path):
    """A null interval means point estimate only; a half-null pair is still rejected."""
    results = _make_full_results()
    results.leaderboard[0].intervals["latency_p95_s"] = None
    out_file = tmp_path / "null_interval.json"

    write_results(out_file, results)
    raw = json.loads(out_file.read_text(encoding="utf-8"))
    assert raw["leaderboard"][0]["intervals"]["latency_p95_s"] is None
    assert read_results(out_file) == results

    with pytest.raises(ValidationError):
        LeaderboardRow(
            config_id="cfg-1",
            options={"m": "1"},
            metrics={"latency_p95_s": 2.0},
            intervals={"latency_p95_s": [2.0, None]},
            musts=[],
            all_met=True,
            tie_group=1,
            rank=1,
        )


def test_minimal_valid_instance():
    """A minimal valid instance can be built with only required fields."""
    min_res = Results(
        inputs=Inputs(
            sha256={"matrix": "h1", "demand": "h2", "scenarios": "h3"},
            demand={"volume_per_month": 1000},
            weights={"sc-1": 1.0},
            race=["sc-1"],
            held_out=["h-1"],
            seed=0,
            faultgate_version="0.5.0",
            fault_matrix_version="0.1.0",
            created_utc="2026-11-14T00:00:00Z",
        ),
        counts=Counts(
            combinations=1,
            removed_by_fact_must=0,
            removed_by_exclude=0,
            configurations=1,
            incompatible_smoke=0,
            race_scenarios=1,
            held_out_scenarios=1,
            runs_race=2,
            runs_confirm=3,
            runs_started=5,
            runs_cached=0,
        ),
        outcome="UNDECIDED",
        recommendation=Recommendation(
            config_id=None,
            options=None,
            keep_incumbent=False,
            message="undecided",
        ),
    )

    assert min_res.schema_version == 3
    assert min_res.headline is None
    assert min_res.headline_note is None
    assert min_res.holdout_needs == []
    assert min_res.diagnostics is None
    assert min_res.selection_note is None
    assert min_res.confirmation is None
    assert min_res.leaderboard == []
    assert min_res.incumbent is None
    assert min_res.factor_effects is None
    assert min_res.search_log == {}
    assert min_res.records == []
    assert min_res.warnings == []
    assert min_res.provisional is False


def test_provisional_defaults_to_false():
    """provisional defaults to False and can be explicitly set to True."""
    results = _make_full_results()
    assert results.provisional is False

    results_prov = Results(
        inputs=results.inputs,
        counts=results.counts,
        outcome="PROVISIONAL",
        recommendation=results.recommendation,
        provisional=True,
    )
    assert results_prov.provisional is True


def test_searcher_info_round_trips_and_old_results_without_it_load(tmp_path: Path):
    """results.searcher is optional: old files load, new ones round-trip."""
    old = _make_full_results().model_dump()
    old.pop("searcher", None)
    old_file = tmp_path / "old.json"
    old_file.write_text(json.dumps(old), encoding="utf-8")
    loaded = read_results(old_file)
    assert loaded.searcher is None

    results = _make_full_results()
    results.searcher = SearcherInfo(
        name="smac",
        version="2.4.1",
        seed=7,
        reason="--searcher smac",
        stop_reason="n_trials reached",
        seconds_per_trial=0.09,
    )
    new_file = tmp_path / "searcher.json"
    write_results(new_file, results)
    loaded = read_results(new_file)
    assert loaded.searcher == results.searcher
    assert loaded.searcher.name == "smac"
    assert loaded.searcher.version == "2.4.1"
    assert loaded.searcher.seconds_per_trial == 0.09


def test_searcher_info_rejects_unknown_names_and_keys():
    with pytest.raises(ValidationError):
        SearcherInfo(name="optuna", seed=0)
    with pytest.raises(ValidationError):
        SearcherInfo(name="racing", seed=0, extra=1)


def test_invalid_json_rejected(tmp_path: Path):
    """read_results raises InputError naming the file on malformed JSON."""
    bad_file = tmp_path / "bad.json"
    bad_file.write_text("{malformed: json", encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_results(bad_file)
    err = str(exc_info.value)
    assert "bad.json" in err
    assert "invalid JSON" in err
    assert "\n" not in err


def test_nonexistent_file_rejected(tmp_path: Path):
    """read_results raises InputError naming the file if file does not exist."""
    missing = tmp_path / "missing.json"

    with pytest.raises(InputError) as exc_info:
        read_results(missing)
    err = str(exc_info.value)
    assert "missing.json" in err
    assert "file does not exist" in err
    assert "\n" not in err


def test_top_level_non_object_rejected(tmp_path: Path):
    """read_results raises InputError if top-level JSON is not an object."""
    array_file = tmp_path / "array.json"
    array_file.write_text("[1, 2, 3]", encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_results(array_file)
    err = str(exc_info.value)
    assert "array.json" in err
    assert "top-level JSON must be an object" in err
    assert "\n" not in err


def test_duplicate_keys_rejected(tmp_path: Path):
    """read_results rejects duplicate keys in JSON with InputError naming the file."""
    dup_file = tmp_path / "dup.json"
    dup_file.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")

    with pytest.raises(InputError) as exc_info:
        read_results(dup_file)
    err = str(exc_info.value)
    assert "dup.json" in err
    assert "duplicate key" in err
    assert "\n" not in err


def test_mkdir_parents(tmp_path: Path):
    """write_results creates missing parent directories automatically."""
    deep_path = tmp_path / "nested" / "sub" / "dir" / "results.json"
    results = _make_full_results()

    write_results(deep_path, results)
    assert deep_path.is_file()
    loaded = read_results(deep_path)
    assert loaded == results


def test_utf8_encoding_preserved(tmp_path: Path):
    """Non-ASCII UTF-8 characters are preserved without unicode escaping (ensure_ascii=False)."""
    results = _make_full_results()
    results.recommendation.message = "Unicode: € α — 日本語"

    out_file = tmp_path / "unicode.json"
    write_results(out_file, results)

    raw_text = out_file.read_text(encoding="utf-8")
    assert "Unicode: € α — 日本語" in raw_text
    assert "\\u20ac" not in raw_text

    loaded = read_results(out_file)
    assert loaded.recommendation.message == "Unicode: € α — 日本語"


def test_write_results_invalid_type(tmp_path: Path):
    """write_results raises TypeError or ValidationError for invalid inputs."""
    out_file = tmp_path / "invalid.json"
    with pytest.raises(TypeError):
        write_results(out_file, "not a dict or model")  # type: ignore

    with pytest.raises(ValidationError):
        write_results(out_file, {"invalid": 123})
