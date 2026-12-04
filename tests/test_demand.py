import json
from pathlib import Path
import pytest
from pydantic import ValidationError

from fault_matrix.schemas import InputError
from fault_matrix.demand import (
    Demand,
    FactMust,
    MetricMust,
    Prefer,
    load_demand,
    rule_label,
    breaks,
    same_json,
    violation_runs_needed,
)


def _write_json(path: Path, data) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_breaks():
    # {"residency":"us"} breaks in [onprem]
    m_in_onprem = FactMust(fact="residency", **{"in": ["onprem"]})
    assert breaks({"residency": "us"}, m_in_onprem) is True

    # {} breaks in [onprem] (fail closed)
    assert breaks({}, m_in_onprem) is True

    # {} passes not_in [us]
    m_not_in_us = FactMust(fact="residency", not_in=["us"])
    assert breaks({}, m_not_in_us) is False

    # {"residency":"us"} breaks not_in [us]
    assert breaks({"residency": "us"}, m_not_in_us) is True

    # {"residency":"eu"} passes not_in [us]
    assert breaks({"residency": "eu"}, m_not_in_us) is False

    # {"residency":"onprem"} passes in [onprem, eu]
    m_in_multi = FactMust(fact="residency", **{"in": ["onprem", "eu"]})
    assert breaks({"residency": "onprem"}, m_in_multi) is False


def test_breaks_compares_fact_values_by_json_type():
    """D4: true never equals 1; a number still equals the same number (1 == 1.0)."""
    # in:[true] rejects the number 1 and in:[1] rejects the boolean true.
    assert breaks({"flag": 1}, FactMust(fact="flag", **{"in": [True]})) is True
    assert breaks({"flag": True}, FactMust(fact="flag", **{"in": [1]})) is True
    # not_in:[true] accepts the number 1.
    assert breaks({"flag": 1}, FactMust(fact="flag", not_in=[True])) is False
    # Numbers compare by value: the float 1.0 is the allowed 1.
    assert breaks({"flag": 1.0}, FactMust(fact="flag", **{"in": [1]})) is False


def test_same_json_is_strict_at_every_depth():
    """Round 5: a bool is never the number it equals, inside lists and maps too."""
    assert same_json({"enabled": True}, {"enabled": 1}) is False
    assert same_json([True], [1]) is False
    assert same_json({"a": 1}, {"a": 1.0}) is True
    assert same_json({"a": [1, {"b": False}]}, {"a": [1.0, {"b": False}]}) is True
    assert same_json({"a": [True]}, {"a": [1]}) is False
    # Strings never equal a bool or a number; object keys must match exactly.
    assert same_json("1", 1) is False
    assert same_json("true", True) is False
    assert same_json({"a": 1}, {"a": 1, "b": 2}) is False


def test_fact_must_validation(tmp_path: Path):
    # Both in and not_in -> InputError at load
    p1 = _write_json(
        tmp_path / "d1.json",
        {
            "volume_per_month": 1000,
            "must": [{"fact": "residency", "in": ["eu"], "not_in": ["us"]}],
        },
    )
    with pytest.raises(InputError) as exc1:
        load_demand(p1)
    assert "\n" not in str(exc1.value)

    # Neither in nor not_in -> InputError at load
    p2 = _write_json(
        tmp_path / "d2.json",
        {
            "volume_per_month": 1000,
            "must": [{"fact": "residency"}],
        },
    )
    with pytest.raises(InputError) as exc2:
        load_demand(p2)
    assert "\n" not in str(exc2.value)

    # Direct model construction
    with pytest.raises(ValidationError):
        FactMust(fact="residency", **{"in": ["eu"], "not_in": ["us"]})
    with pytest.raises(ValidationError):
        FactMust(fact="residency")


def test_violation_rate(tmp_path: Path):
    base = {"volume_per_month": 1000}

    # max 0 -> InputError containing "zero risk cannot be shown by testing"
    p_zero = _write_json(
        tmp_path / "d_zero.json",
        dict(
            base,
            must=[{"metric": "violation_rate", "max": 0, "confidence": 0.95}],
        ),
    )
    with pytest.raises(InputError) as exc_zero:
        load_demand(p_zero)
    assert "zero risk cannot be shown by testing" in str(exc_zero.value)
    assert "\n" not in str(exc_zero.value)

    # max 1 -> InputError
    p_max1 = _write_json(
        tmp_path / "d_max1.json",
        dict(
            base,
            must=[{"metric": "violation_rate", "max": 1, "confidence": 0.95}],
        ),
    )
    with pytest.raises(InputError) as exc_max1:
        load_demand(p_max1)
    assert "\n" not in str(exc_max1.value)

    # confidence 0 -> InputError
    p_c0 = _write_json(
        tmp_path / "d_c0.json",
        dict(
            base,
            must=[{"metric": "violation_rate", "max": 0.001, "confidence": 0}],
        ),
    )
    with pytest.raises(InputError) as exc_c0:
        load_demand(p_c0)
    assert "\n" not in str(exc_c0.value)

    # confidence 1 -> InputError
    p_c1 = _write_json(
        tmp_path / "d_c1.json",
        dict(
            base,
            must=[{"metric": "violation_rate", "max": 0.001, "confidence": 1}],
        ),
    )
    with pytest.raises(InputError) as exc_c1:
        load_demand(p_c1)
    assert "\n" not in str(exc_c1.value)

    # missing confidence -> InputError
    p_no_c = _write_json(
        tmp_path / "d_no_c.json",
        dict(
            base,
            must=[{"metric": "violation_rate", "max": 0.001}],
        ),
    )
    with pytest.raises(InputError) as exc_no_c:
        load_demand(p_no_c)
    assert "\n" not in str(exc_no_c.value)

    # max too small (1e-17) surfaces at load (exit 2)
    p_tiny = _write_json(
        tmp_path / "d_tiny.json",
        dict(
            base,
            must=[{"metric": "violation_rate", "max": 1e-17, "confidence": 0.95}],
        ),
    )
    with pytest.raises(InputError) as exc_tiny:
        load_demand(p_tiny)
    assert "too small to compute runs needed" in str(exc_tiny.value)
    assert repr(1e-17) in str(exc_tiny.value)
    assert "\n" not in str(exc_tiny.value)


def test_violation_runs_needed():
    assert violation_runs_needed(0.001, 0.95) == 2995
    assert violation_runs_needed(0.01, 0.95) == 299
    assert violation_runs_needed(0.05, 0.95) == 59

    # max 0 -> InputError containing "zero risk cannot be shown by testing"
    with pytest.raises(InputError) as exc_zero:
        violation_runs_needed(0, 0.95)
    assert "zero risk cannot be shown by testing" in str(exc_zero.value)
    assert "\n" not in str(exc_zero.value)

    # max 1 -> InputError
    with pytest.raises(InputError) as exc_max1:
        violation_runs_needed(1, 0.95)
    assert "\n" not in str(exc_max1.value)

    # confidence 0 or 1 -> InputError
    with pytest.raises(InputError) as exc_c0:
        violation_runs_needed(0.01, 0)
    assert "\n" not in str(exc_c0.value)

    with pytest.raises(InputError) as exc_c1:
        violation_runs_needed(0.01, 1)
    assert "\n" not in str(exc_c1.value)

    # max too small (1e-17) -> InputError
    with pytest.raises(InputError) as exc_tiny:
        violation_runs_needed(1e-17, 0.95)
    msg = str(exc_tiny.value)
    assert "is too small to compute runs needed" in msg
    assert repr(1e-17) in msg
    assert "\n" not in msg


def test_demand_validation_errors(tmp_path: Path):
    base = {"volume_per_month": 1000}

    # unknown metric in must -> InputError
    p1 = _write_json(
        tmp_path / "d_unk_m.json",
        dict(base, must=[{"metric": "unknown_metric", "min": 0.5}]),
    )
    with pytest.raises(InputError) as exc1:
        load_demand(p1)
    assert "\n" not in str(exc1.value)

    # unknown metric in prefer -> InputError
    p1b = _write_json(
        tmp_path / "d_unk_pref.json",
        dict(base, prefer=[{"metric": "unknown_metric"}]),
    )
    with pytest.raises(InputError) as exc1b:
        load_demand(p1b)
    assert "\n" not in str(exc1b.value)

    # prefer tie non-numeric -> InputError
    p_tie_str = _write_json(
        tmp_path / "d_tie_str.json",
        dict(base, prefer=[{"metric": "latency_mean_s", "tie": "fast"}]),
    )
    with pytest.raises(InputError) as exc_tie_str:
        load_demand(p_tie_str)
    assert "\n" not in str(exc_tie_str.value)

    # must min non-numeric -> InputError
    p_min_str = _write_json(
        tmp_path / "d_min_str.json",
        dict(base, must=[{"metric": "correctness", "min": "good"}]),
    )
    with pytest.raises(InputError) as exc_min_str:
        load_demand(p_min_str)
    assert "\n" not in str(exc_min_str.value)

    # strict type rejection: volume_per_month "1000" (string) -> InputError
    p_vol_str = _write_json(tmp_path / "d_vol_str.json", {"volume_per_month": "1000"})
    with pytest.raises(InputError) as exc_vol_str:
        load_demand(p_vol_str)
    assert "\n" not in str(exc_vol_str.value)

    # strict type rejection: volume_per_month true (bool) -> InputError
    p_vol_bool = _write_json(tmp_path / "d_vol_bool.json", {"volume_per_month": True})
    with pytest.raises(InputError) as exc_vol_bool:
        load_demand(p_vol_bool)
    assert "\n" not in str(exc_vol_bool.value)

    # prefer tie -1 -> InputError
    p2 = _write_json(
        tmp_path / "d_tie_neg.json",
        dict(base, prefer=[{"metric": "correctness", "tie": -1}]),
    )
    with pytest.raises(InputError) as exc2:
        load_demand(p2)
    assert "\n" not in str(exc2.value)

    # volume_per_month 0 -> InputError
    p3 = _write_json(tmp_path / "d_vol_0.json", {"volume_per_month": 0})
    with pytest.raises(InputError) as exc3:
        load_demand(p3)
    assert "\n" not in str(exc3.value)

    # unknown key -> InputError
    p4 = _write_json(
        tmp_path / "d_extra.json",
        {"volume_per_month": 1000, "unknown_field": 42},
    )
    with pytest.raises(InputError) as exc4:
        load_demand(p4)
    assert "unknown_field" in str(exc4.value)
    assert "\n" not in str(exc4.value)

    # must item with both fact and metric -> InputError
    p5 = _write_json(
        tmp_path / "d_both.json",
        dict(
            base,
            must=[{"fact": "residency", "metric": "correctness", "in": ["eu"]}],
        ),
    )
    with pytest.raises(InputError) as exc5:
        load_demand(p5)
    assert "\n" not in str(exc5.value)

    # must item with neither fact nor metric -> InputError
    p6 = _write_json(
        tmp_path / "d_neither.json",
        dict(base, must=[{"some_key": "val"}]),
    )
    with pytest.raises(InputError) as exc6:
        load_demand(p6)
    assert "\n" not in str(exc6.value)

    # duplicate JSON keys -> InputError
    p7 = tmp_path / "d_dup.json"
    p7.write_text('{"volume_per_month": 100, "volume_per_month": 200}', encoding="utf-8")
    with pytest.raises(InputError) as exc7:
        load_demand(p7)
    assert "duplicate key" in str(exc7.value)
    assert "\n" not in str(exc7.value)


def test_rule_label():
    m1 = FactMust(fact="residency", **{"in": ["onprem", "eu"]})
    assert rule_label(m1) == "residency in [onprem, eu]"

    m2 = FactMust(fact="licence", not_in=["research-only"])
    assert rule_label(m2) == "licence not_in [research-only]"


def test_valid_demand_loads(tmp_path: Path):
    data = {
        "volume_per_month": 50000,
        "must": [
            {"fact": "residency", "in": ["onprem", "eu"]},
            {"metric": "violation_rate", "max": 0.001, "confidence": 0.95},
            {"metric": "correctness", "min": 0.85},
        ],
        "prefer": [
            {"metric": "net_value_per_month"},
            {"metric": "latency_mean_s", "tie": 0.1},
        ],
        "money": {
            "value_per_success_usd": 1.00,
            "cost_per_failure_usd": 0.20,
            "cost_per_violation_usd": 50.00,
        },
    }
    p = _write_json(tmp_path / "demand.json", data)
    d = load_demand(p)

    assert d.volume_per_month == 50000
    assert len(d.must) == 3
    assert isinstance(d.must[0], FactMust)
    assert d.must[0].fact == "residency"
    assert d.must[0].in_ == ["onprem", "eu"]

    assert isinstance(d.must[1], MetricMust)
    assert d.must[1].metric == "violation_rate"
    assert d.must[1].max == 0.001
    assert d.must[1].confidence == 0.95

    assert isinstance(d.must[2], MetricMust)
    assert d.must[2].metric == "correctness"
    assert d.must[2].min == 0.85

    assert len(d.prefer) == 2
    assert d.prefer[0].metric == "net_value_per_month"
    assert d.prefer[0].tie is None
    assert d.prefer[1].metric == "latency_mean_s"
    assert d.prefer[1].tie == 0.1

    assert d.money is not None
    assert d.money.value_per_success_usd == 1.00
    assert d.money.cost_per_failure_usd == 0.20
    assert d.money.cost_per_violation_usd == 50.00


def test_non_finite_numbers_rejected_in_demand(tmp_path: Path):
    # volume_per_month Infinity rejected
    p_vol_inf = _write_json(
        tmp_path / "d_vol_inf.json",
        {"volume_per_month": float("inf")},
    )
    with pytest.raises(InputError) as exc_vol_inf:
        load_demand(p_vol_inf)
    assert "volume_per_month" in str(exc_vol_inf.value)
    assert "\n" not in str(exc_vol_inf.value)

    # volume_per_month NaN rejected
    p_vol_nan = _write_json(
        tmp_path / "d_vol_nan.json",
        {"volume_per_month": float("nan")},
    )
    with pytest.raises(InputError) as exc_vol_nan:
        load_demand(p_vol_nan)
    assert "volume_per_month" in str(exc_vol_nan.value)
    assert "\n" not in str(exc_vol_nan.value)

    # must min NaN rejected
    p_min_nan = _write_json(
        tmp_path / "d_min_nan.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": float("nan")}],
        },
    )
    with pytest.raises(InputError) as exc_min_nan:
        load_demand(p_min_nan)
    assert "\n" not in str(exc_min_nan.value)

    # prefer tie Infinity rejected
    p_tie_inf = _write_json(
        tmp_path / "d_tie_inf.json",
        {
            "volume_per_month": 1000,
            "prefer": [{"metric": "latency_mean_s", "tie": float("inf")}],
        },
    )
    with pytest.raises(InputError) as exc_tie_inf:
        load_demand(p_tie_inf)
    assert "\n" not in str(exc_tie_inf.value)

    # money field NaN rejected
    p_money_nan = _write_json(
        tmp_path / "d_money_nan.json",
        {
            "volume_per_month": 1000,
            "money": {
                "value_per_success_usd": float("nan"),
                "cost_per_failure_usd": 0.2,
                "cost_per_violation_usd": 50.0,
            },
        },
    )
    with pytest.raises(InputError) as exc_money_nan:
        load_demand(p_money_nan)
    assert "\n" not in str(exc_money_nan.value)


def test_metric_must_min_max_ordering(tmp_path: Path):
    # min > max rejected
    p_min_gt_max = _write_json(
        tmp_path / "d_min_gt_max.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.9, "max": 0.8}],
        },
    )
    with pytest.raises(InputError) as exc_min_gt:
        load_demand(p_min_gt_max)
    msg = str(exc_min_gt.value)
    assert "min must be <= max" in msg
    assert "Value error, " not in msg
    assert "\n" not in msg

    # min < max accepted
    p_min_le_max = _write_json(
        tmp_path / "d_min_le_max.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.8, "max": 0.9}],
        },
    )
    d = load_demand(p_min_le_max)
    assert d.must[0].min == 0.8
    assert d.must[0].max == 0.9

    # min == max accepted
    p_min_eq_max = _write_json(
        tmp_path / "d_min_eq_max.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.85, "max": 0.85}],
        },
    )
    d_eq = load_demand(p_min_eq_max)
    assert d_eq.must[0].min == 0.85
    assert d_eq.must[0].max == 0.85


def test_metric_must_confidence_every_metric(tmp_path: Path):
    # confidence out of (0, 1) bounds rejected for non-violation_rate metric
    for bad_c in [0, 1, 1.5, -0.1]:
        p_bad_c = _write_json(
            tmp_path / f"d_bad_c_{bad_c}.json",
            {
                "volume_per_month": 1000,
                "must": [{"metric": "correctness", "min": 0.8, "confidence": bad_c}],
            },
        )
        with pytest.raises(InputError) as exc_bad_c:
            load_demand(p_bad_c)
        msg = str(exc_bad_c.value)
        assert "confidence must be between 0 and 1 exclusive" in msg
        assert "Value error, " not in msg
        assert "\n" not in msg

    # confidence in (0, 1) accepted
    p_good_c = _write_json(
        tmp_path / "d_good_c.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.8, "confidence": 0.95}],
        },
    )
    d = load_demand(p_good_c)
    assert d.must[0].confidence == 0.95


def test_violation_rate_grammar_and_strip_value_error(tmp_path: Path):
    # missing max uses "violation_rate must needs 'max'" and strips "Value error, "
    p_no_max = _write_json(
        tmp_path / "d_no_max.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "violation_rate", "confidence": 0.95}],
        },
    )
    with pytest.raises(InputError) as exc_no_max:
        load_demand(p_no_max)
    msg_max = str(exc_no_max.value)
    assert "violation_rate must needs 'max'" in msg_max
    assert "requires" not in msg_max
    assert "Value error, " not in msg_max
    assert "\n" not in msg_max

    # missing confidence uses "violation_rate must needs 'confidence'" and strips "Value error, "
    p_no_conf = _write_json(
        tmp_path / "d_no_conf.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "violation_rate", "max": 0.001}],
        },
    )
    with pytest.raises(InputError) as exc_no_conf:
        load_demand(p_no_conf)
    msg_conf = str(exc_no_conf.value)
    assert "violation_rate must needs 'confidence'" in msg_conf
    assert "requires" not in msg_conf
    assert "Value error, " not in msg_conf
    assert "\n" not in msg_conf


def test_demand_oneline_error_newline_in_key(tmp_path: Path):
    # Unknown key "fo\no" at top level
    p_nl_top = _write_json(
        tmp_path / "d_nl_top.json",
        {"volume_per_month": 1000, "fo\no": "bad"},
    )
    with pytest.raises(InputError) as exc_nl_top:
        load_demand(p_nl_top)
    msg_top = str(exc_nl_top.value)
    assert "\n" not in msg_top
    assert "\r" not in msg_top
    assert "fo" in msg_top

    # Unknown key "fo\no" in must item
    p_nl_must = _write_json(
        tmp_path / "d_nl_must.json",
        {
            "volume_per_month": 1000,
            "must": [{"metric": "correctness", "min": 0.5, "fo\no": "bad"}],
        },
    )
    with pytest.raises(InputError) as exc_nl_must:
        load_demand(p_nl_must)
    msg_must = str(exc_nl_must.value)
    assert "\n" not in msg_must
    assert "\r" not in msg_must
    assert "fo" in msg_must


def test_demand_with_utf8_bom_loads(tmp_path: Path):
    data = {
        "volume_per_month": 1000,
        "must": [{"fact": "residency", "in": ["eu"]}],
    }
    p = tmp_path / "demand_bom.json"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps(data).encode("utf-8"))
    d = load_demand(p)
    assert d.volume_per_month == 1000
    assert len(d.must) == 1


def test_violation_rate_min_rejected(tmp_path: Path):
    base = {"volume_per_month": 1000}

    # violation_rate with min, max, confidence -> InputError on one line
    p1 = _write_json(
        tmp_path / "d_vr_min1.json",
        dict(
            base,
            must=[{"metric": "violation_rate", "min": 0.01, "max": 0.05, "confidence": 0.95}],
        ),
    )
    with pytest.raises(InputError) as exc1:
        load_demand(p1)
    msg1 = str(exc1.value)
    assert "violation_rate must takes only max and confidence" in msg1
    assert "\n" not in msg1

    # violation_rate with only min -> InputError on one line
    p2 = _write_json(
        tmp_path / "d_vr_min2.json",
        dict(
            base,
            must=[{"metric": "violation_rate", "min": 0.01}],
        ),
    )
    with pytest.raises(InputError) as exc2:
        load_demand(p2)
    msg2 = str(exc2.value)
    assert "violation_rate must takes only max and confidence" in msg2
    assert "\n" not in msg2

    # Direct model construction
    with pytest.raises(ValidationError) as exc_model:
        MetricMust(metric="violation_rate", min=0.01, max=0.05, confidence=0.95)
    assert "violation_rate must takes only max and confidence" in str(exc_model.value)


def test_net_value_per_month_needs_money_rejected_at_load(tmp_path: Path):
    base = {"volume_per_month": 1000}

    # prefer with net_value_per_month without money -> InputError on one line
    p_pref = _write_json(
        tmp_path / "d_nv_pref.json",
        dict(base, prefer=[{"metric": "net_value_per_month"}]),
    )
    with pytest.raises(InputError) as exc_pref:
        load_demand(p_pref)
    msg_pref = str(exc_pref.value)
    assert "net_value_per_month needs money in the demand" in msg_pref
    assert "\n" not in msg_pref

    # must with net_value_per_month without money -> InputError on one line
    p_must = _write_json(
        tmp_path / "d_nv_must.json",
        dict(base, must=[{"metric": "net_value_per_month", "min": 100.0}]),
    )
    with pytest.raises(InputError) as exc_must:
        load_demand(p_must)
    msg_must = str(exc_must.value)
    assert "net_value_per_month needs money in the demand" in msg_must
    assert "\n" not in msg_must

    # both prefer and must with net_value_per_month without money -> InputError on one line
    p_both = _write_json(
        tmp_path / "d_nv_both.json",
        dict(
            base,
            must=[{"metric": "net_value_per_month", "min": 100.0}],
            prefer=[{"metric": "net_value_per_month"}],
        ),
    )
    with pytest.raises(InputError) as exc_both:
        load_demand(p_both)
    msg_both = str(exc_both.value)
    assert "net_value_per_month needs money in the demand" in msg_both
    assert "\n" not in msg_both

    # Direct model construction without money -> ValidationError
    with pytest.raises(ValidationError) as exc_m1:
        Demand(volume_per_month=1000, prefer=[Prefer(metric="net_value_per_month")])
    assert "net_value_per_month needs money in the demand" in str(exc_m1.value)

    with pytest.raises(ValidationError) as exc_m2:
        Demand(
            volume_per_month=1000,
            must=[MetricMust(metric="net_value_per_month", min=100.0)],
        )
    assert "net_value_per_month needs money in the demand" in str(exc_m2.value)

    # With money -> loads cleanly
    p_ok = _write_json(
        tmp_path / "d_nv_ok.json",
        dict(
            base,
            must=[{"metric": "net_value_per_month", "min": 100.0}],
            prefer=[{"metric": "net_value_per_month"}],
            money={
                "value_per_success_usd": 1.0,
                "cost_per_failure_usd": 0.2,
                "cost_per_violation_usd": 50.0,
            },
        ),
    )
    d = load_demand(p_ok)
    assert d.prefer[0].metric == "net_value_per_month"
    assert len(d.must) == 1
    assert d.money is not None


def test_scope_defaults_to_scenario_set_and_loads_on_rate_needs(tmp_path: Path):
    base = {"volume_per_month": 1000}
    p = _write_json(
        tmp_path / "d_scope_ok.json",
        dict(
            base,
            must=[
                {"metric": "correctness", "min": 0.9},
                {"metric": "violation_rate", "max": 0.01, "confidence": 0.95, "scope": "population"},
                {"metric": "latency_p95_s", "max": 2.0, "scope": "population"},
            ],
        ),
    )
    d = load_demand(p)
    assert d.must[0].scope == "scenario_set"  # missing key = scenario_set
    assert d.must[1].scope == "population"
    assert d.must[2].scope == "population"


def test_scope_population_is_rejected_on_non_rate_needs(tmp_path: Path):
    base = {"volume_per_month": 1000}
    cases = [
        {"metric": "correctness", "max": 0.9, "scope": "population"},
        {"metric": "correctness", "min": 0.5, "max": 0.9, "scope": "population"},
        {"metric": "latency_p95_s", "min": 0.1, "scope": "population"},
        {"metric": "calls_per_run", "max": 3.0, "scope": "population"},
    ]
    for i, must in enumerate(cases):
        p = _write_json(tmp_path / f"d_scope_bad_{i}.json", dict(base, must=[must]))
        with pytest.raises(InputError) as exc:
            load_demand(p)
        msg = str(exc.value)
        assert "scope population is only allowed on a rate need" in msg
        assert "\n" not in msg

    with pytest.raises(ValidationError) as exc_model:
        MetricMust(metric="calls_per_run", max=3.0, scope="population")
    assert "scope population is only allowed on a rate need" in str(exc_model.value)


def test_scope_unknown_value_exits_with_one_line(tmp_path: Path):
    p = _write_json(
        tmp_path / "d_scope_everything.json",
        {
            "volume_per_month": 1000,
            "must": [
                {"metric": "correctness", "min": 0.9, "scope": "everything"},
            ],
        },
    )
    with pytest.raises(InputError) as exc:
        load_demand(p)
    msg = str(exc.value)
    assert "scope" in msg
    assert "scenario_set" in msg and "population" in msg
    assert "\n" not in msg


def test_scope_round_trips_through_the_stored_demand(tmp_path: Path):
    # results.json stores demand.model_dump(), which always carries the default
    # scope, so a non-rate must must still validate when it is read back.
    p = _write_json(
        tmp_path / "d_scope_roundtrip.json",
        {
            "volume_per_month": 1000,
            "must": [
                {"metric": "correctness", "max": 0.9},
                {"metric": "violation_rate", "max": 0.01, "confidence": 0.95},
            ],
        },
    )
    d = load_demand(p)
    stored = d.model_dump(by_alias=True, exclude_none=True)
    assert stored["must"][0]["scope"] == "scenario_set"
    assert Demand.model_validate(stored) == d


