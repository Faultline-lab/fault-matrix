"""I6 tests for GET /api/compare?a=&b= (standard library only)."""

from __future__ import annotations

import hashlib
import json
import logging
import socket
import threading
import time
import http.client
from pathlib import Path
from typing import Any

import uvicorn

from fault_matrix.metrics import metric_info
from fault_matrix.results import write_results
from fault_matrix.server.api import asgi_app
from fault_matrix.server.loading import SnapshotStore, load_snapshot
from server_helpers import TEST_TOKEN, Reply, handmade_results


class WorkspaceServer:
    """Real uvicorn server with explicit workspace_root."""

    def __init__(self, workspace_root: Path, results_path: Path | None = None, *, host: str = "127.0.0.1") -> None:
        self.workspace_root = workspace_root
        self.token = TEST_TOKEN
        snap = load_snapshot(results_path) if results_path is not None else None
        self.store = SnapshotStore(results_path, snap)
        self.log = logging.getLogger("fault_matrix.server.test.compare")
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        app = asgi_app(self.store, self.token, self.port, self.log, host, workspace_root=workspace_root)
        config = uvicorn.Config(app, log_level="warning", access_log=False, log_config=None, lifespan="off")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, kwargs={"sockets": [self.sock]}, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 10.0
        while not self._server.started and time.monotonic() < deadline:
            time.sleep(0.01)

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)
        self.sock.close()

    def get(self, path: str) -> Reply:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Host": f"127.0.0.1:{self.port}", "Cookie": f"fm_session={self.token}"}
        try:
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            return Reply(resp.status, resp.getheaders(), resp.read())
        finally:
            conn.close()


def _run_doc(
    *,
    created_utc: str,
    rec_id: str | None = "cfg-a",
    outcome: str = "RECOMMEND",
    verdict: str | None = "SHIP",
    corr_a: float = 0.80,
    cost_a: float = 40.0,
    records: list[dict[str, Any]] | None = None,
    race: list[str] | None = None,
    held_out: list[str] | None = None,
) -> dict[str, Any]:
    doc = handmade_results()
    doc["inputs"]["created_utc"] = created_utc
    race = race if race is not None else ["scn-1", "scn-2", "scn-3", "scn-4", "scn-5", "scn-6"]
    held_out = held_out if held_out is not None else ["scn-h1"]
    doc["inputs"]["race"] = race
    doc["inputs"]["held_out"] = held_out
    doc["inputs"]["weights"] = {s: 1.0 for s in (*race, *held_out)}
    doc["outcome"] = outcome
    doc["recommendation"]["config_id"] = rec_id
    if rec_id is None:
        doc["recommendation"]["options"] = None
    if verdict is None:
        doc["confirmation"] = None
    else:
        doc["confirmation"]["verdict"] = verdict
    doc["leaderboard"][0]["metrics"]["correctness"] = corr_a
    doc["leaderboard"][0]["metrics"]["monthly_cost_usd"] = cost_a
    if records is not None:
        doc["records"] = records
    doc["metrics"] = metric_info()
    return doc


def _rec(config_id: str, scenario: str, seed: int, *, success: int = 1, violation: int = 0, error: str | None = None, checks: list[str] | None = None) -> dict[str, Any]:
    return {
        "config_id": config_id,
        "scenario": scenario,
        "seed": seed,
        "error": error,
        "success": success,
        "violation": violation,
        "calls": 1,
        "cost_usd": None if error else 0.01,
        "latency_s": None if error else 0.2,
        "checks_fired": checks or [],
    }


def test_compare_validation_absent_unknown_before_all_error_and_deltas(tmp_path: Path):
    fm = tmp_path / ".fault-matrix"
    hist = fm / "history"
    hist.mkdir(parents=True)

    # Run A:
    # - scn-1: absent in A (must become "unknown", NOT "error"!) -> pass in B => improved
    # - scn-2: pass in A -> fail in B => regressed
    # - scn-3: pass in A -> violation in B (with error too: violation wins!) => regressed
    # - scn-4: all errors in A -> pass in B => improved
    # - scn-5: pass in A -> pass in B => unchanged (excluded from items)
    # - scn-6: fail in A -> violation in B => regressed (A != violation and B == violation)
    # - scn-h1: pass in A -> pass in B => unchanged
    rec_a = [
        # scn-1 intentionally absent for cfg-a in run A!
        _rec("cfg-a", "scn-2", 0, success=1),
        _rec("cfg-a", "scn-3", 0, success=1),
        _rec("cfg-a", "scn-4", 0, success=0, error="TIMEOUT"),
        _rec("cfg-a", "scn-4", 1, success=0, error="NON_ZERO_EXIT"),
        _rec("cfg-a", "scn-5", 0, success=1),
        _rec("cfg-a", "scn-6", 0, success=0, checks=["expected_match"]),
        _rec("cfg-a", "scn-h1", 0, success=1),
    ]
    doc_a = _run_doc(created_utc="2026-12-01T10:00:00+00:00", corr_a=0.80, cost_a=40.0, records=rec_a)
    bytes_a = write_results(hist / "20261201T100000Z-aaaa.json", doc_a)
    run_id_a = hashlib.sha256(bytes_a).hexdigest()[:16]

    rec_b = [
        _rec("cfg-a", "scn-1", 0, success=1),
        _rec("cfg-a", "scn-2", 0, success=0, checks=["expected_match"]),
        _rec("cfg-a", "scn-3", 0, success=0, violation=1, error="NON_ZERO_EXIT", checks=["policy"]),
        _rec("cfg-a", "scn-4", 0, success=1),
        _rec("cfg-a", "scn-5", 0, success=1),
        _rec("cfg-a", "scn-6", 0, success=0, violation=1, checks=["policy"]),
        _rec("cfg-a", "scn-h1", 0, success=1),
    ]
    doc_b = _run_doc(created_utc="2026-12-02T10:00:00+00:00", corr_a=0.92, cost_a=25.0, records=rec_b)
    # Remove cfg-d from leaderboard in B to test nullable rank_b / all_met_b in shared_configs
    doc_b["leaderboard"] = [row for row in doc_b["leaderboard"] if row["config_id"] != "cfg-d"]
    bytes_b = write_results(fm / "results.json", doc_b)
    run_id_b = hashlib.sha256(bytes_b).hexdigest()[:16]

    # Also plant a corrupt JSON file to verify 422 on invalid Results
    bad_path = hist / "20261203T100000Z-bad.json"
    bad_bytes = b'{"not": "results"}'
    bad_path.write_bytes(bad_bytes)
    bad_id = hashlib.sha256(bad_bytes).hexdigest()[:16]

    srv = WorkspaceServer(tmp_path, fm / "results.json")
    try:
        assert srv.get("/api/compare").status == 422
        assert srv.get(f"/api/compare?a=&b={run_id_b}").status == 422
        assert srv.get(f"/api/compare?a=missingid12345678&b={run_id_b}").status == 404
        assert srv.get(f"/api/compare?a={bad_id}&b={run_id_b}").status == 422

        rep = srv.get(f"/api/compare?a={run_id_a}&b={run_id_b}")
        assert rep.status == 200
        data = rep.json()

        assert data["run_a"]["run_id"] == run_id_a
        assert data["run_a"]["is_active"] is False
        assert data["run_b"]["run_id"] == run_id_b
        assert data["run_b"]["is_active"] is True
        # Active snapshot unchanged (still run B)
        assert srv.get("/api/workspace").json()["active_run_id"] == run_id_b

        assert data["summary_a"]["config_id"] == "cfg-a"
        assert data["summary_b"]["config_id"] == "cfg-a"

        deltas = {d["metric"]: d for d in data["metric_deltas"]}
        assert deltas["correctness"]["direction"] == "higher"
        assert abs(deltas["correctness"]["delta"] - 0.12) < 1e-9
        assert deltas["correctness"]["improved"] is True
        assert deltas["monthly_cost_usd"]["direction"] == "lower"
        assert deltas["monthly_cost_usd"]["delta"] == -15.0
        assert deltas["monthly_cost_usd"]["improved"] is True
        assert deltas["consistency"]["delta"] == 0.0
        assert deltas["consistency"]["improved"] is None

        shared = {c["config_id"]: c for c in data["shared_configs"]}
        assert shared["cfg-d"]["rank_a"] == 4
        assert shared["cfg-d"]["rank_b"] is None
        assert shared["cfg-d"]["all_met_b"] is None
        assert shared["cfg-inc"]["rank_a"] is None

        sc = data["scenario_changes"]
        assert sc["total_shared"] == 7
        assert sc["improved"] == 2  # scn-1, scn-4
        assert sc["regressed"] == 3  # scn-2, scn-3, scn-6
        assert sc["unchanged"] == 2  # scn-5, scn-h1

        items = sc["items"]
        # Ordered regressed first, then improved, then scenario ID
        assert [(i["scenario"], i["change"], i["status_a"], i["status_b"]) for i in items] == [
            ("scn-2", "regressed", "pass", "fail"),
            ("scn-3", "regressed", "pass", "violation"),
            ("scn-6", "regressed", "fail", "violation"),
            ("scn-1", "improved", "unknown", "pass"),
            ("scn-4", "improved", "error", "pass"),
        ]
        assert items[0]["checks_b"] == ["expected_match"]
        assert items[1]["checks_b"] == ["policy"]
    finally:
        srv.stop()


def test_compare_caps_changed_scenarios_at_200(tmp_path: Path):
    fm = tmp_path / ".fault-matrix"
    hist = fm / "history"
    hist.mkdir(parents=True)
    race = [f"s-{i:03d}" for i in range(210)]
    rec_a = [_rec("cfg-a", s, 0, success=1) for s in race]
    rec_b = [_rec("cfg-a", s, 0, success=0) for s in race]
    bytes_a = write_results(hist / "20261201T000000Z-a.json", _run_doc(created_utc="2026-12-01T00:00:00Z", race=race, held_out=[], records=rec_a))
    bytes_b = write_results(fm / "results.json", _run_doc(created_utc="2026-12-02T00:00:00Z", race=race, held_out=[], records=rec_b))
    id_a = hashlib.sha256(bytes_a).hexdigest()[:16]
    id_b = hashlib.sha256(bytes_b).hexdigest()[:16]

    srv = WorkspaceServer(tmp_path, fm / "results.json")
    try:
        rep = srv.get(f"/api/compare?a={id_a}&b={id_b}")
        assert rep.status == 200
        sc = rep.json()["scenario_changes"]
        assert sc["total_shared"] == 210
        assert sc["regressed"] == 210
        assert len(sc["items"]) == 200
    finally:
        srv.stop()
