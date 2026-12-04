"""Task 38: the incumbent on GET /api/results carries its distribution."""

from __future__ import annotations

import json

from server_helpers import TEST_TOKEN, LiveServer, handmade_results


def test_results_incumbent_carries_its_distribution(tmp_path):
    """The incumbent object on /api/results gets its race percentiles like a row."""
    raw = handmade_results()
    raw["records"] += [
        {
            "config_id": "cfg-inc",
            "scenario": "scn-1",
            "seed": 0,
            "error": None,
            "success": 1,
            "violation": 0,
            "calls": 2,
            "cost_usd": 0.002,
            "latency_s": 0.4,
            "checks_fired": [],
        },
        {
            "config_id": "cfg-inc",
            "scenario": "scn-1",
            "seed": 1,
            "error": None,
            "success": 0,
            "violation": 1,
            "calls": 2,
            "cost_usd": 0.004,
            "latency_s": 0.6,
            "checks_fired": [],
        },
    ]
    path = tmp_path / "results.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    live = LiveServer(path)
    try:
        body = live.request("/api/results", cookie=TEST_TOKEN).json()
    finally:
        live.stop()
    assert body["incumbent"]["config_id"] == "cfg-inc"
    assert body["incumbent"]["distribution"] == {
        "latency_s": {
            "n": 2,
            "min": 0.4,
            "p50": 0.5,
            "p90": 0.58,
            "p95": 0.59,
            "p99": 0.598,
            "max": 0.6,
        },
        "cost_usd": {
            "n": 2,
            "min": 0.002,
            "p50": 0.003,
            "p90": 0.0038,
            "p95": 0.0039,
            "p99": 0.00398,
            "max": 0.004,
        },
    }
