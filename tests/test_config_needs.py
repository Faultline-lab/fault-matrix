"""Task 6: needs convenience keys and the escape hatch map to Demand; money defaults."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from fault_matrix.cli import app
from fault_matrix.config import load_config, write_compiled
from fault_matrix.demand import FactMust, MetricMust
from fault_matrix.schemas import InputError

REPO = Path(__file__).resolve().parents[1]
SHOPCO = REPO / "examples" / "shopco"


def _base(needs: dict) -> dict:
    return {
        "agent": {"command": [sys.executable, "-c", "pass", "--out={out}"]},
        "try": {"model": {"m1": {}}},
        "tests": [{"id": f"s{i:02d}"} for i in range(12)],
        "needs": needs,
    }


def _write(path: Path, doc: dict) -> Path:
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


def _demand(needs: dict, tmp_path: Path):
    return load_config(_write(tmp_path / "c.yaml", _base(needs))).demand


def test_the_three_convenience_keys_become_the_documented_musts(tmp_path: Path):
    demand = _demand(
        {
            "requests_per_month": 50000,
            "data_may_go": ["eu", "onprem"],
            "minimum_correct": 0.90,
            "max_rule_breaks": 0.001,
        },
        tmp_path,
    )

    assert demand.volume_per_month == 50000.0
    residency, correctness, violation = demand.must
    assert isinstance(residency, FactMust)
    assert residency.fact == "residency" and residency.in_ == ["eu", "onprem"]
    assert isinstance(correctness, MetricMust)
    assert correctness.metric == "correctness" and correctness.min == 0.90
    assert isinstance(violation, MetricMust)
    assert violation.metric == "violation_rate" and violation.max == 0.001
    assert violation.confidence == 0.95
    assert [p.metric for p in demand.prefer] == ["net_value_per_month"]


def test_money_defaults_and_overrides(tmp_path: Path):
    default = _demand({"requests_per_month": 1}, tmp_path)
    assert default.money is not None
    assert (
        default.money.value_per_success_usd,
        default.money.cost_per_failure_usd,
        default.money.cost_per_violation_usd,
    ) == (1.0, 0.2, 50.0)

    given = _demand({"requests_per_month": 1, "money": {"rule_break_usd": 500}}, tmp_path)
    assert given.money is not None
    assert given.money.cost_per_violation_usd == 500.0
    assert given.money.value_per_success_usd == 1.0


def test_the_escape_hatch_is_used_verbatim(tmp_path: Path):
    demand = _demand(
        {
            "requests_per_month": 10,
            "must": [{"metric": "latency_p95_s", "max": 2.5}, {"fact": "licence", "not_in": ["proprietary"]}],
            "prefer": [{"metric": "latency_mean_s", "tie": 0.1}],
        },
        tmp_path,
    )
    assert isinstance(demand.must[0], MetricMust) and demand.must[0].metric == "latency_p95_s"
    assert isinstance(demand.must[1], FactMust) and demand.must[1].fact == "licence"
    assert [p.metric for p in demand.prefer] == ["latency_mean_s"]


@pytest.mark.parametrize(
    "needs",
    [
        {"requests_per_month": 100, "minimum_correct": 0.9, "must": [{"metric": "correctness", "min": 0.8}]},
        {
            "requests_per_month": 100,
            "max_rule_breaks": 0.01,
            "must": [{"metric": "violation_rate", "max": 0.02, "confidence": 0.9}],
        },
    ],
)
def test_a_duplicate_metric_exits_2(tmp_path: Path, needs: dict):
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", _base(needs)))
    assert "delete" in str(err.value)


def test_zero_rule_breaks_exits_2(tmp_path: Path):
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", _base({"requests_per_month": 100, "max_rule_breaks": 0})))
    assert "zero risk cannot be shown by testing" in str(err.value)


def test_a_needs_file_path_works(tmp_path: Path):
    (tmp_path / "support-needs.yaml").write_text(
        yaml.safe_dump({"requests_per_month": 50000, "minimum_correct": 0.9}), encoding="utf-8"
    )
    conf = load_config(_write(tmp_path / "c.yaml", _base("support-needs.yaml")))
    assert conf.demand.volume_per_month == 50000.0
    assert conf.demand.must[0].metric == "correctness"


def test_the_shopco_split_needs_file_is_the_one_the_one_file_compiles_to(tmp_path: Path):
    one = load_config(SHOPCO / "faultmatrix.yaml")
    split = load_config(SHOPCO / "split" / "faultmatrix.yaml")
    assert split.demand == one.demand
    assert split.demand.volume_per_month == 50000.0
    assert any(isinstance(m, MetricMust) and m.metric == "violation_rate" for m in split.demand.must)


def test_unknown_needs_key_exits_2(tmp_path: Path):
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", _base({"requests_per_month": 1, "minimum_corret": 0.9})))
    assert "minimum_corret" in str(err.value)


def test_missing_requests_per_month_exits_2(tmp_path: Path):
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", _base({"minimum_correct": 0.9})))
    assert "requests_per_month" in str(err.value)


def test_plan_prints_the_clean_runs_line_for_zero_point_zero_zero_one(tmp_path: Path):
    conf = load_config(_write(tmp_path / "c.yaml", _base({"requests_per_month": 100, "max_rule_breaks": 0.001})))
    paths = write_compiled(conf, tmp_path / "compiled")

    result = CliRunner().invoke(app, ["plan", str(paths["matrix"]), "--demand", str(paths["demand"])])
    assert result.exit_code == 0, result.output
    assert "clean runs needed for violation_rate <= 0.001" in result.output
