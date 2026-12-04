"""Tests for Task K: POST /api/rank, the what-if re-rank over stored runs.

Standard library only. The server helper (see server_helpers) serves the golden
rank results from tests/data/rerank, whose rows and numbers are pinned by
tests/test_rerank.py against the printed output of `fault-matrix rank`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

import pytest

import fault_matrix.rank
from fault_matrix.demand import Demand, load_demand
from fault_matrix.rank import rerank
from fault_matrix.results import read_results, write_results
from server_helpers import TEST_TOKEN, LiveServer, handmade_results

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).resolve().parent / "data" / "rerank"
ROW_RE = re.compile(
    r"^#(\d+) \(tie group (\d+)\) (\S+)  (all musts met|musts failed|musts unknown)"
)


@pytest.fixture(scope="module")
def server():
    live = LiveServer(DATA / "results.json")
    yield live
    live.stop()


# ---------------------------------------------------------------------------
# Helpers: one row shape for the API, rerank directly, and the printed CLI
# ---------------------------------------------------------------------------


def _demand(name: str) -> dict:
    return json.loads((DATA / f"demand-{name}.json").read_text(encoding="utf-8"))


def post(server: LiveServer, body: str | bytes, credentials: bool = True, **kwargs):
    """POST /api/rank as a browser page would: JSON, the cookie, the local Origin."""
    headers = {"Content-Type": "application/json"}
    if credentials:
        headers["Origin"] = f"http://{server.host}"
        kwargs.setdefault("cookie", TEST_TOKEN)
    headers.update(kwargs.pop("headers", {}) or {})
    return server.request("/api/rank", method="POST", body=body, headers=headers, **kwargs)


def post_json(server: LiveServer, payload: dict, **kwargs):
    return post(server, json.dumps(payload), **kwargs)


def _label(statuses: list[str]) -> str:
    if "failed" in statuses:
        return "musts failed"
    if "unknown" in statuses:
        return "musts unknown"
    return "all musts met"


def _api_rows(payload: dict) -> list[tuple[int, int, str, str]]:
    rows = []
    for item in payload["leaderboard"]:
        statuses = [must["status"] for must in item["musts"]]
        rows.append(
            (item["rank"], item["tie_group"], item["config_id"], _label(statuses))
        )
    return rows


def _api_points(payload: dict) -> dict[str, dict[str, float | None]]:
    return {
        item["config_id"]: {
            name: value["value"] for name, value in item["metrics"].items()
        }
        for item in payload["leaderboard"]
    }


def _rerank_rows(result) -> list[tuple[int, int, str, str]]:
    return [
        (
            row["rank"],
            row["tie_group"],
            row["config_id"],
            _label([must["status"] for must in row["musts"]]),
        )
        for row in result.rows
    ]


def _cli_rows(results_path: Path, demand_path: Path) -> tuple[list[tuple], list[str]]:
    """Run the real rank command and parse the leaderboard and race-again lines."""
    env = os.environ.copy()
    src_dir = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src_dir + (";" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    script = (
        "import sys; sys.argv = ['fault-matrix', 'rank', __RES__, '--demand', __DEM__];"
        "from fault_matrix.cli import app; app()"
    )
    script = script.replace("__RES__", json.dumps(str(results_path))).replace(
        "__DEM__", json.dumps(str(demand_path))
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr
    rows = []
    for line in proc.stdout.splitlines():
        match = ROW_RE.match(line)
        if match:
            rank, tie, cid, label = match.groups()
            rows.append((int(rank), int(tie), cid, label))
    race_again: list[str] = []
    in_block = False
    for line in proc.stdout.splitlines():
        if line.startswith("configurations to race again"):
            in_block = True
            continue
        if in_block:
            if line.startswith("  "):
                race_again.append(line.strip().split(":")[0])
            else:
                in_block = False
    return rows, race_again


def _fresh(results_path: Path) -> LiveServer:
    """A server with its own empty re-rank cache."""
    return LiveServer(results_path)


# ---------------------------------------------------------------------------
# Same numbers as rerank and as `fault-matrix rank`
# ---------------------------------------------------------------------------


def test_stored_demand_matches_rerank_and_printed_rank(server: LiveServer):
    payload = post_json(server, _demand("stored")).json()
    direct = rerank(read_results(DATA / "results.json"), load_demand(DATA / "demand-stored.json"))

    assert payload["leaderboard"]
    assert _api_rows(payload) == _rerank_rows(direct)
    assert _api_points(payload) == {row["config_id"]: row["metrics"] for row in direct.rows}
    assert payload["outcome"] == direct.outcome
    assert payload["candidate"] == direct.candidate
    assert payload["provisional"] is direct.provisional is False
    assert payload["search_provisional"] is False  # the golden file is not provisional
    assert payload["race_again"] == []
    assert payload["newly_allowed"] == direct.newly_allowed
    assert payload["runs_needed"] == direct.runs_needed
    assert payload["warnings"] == direct.warnings

    cli_rows, cli_race_again = _cli_rows(DATA / "results.json", DATA / "demand-stored.json")
    assert cli_rows == _api_rows(payload)
    assert cli_race_again == []


def test_changed_preference_is_provisional_with_the_same_race_again(server: LiveServer):
    payload = post_json(server, _demand("preference")).json()
    direct = rerank(
        read_results(DATA / "results.json"), load_demand(DATA / "demand-preference.json")
    )

    assert direct.provisional is True
    assert payload["provisional"] is True
    assert payload["outcome"] == direct.outcome
    assert payload["candidate"] == direct.candidate
    assert payload["runs_needed"] == direct.runs_needed
    assert payload["warnings"] == direct.warnings
    assert _api_rows(payload) == _rerank_rows(direct)
    assert _api_points(payload) == {row["config_id"]: row["metrics"] for row in direct.rows}
    assert [(item["config_id"], item["reason"]) for item in payload["race_again"]] == [
        (cid, reason) for cid, reason in direct.race_again
    ]
    assert payload["race_again"]

    cli_rows, cli_race_again = _cli_rows(
        DATA / "results.json", DATA / "demand-preference.json"
    )
    assert cli_rows == _api_rows(payload)
    assert cli_race_again == [item["config_id"] for item in payload["race_again"]]


def test_changed_metric_must_matches_rerank_including_runs_needed(server: LiveServer):
    """A must the stored runs cannot settle comes back with the same runs_needed."""
    demand = {
        "volume_per_month": 1000,
        "must": [{"metric": "correctness", "min": 0.9}],
        "prefer": [{"metric": "calls_per_run"}],
    }
    payload = post_json(server, demand).json()
    direct = rerank(read_results(DATA / "results.json"), Demand.model_validate(demand))

    assert payload["outcome"] == direct.outcome
    assert payload["candidate"] == direct.candidate
    assert payload["runs_needed"] == direct.runs_needed
    assert payload["runs_needed"], "the fixture should leave the new must unknown"
    assert payload["warnings"] == direct.warnings
    assert _api_rows(payload) == _rerank_rows(direct)


def test_relaxed_fact_must_lists_the_newly_allowed_configurations(tmp_path: Path):
    """A fact must removed cfg-a (size 7); relaxing it to sizes 3 and 7 allows it."""
    doc = handmade_results()
    doc["inputs"]["demand"] = {
        "volume_per_month": 10000,
        "must": [{"fact": "size", "in": [3]}],
    }
    path = tmp_path / "results.json"
    write_results(path, doc)

    demand = {"volume_per_month": 10000, "must": [{"fact": "size", "in": [3, 7]}]}
    live = _fresh(path)
    try:
        reply = post_json(live, demand)
        assert reply.status == 200, reply.text
        payload = reply.json()
    finally:
        live.stop()
    direct = rerank(read_results(path), Demand.model_validate(demand))

    assert payload["newly_allowed"] == direct.newly_allowed == ["cfg-a"]
    assert payload["outcome"] == direct.outcome
    assert payload["candidate"] == direct.candidate


# ---------------------------------------------------------------------------
# Body validation
# ---------------------------------------------------------------------------


def test_unknown_key_is_invalid_request(server: LiveServer):
    reply = post_json(server, {"volume_per_month": 1000, "nope": 1})
    assert reply.status == 422
    assert reply.json()["error"]["code"] == "invalid_request"


def test_unauthenticated_invalid_body_is_401_not_422(server: LiveServer):
    """Credentials are checked before the body, so no token never learns why."""
    reply = post(
        server,
        json.dumps({"volume_per_month": 1000, "nope": 1}),
        credentials=False,
        headers={"Origin": f"http://{server.host}"},
    )
    assert reply.status == 401
    assert reply.json()["error"]["code"] == "unauthorized"


def test_unauthenticated_wrong_content_type_is_401_not_415(server: LiveServer):
    reply = post(
        server,
        "volume_per_month=1000",
        credentials=False,
        headers={
            "Origin": f"http://{server.host}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    assert reply.status == 401
    assert reply.json()["error"]["code"] == "unauthorized"


def test_form_encoded_body_is_unsupported_media_type(server: LiveServer):
    reply = post(
        server,
        "volume_per_month=1000",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert reply.status == 415
    assert reply.json()["error"]["code"] == "unsupported_media_type"


def test_text_plain_body_is_unsupported_media_type(server: LiveServer):
    reply = post(
        server,
        json.dumps({"volume_per_month": 1000}),
        headers={"Content-Type": "text/plain"},
    )
    assert reply.status == 415
    assert reply.json()["error"]["code"] == "unsupported_media_type"


def test_charset_parameter_is_accepted(server: LiveServer):
    reply = post(
        server,
        json.dumps({"volume_per_month": 1000}),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    assert reply.status == 200, reply.text


def test_violation_rate_too_small_to_bound_is_rejected_like_the_cli(
    server: LiveServer, tmp_path: Path
):
    """The file-level check load_demand runs after model validation runs too."""
    demand = {
        "volume_per_month": 1000,
        "must": [{"metric": "violation_rate", "max": 1e-300, "confidence": 0.95}],
    }
    reply = post_json(server, demand)
    assert reply.status == 422, reply.text
    assert reply.json()["error"]["code"] == "invalid_request"

    demand_path = tmp_path / "demand.json"
    demand_path.write_text(json.dumps(demand), encoding="utf-8")
    env = os.environ.copy()
    src_dir = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src_dir + (";" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    script = (
        "import sys; sys.argv = ['fault-matrix', 'rank', __RES__, '--demand', __DEM__];"
        "from fault_matrix.cli import app; app()"
    )
    script = script.replace("__RES__", json.dumps(str(DATA / "results.json"))).replace(
        "__DEM__", json.dumps(str(demand_path))
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=300,
    )
    assert proc.returncode == 2
    assert "too small" in proc.stderr


# ---------------------------------------------------------------------------
# Cache: keyed on the canonical demand and the snapshot hash
# ---------------------------------------------------------------------------


def test_second_identical_call_is_served_from_the_cache(monkeypatch):
    calls: list[float] = []
    real = fault_matrix.rank.rerank

    def counting(results, demand):
        calls.append(demand.volume_per_month)
        return real(results, demand)

    monkeypatch.setattr(fault_matrix.rank, "rerank", counting)
    live = _fresh(DATA / "results.json")
    try:
        body = json.dumps(_demand("stored"))
        first = post(live, body)
        assert first.status == 200, first.text
        start = time.perf_counter()
        second = post(live, body)
        elapsed = time.perf_counter() - start
        assert second.status == 200, second.text
        assert second.json() == first.json()
        assert len(calls) == 1
        assert elapsed < 0.1, elapsed
    finally:
        live.stop()


def test_33rd_distinct_demand_evicts_the_first(monkeypatch):
    calls: list[float] = []
    real = fault_matrix.rank.rerank

    def counting(results, demand):
        calls.append(demand.volume_per_month)
        return real(results, demand)

    monkeypatch.setattr(fault_matrix.rank, "rerank", counting)
    live = _fresh(DATA / "results.json")
    try:
        for volume in range(1, 34):
            reply = post_json(live, {"volume_per_month": volume})
            assert reply.status == 200, reply.text
        assert len(calls) == 33
        # The first demand was evicted by the 33rd, so it is ranked again.
        assert post_json(live, {"volume_per_month": 1}).status == 200
        assert len(calls) == 34
        # The newest entry is still cached.
        assert post_json(live, {"volume_per_month": 33}).status == 200
        assert len(calls) == 34
    finally:
        live.stop()


def test_concurrent_duplicate_miss_evicts_only_one_entry(monkeypatch):
    """Two threads missing the same key on a full cache evict one entry, not two."""
    calls: list[float] = []
    real = fault_matrix.rank.rerank
    barrier = threading.Barrier(2, timeout=30)

    def counting(results, demand):
        calls.append(demand.volume_per_month)
        if demand.volume_per_month == 33:
            barrier.wait()  # both threads are inside rerank, so both missed
        return real(results, demand)

    monkeypatch.setattr(fault_matrix.rank, "rerank", counting)
    live = _fresh(DATA / "results.json")
    try:
        for volume in range(1, 33):
            assert post_json(live, {"volume_per_month": volume}).status == 200
        assert len(calls) == 32

        replies: list = []
        threads = [
            threading.Thread(
                target=lambda: replies.append(post_json(live, {"volume_per_month": 33}))
            )
            for _ in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert [reply.status for reply in replies] == [200, 200]
        assert len(calls) == 34  # both missed before either could insert

        # Only the first demand was evicted: the duplicate insert evicted nothing.
        assert post_json(live, {"volume_per_month": 2}).status == 200
        assert len(calls) == 34
    finally:
        live.stop()


def test_replaced_results_file_is_ranked_again(monkeypatch, tmp_path: Path):
    """The cache is partitioned by snapshot sha256, so a new file is never stale."""
    calls: list[float] = []
    real = fault_matrix.rank.rerank

    def counting(results, demand):
        calls.append(demand.volume_per_month)
        return real(results, demand)

    path = tmp_path / "results.json"
    path.write_bytes((DATA / "results.json").read_bytes())
    monkeypatch.setattr(fault_matrix.rank, "rerank", counting)
    live = _fresh(path)
    try:
        body = json.dumps(_demand("stored"))
        assert post(live, body).status == 200
        assert len(calls) == 1

        changed = json.loads(path.read_text(encoding="utf-8"))
        changed["warnings"] = ["the replacement file"]
        replacement = tmp_path / "replacement.json"
        replacement.write_text(json.dumps(changed), encoding="utf-8")
        os.replace(replacement, path)

        assert post(live, body).status == 200
        assert len(calls) == 2  # a different sha256 is a different cache key
        assert post(live, body).status == 200
        assert len(calls) == 2  # and that new key is cached
    finally:
        live.stop()


# ---------------------------------------------------------------------------
# Origin rules on the POST
# ---------------------------------------------------------------------------


def test_cookie_without_origin_is_forbidden(server: LiveServer):
    reply = post_json(server, _demand("stored"), credentials=False, cookie=TEST_TOKEN)
    assert reply.status == 403
    assert reply.json()["error"]["code"] == "bad_origin"


def test_bearer_only_is_allowed(server: LiveServer):
    reply = post_json(server, _demand("stored"), credentials=False, bearer=TEST_TOKEN)
    assert reply.status == 200, reply.text


def test_cookie_with_matching_origin_is_allowed(server: LiveServer):
    reply = post_json(
        server,
        _demand("stored"),
        credentials=False,
        cookie=TEST_TOKEN,
        headers={"Origin": f"http://{server.host}"},
    )
    assert reply.status == 200, reply.text


def test_foreign_origin_is_forbidden(server: LiveServer):
    reply = post_json(
        server,
        _demand("stored"),
        credentials=False,
        cookie=TEST_TOKEN,
        headers={"Origin": "http://evil.example"},
    )
    assert reply.status == 403
    assert reply.json()["error"]["code"] == "bad_origin"


def test_null_origin_is_forbidden(server: LiveServer):
    reply = post_json(
        server,
        _demand("stored"),
        credentials=False,
        cookie=TEST_TOKEN,
        headers={"Origin": "null"},
    )
    assert reply.status == 403
    assert reply.json()["error"]["code"] == "bad_origin"


def test_cross_site_fetch_metadata_is_forbidden_with_a_valid_bearer(server: LiveServer):
    reply = post_json(
        server,
        _demand("stored"),
        credentials=False,
        bearer=TEST_TOKEN,
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert reply.status == 403
    assert reply.json()["error"]["code"] == "bad_origin"


def test_rank_documents_the_demand_model():
    """The route documents the same Demand model `fault-matrix rank` validates with."""
    from fault_matrix.server import api

    operation = api.build_app(None, TEST_TOKEN).openapi()["paths"]["/api/rank"]["post"]
    body_schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert body_schema["$ref"] == "#/components/schemas/Demand"
