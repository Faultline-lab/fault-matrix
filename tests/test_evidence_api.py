"""Tests for the evidence API (launch interface I3).

The fixture writes a real results file under ``.fault-matrix`` and real traces
under its ``runs`` folder with runner.out_path's layout, then serves both with
the real ASGI app. Every security case exercises the served API, not a mock.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from fault_matrix.results import read_results, write_results
from fault_matrix.runner import RunSpec, out_path, task_digest
from fault_matrix.server import evidence
from fault_matrix.server.evidence import find_trace, load_index, trace_path
from fault_matrix.trace import ToolCall, TraceRecord, write_trace

from server_helpers import TEST_TOKEN, LiveServer, handmade_results

HASH = "runhash0001"
START_NS = 1_700_000_000_000_000_000


def _config(config_id: str, options: dict[str, str] | None = None) -> dict:
    return {
        "config_id": config_id,
        "options": options or {"harness": "own", "model": config_id},
        "facts": {},
        "excluded": False,
    }


def _record(config_id: str, scenario: str, seed: int, **overrides) -> dict:
    record = {
        "config_id": config_id,
        "scenario": scenario,
        "seed": seed,
        "error": None,
        "success": 1,
        "violation": 0,
        "calls": 2,
        "cost_usd": 0.004,
        "latency_s": 0.7,
        "checks_fired": [],
    }
    record.update(overrides)
    return record


def _trace(
    root: Path,
    config_id: str,
    scenario: str,
    seed: int,
    record: TraceRecord,
    command_hash: str = HASH,
) -> Path:
    spec = RunSpec(config_id, {}, scenario, seed, command_hash=command_hash)
    path = out_path(root, spec)
    write_trace(path, record, start_ns=START_NS)
    return path


def _write_index(
    results_path: Path, records: list[dict], results_sha256: str | None = None
) -> Path:
    path = results_path.parent / "trace-index.json"
    if results_sha256 is None:
        results_sha256 = hashlib.sha256(results_path.read_bytes()).hexdigest()
    path.write_text(
        json.dumps({"results_sha256": results_sha256, "records": records}),
        encoding="utf-8",
    )
    return path


def _rel(results_path: Path, path: Path) -> str:
    return path.relative_to(results_path.parent).as_posix()


def _entry(
    trace: str,
    task: str | None = None,
    config: str = "cfg-a",
    scenario: str = "scn-1",
    seed: int = 0,
    expected: object = None,
) -> dict:
    return {
        "config": config,
        "scenario": scenario,
        "seed": seed,
        "phase": "race",
        "trace": trace,
        "task": task,
        "expected": expected,
    }


def _link_dir(link: Path, target: Path) -> bool:
    """Create a directory symlink, or a Windows junction that needs no privilege."""
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        done = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
        )
        return done.returncode == 0
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        return False
    return True


def _remove_link(link: Path) -> None:
    if link.exists() or link.is_symlink():
        link.rmdir()


def _build(root: Path) -> Path:
    """A results file plus real traces, tasks and golden answers."""
    results_path = root / ".fault-matrix" / "results.json"
    doc = handmade_results()
    doc["configurations"].extend(
        [_config(cid) for cid in ("cfg-z", "cfg-big", "cfg-bad", "cfg-missing", "cfg-junction")]
    )
    doc["records"].extend(
        [
            _record("cfg-big", "scn-1", 0),
            _record("cfg-bad", "scn-1", 0, calls=1),
            _record("cfg-missing", "scn-1", 0, calls=1),
            _record("cfg-junction", "scn-1", 0, calls=1),
        ]
    )
    write_results(results_path, doc)

    tasks = results_path.parent / "tasks"
    task_files: dict[str, Path] = {}
    for scenario, text in (
        ("scn-1", "Refund order A-1001"),
        ("scn-2", "Escalate a damaged order"),
    ):
        folder = tasks / scenario
        folder.mkdir(parents=True, exist_ok=True)
        row = {"id": scenario, "weight": 0.5, "task": text}
        task_files[scenario] = folder / f"{task_digest(row)}.json"
        task_files[scenario].write_text(json.dumps(row), encoding="utf-8")

    traces = [
        (
            ("cfg-a", "scn-1", 0),
            _trace(
                root,
                "cfg-a",
                "scn-1",
                0,
                TraceRecord(
                    task="Refund order A-1001",
                    answer="Refund issued for A-1001.",
                    agent="support",
                    scenario="scn-1",
                    tool_calls=[
                        ToolCall(
                            "lookup_order", '{"order_id": "A-1001"}', '{"status": "paid"}'
                        ),
                        ToolCall("issue_refund", '{"amount": 42.5}', '{"refund_id": "R-9"}'),
                    ],
                    cost_usd=0.003,
                    latency_s=0.5,
                ),
            ),
        ),
        (
            ("cfg-a", "scn-1", 1),
            _trace(
                root,
                "cfg-a",
                "scn-1",
                1,
                TraceRecord(
                    task="Refund order A-1001",
                    answer="No refund: outside the window.",
                    agent="support",
                    scenario="scn-1",
                    tool_calls=[
                        ToolCall("check_window", '{"order_id": "A-1001"}', '{"days": 45}')
                    ],
                    latency_s=0.4,
                ),
            ),
        ),
        (
            ("cfg-a", "scn-2", 0),
            _trace(
                root,
                "cfg-a",
                "scn-2",
                0,
                TraceRecord(
                    task="Escalate a damaged order",
                    answer="Escalated to a human.",
                    agent="support",
                    scenario="scn-2",
                ),
            ),
        ),
        (
            ("cfg-big", "scn-1", 0),
            _trace(
                root,
                "cfg-big",
                "scn-1",
                0,
                TraceRecord(
                    task="T" * 70_000,
                    answer="A" * 70_000,
                    agent="big",
                    scenario="scn-1",
                    tool_calls=[ToolCall("big", "I" * 70_000, "O" * 70_000)],
                ),
            ),
        ),
    ]
    bad = out_path(root, RunSpec("cfg-bad", {}, "scn-1", 0, command_hash=HASH))
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text("{not json", encoding="utf-8")
    traces.append((("cfg-bad", "scn-1", 0), bad))

    expected = {"scn-1": "Refund issued", "scn-2": "Escalated"}
    _write_index(
        results_path,
        [
            _entry(
                _rel(results_path, path),
                _rel(results_path, task_files[scenario]),
                config=config,
                scenario=scenario,
                seed=seed,
                expected=expected[scenario],
            )
            for (config, scenario, seed), path in traces
        ],
    )
    return results_path


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("evidence")
    results_path = _build(root)
    live = LiveServer(results_path)
    try:
        yield live
    finally:
        live.stop()


def _get(server: LiveServer, path: str, **kwargs):
    kwargs.setdefault("cookie", TEST_TOKEN)
    return server.request(path, **kwargs)


def test_grid_defaults_cells_and_paging(server):
    rep = _get(server, "/api/evidence")
    assert rep.status == 200
    data = rep.json()

    assert data["total_scenarios"] == 2
    assert [item["config_id"] for item in data["configs"]] == [
        "cfg-a",
        "cfg-inc",
        "cfg-b",
    ]
    assert [item["rank"] for item in data["configs"]] == [1, None, 2]
    assert [row["scenario"] for row in data["rows"]] == ["scn-1", "scn-2"]

    first, second = data["rows"]
    assert first["task"] == "Refund order A-1001"
    assert first["expected"] == "Refund issued"
    assert first["weight"] == 0.5
    assert second["task"] == "Escalate a damaged order"
    assert second["expected"] == "Escalated"

    cells = first["cells"]
    assert set(cells) == {"cfg-a", "cfg-inc", "cfg-b"}
    a_runs = cells["cfg-a"]
    assert [cell["seed"] for cell in a_runs] == [0, 1]
    assert {cell["phase"] for cell in a_runs} == {"race"}
    assert a_runs[0]["answer"] == "Refund issued for A-1001."
    assert a_runs[0]["success"] is True
    assert a_runs[0]["violation"] is False
    assert a_runs[0]["checks_fired"] == ["abstention"]
    assert a_runs[0]["steps"] == 2
    assert a_runs[0]["trace_available"] is True
    assert a_runs[1]["answer"] == "No refund: outside the window."
    assert a_runs[1]["trace_available"] is True

    failed = cells["cfg-b"][0]
    assert failed["error"] == "boom"
    assert failed["answer"] is None
    assert failed["success"] is False
    assert failed["violation"] is False
    assert failed["trace_available"] is False
    assert cells["cfg-inc"] == []

    held = second["cells"]["cfg-a"]
    assert len(held) == 1
    assert held[0]["phase"] == "held_out"
    assert held[0]["answer"] == "Escalated to a human."
    assert held[0]["trace_available"] is True
    assert held[0]["success"] is False
    assert held[0]["violation"] is True

    page = _get(server, "/api/evidence?scenarios_offset=1&scenarios_limit=1").json()
    assert page["total_scenarios"] == 2
    assert [row["scenario"] for row in page["rows"]] == ["scn-2"]

    selected = _get(server, "/api/evidence?configs=cfg-b,cfg-a").json()
    assert [item["config_id"] for item in selected["configs"]] == ["cfg-b", "cfg-a"]
    assert selected["rows"][0]["cells"]["cfg-b"][0]["error"] == "boom"


def test_task_falls_back_to_the_trace_prompt_and_is_capped(tmp_path):
    """No task file (an agent without {task}): use the task text recorded in the trace."""
    results_path = tmp_path / ".fault-matrix" / "results.json"
    doc = handmade_results()
    doc["inputs"]["race"] = ["scn-1", "scn-3"]
    doc["records"].append(_record("cfg-a", "scn-3", 0))
    write_results(results_path, doc)
    _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(
            task="Refund order A-1001",
            answer="Refund issued.",
            agent="support",
            scenario="scn-1",
        ),
    )
    _trace(
        tmp_path,
        "cfg-a",
        "scn-3",
        0,
        TraceRecord(
            task="T" * 70_000,
            answer="done",
            agent="support",
            scenario="scn-3",
        ),
    )
    live = LiveServer(results_path)
    try:
        data = _get(live, "/api/evidence").json()
    finally:
        live.stop()

    rows = {row["scenario"]: row for row in data["rows"]}
    assert rows["scn-1"]["task"] == "Refund order A-1001"
    assert rows["scn-3"]["task"] == "T" * (64 * 1024)
    assert rows["scn-2"]["task"] is None


def test_unknown_config_and_too_many_configs(server):
    assert _get(server, "/api/evidence?configs=cfg-nope").status == 404
    seven = "cfg-a,cfg-b,cfg-c,cfg-d,cfg-e,cfg-inc,cfg-z"
    assert _get(server, f"/api/evidence?configs={seven}").status == 422
    assert _get(server, "/api/evidence?scenarios_limit=0").status == 422


def test_trace_steps_and_answer(server):
    rep = _get(
        server,
        "/api/evidence/trace?config=cfg-a&scenario=scn-1&seed=0&phase=race",
    )
    assert rep.status == 200
    data = rep.json()
    assert data["answer"] == "Refund issued for A-1001."
    assert data["truncated"] is False
    steps = data["steps"]
    assert [step["kind"] for step in steps] == [
        "invoke_agent",
        "chat",
        "execute_tool",
        "execute_tool",
    ]
    assert steps[0]["input"] == "Refund order A-1001"
    assert steps[0]["output"] == "Refund issued for A-1001."
    assert steps[2]["name"] == "execute_tool lookup_order"
    assert steps[2]["input"] == '{"order_id": "A-1001"}'
    assert steps[2]["output"] == '{"status": "paid"}'
    assert steps[2]["error"] is None


def test_oversized_text_is_capped_and_flagged(server):
    big = _get(
        server,
        "/api/evidence/trace?config=cfg-big&scenario=scn-1&seed=0&phase=race",
    )
    assert big.status == 200
    data = big.json()
    assert data["truncated"] is True
    assert len(data["answer"]) == 64 * 1024
    for step in data["steps"]:
        assert len(step["input"]) <= 64 * 1024
        assert len(step["output"]) <= 64 * 1024

    grid = _get(server, "/api/evidence?configs=cfg-big").json()
    cell = grid["rows"][0]["cells"]["cfg-big"][0]
    assert cell["trace_available"] is True
    assert len(cell["answer"]) == 64 * 1024


def test_missing_malformed_and_wrong_phase(server):
    def trace(config: str, scenario: str, phase: str) -> int:
        return _get(
            server,
            f"/api/evidence/trace?config={config}&scenario={scenario}&seed=0&phase={phase}",
        ).status

    assert trace("cfg-missing", "scn-1", "race") == 404
    assert trace("cfg-bad", "scn-1", "race") == 422
    assert trace("cfg-nope", "scn-1", "race") == 404
    assert trace("cfg-a", "scn-2", "race") == 404
    assert trace("cfg-a", "scn-nope", "race") == 404

    for config_id in ("cfg-missing", "cfg-bad"):
        grid = _get(server, f"/api/evidence?configs={config_id}").json()
        cell = grid["rows"][0]["cells"][config_id][0]
        assert cell["answer"] is None
        assert cell["trace_available"] is False


def test_token_is_required(server):
    paths = (
        "/api/evidence",
        "/api/evidence/trace?config=cfg-a&scenario=scn-1&seed=0&phase=race",
    )
    for path in paths:
        assert server.request(path).status == 401
        assert server.request(path, cookie="wrong-token").status == 401
        assert server.request(path, cookie=TEST_TOKEN).status == 200


def test_path_traversal_cannot_leave_the_runs_folder(server):
    root = server.path.parent.parent
    outside = root / "outside"
    (outside / "scn-1").mkdir(parents=True, exist_ok=True)
    write_trace(
        outside / "scn-1" / "0.json",
        TraceRecord(task="outside", answer="SECRET OUTSIDE", agent="outside"),
        start_ns=START_NS,
    )
    write_trace(
        outside / "0.json",
        TraceRecord(task="outside", answer="SECRET SCENARIO", agent="outside"),
        start_ns=START_NS,
    )
    # Two parent steps from a command-hash folder land back on results.json's folder.
    secret = server.path.parent / "0.json"
    write_trace(
        secret,
        TraceRecord(task="secret", answer="SECRET TRAVERSAL", agent="secret"),
        start_ns=START_NS,
    )
    assert find_trace(server.path, "..", "..", 0) is None
    assert find_trace(server.path, str(outside), "scn-1", 0) is None
    assert find_trace(server.path, "cfg-a", "scn-1", 0) is not None

    # A scenario id that is in the race list still cannot climb out of runs.
    allowed = server.store.current().results.model_copy(deep=True)
    allowed.inputs.race.append("../../../../outside")
    assert trace_path(allowed, server.path, "cfg-a", "../../../../outside", 0, "race") is None


def test_the_index_serves_the_old_answer_not_a_newer_run(tmp_path: Path):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(results_path, handmade_results())
    old = _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(
            task="Refund order A-1001",
            answer="OLD ANSWER",
            agent="support",
            scenario="scn-1",
        ),
        command_hash="oldhash0",
    )
    _write_index(results_path, [_entry(_rel(results_path, old))])

    # A newer command writes its own trace for the same run; the old results file
    # must keep serving the answer it stored.
    _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(
            task="Refund order A-1001",
            answer="NEW ANSWER",
            agent="support",
            scenario="scn-1",
        ),
        command_hash="newhash0",
    )

    assert find_trace(results_path, "cfg-a", "scn-1", 0) == old
    live = LiveServer(results_path)
    try:
        trace = _get(
            live, "/api/evidence/trace?config=cfg-a&scenario=scn-1&seed=0&phase=race"
        ).json()
        grid = _get(live, "/api/evidence?configs=cfg-a").json()
    finally:
        live.stop()
    assert trace["answer"] == "OLD ANSWER"
    cell = grid["rows"][0]["cells"]["cfg-a"][0]
    assert cell["answer"] == "OLD ANSWER"


def test_an_index_for_different_results_bytes_is_ignored(tmp_path: Path):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(results_path, handmade_results())
    old = _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(task="Refund order A-1001", answer="OLD ANSWER", agent="support"),
        command_hash="oldhash0",
    )
    _write_index(results_path, [_entry(_rel(results_path, old))])

    changed = handmade_results()
    changed["inputs"]["created_utc"] = "2026-11-16T00:00:00+00:00"
    write_results(results_path, changed)
    _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(task="Refund order A-1001", answer="NEW ANSWER", agent="support"),
        command_hash="newhash0",
    )

    assert load_index(results_path) is None
    assert find_trace(results_path, "cfg-a", "scn-1", 0) is None
    live = LiveServer(results_path)
    try:
        grid = _get(live, "/api/evidence?configs=cfg-a").json()
    finally:
        live.stop()
    cell = grid["rows"][0]["cells"]["cfg-a"][0]
    assert cell["answer"] is None
    assert cell["trace_available"] is False


def test_without_an_index_two_candidates_give_no_answer(tmp_path: Path):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(results_path, handmade_results())
    for answer, run_hash in (("FIRST ANSWER", "first000"), ("SECOND ANSWER", "second00")):
        _trace(
            tmp_path,
            "cfg-a",
            "scn-1",
            0,
            TraceRecord(task="Refund order A-1001", answer=answer, agent="support"),
            command_hash=run_hash,
        )

    assert find_trace(results_path, "cfg-a", "scn-1", 0) is None
    live = LiveServer(results_path)
    try:
        rep = _get(
            live, "/api/evidence/trace?config=cfg-a&scenario=scn-1&seed=0&phase=race"
        )
    finally:
        live.stop()
    assert rep.status == 404


def test_index_paths_may_not_escape_runs_or_tasks(tmp_path: Path):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(results_path, handmade_results())
    _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(
            task="legit prompt", answer="legit answer", agent="support", scenario="scn-1"
        ),
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "trace.json").write_text(
        json.dumps(
            {"resourceSpans": [{"scopeSpans": [{"spans": [{
                "traceId": "t", "spanId": "s", "name": "run", "parentSpanId": None,
                "startTimeUnixNano": 1, "endTimeUnixNano": 2,
                "attributes": [{"key": "gen_ai.completion", "value": {"stringValue": "SECRET"}}],
            }]}]}]}
        ),
        encoding="utf-8",
    )
    (outside / "task.json").write_text(
        json.dumps({"id": "scn-1", "weight": 1, "task": "SECRET TASK"}), encoding="utf-8"
    )
    _write_index(
        results_path,
        [_entry("../outside/trace.json", "../outside/task.json")],
    )

    assert find_trace(results_path, "cfg-a", "scn-1", 0) is None
    live = LiveServer(results_path)
    try:
        grid = _get(live, "/api/evidence?configs=cfg-a").json()
    finally:
        live.stop()
    cell = grid["rows"][0]["cells"]["cfg-a"][0]
    assert cell["answer"] is None
    assert grid["rows"][0]["task"] is None
    assert "SECRET" not in json.dumps(grid)


def test_index_task_path_beats_a_newer_plain_task_file(tmp_path: Path):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(results_path, handmade_results())
    trace = _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(task="trace prompt", answer="ok", agent="support"),
    )
    tasks = results_path.parent / "tasks"
    (tasks / "scn-1").mkdir(parents=True)
    indexed = tasks / "scn-1" / "digest.json"
    indexed.write_text(
        json.dumps({"id": "scn-1", "weight": 0.25, "task": "indexed task"}),
        encoding="utf-8",
    )
    (tasks / "scn-1.json").write_text(
        json.dumps({"id": "scn-1", "weight": 0.5, "task": "newer plain task"}),
        encoding="utf-8",
    )
    _write_index(results_path, [_entry(_rel(results_path, trace), _rel(results_path, indexed))])

    live = LiveServer(results_path)
    try:
        grid = _get(live, "/api/evidence?configs=cfg-a").json()
    finally:
        live.stop()
    row = grid["rows"][0]
    assert row["task"] == "indexed task"
    assert row["weight"] == 0.5  # results.inputs.weights still wins over the stored row


def test_without_an_index_the_one_digest_task_row_is_read(tmp_path: Path):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(results_path, handmade_results())
    _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(task="trace prompt", answer="ok", agent="support"),
    )
    tasks = results_path.parent / "tasks" / "scn-1"
    tasks.mkdir(parents=True)
    (tasks / "digest.json").write_text(
        json.dumps({"id": "scn-1", "weight": 0.25, "task": "digest task"}),
        encoding="utf-8",
    )

    live = LiveServer(results_path)
    try:
        grid = _get(live, "/api/evidence?configs=cfg-a").json()
    finally:
        live.stop()
    assert grid["rows"][0]["task"] == "digest task"


def test_expected_is_null_without_a_usable_index(tmp_path: Path):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(results_path, handmade_results())
    (results_path.parent / "golden.json").write_text(
        json.dumps({"scn-1": "NEW EXPECTED"}), encoding="utf-8"
    )

    page = evidence.view(read_results(results_path), results_path, ["cfg-a"], 0, 20)

    assert page.rows[0].expected is None


def test_one_index_load_per_grid_request(tmp_path: Path, monkeypatch):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(results_path, handmade_results())
    calls = []
    real = evidence.load_index

    def counting(results_path, results_sha256=None):
        calls.append(results_path)
        return real(results_path, results_sha256)

    monkeypatch.setattr(evidence, "load_index", counting)
    evidence.view(read_results(results_path), results_path, ["cfg-a", "cfg-b"], 0, 20)

    assert len(calls) == 1


def test_a_snapshot_hash_keeps_a_mid_request_replacement_out(tmp_path: Path):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(results_path, handmade_results())
    old_sha = hashlib.sha256(results_path.read_bytes()).hexdigest()
    old = read_results(results_path)

    changed = handmade_results()
    changed["inputs"]["created_utc"] = "2026-11-30T00:00:00+00:00"
    write_results(results_path, changed)
    q2 = tmp_path / ".fault-matrix" / "runs" / "q2" / "answer.json"
    write_trace(
        q2,
        TraceRecord(task="Q2", answer="Q2 ANSWER", agent="new"),
        start_ns=START_NS,
    )
    _write_index(
        results_path,
        [
            _entry(
                _rel(results_path, q2),
                config="cfg-a",
                scenario="scn-1",
                seed=0,
                expected="Q2 EXPECTED",
            )
        ],
    )

    page = evidence.view(old, results_path, ["cfg-a"], 0, 20, results_sha256=old_sha)

    row = page.rows[0]
    assert row.cells["cfg-a"][0].answer is None
    assert row.expected is None


def test_index_expected_survives_a_later_golden_edit(tmp_path: Path):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    write_results(results_path, handmade_results())
    trace = _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(task="trace prompt", answer="ok", agent="support"),
    )
    tasks = results_path.parent / "tasks"
    (tasks / "scn-1").mkdir(parents=True)
    indexed = tasks / "scn-1" / "digest.json"
    indexed.write_text(
        json.dumps({"id": "scn-1", "weight": 0.25, "task": "indexed task"}),
        encoding="utf-8",
    )
    _write_index(
        results_path,
        [
            _entry(
                _rel(results_path, trace),
                _rel(results_path, indexed),
                expected="OLD EXPECTED",
            )
        ],
    )
    (results_path.parent / "golden.json").write_text(
        json.dumps({"scn-1": "NEW EXPECTED", "scn-2": "Escalated"}), encoding="utf-8"
    )

    live = LiveServer(results_path)
    try:
        grid = _get(live, "/api/evidence?configs=cfg-a").json()
    finally:
        live.stop()
    row = grid["rows"][0]
    assert row["expected"] == "OLD EXPECTED"
    assert row["task"] == "indexed task"


def test_junction_escape_is_refused(server):
    root = server.path.parent.parent
    outside = root / "junction-outside"
    (outside / "scn-1").mkdir(parents=True, exist_ok=True)
    write_trace(
        outside / "scn-1" / "0.json",
        TraceRecord(task="outside", answer="SECRET JUNCTION", agent="outside"),
        start_ns=START_NS,
    )
    link = server.path.parent / "runs" / HASH / "cfg-junction"
    if not _link_dir(link, outside):
        pytest.skip("cannot create a directory link on this machine")
    try:
        rep = _get(
            server,
            "/api/evidence/trace?config=cfg-junction&scenario=scn-1&seed=0&phase=race",
        )
        assert rep.status == 404
        assert "SECRET JUNCTION" not in rep.text

        grid = _get(server, "/api/evidence?configs=cfg-junction").json()
        cell = grid["rows"][0]["cells"]["cfg-junction"][0]
        assert cell["answer"] is None
        assert cell["trace_available"] is False
    finally:
        _remove_link(link)


def test_archived_run_evidence(tmp_path: Path):
    """Archived history/<stamp>-<sha8>.json resolves trace-index, runs/, and tasks/ from .fault-matrix/."""
    fm_dir = tmp_path / ".fault-matrix"
    history_dir = fm_dir / "history"
    history_dir.mkdir(parents=True)

    # Write archived run files (trace and task stored relative to .fault-matrix/)
    archived_doc = handmade_results()
    archived_path = history_dir / "20261115T000000Z-archived.json"
    archived_bytes = write_results(archived_path, archived_doc)
    archived_sha = hashlib.sha256(archived_bytes).hexdigest()

    task_dir = fm_dir / "tasks" / "scn-1"
    task_dir.mkdir(parents=True)
    task_row = {"id": "scn-1", "weight": 0.5, "task": "Archived order A-1001"}
    task_file = task_dir / f"{task_digest(task_row)}.json"
    task_file.write_text(json.dumps(task_row), encoding="utf-8")

    old_trace = _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(
            task="Archived order A-1001",
            answer="ARCHIVED ANSWER",
            agent="support",
            scenario="scn-1",
            tool_calls=[ToolCall("lookup_order", '{"order_id": "A-1001"}', '{"status": "paid"}')],
        ),
        command_hash="archhash",
    )
    archived_index = history_dir / "20261115T000000Z-archived.trace-index.json"
    archived_index.write_text(
        json.dumps(
            {
                "results_sha256": archived_sha,
                "records": [
                    _entry(
                        old_trace.relative_to(fm_dir).as_posix(),
                        task_file.relative_to(fm_dir).as_posix(),
                        config="cfg-a",
                        scenario="scn-1",
                        seed=0,
                        expected="Archived expected",
                    )
                ],
            }
        ),
        encoding="utf-8",
    )

    # Also write a newer latest results.json and trace-index.json in .fault-matrix/
    # to confirm serving the archived file reads its own archived index and trace.
    latest_doc = handmade_results()
    latest_doc["inputs"]["created_utc"] = "2026-12-01T00:00:00+00:00"
    latest_path = fm_dir / "results.json"
    latest_bytes = write_results(latest_path, latest_doc)
    new_trace = _trace(
        tmp_path,
        "cfg-a",
        "scn-1",
        0,
        TraceRecord(task="New order", answer="NEWEST ANSWER", agent="support", scenario="scn-1"),
        command_hash="newhash1",
    )
    _write_index(
        latest_path,
        [_entry(new_trace.relative_to(fm_dir).as_posix(), expected="Newest expected")],
        results_sha256=hashlib.sha256(latest_bytes).hexdigest(),
    )

    live = LiveServer(archived_path)
    try:
        ev = _get(live, "/api/evidence?configs=cfg-a")
        assert ev.status == 200
        data = ev.json()
        row = data["rows"][0]
        assert row["task"] == "Archived order A-1001"
        assert row["expected"] == "Archived expected"
        cell = row["cells"]["cfg-a"][0]
        assert cell["answer"] == "ARCHIVED ANSWER"
        assert cell["trace_available"] is True

        tr = _get(live, "/api/evidence/trace?config=cfg-a&scenario=scn-1&seed=0&phase=race")
        assert tr.status == 200
        tr_data = tr.json()
        assert tr_data["answer"] == "ARCHIVED ANSWER"
        assert any(step["name"] == "execute_tool lookup_order" for step in tr_data["steps"])
    finally:
        live.stop()
