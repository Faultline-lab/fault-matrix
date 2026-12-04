"""Task 38: record grouping is done once per loaded results snapshot."""

from __future__ import annotations

import json
import os
import time

from fault_matrix.server import api
from server_helpers import TEST_TOKEN, LiveServer, handmade_results


def test_two_requests_on_one_snapshot_group_the_records_once(monkeypatch, tmp_path):
    path = tmp_path / "results.json"
    path.write_text(json.dumps(handmade_results()), encoding="utf-8")
    live = LiveServer(path)
    calls: list[str] = []
    group = api._group_phase

    def counting(results, phase):
        calls.append(phase)
        return group(results, phase)

    monkeypatch.setattr(api, "_group_phase", counting)
    try:
        for _ in range(2):
            assert live.request("/api/leaderboard", cookie=TEST_TOKEN).status == 200
    finally:
        live.stop()
    assert calls == ["race"]


def test_reloading_the_results_file_serves_the_new_numbers(tmp_path):
    """A reload builds a new snapshot, so its records are grouped again."""
    path = tmp_path / "results.json"
    first = handmade_results()
    path.write_text(json.dumps(first), encoding="utf-8")
    changed = handmade_results()
    for record in changed["records"]:
        if (
            record["config_id"] == "cfg-a"
            and record["scenario"] == "scn-1"
            and record["seed"] == 1
        ):
            record["success"] = 0
    next_file = tmp_path / "next-results.json"
    next_file.write_text(json.dumps(changed), encoding="utf-8")

    live = LiveServer(path)
    try:
        before = live.request(
            "/api/scenario-matrix?limit=100", cookie=TEST_TOKEN
        ).json()
        deadline = time.monotonic() + 5.0
        while True:
            try:
                os.replace(next_file, path)
                break
            except PermissionError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.005)
        after = live.request(
            "/api/scenario-matrix?limit=100", cookie=TEST_TOKEN
        ).json()
    finally:
        live.stop()

    def cfg_a_cell(body):
        [row] = [item for item in body["items"] if item["config_id"] == "cfg-a"]
        return row["cells"]["scn-1"]

    before_cell = cfg_a_cell(before)
    after_cell = cfg_a_cell(after)
    assert (before_cell["successes"], before_cell["success_rate"]) == (2, 1.0)
    assert (after_cell["successes"], after_cell["success_rate"]) == (1, 0.5)
