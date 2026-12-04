"""Fast smoke test for scripts/calibrate_e1.py (PROMPT-E1 acceptance 17 part 1)."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# spawn workers resolve the module by name, so scripts/ must be importable too.
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))


def load_calibrator():
    spec = importlib.util.spec_from_file_location(
        "calibrate_e1", REPO_ROOT / "scripts" / "calibrate_e1.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_ten_seed_run_produces_every_row(tmp_path):
    module = load_calibrator()
    out = tmp_path / "calibration"
    # The 108 worlds are independent and each is seeded: the pool gives the same rows
    # (sorted, then power-attached) as one worker, only faster. 8 keeps 16-core boxes busy.
    summary = module.calibrate(seeds=10, workers=min(8, os.cpu_count() or 1), out_dir=out)

    rows = summary["rows"]
    assert summary["seeds"] == 10
    assert len(rows) == 108
    for need in ("correctness", "violation_rate", "latency_p95_s"):
        for scope in ("scenario_set", "population"):
            labels = {
                row["size"]
                for row in rows
                if row["need"] == need and row["scope"] == scope
            }
            assert labels == {size.label for size in module.sizes_for(need, scope)}
    assert {row["case"] for row in rows} == {label for label, _ in module.CASES}
    assert {row["variation"] for row in rows} == set(module.VARIATIONS)

    for row in rows:
        assert row["seeds"] == 10
        assert row["scope_label"] == module.SCOPE_LABELS[row["scope"]]
        assert 0.0 <= row["met_share"] <= 1.0
        assert row["wilson_low"] <= row["met_share"] <= row["wilson_high"]
        if row["factor"] > 1.0:
            assert row["power_share"] is not None
            assert 0.0 <= row["power_share"] <= 1.0

    data = json.loads((out / "calibration-e1.json").read_text(encoding="utf-8"))
    assert data["seeds"] == 10
    assert len(data["rows"]) == len(rows)
    text = (out / "calibration-e1.md").read_text(encoding="utf-8")
    assert "met share" in text
    assert "on your scenario set" in text
    assert "on tasks like these" in text


def test_far_above_limit_is_never_certified():
    module = load_calibrator()
    row = module.measure(
        need="correctness",
        scope="scenario_set",
        variation="beta",
        scenarios=300,
        runs=10,
        rate=module.LIMITS["correctness"] * 5.0,
        seeds=10,
    )
    assert row["met"] == 0
    assert row["met_share"] == 0.0
    assert row["wilson_low"] == 0.0
    assert row["wilson_high"] > 0.0
