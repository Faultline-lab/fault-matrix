"""I8 + CLI history/confirmation tests: job runner, SSE progress, confirm-before-spend, and history archive."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from fault_matrix.cli import app
from test_server_workspace import WsServer


AGENT_SCRIPT = '''\
import json, os, sys, time
from pathlib import Path
from fault_matrix.trace import TraceRecord, write_trace

mode, out_path = sys.argv[1], sys.argv[2]
# One file per invocation: concurrent appends to one file lose writes on Windows.
marker = Path(sys.argv[3])
marker.mkdir(parents=True, exist_ok=True)
marker_file = marker / (
    f"{os.environ['FM_SCENARIO']}-{os.environ.get('FM_MODEL', 'none')}-{os.getpid()}.run"
)
marker_file.write_text("run\\n", encoding="utf-8")
if mode == "slow":
    time.sleep(30)
answer = "ok" if os.environ.get("FM_MODEL") == "alpha" else "bad"
write_trace(out_path, TraceRecord(
    task="task", answer=answer, agent="test-agent", scenario=os.environ["FM_SCENARIO"],
    model=os.environ.get("FM_MODEL", "alpha"), input_tokens=10, output_tokens=5,
    cost_usd=0.002, latency_s=0.01,
))
'''


def _write_job_project(
    proj_dir: Path,
    *,
    free: bool | None = None,
    mode: str = "ok",
    use_provider: bool = False,
    with_judge: bool = False,
    count: int = 10,
) -> tuple[Path, Path]:
    proj_dir.mkdir(parents=True, exist_ok=True)
    agent_py = proj_dir / "agent.py"
    agent_py.write_text(AGENT_SCRIPT, encoding="utf-8")
    marker = proj_dir / "invoked.log"

    if use_provider:
        agent_block: dict[str, Any] = {
            "provider": {
                "type": "openai",
                "base_url": "https://api.example.invalid/v1",
                "api_key_env": "DUMMY_PROVIDER_KEY",
                "model": "{model}",
            }
        }
    else:
        agent_block = {"command": [sys.executable, str(agent_py), mode, "{out}", str(marker)]}
        if free is not None:
            agent_block["free"] = free

    doc: dict[str, Any] = {
        "name": "jobs-test",
        "agent": agent_block,
        "current": {"model": "beta"},
        "try": {"model": {"alpha": {}, "beta": {}}},
        "tests": [
            {"id": f"c-{i:02d}", "weight": 1, "task": {"message": f"q {i}"}, "expected": "ok"}
            for i in range(count)
        ],
        "needs": {"requests_per_month": 1000, "minimum_correct": 0.9},
        "limits": {"budget_usd": 20.0, "parallel": 2, "timeout_s": 60},
    }
    if with_judge:
        doc["judge"] = {
            "base_url": "https://api.example.invalid/v1",
            "api_key_env": "DUMMY_JUDGE_KEY",
            "model": "judge-1",
        }
    cfg = proj_dir / "faultmatrix.yaml"
    cfg.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return cfg, marker


def _wait_for_status(srv: WsServer, job_id: str, wanted: set[str], timeout: float = 30.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        last = srv.req("GET", f"/api/jobs/{job_id}").json()
        if last["status"] in wanted:
            return last
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not reach {wanted}; last={last}")


def _read_sse(port: int, path: str, cookie: str, *, last_event_id: str | None = None) -> list[dict[str, Any]]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers = {"Host": f"127.0.0.1:{port}", "Cookie": f"fm_session={cookie}"}
    if last_event_id is not None:
        headers["Last-Event-ID"] = last_event_id
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        assert resp.status == 200
        assert resp.getheader("content-type", "").startswith("text/event-stream")
        frames: list[dict[str, Any]] = []
        current: dict[str, Any] = {}
        while True:
            raw = resp.fp.readline()
            if not raw:
                break
            line = raw.decode("utf-8").rstrip("\r\n")
            if line.startswith(":"):
                continue
            if line == "":
                if current:
                    frames.append(current)
                    if current.get("event") == "done":
                        break
                    current = {}
                continue
            if ":" in line:
                k, _, v = line.partition(":")
                current[k] = v.lstrip(" ")
        return frames
    finally:
        conn.close()


def test_history_archive_and_dedup_on_cli_run(tmp_path: Path):
    cfg, _ = _write_job_project(tmp_path / "proj", free=True)
    res1 = CliRunner().invoke(app, ["run", str(cfg), "--yes"])
    assert res1.exit_code in (0, 3), f"{res1.output}\n{res1.exception}"

    fm = tmp_path / "proj" / ".fault-matrix"
    hist = fm / "history"
    res_bytes = (fm / "results.json").read_bytes()
    idx_bytes = (fm / "trace-index.json").read_bytes()
    sha = hashlib.sha256(res_bytes).hexdigest()
    sha8 = sha[:8]

    arch_files = list(hist.glob(f"*-{sha8}.json"))
    assert len(arch_files) == 1
    assert ":" not in arch_files[0].name
    assert arch_files[0].read_bytes() == res_bytes
    arch_idx = arch_files[0].with_name(f"{arch_files[0].stem}.trace-index.json")
    assert arch_idx.read_bytes() == idx_bytes

    # Calling _save_results with exact same results bytes skips duplicating history
    from fault_matrix.cli import _save_results
    from fault_matrix.config import load_config
    from fault_matrix.results import read_results

    conf = load_config(cfg)
    _save_results(fm / "results.json", read_results(fm / "results.json"), conf.matrix, conf, None)
    assert len(list(hist.glob(f"*-{sha8}.json"))) == 1


def test_history_archive_restores_a_missing_trace_index(tmp_path: Path):
    """A results archive without its paired trace index is completed by the next identical save."""
    cfg, _ = _write_job_project(tmp_path / "proj", free=True)
    assert CliRunner().invoke(app, ["run", str(cfg), "--yes"]).exit_code in (0, 3)

    fm = tmp_path / "proj" / ".fault-matrix"
    hist = fm / "history"
    archived = next(
        path for path in hist.glob("*-*.json") if not path.name.endswith(".trace-index.json")
    )
    archived_index = archived.with_name(f"{archived.stem}.trace-index.json")
    assert archived_index.is_file()
    archived_index.unlink()

    from fault_matrix.cli import _save_results
    from fault_matrix.config import load_config
    from fault_matrix.results import read_results

    conf = load_config(cfg)
    _save_results(fm / "results.json", read_results(fm / "results.json"), conf.matrix, conf, None)

    assert archived.is_file()
    assert archived_index.is_file(), "a later identical save must write the missing trace index"
    assert archived_index.read_bytes() == (fm / "trace-index.json").read_bytes()


def test_job_start_rejects_calibration_outside_the_workspace(tmp_path: Path):
    """I7: judge.calibration is contained, so the job endpoint returns 422."""
    cfg, _ = _write_job_project(tmp_path / "proj", with_judge=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "cal.csv").write_text(
        "task,answer,rule,human_verdict\nt,a,r,PASS\n", encoding="utf-8"
    )
    doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    doc["judge"]["calibration"] = "../outside/cal.csv"
    cfg.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

    srv = WsServer(tmp_path)
    try:
        assert srv.req("POST", "/api/jobs", {"project": "proj"}).status == 422
    finally:
        srv.stop()


def test_cli_pre_smoke_confirmation_for_paid_and_free_configs(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("fault_matrix.cli._stdin_is_interactive", lambda: True)

    # Potentially paid (no agent.free: true) -> prompts before smoke; 'n' aborts before any agent runs
    paid_cfg, paid_marker = _write_job_project(tmp_path / "paid")
    res_no = CliRunner().invoke(app, ["run", str(paid_cfg)], input="n\n")
    assert res_no.exit_code == 0
    assert "run smoke on 2 configurations? [y/N]" in res_no.stdout
    assert "aborted" in res_no.stdout
    assert not paid_marker.exists()

    # Answering 'y' pre-smoke, then 'n' post-smoke runs smoke only and aborts before race
    res_smoke_only = CliRunner().invoke(app, ["run", str(paid_cfg)], input="y\nn\n")
    assert res_smoke_only.exit_code == 0
    assert "run smoke on 2 configurations? [y/N]" in res_smoke_only.stdout
    assert "continue? [y/N]" in res_smoke_only.stdout
    assert paid_marker.is_dir()
    assert len(list(paid_marker.iterdir())) == 2

    # Free agent (agent.free: true, no judge) -> skips pre-smoke prompt, runs smoke, then prompts continue?
    free_cfg, free_marker = _write_job_project(tmp_path / "free", free=True)
    res_free = CliRunner().invoke(app, ["run", str(free_cfg)], input="n\n")
    assert res_free.exit_code == 0
    assert "run smoke on" not in res_free.stdout
    assert "continue? [y/N]" in res_free.stdout
    assert free_marker.is_dir()


def test_jobs_preflight_422_and_paid_pre_smoke_gate(tmp_path: Path, monkeypatch):
    # 1. Missing command on PATH -> synchronous 422
    bad_proj = tmp_path / "bad-path"
    bad_proj.mkdir()
    (bad_proj / "faultmatrix.yaml").write_text(
        yaml.safe_dump({
            "name": "bad",
            "agent": {"command": ["nonexistent-fm-agent-xyz", "{out}"]},
            "try": {"model": {"a": {}}},
            "tests": [{"id": f"s{i}"} for i in range(10)],
            "needs": {"requests_per_month": 100},
        }),
        encoding="utf-8",
    )

    # 2. Potentially paid configs: provider, judge+free, command without free
    _write_job_project(tmp_path / "prov", use_provider=True)
    _write_job_project(tmp_path / "judged", free=True, with_judge=True)
    cfg_cmd, marker_cmd = _write_job_project(tmp_path / "unmarked")

    monkeypatch.delenv("DUMMY_PROVIDER_KEY", raising=False)
    monkeypatch.delenv("DUMMY_JUDGE_KEY", raising=False)
    srv = WsServer(tmp_path)
    try:
        assert srv.req("POST", "/api/jobs", {"project": "bad-path"}).status == 422
        assert srv.req("POST", "/api/jobs", {"project": "missing-proj"}).status == 422

        # Missing provider or judge API key -> synchronous 422, no job created
        for project in ("prov", "judged"):
            r = srv.req("POST", "/api/jobs", {"project": project})
            assert r.status == 422, (project, r.status, r.text)
            assert r.json()["error"]["code"] == "invalid_request"

        monkeypatch.setenv("DUMMY_PROVIDER_KEY", "dummy")
        monkeypatch.setenv("DUMMY_JUDGE_KEY", "dummy")

        # Provider -> awaiting_smoke_confirmation, 0 subprocesses, 409 job_already_running on second job
        j_prov = srv.req("POST", "/api/jobs", {"project": "prov"})
        assert j_prov.status == 202
        jp = j_prov.json()
        assert jp["status"] == "awaiting_smoke_confirmation"
        assert jp["stage"] == "pre_smoke"
        assert jp["pre_smoke"]["may_be_paid"] is True
        assert jp["pre_smoke"]["agent_mode"] == "provider"

        assert srv.req("POST", "/api/jobs", {"project": "judged"}).status == 409
        assert srv.req("POST", "/api/jobs", {"project": "judged"}).json()["error"]["code"] == "job_already_running"
        assert srv.req("POST", f"/api/jobs/{jp['job_id']}/cancel", {}).status == 200

        # Free agent + judge -> still awaiting_smoke_confirmation
        j_judged = srv.req("POST", "/api/jobs", {"project": "judged"}).json()
        assert j_judged["status"] == "awaiting_smoke_confirmation"
        assert srv.req("POST", f"/api/jobs/{j_judged['job_id']}/cancel", {}).status == 200

        # Command without free: true -> awaiting_smoke_confirmation, 0 subprocesses started until confirm
        j_cmd = srv.req("POST", "/api/jobs", {"project": "unmarked"}).json()
        assert j_cmd["status"] == "awaiting_smoke_confirmation"
        assert not marker_cmd.exists()

        # Confirm pre-smoke -> runs smoke -> pauses at awaiting_confirmation before search
        c1 = srv.req("POST", f"/api/jobs/{j_cmd['job_id']}/confirm", {"confirm": True, "budget_usd": 15.0})
        assert c1.status == 200
        paused = _wait_for_status(srv, j_cmd["job_id"], {"awaiting_confirmation"})
        assert paused["stage"] == "awaiting_confirmation"
        assert paused["smoke"]["ok"] == 2
        assert paused["smoke"]["cost_usd"] is not None
        assert paused["pre_smoke"]["budget_usd"] == 15.0
        assert len(list(marker_cmd.iterdir())) == 2  # smoke only

        # Confirm post-smoke -> runs search -> completes & updates SnapshotStore + history
        c2 = srv.req("POST", f"/api/jobs/{j_cmd['job_id']}/confirm", {"confirm": True})
        assert c2.status == 200
        done = _wait_for_status(srv, j_cmd["job_id"], {"completed"})
        assert done["outcome"] in ("RECOMMEND", "UNDECIDED")
        assert done["result_run_id"] is not None

        # Invalid state confirm -> 409 invalid_job_state
        bad_confirm = srv.req("POST", f"/api/jobs/{j_cmd['job_id']}/confirm", {"confirm": True})
        assert bad_confirm.status == 409
        assert bad_confirm.json()["error"]["code"] == "invalid_job_state"

        # SnapshotStore updated automatically
        ws = srv.req("GET", "/api/workspace").json()
        assert ws["has_results"] is True
        assert ws["active_run_id"] == done["result_run_id"]
        assert ws["active_job_id"] is None
        assert srv.req("GET", "/api/status").json()["sha256"]
        assert list((tmp_path / "unmarked" / ".fault-matrix" / "history").glob("*.json"))
    finally:
        srv.stop()


def test_free_job_runs_smoke_immediately_and_streams_sse_events(tmp_path: Path):
    _write_job_project(tmp_path / "demo-free", free=True)
    srv = WsServer(tmp_path)
    try:
        res = srv.req("POST", "/api/jobs", {"project": "demo-free", "searcher": "racing"})
        assert res.status == 202
        job = res.json()
        assert job["status"] in ("smoke", "awaiting_confirmation")
        assert job["pre_smoke"]["may_be_paid"] is False

        paused = _wait_for_status(srv, job["job_id"], {"awaiting_confirmation"})
        assert paused["smoke"]["ok"] == 2
        assert srv.req("GET", "/api/workspace").json()["active_job_id"] == job["job_id"]

        srv.req("POST", f"/api/jobs/{job['job_id']}/confirm", {"confirm": True})
        frames = _read_sse(srv.port, f"/api/jobs/{job['job_id']}/events?after=0", srv.token)
        assert frames[-1]["event"] == "done"
        progress = [json.loads(f["data"]) for f in frames if f.get("event") == "progress"]
        kinds = [p["kind"] for p in progress]
        assert "job_started" in kinds
        assert "awaiting_confirmation" in kinds
        assert "confirmed" in kinds
        assert "job_completed" in kinds

        # Replay via Last-Event-ID returns only events after the given seq plus done
        last_seq = progress[-2]["seq"]
        replayed = _read_sse(
            srv.port,
            f"/api/jobs/{job['job_id']}/events?after=0",
            srv.token,
            last_event_id=str(last_seq),
        )
        replayed_seqs = [json.loads(f["data"])["seq"] for f in replayed if f.get("event") == "progress"]
        assert all(s > last_seq for s in replayed_seqs)
        assert replayed[-1]["event"] == "done"
    finally:
        srv.stop()


def test_cancel_terminates_inflight_subprocess_cleanly(tmp_path: Path):
    _write_job_project(tmp_path / "slow-proj", free=True, mode="slow")
    srv = WsServer(tmp_path)
    try:
        job = srv.req("POST", "/api/jobs", {"project": "slow-proj"}).json()
        marker = tmp_path / "slow-proj" / "invoked.log"
        deadline = time.monotonic() + 10.0
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert marker.exists()

        t0 = time.monotonic()
        cancel_rep = srv.req("POST", f"/api/jobs/{job['job_id']}/cancel", {})
        assert cancel_rep.status == 200
        assert cancel_rep.json()["status"] == "cancelled"
        assert time.monotonic() - t0 < 5.0
        assert not (tmp_path / "slow-proj" / ".fault-matrix" / "results.json").exists()
        assert srv.req("GET", "/api/workspace").json()["active_job_id"] is None
    finally:
        srv.stop()
