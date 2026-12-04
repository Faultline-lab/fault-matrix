import json
from pathlib import Path
import pytest

from fault_matrix.schemas import (
    InputError,
    check_name,
    load_matrix,
    load_scenarios,
)


def _write_json(path: Path, data) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_valid_minimal_matrix_loads(tmp_path: Path):
    scenarios_path = tmp_path / "scenarios.json"
    _write_json(scenarios_path, [{"id": "sc-1"}])

    matrix_data = {
        "command": ["toy-agent", "--model", "{model}"],
        "factors": {
            "model": {
                "m1": {}
            }
        },
        "scenarios": "scenarios.json",
    }
    matrix_path = _write_json(tmp_path / "matrix.json", matrix_data)

    m = load_matrix(matrix_path)
    assert m.command == ["toy-agent", "--model", "{model}"]
    assert "model" in m.factors
    assert m.scenarios == "scenarios.json"

    # Defaults check
    assert m.limits.parallel == 4
    assert m.limits.timeout_s == 300
    assert m.limits.max_cost_usd is None
    assert m.limits.max_runs is None
    assert m.search.seed == 0
    assert m.search.searcher == "auto"
    assert m.exclude == []
    assert m.incumbent is None
    assert m.evaluation is None

    # load_scenarios check
    scenarios = load_scenarios(matrix_path, m)
    assert len(scenarios) == 1
    assert scenarios[0].id == "sc-1"
    assert scenarios[0].weight == 1.0


@pytest.mark.parametrize(
    "bad_name",
    [
        "-rf",
        r"..\x",
        "a/b",
        "..",
        "a b",
        "x.",
        "CON",
        "nul.json",
        "&calc",
        "Com1",
        "lpt9.txt",
    ],
)
def test_check_name_bad_option_names(bad_name: str, tmp_path: Path):
    with pytest.raises(InputError) as exc_info:
        check_name(bad_name, "option")
    msg = str(exc_info.value)
    assert repr(bad_name) in msg
    assert "\n" not in msg

    # Also test via load_matrix
    scenarios_path = tmp_path / "scenarios.json"
    _write_json(scenarios_path, [{"id": "s1"}])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {bad_name: {}}},
            "scenarios": "scenarios.json",
        },
    )
    with pytest.raises(InputError) as exc_info_m:
        load_matrix(matrix_path)
    msg_m = str(exc_info_m.value)
    assert repr(bad_name) in msg_m
    assert "\n" not in msg_m


@pytest.mark.parametrize("trailing_newline_name", ["CON\n", "s1\n", "a\n", "a\r"])
def test_check_name_trailing_newlines_rejected(trailing_newline_name: str):
    # Trust boundary blocker: fullmatch must reject trailing newlines/carriage returns
    with pytest.raises(InputError) as exc_info:
        check_name(trailing_newline_name, "option")
    msg = str(exc_info.value)
    assert repr(trailing_newline_name) in msg
    assert "\n" not in msg

    with pytest.raises(InputError) as exc_info_sc:
        check_name(trailing_newline_name, "scenario")
    assert repr(trailing_newline_name) in str(exc_info_sc.value)


def test_load_scenarios_rejects_trailing_newline_id(tmp_path: Path):
    scenarios_path = _write_json(tmp_path / "scenarios.json", [{"id": "s1\n"}])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )
    m = load_matrix(matrix_path)
    with pytest.raises(InputError) as exc_info:
        load_scenarios(matrix_path, m)
    msg = str(exc_info.value)
    assert repr("s1\n") in msg or "'s1\\n'" in msg
    assert "\n" not in msg


def test_check_name_bad_factor_names(tmp_path: Path):
    long_name_65 = "a" * 65
    for bad_factor in ["con", long_name_65]:
        with pytest.raises(InputError) as exc_info:
            check_name(bad_factor, "factor")
        msg = str(exc_info.value)
        assert repr(bad_factor) in msg
        assert "\n" not in msg

        # Also via load_matrix
        scenarios_path = tmp_path / "scenarios.json"
        _write_json(scenarios_path, [{"id": "s1"}])
        matrix_path = _write_json(
            tmp_path / "matrix.json",
            {
                "command": ["agent", f"{{{bad_factor}}}"],
                "factors": {bad_factor: {"opt1": {}}},
                "scenarios": "scenarios.json",
            },
        )
        with pytest.raises(InputError) as exc_info_m:
            load_matrix(matrix_path)
        msg_m = str(exc_info_m.value)
        assert repr(bad_factor) in msg_m
        assert "\n" not in msg_m


@pytest.mark.parametrize(
    "valid_name",
    [
        "a",
        "_x",
        "gpt-4.1",
        "v1.2",
        "qwen3-32b-awq",
        "a" * 64,
        "console",
        "nullable",
        "com10",
    ],
)
def test_check_name_valid_names(valid_name: str):
    assert check_name(valid_name, "option") == valid_name
    assert check_name(valid_name, "factor") == valid_name


def test_factor_name_conflicts(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])

    # Model and model together -> InputError
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}", "{Model}"],
            "factors": {
                "model": {"m1": {}},
                "Model": {"m2": {}},
            },
            "scenarios": "scenarios.json",
        },
    )
    with pytest.raises(InputError) as exc_info:
        load_matrix(matrix_path)
    assert "\n" not in str(exc_info.value)
    assert "model" in str(exc_info.value).lower()

    # Factor named "seed" -> InputError
    for reserved in ["seed", "scenario", "out", "Seed", "SCENARIO", "OUT"]:
        m_path = _write_json(
            tmp_path / "matrix.json",
            {
                "command": ["agent", f"{{{reserved}}}"],
                "factors": {
                    reserved: {"opt1": {}},
                },
                "scenarios": "scenarios.json",
            },
        )
        with pytest.raises(InputError) as exc_info:
            load_matrix(m_path)
        assert "\n" not in str(exc_info.value)
        assert repr(reserved) in str(exc_info.value)


def test_command_placeholders(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])

    # "{unknown}" in command -> InputError containing "{unknown}"
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "--opt", "{unknown}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )
    with pytest.raises(InputError) as exc_info:
        load_matrix(matrix_path)
    assert "{unknown}" in str(exc_info.value)
    assert "\n" not in str(exc_info.value)

    # "--model={model}" accepted; "{seed}", "{scenario}", "{out}" accepted
    matrix_path_ok = _write_json(
        tmp_path / "matrix_ok.json",
        {
            "command": [
                "agent",
                "--model={model}",
                "--seed={seed}",
                "--scenario={scenario}",
                "--out={out}",
            ],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )
    m = load_matrix(matrix_path_ok)
    assert len(m.command) == 5


def test_unknown_keys(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])

    # Unknown top-level key -> InputError
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "unknown_top": "invalid",
        },
    )
    with pytest.raises(InputError) as exc_info:
        load_matrix(matrix_path)
    assert "unknown_top" in str(exc_info.value)
    assert "\n" not in str(exc_info.value)

    # Unknown key inside limits -> InputError
    matrix_path_lim = _write_json(
        tmp_path / "matrix_lim.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "limits": {"parallel": 4, "extra_limit": 10},
        },
    )
    with pytest.raises(InputError) as exc_info_lim:
        load_matrix(matrix_path_lim)
    assert "limits.extra_limit" in str(exc_info_lim.value)
    assert "\n" not in str(exc_info_lim.value)

    # Unknown key inside search -> InputError
    matrix_path_search = _write_json(
        tmp_path / "matrix_search.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "search": {"seed": 0, "extra_search": "bad"},
        },
    )
    with pytest.raises(InputError) as exc_info_search:
        load_matrix(matrix_path_search)
    assert "search.extra_search" in str(exc_info_search.value)
    assert "\n" not in str(exc_info_search.value)

    # Unknown key inside evaluation -> InputError
    matrix_path_eval = _write_json(
        tmp_path / "matrix_eval.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "evaluation": {"policy": "pol", "extra_eval": "bad"},
        },
    )
    with pytest.raises(InputError) as exc_info_eval:
        load_matrix(matrix_path_eval)
    assert "evaluation.extra_eval" in str(exc_info_eval.value)
    assert "\n" not in str(exc_info_eval.value)

    # Unknown key inside facts object is ALLOWED
    matrix_path_facts = _write_json(
        tmp_path / "matrix_facts.json",
        {
            "command": ["agent", "{model}"],
            "factors": {
                "model": {
                    "m1": {
                        "custom_fact": "allowed",
                        "nested": {"any": "thing", "numbers": [1, 2, 3]},
                    }
                }
            },
            "scenarios": "scenarios.json",
        },
    )
    m = load_matrix(matrix_path_facts)
    assert m.factors["model"]["m1"]["custom_fact"] == "allowed"
    assert m.factors["model"]["m1"]["nested"]["numbers"] == [1, 2, 3]


def test_conditions_key_rejected(tmp_path: Path):
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "conditions": {"model": "m1"},
        },
    )
    with pytest.raises(InputError) as exc_info:
        load_matrix(matrix_path)
    assert str(exc_info.value) == "conditions are not supported in M1"


def test_incumbent_validation(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])

    base = {
        "command": ["agent", "{model}", "{prompt}"],
        "factors": {
            "model": {"m1": {}, "m2": {}},
            "prompt": {"p1": {}, "p2": {}},
        },
        "scenarios": "scenarios.json",
    }

    # Incumbent naming unknown option -> InputError
    bad_opt = dict(base, incumbent={"model": "unknown_opt", "prompt": "p1"})
    p1 = _write_json(tmp_path / "m1.json", bad_opt)
    with pytest.raises(InputError) as exc:
        load_matrix(p1)
    assert "unknown_opt" in str(exc.value)
    assert "\n" not in str(exc.value)

    # Incumbent naming unknown factor -> InputError
    bad_factor = dict(base, incumbent={"model": "m1", "prompt": "p1", "extra": "x"})
    p2 = _write_json(tmp_path / "m2.json", bad_factor)
    with pytest.raises(InputError) as exc:
        load_matrix(p2)
    assert "extra" in str(exc.value)
    assert "\n" not in str(exc.value)

    # Incumbent missing a factor -> InputError
    missing_factor = dict(base, incumbent={"model": "m1"})
    p3 = _write_json(tmp_path / "m3.json", missing_factor)
    with pytest.raises(InputError) as exc:
        load_matrix(p3)
    assert "prompt" in str(exc.value)
    assert "\n" not in str(exc.value)

    # Valid incumbent
    ok = dict(base, incumbent={"model": "m1", "prompt": "p1"})
    p4 = _write_json(tmp_path / "m4.json", ok)
    m = load_matrix(p4)
    assert m.incumbent == {"model": "m1", "prompt": "p1"}


def test_exclude_validation(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])

    base = {
        "command": ["agent", "{model}", "{prompt}"],
        "factors": {
            "model": {"m1": {}, "m2": {}},
            "prompt": {"p1": {}, "p2": {}},
        },
        "scenarios": "scenarios.json",
    }

    # Exclude naming unknown option -> InputError
    bad_opt = dict(base, exclude=[{"model": "m_unknown"}])
    p1 = _write_json(tmp_path / "m1.json", bad_opt)
    with pytest.raises(InputError) as exc:
        load_matrix(p1)
    assert "m_unknown" in str(exc.value)
    assert "\n" not in str(exc.value)

    # Exclude naming unknown factor -> InputError
    bad_fac = dict(base, exclude=[{"unknown_fac": "m1"}])
    p2 = _write_json(tmp_path / "m2.json", bad_fac)
    with pytest.raises(InputError) as exc:
        load_matrix(p2)
    assert "unknown_fac" in str(exc.value)
    assert "\n" not in str(exc.value)

    # Empty exclude entry {} -> InputError
    empty_exc = dict(base, exclude=[{}])
    p3 = _write_json(tmp_path / "m3.json", empty_exc)
    with pytest.raises(InputError) as exc:
        load_matrix(p3)
    assert "exclude" in str(exc.value).lower()
    assert "\n" not in str(exc.value)


def test_factor_zero_options_rejected(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])
    matrix_path = _write_json(
        tmp_path / "matrix_zero_opts.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {}},
            "scenarios": "scenarios.json",
        },
    )
    with pytest.raises(InputError) as exc:
        load_matrix(matrix_path)
    msg = str(exc.value)
    assert "model" in msg
    assert "at least one option" in msg
    assert "\n" not in msg


def test_limits_validation(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])

    base = {
        "command": ["agent", "{model}"],
        "factors": {"model": {"m1": {}}},
        "scenarios": "scenarios.json",
    }

    # parallel 0 and 65 rejected
    for bad_p in [0, 65]:
        p = _write_json(tmp_path / f"m_par_{bad_p}.json", dict(base, limits={"parallel": bad_p}))
        with pytest.raises(InputError) as exc:
            load_matrix(p)
        assert "\n" not in str(exc.value)

    # max_cost_usd 0 rejected
    p = _write_json(tmp_path / "m_cost_0.json", dict(base, limits={"max_cost_usd": 0}))
    with pytest.raises(InputError) as exc:
        load_matrix(p)
    assert "\n" not in str(exc.value)

    # max_runs 0 rejected
    p = _write_json(tmp_path / "m_runs_0.json", dict(base, limits={"max_runs": 0}))
    with pytest.raises(InputError) as exc:
        load_matrix(p)
    assert "\n" not in str(exc.value)

    # timeout_s 0 rejected
    p = _write_json(tmp_path / "m_timeout_0.json", dict(base, limits={"timeout_s": 0}))
    with pytest.raises(InputError) as exc:
        load_matrix(p)
    assert "\n" not in str(exc.value)


def test_strict_types_limits_and_scenarios(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])

    base = {
        "command": ["agent", "{model}"],
        "factors": {"model": {"m1": {}}},
        "scenarios": "scenarios.json",
    }

    # parallel "4" (string) rejected
    p_str = _write_json(tmp_path / "m_par_str.json", dict(base, limits={"parallel": "4"}))
    with pytest.raises(InputError) as exc_str:
        load_matrix(p_str)
    assert "limits.parallel" in str(exc_str.value)
    assert "\n" not in str(exc_str.value)

    # parallel true (boolean) rejected
    p_bool = _write_json(tmp_path / "m_par_bool.json", dict(base, limits={"parallel": True}))
    with pytest.raises(InputError) as exc_bool:
        load_matrix(p_bool)
    assert "limits.parallel" in str(exc_bool.value)
    assert "\n" not in str(exc_bool.value)

    # timeout_s 60 (int for float) accepted
    p_int_timeout = _write_json(tmp_path / "m_timeout_int.json", dict(base, limits={"timeout_s": 60}))
    m_ok = load_matrix(p_int_timeout)
    assert m_ok.limits.timeout_s == 60.0

    # scenario weight 2 (int for float) accepted
    sc_path = _write_json(tmp_path / "sc_int_weight.json", [{"id": "s1", "weight": 2}])
    p_sc_ok = _write_json(tmp_path / "m_sc_ok.json", dict(base, scenarios="sc_int_weight.json"))
    m_sc = load_matrix(p_sc_ok)
    scs = load_scenarios(p_sc_ok, m_sc)
    assert scs[0].weight == 2.0


def test_invalid_json_and_duplicates(tmp_path: Path):
    # Invalid JSON
    p1 = tmp_path / "bad.json"
    p1.write_text("{broken json: 123", encoding="utf-8")
    with pytest.raises(InputError) as exc1:
        load_matrix(p1)
    assert "\n" not in str(exc1.value)

    # Duplicate JSON keys
    p2 = tmp_path / "dup.json"
    p2.write_text(
        '{"command": ["a"], "command": ["b"], "factors": {"m": {"m1": {}}}, "scenarios": "s.json"}',
        encoding="utf-8",
    )
    with pytest.raises(InputError) as exc2:
        load_matrix(p2)
    assert "duplicate key 'command'" in str(exc2.value)
    assert "\n" not in str(exc2.value)


def test_load_scenarios(tmp_path: Path):
    sub = tmp_path / "nested"
    sub.mkdir()
    scenarios_file = sub / "my_scenarios.json"

    # Weight default 1
    _write_json(scenarios_file, [{"id": "s1"}])
    matrix_file = _write_json(
        sub / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "my_scenarios.json",
        },
    )
    m = load_matrix(matrix_file)
    scs = load_scenarios(matrix_file, m)
    assert len(scs) == 1
    assert scs[0].id == "s1"
    assert scs[0].weight == 1.0

    # Weight 0 rejected
    _write_json(scenarios_file, [{"id": "s1", "weight": 0}])
    with pytest.raises(InputError) as exc:
        load_scenarios(matrix_file, m)
    assert "\n" not in str(exc.value)

    # id "..\\etc" rejected naming it
    _write_json(scenarios_file, [{"id": r"..\etc"}])
    with pytest.raises(InputError) as exc:
        load_scenarios(matrix_file, m)
    assert repr(r"..\etc") in str(exc.value)
    assert "\n" not in str(exc.value)

    # ids "Refund-1" and "refund-1" rejected naming both
    _write_json(scenarios_file, [{"id": "Refund-1"}, {"id": "refund-1"}])
    with pytest.raises(InputError) as exc:
        load_scenarios(matrix_file, m)
    msg = str(exc.value)
    assert "Refund-1" in msg
    assert "refund-1" in msg
    assert "\n" not in msg

    # Bad scenario ids: "CON", "nul.json", "s1.", 65-char id rejected
    long_sc_65 = "s" * 65
    for bad_id in ["CON", "nul.json", "s1.", long_sc_65]:
        _write_json(scenarios_file, [{"id": bad_id}])
        with pytest.raises(InputError) as exc_bad:
            load_scenarios(matrix_file, m)
        assert repr(bad_id) in str(exc_bad.value)
        assert "\n" not in str(exc_bad.value)

    # Unknown key inside a scenarios item rejected
    _write_json(scenarios_file, [{"id": "s1", "unknown_scenario_key": "bad"}])
    with pytest.raises(InputError) as exc_unk:
        load_scenarios(matrix_file, m)
    assert "unknown_scenario_key" in str(exc_unk.value)
    assert "\n" not in str(exc_unk.value)


def test_non_ascii_facts(tmp_path: Path):
    scenarios_path = _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {
                "model": {
                    "m1": {"vendor": "Société", "description": "Modèle d'IA"}
                }
            },
            "scenarios": "scenarios.json",
        },
    )
    m = load_matrix(matrix_path)
    assert m.factors["model"]["m1"]["vendor"] == "Société"
    assert m.factors["model"]["m1"]["description"] == "Modèle d'IA"


def test_newline_in_pydantic_keys_produces_oneline_error(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])

    # Unknown key "fo\no" at top level -> message has no "\n" and no "\r"
    matrix_path = _write_json(
        tmp_path / "m_nl_top.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "fo\no": "bar",
        },
    )
    with pytest.raises(InputError) as exc_info:
        load_matrix(matrix_path)
    msg = str(exc_info.value)
    assert "\n" not in msg
    assert "\r" not in msg
    assert "fo" in msg

    # Unknown key "fo\no" in limits -> message has no "\n" and no "\r"
    matrix_path_lim = _write_json(
        tmp_path / "m_nl_lim.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "limits": {"parallel": 4, "fo\no": 10},
        },
    )
    with pytest.raises(InputError) as exc_info_lim:
        load_matrix(matrix_path_lim)
    msg_lim = str(exc_info_lim.value)
    assert "\n" not in msg_lim
    assert "\r" not in msg_lim
    assert "fo" in msg_lim


def test_non_finite_floats_rejected_in_matrix_and_scenarios(tmp_path: Path):
    scenarios_path = _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])

    # timeout_s Infinity rejected
    m_path_inf = _write_json(
        tmp_path / "m_inf.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "limits": {"timeout_s": float("inf")},
        },
    )
    with pytest.raises(InputError) as exc_inf:
        load_matrix(m_path_inf)
    assert "timeout_s" in str(exc_inf.value)
    assert "\n" not in str(exc_inf.value)

    # max_cost_usd Infinity rejected
    m_path_cost_inf = _write_json(
        tmp_path / "m_cost_inf.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "limits": {"max_cost_usd": float("inf")},
        },
    )
    with pytest.raises(InputError) as exc_cost_inf:
        load_matrix(m_path_cost_inf)
    assert "max_cost_usd" in str(exc_cost_inf.value)
    assert "\n" not in str(exc_cost_inf.value)

    # weight NaN rejected
    sc_path_nan = _write_json(
        tmp_path / "sc_nan.json",
        [{"id": "s1", "weight": float("nan")}],
    )
    m_path_sc = _write_json(
        tmp_path / "m_sc_nan.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "sc_nan.json",
        },
    )
    m = load_matrix(m_path_sc)
    with pytest.raises(InputError) as exc_sc_nan:
        load_scenarios(m_path_sc, m)
    assert "weight" in str(exc_sc_nan.value)
    assert "\n" not in str(exc_sc_nan.value)

    # weight Infinity rejected
    sc_path_inf = _write_json(
        tmp_path / "sc_inf.json",
        [{"id": "s1", "weight": float("inf")}],
    )
    m_path_sc_inf = _write_json(
        tmp_path / "m_sc_inf.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "sc_inf.json",
        },
    )
    m_inf = load_matrix(m_path_sc_inf)
    with pytest.raises(InputError) as exc_sc_inf:
        load_scenarios(m_path_sc_inf, m_inf)
    assert "weight" in str(exc_sc_inf.value)
    assert "\n" not in str(exc_sc_inf.value)


def test_matrix_with_utf8_bom_loads(tmp_path: Path):
    scenarios_path = tmp_path / "scenarios.json"
    scenarios_path.write_bytes(
        b"\xef\xbb\xbf" + json.dumps([{"id": "sc-1"}]).encode("utf-8")
    )

    matrix_data = {
        "command": ["toy-agent", "--model", "{model}"],
        "factors": {"model": {"m1": {}}},
        "scenarios": "scenarios.json",
    }
    matrix_path = tmp_path / "matrix_bom.json"
    matrix_path.write_bytes(
        b"\xef\xbb\xbf" + json.dumps(matrix_data).encode("utf-8")
    )

    m = load_matrix(matrix_path)
    assert m.command == ["toy-agent", "--model", "{model}"]
    assert "model" in m.factors

    scenarios = load_scenarios(matrix_path, m)
    assert len(scenarios) == 1
    assert scenarios[0].id == "sc-1"


def test_legacy_matrix_may_name_a_task_factor_and_use_it(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])
    path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{task}"],
            "factors": {"task": {"row-1": {}, "row-2": {}}},
            "scenarios": "scenarios.json",
        },
    )

    matrix = load_matrix(path)
    assert matrix.factors["task"] == {"row-1": {}, "row-2": {}}


def test_legacy_matrix_refuses_task_without_a_task_factor(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])
    path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{task}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )

    with pytest.raises(InputError) as exc:
        load_matrix(path)
    assert "{task}" in str(exc.value)


def test_only_the_yaml_caller_may_use_the_runner_task_input(tmp_path: Path):
    import sys

    import yaml

    from fault_matrix.config import load_config, write_compiled

    doc = {
        "agent": {"command": [sys.executable, "-c", "pass", "{task}", "{out}"]},
        "try": {"model": {"m1": {}}},
        "tests": [{"id": f"t{i}", "task": {"message": i}} for i in range(10)],
        "needs": {"requests_per_month": 100},
    }
    yaml_path = tmp_path / "faultmatrix.yaml"
    yaml_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    paths = write_compiled(load_config(yaml_path), tmp_path / "compiled")

    # The caller that still holds the YAML config passes the permission in code.
    matrix = load_matrix(paths["matrix"], task_input=True)
    assert any("{task}" in element for element in matrix.command)
    # The same compiled file read on its own has no rows, so {task} is refused.
    with pytest.raises(InputError) as exc:
        load_matrix(paths["matrix"])
    assert "{task}" in str(exc.value)


def test_a_matrix_json_marker_never_grants_the_runner_task_input(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])
    path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{task}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "evaluation": {"task_input": True},
        },
    )

    with pytest.raises(InputError):
        load_matrix(path)


def test_a_matrix_json_with_task_placeholder_is_refused_before_any_run(tmp_path: Path):
    import sys

    from typer.testing import CliRunner

    from fault_matrix.cli import app

    marker = tmp_path / "started"
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])
    matrix = _write_json(
        tmp_path / "matrix.json",
        {
            "command": [
                sys.executable,
                "-c",
                f"open({str(marker)!r}, 'w').close()",
                "{task}",
            ],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "evaluation": {"task_input": True},
        },
    )
    demand = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})

    result = CliRunner().invoke(
        app,
        ["run", str(matrix), "--demand", str(demand), "--stage", "smoke", "--yes"],
    )

    assert result.exit_code == 2, result.output
    assert "task_input" in result.output or "{task}" in result.output
    assert not marker.exists()


def test_command_placeholders_unbalanced_and_nested_braces(tmp_path: Path):
    _write_json(tmp_path / "scenarios.json", [{"id": "s1"}])

    # Unbalanced opening brace "{harness"
    m_path_unbal = _write_json(
        tmp_path / "m_unbal.json",
        {
            "command": ["toy-agent", "{harness"],
            "factors": {"harness": {"crew": {}}},
            "scenarios": "scenarios.json",
        },
    )
    with pytest.raises(InputError) as exc_unbal:
        load_matrix(m_path_unbal)
    assert "{harness" in str(exc_unbal.value)
    assert "\n" not in str(exc_unbal.value)

    # Nested braces "{{harness}}"
    m_path_nested = _write_json(
        tmp_path / "m_nested.json",
        {
            "command": ["toy-agent", "{{harness}}"],
            "factors": {"harness": {"crew": {}}},
            "scenarios": "scenarios.json",
        },
    )
    with pytest.raises(InputError) as exc_nested:
        load_matrix(m_path_nested)
    assert "{{harness}}" in str(exc_nested.value)
    assert "\n" not in str(exc_nested.value)

    # Unbalanced closing brace "harness}"
    m_path_close = _write_json(
        tmp_path / "m_close.json",
        {
            "command": ["toy-agent", "harness}"],
            "factors": {"harness": {"crew": {}}},
            "scenarios": "scenarios.json",
        },
    )
    with pytest.raises(InputError) as exc_close:
        load_matrix(m_path_close)
    assert "harness}" in str(exc_close.value)
    assert "\n" not in str(exc_close.value)
