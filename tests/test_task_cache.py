"""A cached run belongs to one task row: editing a test reruns only that test.

Before this, every trace in ``.fault-matrix/runs`` was reused whatever the test row
said, so editing the tests and rerunning started nothing.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from typer.testing import CliRunner

from fault_matrix.cli import app
from fault_matrix.config import load_config
from fault_matrix.results import Results, write_results
from fault_matrix.runner import (
    RunSpec,
    out_path,
    run_all,
    task_digest,
    task_path,
    write_trace_index,
)
from fault_matrix.schemas import Limits
from fault_matrix.server.evidence import load_index
from fault_matrix.space import split_scenarios

from server_helpers import handmade_results

HELPER = '''\
import json, os, sys, time
from pathlib import Path

mode, task_file, out_file, seen_file = sys.argv[1:5]
path = Path(task_file)
task = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
answer = "bad" if os.environ.get("FM_MODEL") == "two" else "ok"
held = path.open("r", encoding="utf-8") if mode == "hold" and path.is_file() else None
line = (json.dumps({"scenario": os.environ["FM_SCENARIO"], "task": task}, sort_keys=True) + "\\n").encode()
fd = os.open(seen_file, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
try:
    if os.name == "nt":
        import msvcrt
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                time.sleep(0.001)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX)
    os.write(fd, line)
finally:
    os.close(fd)
if held is not None:
    time.sleep(0.3)

if mode == "crash" or (task and "crash" in task["task"]["message"]):
    sys.exit(3)
if mode == "nofile":
    sys.exit(0)

doc = {"resourceSpans": [{"scopeSpans": [{"spans": [{
    "traceId": "t1", "spanId": "s1", "name": "run", "parentSpanId": None,
    "startTimeUnixNano": 1, "endTimeUnixNano": 2,
    "attributes": [
        {"key": "gen_ai.agent.name", "value": {"stringValue": "helper"}},
        {"key": "gen_ai.completion", "value": {"stringValue": answer}},
        {"key": "faultgate.scenario", "value": {"stringValue": os.environ["FM_SCENARIO"]}},
        {"key": "faultgate.cost_usd", "value": {"doubleValue": 0.01}},
    ]}]}]}]}
out_file = Path(out_file)
out_file.parent.mkdir(parents=True, exist_ok=True)
out_file.write_text(json.dumps(doc), encoding="utf-8")
'''


def _helper(tmp_path: Path) -> Path:
    path = tmp_path / "agent.py"
    path.write_text(HELPER, encoding="utf-8")
    return path


def _cmd(helper: Path, seen: Path, mode: str = "ok") -> list[str]:
    return [sys.executable, str(helper), mode, "{task}", "{out}", str(seen)]


def _row(scenario: str, message: str) -> dict:
    return {"id": scenario, "weight": 1.0, "task": {"message": message}}


def _spec(scenario: str, message: str | None = None) -> RunSpec:
    task = None if message is None else _row(scenario, message)
    return RunSpec("cfg", {}, scenario, 0, task=task)


def _starts(seen: Path) -> list[dict]:
    if not seen.is_file():
        return []
    return [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]


def _cached(results) -> dict[str, bool]:
    return {result.spec.scenario: result.cached for result in results}


def test_editing_one_task_reruns_only_that_task(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    one, two = _spec("t1", "one"), _spec("t2", "two")
    cmd = _cmd(helper, seen)

    first = run_all(cmd, [one, two], tmp_path, Limits(parallel=1), lambda _m: None)
    assert first.started == 2

    second = run_all(
        cmd,
        [_spec("t1", "one edited"), two],
        tmp_path,
        Limits(parallel=1),
        lambda _m: None,
    )
    assert second.started == 1
    assert _cached(second.results) == {"t1": False, "t2": True}
    assert _starts(seen)[-1]["task"]["task"]["message"] == "one edited"


def test_editing_every_task_starts_every_run_again(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    specs = [_spec(f"t{i}", f"question {i}") for i in range(3)]
    cmd = _cmd(helper, seen)

    assert run_all(cmd, specs, tmp_path, Limits(parallel=1), lambda _m: None).started == 3
    edited = [_spec(f"t{i}", f"edited question {i}") for i in range(3)]
    second = run_all(cmd, edited, tmp_path, Limits(parallel=1), lambda _m: None)
    assert second.started == 3
    assert all(result.cached is False for result in second.results)


def test_reverting_an_edit_never_serves_the_old_answer(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    original = _spec("t1", "one")
    cmd = _cmd(helper, seen)

    assert run_all(cmd, [original], tmp_path, Limits(parallel=1), lambda _m: None).started == 1
    assert (
        run_all(
            cmd, [_spec("t1", "one edited")], tmp_path, Limits(parallel=1), lambda _m: None
        ).started
        == 1
    )

    # Reverting finds the answer stored under the original digest, never the edit's.
    reverted = run_all(cmd, [original], tmp_path, Limits(parallel=1), lambda _m: None)
    assert reverted.started == 0
    assert reverted.results[0].cached is True
    assert _starts(seen)[-1]["task"]["task"]["message"] == "one edited"


def test_task_paths_carry_the_digest_and_a_legacy_run_never_serves_them(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    legacy, task = _spec("t1"), _spec("t1", "one")
    cmd = _cmd(helper, seen)
    digest = task_digest(task.task)

    assert digest not in str(out_path(tmp_path, legacy))
    out, row = out_path(tmp_path, task), task_path(tmp_path, task)
    assert digest in str(out)
    assert digest in str(out.with_suffix(".error.json"))
    assert digest in str(out.with_suffix(".stderr.txt"))
    assert digest in str(row)

    # A legacy matrix.json run leaves a valid trace at the old path; a row never reuses it.
    assert run_all(cmd, [legacy], tmp_path, Limits(parallel=1), lambda _m: None).started == 1
    assert run_all(cmd, [task], tmp_path, Limits(parallel=1), lambda _m: None).started == 1
    assert run_all(cmd, [task], tmp_path, Limits(parallel=1), lambda _m: None).started == 0


def test_a_scenario_named_like_a_task_folder_does_not_collide(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    cmd = _cmd(helper, seen)
    specs = [_spec("t1", "one"), _spec("t1.json", "two")]

    report = run_all(cmd, specs, tmp_path, Limits(parallel=1), lambda _m: None)

    assert all(result.error is None for result in report.results)
    first, second = (task_path(tmp_path, spec) for spec in specs)
    assert first.is_file() and second.is_file()
    assert first.parent == tmp_path / ".fault-matrix" / "tasks" / "t1"
    assert second.parent == tmp_path / ".fault-matrix" / "tasks" / "t1.json"


def test_a_cached_error_is_not_reused_for_an_edited_task(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    cmd = _cmd(helper, seen, "nofile")
    original = _spec("t1", "one")

    first = run_all(cmd, [original], tmp_path, Limits(parallel=1), lambda _m: None)
    assert first.results[0].error == "NO_TRACE"
    cached = run_all(cmd, [original], tmp_path, Limits(parallel=1), lambda _m: None)
    assert cached.started == 0
    assert cached.results[0].error == "NO_TRACE"
    assert cached.results[0].cached is True

    edited = run_all(
        cmd, [_spec("t1", "one edited")], tmp_path, Limits(parallel=1), lambda _m: None
    )
    assert edited.started == 1
    assert edited.results[0].error == "NO_TRACE"
    assert edited.results[0].cached is False

    # Reverting reads the original row's own cached error, not the edited row's.
    reverted = run_all(cmd, [original], tmp_path, Limits(parallel=1), lambda _m: None)
    assert reverted.started == 0
    assert reverted.results[0].cached is True
    assert reverted.results[0].error == "NO_TRACE"


def test_a_crash_mid_rerun_never_leaves_the_old_answer_bound_to_the_new_task(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    original = _spec("t1", "one")
    changed = _spec("t1", "two crash")
    cmd = _cmd(helper, seen)

    assert run_all(cmd, [original], tmp_path, Limits(parallel=1), lambda _m: None).started == 1

    # The task changed; the agent dies before writing its answer.
    died = run_all(cmd, [changed], tmp_path, Limits(parallel=1), lambda _m: None)
    assert died.started == 1
    assert died.results[0].error == "NON_ZERO_EXIT"
    assert died.results[0].cached is False

    # Reverting serves the original answer from its own path; the crash never touched it.
    reverted = run_all(cmd, [original], tmp_path, Limits(parallel=1), lambda _m: None)
    assert reverted.started == 0
    assert reverted.results[0].cached is True
    assert _starts(seen)[-1]["task"]["task"]["message"] == "two crash"


def test_runs_without_a_task_row_keep_todays_path_and_cache(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    legacy = _spec("t1")
    assert out_path(tmp_path, legacy) == (
        tmp_path / ".fault-matrix" / "runs" / "cfg" / "t1" / "0.json"
    )
    cmd = _cmd(helper, seen)

    assert run_all(cmd, [legacy], tmp_path, Limits(parallel=1), lambda _m: None).started == 1
    again = run_all(cmd, [legacy], tmp_path, Limits(parallel=1), lambda _m: None)
    assert again.started == 0
    assert again.results[0].cached is True
    assert not out_path(tmp_path, legacy).with_suffix(".task.json").exists()


def test_cli_is_cached_run_rejects_a_changed_task(tmp_path: Path):
    from fault_matrix.cli import _is_cached_run

    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    original = _spec("t1", "one")
    cmd = _cmd(helper, seen)
    report = run_all(cmd, [original], tmp_path, Limits(parallel=1), lambda _m: None)
    assert report.started == 1

    run = report.results[0].spec
    out = out_path(tmp_path, run)
    assert _is_cached_run(out) is True
    assert _is_cached_run(out_path(tmp_path, _spec("t1", "one edited"))) is False


def test_a_row_and_a_rowless_run_never_share_a_cache(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    cmd = _cmd(helper, seen)

    assert run_all(cmd, [_spec("t1", "one")], tmp_path, Limits(parallel=1), lambda _m: None).started == 1
    legacy = run_all(cmd, [_spec("t1")], tmp_path, Limits(parallel=1), lambda _m: None)
    assert legacy.started == 1
    assert legacy.results[0].cached is False

    assert run_all(cmd, [_spec("t1")], tmp_path, Limits(parallel=1), lambda _m: None).started == 0
    again = run_all(cmd, [_spec("t1", "one")], tmp_path, Limits(parallel=1), lambda _m: None)
    assert again.started == 0
    assert again.results[0].cached is True


def test_overlapping_invocations_share_one_write_once_task_file(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    cmd = _cmd(helper, seen, "hold")

    def invoke(_):
        return run_all(cmd, [_spec("t1", "one")], tmp_path, Limits(parallel=1), lambda _m: None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        reports = list(pool.map(invoke, range(2)))

    assert all(report.results[0].error is None for report in reports)
    task_file = task_path(tmp_path, _spec("t1", "one"))
    assert json.loads(task_file.read_text(encoding="utf-8"))["task"]["message"] == "one"
    assert not list(task_file.parent.glob("*.tmp"))


def test_parallel_twelve_keep_the_task_file_held_open(tmp_path: Path):
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    cmd = _cmd(helper, seen, "hold")
    specs = [RunSpec("cfg", {}, "t1", seed, task=_row("t1", "one")) for seed in range(12)]

    report = run_all(cmd, specs, tmp_path, Limits(parallel=12), lambda _m: None)

    assert report.started == 12
    assert len(_starts(seen)) == 12  # every helper started, and its line survived
    assert all(result.error is None for result in report.results)
    task_file = task_path(tmp_path, specs[0])
    assert json.loads(task_file.read_text(encoding="utf-8"))["task"]["message"] == "one"


PROMPTFOO_FAKE = '''\
import json, pathlib, sys, yaml

args = sys.argv[1:]
cfg = pathlib.Path(args[args.index("-c") + 1])
out = pathlib.Path(args[args.index("--output") + 1])
marker = cfg.parent / "invoked.txt"
marker.write_text((marker.read_text(encoding="utf-8") if marker.exists() else "") + "x", encoding="utf-8")
doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
rows = []
for test in doc["tests"]:
    for repeat in range(doc["evaluateOptions"]["repeat"]):
        rows.append({
            "vars": test["vars"],
            "repeat": repeat,
            "prompt": {"raw": "prompt"},
            "response": {"output": "ok", "tokenUsage": {"prompt": 1, "completion": 1}},
            "latencyMs": 5,
            "cost": 0.001,
        })
out.write_text("\\n".join(json.dumps(row) for row in rows), encoding="utf-8")
'''


def _promptfoo_project(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "fake_promptfoo.py").write_text(PROMPTFOO_FAKE, encoding="utf-8")
    (bin_dir / "promptfoo.cmd").write_text(
        f'@echo off\r\n"{sys.executable}" "%~dp0fake_promptfoo.py" %*\r\n', encoding="utf-8"
    )
    (tmp_path / "prompt.txt").write_text("Say {{message}}\n", encoding="utf-8")
    (tmp_path / "promptfooconfig.yaml").write_text(
        "providers:\n  - openai:gpt-4o\nprompts:\n  - prompt.txt\n", encoding="utf-8"
    )
    tests = [
        {"id": f"t{i:02d}", "task": {"message": f"question {i}"}} for i in range(10)
    ]
    doc = {
        "name": "promptfoo task cache",
        "agent": {
            "executor": "promptfoo",
            "config": "promptfooconfig.yaml",
            "map": {"model": "{provider}", "prompt": "{promptfile}"},
        },
        "try": {"model": {"alpha": {"provider": "openai:alpha", "promptfile": "prompt.txt"}}},
        "tests": tests,
        "needs": {"requests_per_month": 1000},
        "limits": {"parallel": 1},
    }
    path = tmp_path / "faultmatrix.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


def test_promptfoo_executor_reruns_an_edited_row(tmp_path: Path, monkeypatch):
    path = _promptfoo_project(tmp_path)
    monkeypatch.setenv(
        "PATH", str(tmp_path / "bin") + os.pathsep + os.environ["PATH"]
    )
    conf = load_config(path)
    race, _ = split_scenarios(conf.scenarios, conf.matrix.search.seed)
    runner = CliRunner()

    first = runner.invoke(app, ["run", str(path), "--stage", "smoke", "--yes"])
    assert first.exit_code == 0, f"{first.output}\n{first.exception}"
    marker = next((tmp_path / ".fault-matrix" / "exec").glob("*/*/invoked.txt"))
    assert len(marker.read_text(encoding="utf-8")) == 1
    first_traces = sorted((tmp_path / ".fault-matrix" / "runs").glob("*/*/*/0.json"))
    assert len(first_traces) == 1

    tests = yaml.safe_load(path.read_text(encoding="utf-8"))["tests"]
    _edit(path, tests, race[0], "edited promptfoo question")
    second = runner.invoke(app, ["run", str(path), "--stage", "smoke", "--yes"])
    assert second.exit_code == 0, f"{second.output}\n{second.exception}"
    assert sum(
        len(item.read_text(encoding="utf-8"))
        for item in (tmp_path / ".fault-matrix" / "exec").glob("*/*/invoked.txt")
    ) == 2
    traces = sorted((tmp_path / ".fault-matrix" / "runs").glob("*/*/*/0.json"))
    assert len(traces) == 2
    temps = (tmp_path / ".fault-matrix" / "exec").glob("*/*/promptfooconfig.yaml")
    assert any("edited promptfoo question" in item.read_text(encoding="utf-8") for item in temps)


# ------------------------------------------------------------------- CLI paths


def _project(tmp_path: Path, count: int = 10) -> tuple[Path, Path, list[dict]]:
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    tests = [{"id": f"t{i:02d}", "task": {"message": f"question {i}"}} for i in range(count)]
    doc = {
        "name": "task cache",
        "agent": {"command": [sys.executable, str(helper), "ok", "{task}", "{out}", str(seen)]},
        "try": {"model": {"one": {}}},
        "tests": tests,
        "needs": {"requests_per_month": 1000},
        "limits": {"parallel": 1},
    }
    path = tmp_path / "faultmatrix.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path, seen, tests


def _edit(path: Path, tests: list[dict], scenario: str, message: str) -> None:
    for row in tests:
        if row["id"] == scenario:
            row["task"] = {"message": message}
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc["tests"] = tests
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def _two_model_project(tmp_path: Path, count: int = 10) -> tuple[Path, Path, list[dict]]:
    """One model answers the golden answer, the incumbent does not: held-out confirmation runs."""
    helper, seen = _helper(tmp_path), tmp_path / "seen.jsonl"
    tests = [
        {"id": f"t{i:02d}", "task": {"message": f"question {i}"}, "expected": "ok"}
        for i in range(count)
    ]
    doc = {
        "name": "task cache confirmation",
        "agent": {"command": [sys.executable, str(helper), "ok", "{task}", "{out}", str(seen)]},
        "current": {"model": "two"},
        "try": {"model": {"one": {}, "two": {}}},
        "tests": tests,
        "needs": {"requests_per_month": 1000},
        "limits": {"parallel": 4},
    }
    path = tmp_path / "faultmatrix.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path, seen, tests


def test_held_out_confirmation_reruns_after_a_held_out_test_is_edited(tmp_path: Path):
    path, seen, tests = _two_model_project(tmp_path)
    conf = load_config(path)
    _, held_out = split_scenarios(conf.scenarios, conf.matrix.search.seed)
    runner = CliRunner()

    first = runner.invoke(app, ["run", str(path), "--yes"])
    assert first.exit_code in (0, 3), f"{first.output}\n{first.exception}"
    results = json.loads((tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8"))
    assert results["outcome"] == "RECOMMEND"
    assert results["confirmation"] is not None
    before = len(_starts(seen))

    edited = held_out[0]
    _edit(path, tests, edited, "edited held-out question")
    second = runner.invoke(app, ["run", str(path), "--yes"])
    assert second.exit_code in (0, 3), f"{second.output}\n{second.exception}"

    new = _starts(seen)[before:]
    assert len(new) == 6, (  # candidate and baseline, three held-out seeds
        before,
        [start["scenario"] for start in new],
        second.output[-800:],
    )
    assert {start["scenario"] for start in new} == {edited}
    assert all(start["task"]["task"]["message"] == "edited held-out question" for start in new)


def test_smoke_reruns_only_the_edited_test(tmp_path: Path):
    path, seen, tests = _project(tmp_path)
    conf = load_config(path)
    race, _ = split_scenarios(conf.scenarios, conf.matrix.search.seed)
    runner = CliRunner()

    first = runner.invoke(app, ["run", str(path), "--stage", "smoke", "--yes"])
    assert first.exit_code == 0, first.output
    assert len(_starts(seen)) == 1

    cached = runner.invoke(app, ["run", str(path), "--stage", "smoke", "--yes"])
    assert cached.exit_code == 0, cached.output
    assert len(_starts(seen)) == 1

    # An edit to a test smoke never runs (not race[0]) changes nothing.
    _edit(path, tests, race[1], "unused edit")
    untouched = runner.invoke(app, ["run", str(path), "--stage", "smoke", "--yes"])
    assert untouched.exit_code == 0, untouched.output
    assert len(_starts(seen)) == 1

    _edit(path, tests, race[0], "edited race question")
    edited = runner.invoke(app, ["run", str(path), "--stage", "smoke", "--yes"])
    assert edited.exit_code == 0, edited.output
    assert len(_starts(seen)) == 2
    assert _starts(seen)[-1]["scenario"] == race[0]
    assert _starts(seen)[-1]["task"]["task"]["message"] == "edited race question"


def test_run_writes_a_trace_index_for_every_record(tmp_path: Path):
    path, seen, _ = _project(tmp_path)
    runner = CliRunner()
    result = runner.invoke(app, ["run", str(path), "--yes"])
    assert result.exit_code in (0, 3), f"{result.output}\n{result.exception}"

    root = tmp_path / ".fault-matrix"
    results = json.loads((root / "results.json").read_text(encoding="utf-8"))
    index = json.loads((root / "trace-index.json").read_text(encoding="utf-8"))
    entries = {
        (entry["config"], entry["scenario"], entry["seed"]): entry
        for entry in index["records"]
    }
    assert len(entries) == len(results["records"])
    for record in results["records"]:
        entry = entries[(record["config_id"], record["scenario"], record["seed"])]
        assert (root / entry["trace"]).is_file()
        assert (root / entry["task"]).is_file()
        assert entry["task"].startswith("tasks/")


def test_trace_index_entries_do_not_include_a_phase_field(tmp_path: Path):
    path, _seen, _tests = _project(tmp_path)
    result = CliRunner().invoke(app, ["run", str(path), "--yes"])
    assert result.exit_code in (0, 3), f"{result.output}\n{result.exception}"

    root = tmp_path / ".fault-matrix"
    index = json.loads((root / "trace-index.json").read_text(encoding="utf-8"))
    assert index["records"]
    for entry in index["records"]:
        assert "phase" not in entry


def test_trace_index_records_the_results_hash_expected_and_task_reference(tmp_path: Path):
    path, _seen, _tests = _project(tmp_path, count=10)
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    for row in doc["tests"]:
        row["expected"] = "ok"
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

    result = CliRunner().invoke(app, ["run", str(path), "--yes"])
    assert result.exit_code in (0, 3), f"{result.output}\n{result.exception}"

    root = tmp_path / ".fault-matrix"
    index = json.loads((root / "trace-index.json").read_text(encoding="utf-8"))
    assert index["results_sha256"] == hashlib.sha256(
        (root / "results.json").read_bytes()
    ).hexdigest()
    entry = index["records"][0]
    assert entry["expected"] == "ok"
    assert entry["task"].startswith("tasks/")


def test_the_index_hash_comes_from_its_own_published_bytes(tmp_path: Path):
    results_path = tmp_path / ".fault-matrix" / "results.json"
    first = handmade_results()
    first_bytes = write_results(results_path, first)
    second = handmade_results()
    second["inputs"]["created_utc"] = "2026-11-30T00:00:00+00:00"
    second_bytes = write_results(results_path, second)

    # B publishes its index, then A publishes one for bytes that are no longer on disk.
    write_trace_index(
        results_path,
        Results.model_validate(second),
        "run",
        lambda _scenario: None,
        results_sha256=hashlib.sha256(second_bytes).hexdigest(),
    )
    write_trace_index(
        results_path,
        Results.model_validate(first),
        "run",
        lambda _scenario: None,
        results_sha256=hashlib.sha256(first_bytes).hexdigest(),
    )

    assert load_index(results_path) is None


def test_a_failed_trace_index_write_is_an_error_not_a_success(
    tmp_path: Path, monkeypatch
):
    from fault_matrix import runner as runner_module

    path, _seen, _tests = _project(tmp_path, count=10)
    real_replace = os.replace

    def failing_index_replace(src, dst):
        if Path(dst).name == "trace-index.json":
            raise PermissionError(13, "sharing violation")
        return real_replace(src, dst)

    monkeypatch.setattr(runner_module.os, "replace", failing_index_replace)

    result = CliRunner().invoke(app, ["run", str(path), "--yes"])

    assert result.exit_code == 2, f"{result.output}\n{result.exception}"
    assert "trace-index.json" in result.output
    root = tmp_path / ".fault-matrix"
    assert (root / "results.json").is_file()


def test_full_search_reruns_only_the_edited_test(tmp_path: Path):
    path, seen, tests = _project(tmp_path)
    conf = load_config(path)
    race, _ = split_scenarios(conf.scenarios, conf.matrix.search.seed)
    edited_scenario = race[1]
    runner = CliRunner()

    first = runner.invoke(app, ["run", str(path), "--yes"])
    assert first.exit_code in (0, 3), f"{first.output}\n{first.exception}"
    before = len(_starts(seen))
    assert before > 0

    _edit(path, tests, edited_scenario, "edited race question")
    second = runner.invoke(app, ["run", str(path), "--yes"])
    assert second.exit_code in (0, 3), f"{second.output}\n{second.exception}"

    new = _starts(seen)[before:]
    assert len(new) == 2  # the edited scenario's two race seeds
    assert {start["scenario"] for start in new} == {edited_scenario}
    assert all(
        start["task"]["task"]["message"] == "edited race question" for start in new
    )

    # The reported defect: edit every test, and every run starts again.
    after_second = len(_starts(seen))
    for row in tests:
        _edit(path, tests, row["id"], f"everything changed {row['id']}")
    third = runner.invoke(app, ["run", str(path), "--yes"])
    assert third.exit_code in (0, 3), f"{third.output}\n{third.exception}"
    assert len(_starts(seen)) - after_second == before
