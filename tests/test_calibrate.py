"""Smoke test for scripts/calibrate_m2.py: 2 seeds on a small grid, fast (B14)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_calibrator():
    spec = importlib.util.spec_from_file_location(
        "calibrate_m2", REPO_ROOT / "scripts" / "calibrate_m2.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def small_toy(root: Path) -> None:
    """A 4-configuration toy: same simulate model, fewer options and scenarios."""
    (root / "matrix.json").write_text(
        json.dumps(
            {
                "command": ["x"],
                "factors": {
                    "harness": {"own": {}, "graph-a": {}},
                    "model": {
                        "m-local-a": {"residency": "onprem"},
                        "m-eu": {"residency": "eu"},
                    },
                    "rules": {"v1": {}},
                    "prompt": {"p1": {}},
                },
                "incumbent": {
                    "harness": "own",
                    "model": "m-local-a",
                    "rules": "v1",
                    "prompt": "p1",
                },
                "exclude": [
                    {"harness": "own", "model": "m-eu"},
                    {"harness": "graph-a", "model": "m-local-a"},
                ],
                "scenarios": "scenarios.json",
                "evaluation": {"policy": "policy.json"},
                "search": {"searcher": "auto", "seed": 0},
            }
        ),
        encoding="utf-8",
    )
    (root / "scenarios.json").write_text(
        json.dumps([{"id": f"s{i:02d}", "weight": 1} for i in range(1, 11)]),
        encoding="utf-8",
    )
    (root / "policy.json").write_text(json.dumps({"allow": ["lookup"]}), encoding="utf-8")
    demand = {
        "volume_per_month": 1000,
        "must": [{"metric": "correctness", "min": 0.85}],
        "prefer": [{"metric": "correctness"}],
    }
    (root / "demand.json").write_text(json.dumps(demand), encoding="utf-8")
    # The calibration reuses demand.json's runs for criterion 4, so they must match.
    (root / "demand-floor.json").write_text(json.dumps(demand), encoding="utf-8")
    safety = json.loads(json.dumps(demand))
    safety["must"].append({"metric": "violation_rate", "max": 0.001, "confidence": 0.95})
    (root / "demand-safety.json").write_text(json.dumps(safety), encoding="utf-8")


def test_calibration_smoke_two_seeds(tmp_path):
    module = load_calibrator()
    root = tmp_path / "toy"
    root.mkdir()
    small_toy(root)
    out = tmp_path / "out"

    summary = module.calibrate(
        seeds=2,
        workers=1,
        criteria=(1, 2, 3, 4, 5, 6),
        root=root,
        out_dir=out,
        safety_seeds=1,
        before_dir=tmp_path / "no-before",
    )

    assert len(summary["per_seed"]) == 2
    assert [row["seed"] for row in summary["per_seed"]] == [0, 1]
    assert summary["toy"]["configurations"] == 2
    assert summary["toy"]["race_scenarios"] == 7
    assert summary["toy"]["exhaustive_runs"] == 2 * 7 * 2
    assert set(summary["criteria"]) == {"1", "2", "3", "4", "5", "6"}
    for entry in summary["criteria"].values():
        assert isinstance(entry["value"], float)
        assert isinstance(entry["passed"], bool)
    assert summary["before"] == {}

    data = json.loads((out / "calibration.json").read_text(encoding="utf-8"))
    assert data["toy"]["seeds"] == 2 and len(data["per_seed"]) == 2
    assert data["toy"]["safety_seeds"] == 1
    assert data["criteria"]["5"]["seeds"] == 1
    assert data["criteria"]["2"]["seeds"] == 2
    assert not (out / "calibration.partial.jsonl").exists()
    text = (out / "calibration.md").read_text(encoding="utf-8")
    assert "criterion" in text.lower()
    assert "exhaustive" in text.lower()


def test_criterion_2_counts_unique_race_runs_not_started():
    module = load_calibrator()
    rows = [
        {
            "seed": seed,
            "runs_started": 100 + seed,
            "runs_race": 60 + seed,
            "configurations": 2,
            "race_scenarios": 7,
            "held_out_scenarios": 3,
            "true_best_statuses": {"b": "survived"},
            "true_best_options": {"b": {}},
        }
        for seed in range(2)
    ]

    summary = module._summary(rows, (2,), 2, 1, 0.0)
    entry = summary["criteria"]["2"]

    assert entry["exhaustive_runs"] == 2 * 7 * 2
    assert entry["median_unique_race_runs"] == 60.5
    assert entry["value"] == round(60.5 / 28, 6)
    assert entry["median_runs_started"] == 100.5


def test_before_numbers_come_from_the_prior_calibration(tmp_path):
    module = load_calibrator()
    before = tmp_path / "before"
    before.mkdir()
    (before / "calibration.json").write_text(
        json.dumps(
            {
                "criteria": {
                    "1": {"value": 0.5, "passed": True},
                    "2": {
                        "value": 1.5,
                        "passed": False,
                        "median_runs": 30000,
                        "p90_runs": 31000,
                        "p90_ratio": 1.6,
                    },
                    "3": {"value": 0.25, "passed": False},
                }
            }
        ),
        encoding="utf-8",
    )

    loaded = module._load_before(before, (1, 2, 3))

    assert loaded["1"]["value"] == 0.5
    assert module._before_display("2", loaded["2"]) == "median 30000 (1.5), p90 31000 (1.6)"
    assert module._load_before(tmp_path / "absent", (1, 2, 3)) == {}


def test_calibration_can_run_the_safety_criterion_alone(tmp_path):
    module = load_calibrator()
    root = tmp_path / "toy"
    root.mkdir()
    small_toy(root)
    out = tmp_path / "out-safety"

    summary = module.calibrate(
        seeds=1, workers=1, criteria=(5,), root=root, out_dir=out, safety_seeds=1
    )

    assert set(summary["criteria"]) == {"5"}
    assert summary["criteria"]["5"]["seeds"] == 1
    assert "runs_started" not in summary["per_seed"][0]
    assert "safety" in summary["per_seed"][0]
    assert (out / "calibration.md").exists()
    assert not (out / "calibration.partial.jsonl").exists()
