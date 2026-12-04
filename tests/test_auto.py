"""Tests for the auto searcher rule and threshold calculation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fault_matrix import auto
from fault_matrix.auto import choose, threshold_from_bench


def _make_grid_entry(
    grid: str,
    configurations: int,
    racing_median_runs: float = 1000.0,
    racing_tb_rate: float = 0.95,
    smac_median_runs: float = 750.0,  # 75% of racing (<= 80%)
    smac_tb_rate: float = 0.95,       # >= 0.95 - 0.02
    smac_fd_rate: float = 0.02,       # <= 0.05
    smac_mb_rate: float = 0.01,       # <= 0.05
) -> dict:
    """Helper to build a synthetic grid entry matching bench.py output shape."""
    return {
        "grid": grid,
        "configurations": configurations,
        "searchers": {
            "racing": {
                "seeds_used": 200,
                "runs_used": {"median": racing_median_runs},
                "true_best_found": {"rate": racing_tb_rate},
                "false_drop": {"rate": 0.0},
                "must_breaker_recommended": {"rate": 0.0},
            },
            "smac": {
                "seeds_used": 200,
                "runs_used": {"median": smac_median_runs},
                "true_best_found": {"rate": smac_tb_rate},
                "false_drop": {"rate": smac_fd_rate},
                "must_breaker_recommended": {"rate": smac_mb_rate},
            },
        },
    }


def test_threshold_from_bench_never_holds():
    # Grid where smac median runs exceed 80% of racing median runs
    g16 = _make_grid_entry("g16", 16, smac_median_runs=900.0)
    g64 = _make_grid_entry("g64", 64, smac_median_runs=850.0)
    doc = {"date": "2026-11-15", "grids": [g16, g64]}
    assert threshold_from_bench(doc) is None

    # Empty grids or missing keys
    assert threshold_from_bench({"date": "2026-11-15", "grids": []}) is None
    assert threshold_from_bench({}) is None

    # Missing smac or racing searcher
    incomplete_grid = {"grid": "g16", "configurations": 16, "searchers": {"racing": {}}}
    assert threshold_from_bench({"date": "2026-11-15", "grids": [incomplete_grid]}) is None


def test_threshold_from_bench_holds_on_256_and_3000_smallest_regardless_of_order():
    g16 = _make_grid_entry("g16", 16, smac_median_runs=900.0)      # fails (runs)
    g64 = _make_grid_entry("g64", 64, smac_median_runs=850.0)      # fails (runs)
    g256 = _make_grid_entry("g256", 256, smac_median_runs=700.0)   # holds
    g3000 = _make_grid_entry("g3000", 3000, smac_median_runs=500.0) # holds

    # Ascending order [16, 64, 256, 3000] -> 256
    doc_asc = {"date": "2026-11-15", "grids": [g16, g64, g256, g3000]}
    assert threshold_from_bench(doc_asc) == 256

    # Descending order [3000, 256, 64, 16] -> 256
    doc_desc = {"date": "2026-11-15", "grids": [g3000, g256, g64, g16]}
    assert threshold_from_bench(doc_desc) == 256

    # Shuffled order [64, 3000, 16, 256] -> 256
    doc_shuffled = {"date": "2026-11-15", "grids": [g64, g3000, g16, g256]}
    assert threshold_from_bench(doc_shuffled) == 256

    # Just 3000 and 256 in reverse order [3000, 256] -> 256
    doc_two_rev = {"date": "2026-11-15", "grids": [g3000, g256]}
    assert threshold_from_bench(doc_two_rev) == 256


def test_threshold_from_bench_fails_on_runs_alone():
    # smac runs > 0.80 * racing runs (850 > 800)
    g = _make_grid_entry(
        "g256",
        256,
        racing_median_runs=1000.0,
        smac_median_runs=850.0,
        racing_tb_rate=0.95,
        smac_tb_rate=0.95,
        smac_fd_rate=0.02,
        smac_mb_rate=0.01,
    )
    doc = {"date": "2026-11-15", "grids": [g]}
    assert threshold_from_bench(doc) is None


def test_threshold_from_bench_fails_on_true_best_alone():
    # smac tb < racing tb - 0.02 (0.92 < 0.95 - 0.02 = 0.93)
    g = _make_grid_entry(
        "g256",
        256,
        racing_median_runs=1000.0,
        smac_median_runs=700.0,
        racing_tb_rate=0.95,
        smac_tb_rate=0.92,
        smac_fd_rate=0.02,
        smac_mb_rate=0.01,
    )
    doc = {"date": "2026-11-15", "grids": [g]}
    assert threshold_from_bench(doc) is None


def test_threshold_from_bench_fails_on_false_drop_alone():
    # smac false drop > 0.05 (0.06 > 0.05)
    g = _make_grid_entry(
        "g256",
        256,
        racing_median_runs=1000.0,
        smac_median_runs=700.0,
        racing_tb_rate=0.95,
        smac_tb_rate=0.95,
        smac_fd_rate=0.06,
        smac_mb_rate=0.01,
    )
    doc = {"date": "2026-11-15", "grids": [g]}
    assert threshold_from_bench(doc) is None


def test_threshold_from_bench_fails_on_must_breaker_alone():
    # smac must breaker > 0.05 (0.06 > 0.05)
    g = _make_grid_entry(
        "g256",
        256,
        racing_median_runs=1000.0,
        smac_median_runs=700.0,
        racing_tb_rate=0.95,
        smac_tb_rate=0.95,
        smac_fd_rate=0.02,
        smac_mb_rate=0.06,
    )
    doc = {"date": "2026-11-15", "grids": [g]}
    assert threshold_from_bench(doc) is None


def test_threshold_from_bench_exact_boundaries_pass():
    # Exactly on boundary:
    # smac runs == 0.80 * racing runs (800 == 0.80 * 1000)
    # smac tb == racing tb - 0.02 (0.93 == 0.95 - 0.02)
    # smac fd == 0.05
    # smac mb == 0.05
    g = _make_grid_entry(
        "g256",
        256,
        racing_median_runs=1000.0,
        smac_median_runs=800.0,
        racing_tb_rate=0.95,
        smac_tb_rate=0.93,
        smac_fd_rate=0.05,
        smac_mb_rate=0.05,
    )
    doc = {"date": "2026-11-15", "grids": [g]}
    assert threshold_from_bench(doc) == 256


def test_auto_smac_above_matches_benchmark_results():
    repo_root = Path(__file__).resolve().parents[1]
    bench_dir = repo_root / "bench"
    if not bench_dir.is_dir():
        pytest.skip("bench/ directory does not exist")
    results_files = sorted(bench_dir.glob("results-*.json"))
    if not results_files:
        pytest.skip("no bench/results-*.json found")
    newest = max(results_files, key=lambda p: (p.stat().st_mtime, p.name))
    doc = json.loads(newest.read_text(encoding="utf-8"))
    assert auto.AUTO_SMAC_ABOVE == threshold_from_bench(doc)


def test_choose_no_threshold():
    searcher, reason, warning = choose(100, smac_installed=True)
    assert searcher == "racing"
    assert "no threshold set" in reason
    assert warning is None


def test_choose_below_or_equal_threshold(monkeypatch):
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", 256)
    searcher, reason, warning = choose(256, smac_installed=True)
    assert searcher == "racing"
    assert "256 configurations <= threshold 256" in reason
    assert warning is None

    searcher, reason, warning = choose(100, smac_installed=True)
    assert searcher == "racing"
    assert "100 configurations <= threshold 256" in reason
    assert warning is None


def test_choose_above_threshold_with_smac(monkeypatch):
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", 256)
    searcher, reason, warning = choose(350, smac_installed=True)
    assert searcher == "smac"
    assert "350 configurations > threshold 256" in reason
    assert warning is None


def test_choose_above_threshold_without_smac(monkeypatch):
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", 256)
    searcher, reason, warning = choose(350, smac_installed=False)
    assert searcher == "racing"
    assert "350 configurations > threshold 256" in reason
    assert warning == auto.WARNING_NO_SMAC
