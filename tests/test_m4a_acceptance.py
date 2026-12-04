"""M4a local dashboard backend acceptance tests (Task T).

Standard library + pytest only. Drives one module-scoped real server started
on a pre-bound 127.0.0.1 port. Standard-library http.client only (no httpx,
no requests, no TestClient).

Tests:
- test_acc4_no_token_leak
- test_acc12_scope_labels
- test_acc13_tradeoff
- test_acc14_read_only
- test_acc15_reload
- test_acc16_offline
- test_acc17_contract
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import shutil
import socket
import threading
import time
from pathlib import Path
from typing import Any

import pytest

import fault_matrix.web
from fault_matrix.results import write_results
from fault_matrix.server.api import pareto_front, tradeoff_view
from fault_matrix.server.loading import load_snapshot
from server_helpers import TEST_TOKEN, LiveServer, entry_script, write_handmade

_orig_connect = socket.socket.connect
_orig_connect_ex = socket.socket.connect_ex
_orig_create_connection = socket.create_connection


def _assert_127_0_0_1(address: Any) -> None:
    if isinstance(address, tuple) and len(address) > 0:
        host = address[0]
    elif isinstance(address, str):
        host = address
    else:
        host = str(address)
    if host != "127.0.0.1":
        raise OSError(f"Offline mode: connection to {host} is forbidden")


def _patched_connect(self, address, *args, **kwargs):
    _assert_127_0_0_1(address)
    return _orig_connect(self, address, *args, **kwargs)


def _patched_connect_ex(self, address, *args, **kwargs):
    _assert_127_0_0_1(address)
    return _orig_connect_ex(self, address, *args, **kwargs)


def _patched_create_connection(address, *args, **kwargs):
    _assert_127_0_0_1(address)
    return _orig_create_connection(address, *args, **kwargs)


def _atomic_replace(src: Path, dst: Path, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            os.replace(src, dst)
            break
        except (PermissionError, OSError):
            if time.monotonic() > deadline:
                raise
            time.sleep(0.005)


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    # Patch socket connect BEFORE starting the server
    socket.socket.connect = _patched_connect
    socket.socket.connect_ex = _patched_connect_ex
    socket.create_connection = _patched_create_connection
    results_path = tmp_path_factory.mktemp("acc_results") / "results.json"
    write_handmade(results_path)
    live = LiveServer(results_path)
    try:
        yield live
    finally:
        live.stop()
        socket.socket.connect = _orig_connect
        socket.socket.connect_ex = _orig_connect_ex
        socket.create_connection = _orig_create_connection


# ---------------------------------------------------------------------------
# acc16 offline
# ---------------------------------------------------------------------------


def test_acc16_offline(server):
    # 1. Non-127.0.0.1 addresses raise OSError
    with pytest.raises(OSError):
        s = socket.socket()
        try:
            s.connect(("8.8.8.8", 80))
        finally:
            s.close()

    with pytest.raises(OSError):
        s = socket.socket()
        try:
            s.connect_ex(("192.168.1.1", 80))
        finally:
            s.close()

    with pytest.raises(OSError):
        socket.create_connection(("example.com", 80))

    # 2. Every endpoint still answers on 127.0.0.1
    token = server.token
    endpoints = [
        ("/", {"cookie": token}),
        (entry_script(), {"cookie": token}),
        ("/api/status", {"cookie": token}),
        ("/api/results", {"cookie": token}),
        ("/api/leaderboard", {"cookie": token}),
        ("/api/search-log", {"cookie": token}),
        ("/api/config/cfg-a", {"cookie": token}),
        ("/api/runs?config_id=cfg-a", {"cookie": token}),
        ("/api/tradeoff", {"cookie": token}),
    ]
    for ep, kwargs in endpoints:
        rep = server.request(ep, **kwargs)
        assert rep.status == 200, f"{ep} returned status {rep.status}"

    rank_body = json.dumps({"volume_per_month": 10000}).encode("utf-8")
    rep_rank = server.request(
        "/api/rank",
        method="POST",
        bearer=token,
        headers={"Content-Type": "application/json"},
        body=rank_body,
    )
    assert rep_rank.status == 200, f"/api/rank returned status {rep_rank.status}"

    # 3. Read index.html and assert it has no external references.
    # The JS/CSS assets are not scanned here: bundled libraries embed absolute
    # URLs as strings (XML namespaces, documentation links) that are never
    # requested. web/e2e/no-network.spec.ts records every network request in a
    # browser instead.
    dist = Path(fault_matrix.web.__file__).parent / "dist"
    index_html = dist / "index.html"
    assert index_html.is_file(), f"Missing {index_html}"

    forbidden = ("http:", "https:", "//", "www.")
    html_text = index_html.read_text(encoding="utf-8")

    for pat in forbidden:
        assert pat not in html_text.lower(), f"Forbidden string {pat!r} found in index.html"


# ---------------------------------------------------------------------------
# acc4 no token leak
# ---------------------------------------------------------------------------


def test_acc4_no_token_leak(server):
    token = server.token
    token_bytes = token.encode("utf-8")

    def check_reply(reply, is_good_303=False, context=""):
        # Body check
        assert token_bytes not in reply.body, f"Token leaked in response body ({context})"
        assert token not in reply.text, f"Token leaked in response text ({context})"

        # Header check
        for key, value in reply.headers:
            if is_good_303 and key.lower() == "set-cookie":
                assert f"fm_session={token}" in value
                continue
            assert token not in value, f"Token leaked in header '{key}: {value}' ({context})"

    # 1. GET /?token=good (303 redirect)
    reply_303 = server.request(f"/?token={token}")
    assert reply_303.status == 303
    assert reply_303.header("location") == "/"
    check_reply(reply_303, is_good_303=True, context="GET /?token=good")

    # 2. GET / with cookie
    reply_root = server.request("/", cookie=token)
    assert reply_root.status == 200
    check_reply(reply_root, context="GET /")

    # 3. GET the entry script with cookie
    reply_app_js = server.request(entry_script(), cookie=token)
    assert reply_app_js.status == 200
    check_reply(reply_app_js, context=f"GET {entry_script()}")

    # 4. GET /api/status with cookie
    reply_status = server.request("/api/status", cookie=token)
    assert reply_status.status == 200
    check_reply(reply_status, context="GET /api/status")

    # 5. GET /api/results with cookie
    reply_results = server.request("/api/results", cookie=token)
    assert reply_results.status == 200
    check_reply(reply_results, context="GET /api/results")
    # The configurations live in the results file; /api/results returns factors.
    on_disk = json.loads(Path(server.path).read_text(encoding="utf-8"))

    # 6. GET /api/leaderboard all pages
    offset = 0
    total = None
    while total is None or offset < total:
        reply_lb = server.request(f"/api/leaderboard?offset={offset}&limit=2", cookie=token)
        assert reply_lb.status == 200
        check_reply(reply_lb, context=f"GET /api/leaderboard offset={offset}")
        data = reply_lb.json()
        total = data["total"]
        assert data["items"]
        offset += len(data["items"])

    # 7. GET /api/search-log all pages
    offset = 0
    total = None
    while total is None or offset < total:
        reply_sl = server.request(f"/api/search-log?offset={offset}&limit=2", cookie=token)
        assert reply_sl.status == 200
        check_reply(reply_sl, context=f"GET /api/search-log offset={offset}")
        data = reply_sl.json()
        total = data["total"]
        assert data["items"]
        offset += len(data["items"])

    # 8. GET /api/config/<id> for all configurations
    for entry in on_disk["configurations"]:
        cid = entry["config_id"]
        reply_cfg = server.request(f"/api/config/{cid}", cookie=token)
        assert reply_cfg.status == 200
        check_reply(reply_cfg, context=f"GET /api/config/{cid}")

    # 9. GET /api/runs all pages
    first_cid = on_disk["configurations"][0]["config_id"]
    offset = 0
    total = None
    while total is None or offset < total:
        reply_runs = server.request(f"/api/runs?config_id={first_cid}&offset={offset}&limit=2", cookie=token)
        assert reply_runs.status == 200
        check_reply(reply_runs, context=f"GET /api/runs offset={offset}")
        data = reply_runs.json()
        total = data["total"]
        if not data["items"]:
            break
        offset += len(data["items"])

    # 10. GET /api/tradeoff
    reply_to = server.request("/api/tradeoff", cookie=token)
    assert reply_to.status == 200
    check_reply(reply_to, context="GET /api/tradeoff")

    # 11. POST /api/rank with bearer
    rank_body = json.dumps({"volume_per_month": 10000}).encode("utf-8")
    reply_rank = server.request(
        "/api/rank",
        method="POST",
        bearer=token,
        headers={"Content-Type": "application/json"},
        body=rank_body,
    )
    assert reply_rank.status == 200
    check_reply(reply_rank, context="POST /api/rank")

    # 12. 401 cases
    unauth_cases = [
        ({"path": f"/?token=bad-{token}"}, "bad token parameter"),
        ({"path": "/?token="}, "empty token parameter"),
        ({"path": "/api/status"}, "missing credentials"),
        ({"path": "/api/status", "cookie": "wrong-token"}, "wrong cookie"),
        ({"path": "/api/status", "bearer": "wrong-token"}, "wrong bearer"),
        ({
            "path": "/api/rank",
            "method": "POST",
            "bearer": "wrong-token",
            "headers": {"Content-Type": "application/json"},
            "body": rank_body,
        }, "POST /api/rank wrong bearer"),
    ]
    for kwargs, desc in unauth_cases:
        rep = server.request(**kwargs)
        assert rep.status == 401, f"{desc} expected 401, got {rep.status}"
        check_reply(rep, context=f"401 case: {desc}")

    # 13. 403 cases
    forbidden_cases = [
        ({
            "path": "/api/status",
            "cookie": token,
            "headers": {"Origin": "http://evil.example"},
        }, "foreign origin"),
        ({
            "path": "/api/status",
            "cookie": token,
            "headers": {"Sec-Fetch-Site": "cross-site"},
        }, "cross-site sec-fetch-site"),
        ({
            "path": "/api/rank",
            "method": "POST",
            "cookie": token,
            "headers": {"Content-Type": "application/json"},
            "body": rank_body,
        }, "POST /api/rank cookie only (no origin, no bearer)"),
    ]
    for kwargs, desc in forbidden_cases:
        rep = server.request(**kwargs)
        assert rep.status == 403, f"{desc} expected 403, got {rep.status}"
        check_reply(rep, context=f"403 case: {desc}")

    # 14. 404 cases
    for not_found_path in (
        "/api/config/nonexistent-cfg-id",
        "/api/runs?config_id=nonexistent-cfg-id",
        "/api/nonexistent-endpoint",
        "/docs",
        "/redoc",
        "/openapi.json",
    ):
        rep = server.request(not_found_path, cookie=token)
        assert rep.status == 404, f"{not_found_path} expected 404, got {rep.status}"
        check_reply(rep, context=f"404 case: {not_found_path}")

    # 15. Scan every file under results folder for the token
    results_dir = server.path.parent
    scanned = 0
    for file_path in results_dir.rglob("*"):
        if file_path.is_file():
            scanned += 1
            content = file_path.read_bytes()
            assert token_bytes not in content, (
                f"Token leaked in file {file_path.relative_to(results_dir)}"
            )
    assert scanned > 0, "No files found to scan in results folder"


# ---------------------------------------------------------------------------
# acc12 scope labels
# ---------------------------------------------------------------------------


def test_acc12_scope_labels(server):
    token = server.token
    checked_count = {"rate_bound": 0, "must_bounds": 0, "rate_needs": 0, "holdout_needs": 0}

    def walk(data: Any, path: str = "$") -> None:
        if isinstance(data, dict):
            # 1. every dict with interval_kind == "rate_bound" has a non-empty scope_label
            if data.get("interval_kind") == "rate_bound":
                lbl = data.get("scope_label")
                if not isinstance(lbl, str) or not lbl.strip():
                    raise AssertionError(
                        f"At {path}: dict has interval_kind='rate_bound' but empty/missing scope_label {lbl!r}"
                    )
                checked_count["rate_bound"] += 1

            # 2. every must dict with a non-null "bounds" has a non-empty scope_label
            if "bounds" in data and data["bounds"] is not None:
                lbl = data.get("scope_label")
                if not isinstance(lbl, str) or not lbl.strip():
                    raise AssertionError(
                        f"At {path}: must dict has non-null bounds but empty/missing scope_label {lbl!r}"
                    )
                checked_count["must_bounds"] += 1

            # 3. every headline rate_needs entry has a non-empty scope_label
            if "rate_needs" in data and isinstance(data["rate_needs"], dict):
                for rk, rv in data["rate_needs"].items():
                    if isinstance(rv, dict):
                        lbl = rv.get("scope_label")
                        if not isinstance(lbl, str) or not lbl.strip():
                            raise AssertionError(
                                f"At {path}.rate_needs.{rk}: rate_needs entry has empty/missing scope_label {lbl!r}"
                            )
                        checked_count["rate_needs"] += 1

            # 4. every holdout_needs entry has a non-empty scope_label
            if "holdout_needs" in data and isinstance(data["holdout_needs"], list):
                for idx, item in enumerate(data["holdout_needs"]):
                    if isinstance(item, dict):
                        lbl = item.get("scope_label")
                        if not isinstance(lbl, str) or not lbl.strip():
                            raise AssertionError(
                                f"At {path}.holdout_needs[{idx}]: holdout_needs entry has empty/missing scope_label {lbl!r}"
                            )
                        checked_count["holdout_needs"] += 1

            # Recurse
            for k, v in data.items():
                walk(v, f"{path}.{k}")

        elif isinstance(data, list):
            for idx, item in enumerate(data):
                walk(item, f"{path}[{idx}]")

    endpoints = [
        "/api/results",
        "/api/leaderboard?limit=1000",
        "/api/status",
        "/api/search-log?limit=1000",
        "/api/config/cfg-a",
        "/api/config/cfg-b",
        "/api/config/cfg-c",
        "/api/config/cfg-d",
        "/api/config/cfg-e",
        "/api/config/cfg-inc",
        "/api/runs?config_id=cfg-a&limit=1000",
        "/api/tradeoff?x=correctness&y=monthly_cost_usd",
    ]
    for ep in endpoints:
        rep = server.request(ep, cookie=token)
        assert rep.status == 200, f"{ep} returned {rep.status}"
        walk(rep.json(), path=ep)

    rank_body = json.dumps({"volume_per_month": 10000}).encode("utf-8")
    rank_rep = server.request(
        "/api/rank",
        method="POST",
        bearer=token,
        headers={"Content-Type": "application/json"},
        body=rank_body,
    )
    assert rank_rep.status == 200, f"/api/rank returned {rank_rep.status}"
    walk(rank_rep.json(), path="/api/rank")

    assert checked_count["rate_bound"] > 0, "No rate_bound intervals were verified"
    assert checked_count["must_bounds"] > 0, "No musts with bounds were verified"
    assert checked_count["rate_needs"] > 0, "No rate_needs entries were verified"
    assert checked_count["holdout_needs"] > 0, "No holdout_needs entries were verified"


# ---------------------------------------------------------------------------
# acc14 read-only
# ---------------------------------------------------------------------------


def test_acc14_read_only(server):
    results_dir = server.path.parent

    def scan_tree() -> dict[str, tuple[int, int]]:
        tree = {}
        for p in results_dir.rglob("*"):
            if p.is_file():
                rel = p.relative_to(results_dir).as_posix()
                st = p.stat()
                tree[rel] = (st.st_size, st.st_mtime_ns)
        return tree

    before = scan_tree()

    token = server.token
    endpoints = [
        ("/", {"cookie": token}),
        (entry_script(), {"cookie": token}),
        ("/api/status", {"cookie": token}),
        ("/api/results", {"cookie": token}),
        ("/api/leaderboard?limit=1000", {"cookie": token}),
        ("/api/search-log?limit=1000", {"cookie": token}),
        ("/api/config/cfg-a", {"cookie": token}),
        ("/api/runs?config_id=cfg-a&limit=1000", {"cookie": token}),
        ("/api/tradeoff", {"cookie": token}),
        ("/api/tradeoff?x=correctness&y=monthly_cost_usd", {"cookie": token}),
    ]
    for ep, kwargs in endpoints:
        rep = server.request(ep, **kwargs)
        assert rep.status == 200, f"{ep} returned {rep.status}"

    rank_body = json.dumps({"volume_per_month": 10000}).encode("utf-8")
    rep_rank = server.request(
        "/api/rank",
        method="POST",
        bearer=token,
        headers={"Content-Type": "application/json"},
        body=rank_body,
    )
    assert rep_rank.status == 200, f"/api/rank returned {rep_rank.status}"

    after = scan_tree()

    all_files = set(before) | set(after)
    for f in all_files:
        if f == "serve.log":
            continue
        assert f in before, f"File unexpectedly created under results folder: {f}"
        assert f in after, f"File unexpectedly deleted under results folder: {f}"
        assert before[f] == after[f], (
            f"File modified under results folder: {f} (before={before[f]}, after={after[f]})"
        )


# ---------------------------------------------------------------------------
# acc17 contract
# ---------------------------------------------------------------------------


def test_acc17_contract(server, tmp_path):
    from fault_matrix.server.run import export_openapi

    tmp_export = tmp_path / "openapi_export.json"
    ret = export_openapi(tmp_export)
    assert ret == 0 or ret is None

    assert tmp_export.is_file(), f"export_openapi did not create {tmp_export}"
    exported = json.loads(tmp_export.read_text(encoding="utf-8"))

    committed_path = (
        Path(__file__).resolve().parent.parent
        / "src"
        / "fault_matrix"
        / "web"
        / "openapi.json"
    )
    assert committed_path.is_file(), f"Committed openapi.json not found at {committed_path}"
    committed = json.loads(committed_path.read_text(encoding="utf-8"))

    # 1. json.load of export equals json.load of committed (parsed, not bytes)
    assert exported == committed

    # 2. components.securitySchemes has exactly an apiKey cookie scheme named fm_session and an http bearer scheme
    sec_schemes = exported.get("components", {}).get("securitySchemes", {})
    assert len(sec_schemes) == 2, f"Expected 2 security schemes, got {list(sec_schemes)}"
    cookie_schemes = [
        s for s in sec_schemes.values()
        if s.get("type") == "apiKey" and s.get("in") == "cookie" and s.get("name") == "fm_session"
    ]
    assert len(cookie_schemes) == 1, f"Expected apiKey cookie scheme named fm_session, got: {sec_schemes}"
    bearer_schemes = [
        s for s in sec_schemes.values()
        if s.get("type") == "http" and s.get("scheme", "").lower() == "bearer"
    ]
    assert len(bearer_schemes) == 1, f"Expected http bearer scheme, got: {sec_schemes}"

    # 3. every operation lists responses for 401 and 403 and every other error it can return
    paths = exported.get("paths", {})
    assert paths, "OpenAPI schema paths is empty"
    for path_str, path_item in paths.items():
        for method in ("get", "post", "put", "delete", "patch", "head", "options"):
            if method in path_item:
                op = path_item[method]
                responses = op.get("responses", {})
                status_codes = {str(code) for code in responses.keys()}
                assert "401" in status_codes, f"{method.upper()} {path_str} missing 401 response"
                assert "403" in status_codes, f"{method.upper()} {path_str} missing 403 response"

    # 4. every property of every component schema has a non-empty description
    schemas = exported.get("components", {}).get("schemas", {})
    assert schemas, "No component schemas found in OpenAPI schema"
    for schema_name, schema_obj in schemas.items():
        props = schema_obj.get("properties", {})
        for prop_name, prop_val in props.items():
            desc = prop_val.get("description")
            if not desc and "$ref" in prop_val:
                ref_name = prop_val["$ref"].split("/")[-1]
                desc = schemas.get(ref_name, {}).get("description")
            if not desc and "allOf" in prop_val:
                for item in prop_val["allOf"]:
                    if "description" in item:
                        desc = item["description"]
                        break
                    if "$ref" in item:
                        ref_name = item["$ref"].split("/")[-1]
                        desc = schemas.get(ref_name, {}).get("description")
                        if desc:
                            break
            if not desc and "anyOf" in prop_val:
                for item in prop_val["anyOf"]:
                    if "description" in item:
                        desc = item["description"]
                        break
                    if "$ref" in item:
                        ref_name = item["$ref"].split("/")[-1]
                        desc = schemas.get(ref_name, {}).get("description")
                        if desc:
                            break
            assert (
                isinstance(desc, str) and len(desc.strip()) > 0
            ), f"Schema '{schema_name}' property '{prop_name}' has empty or missing description"

    # 5. GET /docs, /redoc, /openapi.json with a valid cookie give 404 on the running server
    for forbidden in ("/docs", "/redoc", "/openapi.json"):
        rep = server.request(forbidden, cookie=server.token)
        assert rep.status == 404, f"{forbidden} returned {rep.status}, expected 404"
        assert rep.json()["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# acc13 trade-off
# ---------------------------------------------------------------------------


def test_acc13_tradeoff(server, tmp_path):
    orig_bytes = server.path.read_bytes()

    def make_row(cid: str, rank: int, corr: float, cost: float | None, net_val: float, viol: float, lat: float) -> dict:
        return {
            "config_id": cid,
            "options": {"opt": cid},
            "rank": rank,
            "tie_group": rank,
            "all_met": True,
            "metrics": {
                "correctness": corr,
                "consistency": 1.0,
                "violation_rate": viol,
                "calls_per_run": 2.0,
                "cost_per_run_usd": 0.003 if cost is not None else None,
                "monthly_cost_usd": cost,
                "latency_mean_s": lat,
                "latency_p95_s": lat + 0.2,
                "net_value_per_month": net_val,
            },
            "intervals": {
                "correctness": [corr - 0.01, min(1.0, corr + 0.01)],
                "consistency": [0.99, 1.0],
                "violation_rate": [viol, viol + 0.01],
                "calls_per_run": [2.0, 2.0],
                "cost_per_run_usd": None if cost is None else [0.002, 0.004],
                "monthly_cost_usd": None if cost is None else [cost - 1.0, cost + 1.0],
                "latency_mean_s": [lat - 0.1, lat + 0.1],
                "latency_p95_s": None,
                "net_value_per_month": [net_val - 10.0, net_val + 10.0],
            },
            "musts": [],
            "se": {"correctness": 0.01},
        }

    raw = json.loads(orig_bytes.decode("utf-8"))
    raw["leaderboard"] = [
        make_row("c1", 1, 0.95, 100.0, 500.0, 0.01, 2.0),
        make_row("c2", 2, 0.90, 50.0, 800.0, 0.03, 1.0),
        make_row("c3", 3, 0.85, 20.0, 1000.0, 0.05, 0.5),
        make_row("c4", 4, 0.80, 80.0, 600.0, 0.04, 1.5),
        make_row("c5", 5, 0.70, None, 300.0, 0.08, 3.0),
    ]
    raw["incumbent"] = None
    raw["recommendation"] = {
        "config_id": "c1",
        "options": {"opt": "c1"},
        "keep_incumbent": False,
        "message": "RECOMMEND c1",
    }
    raw["configurations"] = [
        {"config_id": f"c{i}", "options": {"opt": f"c{i}"}, "facts": {}, "excluded": False}
        for i in range(1, 6)
    ]
    raw["search_log"] = {
        f"c{i}": {"status": "survived", "round": 1, "reason": "survived"}
        for i in range(1, 6)
    }

    doc_path = tmp_path / "tradeoff_acc13.json"
    write_results(doc_path, raw)

    # In-memory check with tradeoff_view
    snap = load_snapshot(doc_path)
    res_obj = snap.results

    # 1. (correctness higher, monthly_cost_usd lower)
    view1 = tradeoff_view(res_obj, "correctness", "monthly_cost_usd")
    assert {item.config_id for item in view1.items if item.pareto} == {"c1", "c2", "c3"}
    c5_item = next(item for item in view1.items if item.config_id == "c5")
    assert c5_item.y.value is None
    assert c5_item.pareto is False

    # 2. (correctness higher, net_value_per_month higher)
    view2 = tradeoff_view(res_obj, "correctness", "net_value_per_month")
    assert {item.config_id for item in view2.items if item.pareto} == {"c1", "c2", "c3"}

    # 3. (violation_rate lower, latency_mean_s lower)
    view3 = tradeoff_view(res_obj, "violation_rate", "latency_mean_s")
    assert {item.config_id for item in view3.items if item.pareto} == {"c1", "c2", "c3"}

    # Live server check
    tmp_swap = server.path.with_name("acc13_swap.json")
    try:
        shutil.copyfile(doc_path, tmp_swap)
        _atomic_replace(tmp_swap, server.path)

        rep1 = server.request("/api/tradeoff?x=correctness&y=monthly_cost_usd", cookie=server.token)
        assert rep1.status == 200
        d1 = rep1.json()
        assert {item["config_id"] for item in d1["items"] if item["pareto"]} == {"c1", "c2", "c3"}
        hc5 = next(item for item in d1["items"] if item["config_id"] == "c5")
        assert hc5["y"]["value"] is None
        assert hc5["pareto"] is False

        rep2 = server.request("/api/tradeoff?x=correctness&y=net_value_per_month", cookie=server.token)
        assert rep2.status == 200
        d2 = rep2.json()
        assert {item["config_id"] for item in d2["items"] if item["pareto"]} == {"c1", "c2", "c3"}

        rep3 = server.request("/api/tradeoff?x=violation_rate&y=latency_mean_s", cookie=server.token)
        assert rep3.status == 200
        d3 = rep3.json()
        assert {item["config_id"] for item in d3["items"] if item["pareto"]} == {"c1", "c2", "c3"}
    finally:
        tmp_restore = server.path.with_name("acc13_restore.json")
        tmp_restore.write_bytes(orig_bytes)
        _atomic_replace(tmp_restore, server.path)
        if tmp_swap.exists():
            try:
                tmp_swap.unlink()
            except OSError:
                pass
        server.request("/api/status", cookie=server.token)


# ---------------------------------------------------------------------------
# acc15 reload
# ---------------------------------------------------------------------------


def test_acc15_reload(server):
    token = server.token
    orig_bytes = server.path.read_bytes()
    orig_sha = hashlib.sha256(orig_bytes).hexdigest()
    orig_doc = json.loads(orig_bytes.decode("utf-8"))

    # Phase 1: os.replace with copy whose inputs.created_utc differs -> next /api/status sha256 equals new file sha256
    copy1 = json.loads(json.dumps(orig_doc))
    copy1["inputs"]["created_utc"] = "2026-11-15T09:15:30Z"
    tmp1 = server.path.with_name("acc15_copy1.json")
    write_results(tmp1, copy1)
    sha1 = hashlib.sha256(tmp1.read_bytes()).hexdigest()
    assert sha1 != orig_sha

    tmp_bad = server.path.with_name("acc15_bad.json")
    template_a = server.path.with_name("acc15_ver_a.json")
    template_b = server.path.with_name("acc15_ver_b.json")
    swap_tmp = server.path.with_name("acc15_swap.json")

    try:
        _atomic_replace(tmp1, server.path)
        rep1 = server.request("/api/status", cookie=token)
        assert rep1.status == 200
        st1 = rep1.json()
        assert st1["sha256"] == sha1
        assert st1["reload_warning"] is None

        # Phase 2: replace with "{" -> /api/status still serves previous sha256 and reload_warning is non-null
        tmp_bad.write_text("{", encoding="utf-8")
        _atomic_replace(tmp_bad, server.path)
        rep2 = server.request("/api/status", cookie=token)
        assert rep2.status == 200
        st2 = rep2.json()
        assert st2["sha256"] == sha1
        assert st2["reload_warning"] is not None

        # Phase 3: 20 threads requesting /api/results while main thread replaces between two valid versions
        copy2 = json.loads(json.dumps(orig_doc))
        copy2["inputs"]["created_utc"] = "2026-11-15T18:45:00Z"
        write_results(template_a, copy1)
        write_results(template_b, copy2)

        # Measure expected bodies
        _atomic_replace(template_a, server.path)
        body_a = server.request("/api/results", cookie=token).text
        write_results(template_a, copy1)

        _atomic_replace(template_b, server.path)
        body_b = server.request("/api/results", cookie=token).text
        write_results(template_b, copy2)

        assert body_a != body_b

        responses: list[str] = []
        errors: list[str] = []
        lock = threading.Lock()
        stop_event = threading.Event()
        barrier = threading.Barrier(21)

        def worker():
            barrier.wait()
            while not stop_event.is_set():
                try:
                    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
                    try:
                        conn.request(
                            "GET",
                            "/api/results",
                            headers={
                                "Host": server.host,
                                "Cookie": f"fm_session={token}",
                            },
                        )
                        r = conn.getresponse()
                        text = r.read().decode("utf-8")
                        if r.status == 200:
                            with lock:
                                responses.append(text)
                        else:
                            with lock:
                                errors.append(f"HTTP {r.status}: {text}")
                    finally:
                        conn.close()
                except Exception as exc:
                    with lock:
                        errors.append(str(exc))
                time.sleep(0.002)

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for t in threads:
            t.start()

        barrier.wait()
        for i in range(8):
            src = template_a if (i % 2 == 0) else template_b
            shutil.copyfile(src, swap_tmp)
            _atomic_replace(swap_tmp, server.path)
            time.sleep(0.03)

        time.sleep(0.05)
        stop_event.set()
        for t in threads:
            t.join(timeout=5)

        assert not errors, f"Errors in concurrent requests: {errors[:5]}"
        assert len(responses) >= 20, f"Expected at least 20 responses, got {len(responses)}"
        allowed = {body_a, body_b}
        for resp in responses:
            assert resp in allowed, "Response body was not one of the two expected bodies exactly"
        assert any(resp == body_a for resp in responses), "Never saw body A during concurrent replacement"
        assert any(resp == body_b for resp in responses), "Never saw body B during concurrent replacement"

    finally:
        for p in (tmp1, tmp_bad, template_a, template_b, swap_tmp):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
        tmp_restore = server.path.with_name("acc15_restore.json")
        tmp_restore.write_bytes(orig_bytes)
        _atomic_replace(tmp_restore, server.path)
        st_restored = server.request("/api/status", cookie=token).json()
        assert st_restored["sha256"] == orig_sha
        assert st_restored["reload_warning"] is None
