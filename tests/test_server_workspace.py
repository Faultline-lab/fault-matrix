"""I5 & I7 tests: serve --workspace, workspace scan/select, setup write API, and containment."""

from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import uvicorn
import yaml

from fault_matrix.cli import _save_results, app
from fault_matrix.config import load_config, write_compiled
from fault_matrix.demo import write_demo
from fault_matrix.results import Results, write_results
from fault_matrix.runner import RunSpec, check_paths, write_trace_index
from fault_matrix.schemas import InputError
from fault_matrix.server import run as run_module
from fault_matrix.server.api import asgi_app
from fault_matrix.server.loading import SnapshotStore, load_snapshot
from server_helpers import TEST_TOKEN, Reply, handmade_results
from test_serve_cli import _cli_in_process, _free_port, _get, _stop
from test_serve_host import Serving


class WsServer:
    def __init__(self, workspace_root: Path, results_path: Path | None = None, *, host: str = "127.0.0.1") -> None:
        self.workspace_root = workspace_root
        self.host_bind = host
        self.token = TEST_TOKEN
        snap = load_snapshot(results_path) if results_path is not None else None
        self.store = SnapshotStore(results_path, snap)
        self.log = logging.getLogger("fault_matrix.server.test.workspace")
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

    def req(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        raw_body: bytes | None = None,
        cookie: str | None = TEST_TOKEN,
        host: str | None = None,
        origin: str | None = None,
        content_type: str | None = "application/json",
    ) -> Reply:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        hdr_host = host or (f"{self.host_bind}:{self.port}" if self.host_bind == "127.0.0.1" else f"dashboard.example:{self.port}")
        headers: dict[str, str] = {"Host": hdr_host}
        if cookie is not None:
            headers["Cookie"] = f"fm_session={cookie}"
        if method != "GET":
            headers["Origin"] = origin or f"http://{hdr_host}"
            if content_type is not None:
                headers["Content-Type"] = content_type
        payload = raw_body if raw_body is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
        try:
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            return Reply(resp.status, resp.getheaders(), resp.read())
        finally:
            conn.close()


def _mklink(link: Path, target: Path) -> bool:
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        res = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        return res.returncode == 0
    try:
        link.symlink_to(target, target_is_directory=True)
        return True
    except OSError:
        return False


def _valid_yaml_doc(tests_ref: Any = None) -> dict[str, Any]:
    return {
        "name": "ws-test-project",
        "agent": {"command": [sys.executable, "-c", "pass", "{out}"], "free": True},
        "current": {"model": "alpha"},
        "try": {"model": {"alpha": {}, "beta": {}}},
        "tests": tests_ref if tests_ref is not None else [{"id": f"t-{i:02d}", "task": {"q": i}} for i in range(10)],
        "needs": {"requests_per_month": 1000, "minimum_correct": 0.9},
        "limits": {"parallel": 2, "timeout_s": 30},
    }


def test_serve_workspace_with_zero_runs_and_404_snapshot_routes(tmp_path: Path):
    srv = Serving(tmp_path, "--workspace", str(tmp_path), "--port", str(_free_port()), "--no-browser")
    try:
        status, headers, _ = _get(srv.port, "/?token=" + srv.token)
        assert status == 303

        st, _, body = _get(srv.port, "/api/workspace", cookie=srv.token)
        assert st == 200
        ws = json.loads(body)
        assert ws == {
            "workspace_name": tmp_path.name,
            "active_run_id": None,
            "active_project": None,
            "has_results": False,
            "write_enabled": True,
            "active_job_id": None,
        }

        for route in (
            "/api/status",
            "/api/results",
            "/api/leaderboard",
            "/api/search-log",
            "/api/evidence",
            "/api/evidence/trace?config=a&scenario=s&seed=0&phase=race",
            "/api/config/a",
            "/api/scenario-matrix",
            "/api/runs?config_id=a",
            "/api/tradeoff",
        ):
            r_status, _, r_body = _get(srv.port, route, cookie=srv.token)
            assert r_status == 404, (route, r_status, r_body)
            assert json.loads(r_body)["error"]["code"] == "not_found"
    finally:
        code, _, err = srv.stop()
    assert code == 0, err


def test_serve_workspace_picks_newest_run_and_keeps_status_9_fields(tmp_path: Path):
    proj_old = tmp_path / "proj-old"
    (proj_old / ".fault-matrix").mkdir(parents=True)
    d_old = handmade_results()
    d_old["inputs"]["created_utc"] = "2026-11-01T00:00:00+00:00"
    write_results(proj_old / ".fault-matrix" / "results.json", d_old)

    proj_new = tmp_path / "proj-new"
    (proj_new / ".fault-matrix").mkdir(parents=True)
    d_new = handmade_results()
    d_new["inputs"]["created_utc"] = "2026-12-01T00:00:00+00:00"
    new_bytes = write_results(proj_new / ".fault-matrix" / "results.json", d_new)
    new_id = hashlib.sha256(new_bytes).hexdigest()[:16]

    srv = Serving(tmp_path, "--workspace", str(tmp_path), "--port", str(_free_port()), "--no-browser")
    try:
        ws = json.loads(_get(srv.port, "/api/workspace", cookie=srv.token)[2])
        assert ws["active_run_id"] == new_id
        assert ws["active_project"] == "proj-new"
        assert ws["has_results"] is True

        st_status, _, st_body = _get(srv.port, "/api/status", cookie=srv.token)
        assert st_status == 200
        status_json = json.loads(st_body)
        assert set(status_json) == {
            "fault_matrix_version",
            "schema_version",
            "sha256",
            "modified_utc",
            "provisional",
            "provisional_reason",
            "searcher",
            "warnings",
            "reload_warning",
        }
    finally:
        srv.stop()


def test_serve_invalid_workspace_exits_2(tmp_path: Path):
    proc = _cli_in_process("serve", "--workspace", str(tmp_path / "missing-dir"), "--no-browser")
    assert proc.returncode == 2
    assert "workspace" in proc.stderr.lower() or "directory" in proc.stderr.lower()


def test_workspace_runs_dedup_sorting_disambiguation_and_select(tmp_path: Path):
    # Project A has latest results.json and matching archive + older archive
    proj_a = tmp_path / "alpha"
    (proj_a / ".fault-matrix" / "history").mkdir(parents=True)
    (proj_a / "faultmatrix.yaml").write_text("name: Alpha Project\n", encoding="utf-8")
    doc_a1 = handmade_results()
    doc_a1["inputs"]["created_utc"] = "2026-12-01T00:00:00+00:00"
    bytes_a1 = write_results(proj_a / ".fault-matrix" / "results.json", doc_a1)
    sha_a1 = hashlib.sha256(bytes_a1).hexdigest()
    # Duplicate bytes in history -> must dedup keeping is_latest=True
    (proj_a / ".fault-matrix" / "history" / f"20261201T000000Z-{sha_a1[:8]}.json").write_bytes(bytes_a1)

    doc_a0 = handmade_results()
    doc_a0["inputs"]["created_utc"] = "2026-11-10T00:00:00+00:00"
    bytes_a0 = write_results(proj_a / ".fault-matrix" / "history" / "20261110T000000Z-old00001.json", doc_a0)
    id_a0 = hashlib.sha256(bytes_a0).hexdigest()[:16]

    # Project B shares identical bytes with doc_a1 -> run_id must be disambiguated
    proj_b = tmp_path / "beta"
    (proj_b / ".fault-matrix").mkdir(parents=True)
    (proj_b / ".fault-matrix" / "results.json").write_bytes(bytes_a1)

    srv = WsServer(tmp_path, proj_a / ".fault-matrix" / "results.json")
    try:
        runs = srv.req("GET", "/api/workspace/runs").json()
        assert runs["total"] == 3  # 2 in alpha (1 deduped), 1 in beta
        assert [i["created_utc"] for i in runs["items"]] == sorted(
            [i["created_utc"] for i in runs["items"]], reverse=True
        )
        run_ids = [i["run_id"] for i in runs["items"]]
        assert len(set(run_ids)) == 3  # disambiguated when alpha & beta share identical bytes
        alpha_latest = next(i for i in runs["items"] if i["project"] == "alpha" and i["is_latest"])
        assert alpha_latest["name"] == "Alpha Project"
        assert alpha_latest["is_active"] is True

        # Select archived run in alpha
        sel = srv.req("POST", "/api/workspace/select", {"run_id": id_a0})
        assert sel.status == 200
        assert sel.json()["active_run_id"] == id_a0
        assert srv.req("GET", "/api/workspace").json()["active_run_id"] == id_a0
        assert srv.req("POST", "/api/workspace/select", {"run_id": "nonexistent000000"}).status == 404
    finally:
        srv.stop()


def test_setup_projects_config_validate_demo_and_write_security(tmp_path: Path):
    srv = WsServer(tmp_path)
    try:
        # Demo write -> 200, second call without force -> 409 already_exists
        demo1 = srv.req("POST", "/api/workspace/demo", {"project": "my-demo", "force": False})
        assert demo1.status == 200
        assert demo1.json()["valid"] is True
        assert demo1.json()["plan"]["configurations"] == 12
        assert load_config(tmp_path / "my-demo" / "faultmatrix.yaml").agent.get("free") is True

        demo2 = srv.req("POST", "/api/workspace/demo", {"project": "my-demo", "force": False})
        assert demo2.status == 409
        assert demo2.json()["error"]["code"] == "already_exists"

        # Projects list includes my-demo
        projects = srv.req("GET", "/api/workspace/projects").json()["projects"]
        assert any(p["project"] == "my-demo" and p["has_config"] and not p["has_results"] for p in projects)

        # GET config returns yaml_text, tests_file, tests_yaml, and parsed
        doc = srv.req("GET", "/api/workspace/config?project=my-demo").json()
        assert doc["tests_file"] == "tests.yaml"
        assert doc["tests_yaml"] is not None
        assert doc["parsed"]["agent_mode"] == "command"
        assert doc["parsed"]["agent_free"] is True
        assert doc["parsed"]["command"] is not None
        assert doc["parsed"]["provider"] is None
        assert len(doc["parsed"]["tests"]) == 64

        # PUT config via spec -> creates new project; overwrite=False rejects 409
        spec_payload = {
            "project": "from-spec",
            "overwrite": True,
            "spec": {
                "name": "Spec Setup",
                "agent": {"command": [sys.executable, "-c", "pass", "{out}"], "free": True},
                "try_factors": {"model": {"m1": {}, "m2": {}}},
                "current": {"model": "m1"},
                "tests": [{"id": f"c{i}", "task": {"msg": f"q{i}"}} for i in range(10)],
                "needs": {"requests_per_month": 500, "minimum_correct": 0.9},
            },
        }
        put_ok = srv.req("PUT", "/api/workspace/config", spec_payload)
        assert put_ok.status == 200
        assert put_ok.json()["valid"] is True
        assert put_ok.json()["plan"]["configurations"] == 2

        put_dup = srv.req("PUT", "/api/workspace/config", {**spec_payload, "overwrite": False})
        assert put_dup.status == 409
        assert put_dup.json()["error"]["code"] == "already_exists"

        # String command (shell string) is rejected 422
        bad_cmd = srv.req("PUT", "/api/workspace/config", {
            "project": "bad-shell",
            "yaml_text": yaml.safe_dump({"name": "bad", "agent": {"command": "echo hi"}, "try": {"m": {"a": {}}}, "tests": [{"id": "t1"}], "needs": {"requests_per_month": 10}}),
        })
        assert bad_cmd.status == 422

        # Invalid PUT does NOT overwrite existing valid file
        before_yaml = (tmp_path / "from-spec" / "faultmatrix.yaml").read_text(encoding="utf-8")
        bad_overwrite = srv.req("PUT", "/api/workspace/config", {"project": "from-spec", "yaml_text": "not: valid: config"})
        assert bad_overwrite.status == 422
        assert (tmp_path / "from-spec" / "faultmatrix.yaml").read_text(encoding="utf-8") == before_yaml

        # Dry-run validate with yaml_text + tests_yaml doesn't overwrite disk
        val = srv.req("POST", "/api/workspace/validate", {
            "project": "from-spec",
            "yaml_text": yaml.safe_dump(_valid_yaml_doc("custom_tests.yaml")),
            "tests_yaml": yaml.safe_dump([{"id": f"x{i}", "task": {"m": i}} for i in range(10)]),
        })
        assert val.status == 200
        assert val.json()["ok"] is True
        assert not (tmp_path / "from-spec" / "custom_tests.yaml").exists()
        assert (tmp_path / "from-spec" / "faultmatrix.yaml").read_text(encoding="utf-8") == before_yaml

        # BodyLimit: >64 KiB allowed on /api/workspace/config and /api/workspace/validate, rejected 413 on /api/rank & /api/workspace/demo
        big_yaml = yaml.safe_dump(_valid_yaml_doc([{"id": f"t-{i:04d}", "task": {"pad": "x" * 100}} for i in range(900)]))
        assert len(big_yaml.encode("utf-8")) > 70_000
        assert srv.req("POST", "/api/workspace/validate", {"project": "from-spec", "yaml_text": big_yaml}).status == 200
        assert srv.req("PUT", "/api/workspace/config", {"project": "big-proj", "yaml_text": big_yaml}).status == 200
        assert srv.req("POST", "/api/rank", raw_body=b"{" + b" " * 70_000 + b"}").status == 413
        assert srv.req("POST", "/api/workspace/demo", raw_body=b"{" + b" " * 70_000 + b"}").status == 413
    finally:
        srv.stop()


def test_non_loopback_disables_writes_with_403_but_keeps_rank(tmp_path: Path):
    (tmp_path / ".fault-matrix").mkdir()
    res_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(res_path, handmade_results())
    srv = WsServer(tmp_path, res_path, host="0.0.0.0")
    try:
        assert srv.req("GET", "/api/workspace").json()["write_enabled"] is False
        for method, path, body in (
            ("POST", "/api/workspace/select", {"run_id": "abc"}),
            ("PUT", "/api/workspace/config", {"project": ".", "yaml_text": "x"}),
            ("POST", "/api/workspace/validate", {"project": "."}),
            ("POST", "/api/workspace/demo", {"project": "d"}),
            ("POST", "/api/jobs", {"project": "."}),
            ("POST", "/api/jobs/abc/confirm", {"confirm": True}),
            ("POST", "/api/jobs/abc/cancel", {}),
        ):
            r = srv.req(method, path, body)
            assert r.status == 403, (method, path, r.status, r.text)
            assert r.json()["error"]["code"] == "write_requires_localhost"

        # POST /api/rank remains enabled when bound to non-loopback
        rank_r = srv.req("POST", "/api/rank", {"volume_per_month": 1000})
        assert rank_r.status == 200
    finally:
        srv.stop()


def test_yaml_and_output_workspace_containment(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.yaml").write_text(yaml.safe_dump({"requests_per_month": 100}), encoding="utf-8")
    (outside / "tests.yaml").write_text(yaml.safe_dump([{"id": "s1"}]), encoding="utf-8")
    (outside / "policy.json").write_text(json.dumps({"allow": ["lookup"]}), encoding="utf-8")
    (outside / "cal.csv").write_text("task,answer,rule,human_verdict\nt,a,r,PASS\n", encoding="utf-8")
    (outside / "pf.yaml").write_text("providers: [echo]\n", encoding="utf-8")

    srv = WsServer(ws)
    try:
        # 1. Project path escape
        for bad_proj in ("../outside", "a/../../outside", "C:\\temp\\bad", "bad\\proj", "CON"):
            assert srv.req("PUT", "/api/workspace/config", {"project": bad_proj, "yaml_text": yaml.safe_dump(_valid_yaml_doc())}).status in (400, 422)
            assert srv.req("POST", "/api/workspace/demo", {"project": bad_proj}).status in (400, 422)

        # 2. YAML referenced files escaping project_dir / ws via PUT /api/workspace/config
        for field, val in (
            ("needs", "../outside/secret.yaml"),
            ("tests", "../outside/tests.yaml"),
            ("tests", "../outside/*.yaml"),
            ("never", "../outside/policy.json"),
        ):
            doc = _valid_yaml_doc()
            doc[field] = val
            r = srv.req("PUT", "/api/workspace/config", {"project": "proj", "yaml_text": yaml.safe_dump(doc)})
            assert r.status == 422, (field, val, r.status, r.text)

        doc_cal = _valid_yaml_doc()
        doc_cal["judge"] = {"base_url": "https://api.example.invalid/v1", "api_key_env": "", "model": "j", "calibration": "../outside/cal.csv"}
        assert srv.req("PUT", "/api/workspace/config", {"project": "proj", "yaml_text": yaml.safe_dump(doc_cal)}).status == 422

        doc_pf = _valid_yaml_doc()
        doc_pf["agent"] = {"executor": "promptfoo", "config": "../outside/pf.yaml", "map": {"model": "{p}"}}
        assert srv.req("PUT", "/api/workspace/config", {"project": "proj", "yaml_text": yaml.safe_dump(doc_pf)}).status == 422

        # 3. Generated output tests_yaml escaping (.., absolute, glob, symlink)
        for bad_tests_path in ("../escape.yaml", str(outside / "written.yaml"), "sub/*.yaml"):
            doc = _valid_yaml_doc(bad_tests_path)
            r = srv.req("PUT", "/api/workspace/config", {
                "project": "proj",
                "yaml_text": yaml.safe_dump(doc),
                "tests_yaml": yaml.safe_dump([{"id": "s1"}]),
            })
            assert r.status == 422
        assert not (outside / "escape.yaml").exists()
        assert not (outside / "written.yaml").exists()

        # 4. Symlink / junction escape for YAML inputs & generated outputs (.fault-matrix)
        proj = ws / "linked"
        proj.mkdir()
        link_sub = proj / "ext"
        if _mklink(link_sub, outside):
            try:
                doc_sym = _valid_yaml_doc("ext/tests.yaml")
                assert srv.req("PUT", "/api/workspace/config", {"project": "linked", "yaml_text": yaml.safe_dump(doc_sym)}).status == 422
                doc_out_sym = _valid_yaml_doc("ext/written.yaml")
                assert srv.req("PUT", "/api/workspace/config", {
                    "project": "linked",
                    "yaml_text": yaml.safe_dump(doc_out_sym),
                    "tests_yaml": yaml.safe_dump([{"id": "s1"}]),
                }).status == 422
                assert not (outside / "written.yaml").exists()
            finally:
                link_sub.rmdir()

        # 5. Generated .fault-matrix artifact symlink/junction escape in write_compiled, runner, and _save_results
        proj2 = ws / "art"
        proj2.mkdir()
        cfg = proj2 / "faultmatrix.yaml"
        cfg.write_text(yaml.safe_dump(_valid_yaml_doc()), encoding="utf-8")
        loaded = load_config(cfg, workspace_root=ws)
        with pytest.raises(InputError):
            write_compiled(loaded, outside)
        fm_link = proj2 / ".fault-matrix"
        if _mklink(fm_link, outside):
            try:
                with pytest.raises(InputError):
                    write_compiled(loaded)
                with pytest.raises(InputError):
                    check_paths(proj2, [RunSpec("cfg", {}, "t-00", 0)])
                with pytest.raises(InputError):
                    write_trace_index(fm_link / "results.json", Results.model_validate(handmade_results()), "run", lambda _s: None, results_sha256="0" * 64)
            finally:
                fm_link.rmdir()
    finally:
        srv.stop()
