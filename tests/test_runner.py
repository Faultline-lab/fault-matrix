import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from fault_matrix import runner as runner_module
from fault_matrix.runner import (
    RunSpec,
    build_argv,
    check_paths,
    out_path,
    run_all,
    run_one,
)
from fault_matrix.schemas import InputError, Limits

HELPER = '''\
import json, os, subprocess, sys, time, uuid
from pathlib import Path

mode = sys.argv[1]
out = Path(os.environ["FM_OUT"])
side = os.environ.get("FM_SIDE")
if side:
    Path(side).write_text(json.dumps({"argv": sys.argv, "env": {k: v for k, v in os.environ.items() if k.startswith("FM_")}}), encoding="utf-8")
counter = os.environ.get("FM_COUNTER")
if counter:
    counter_dir = Path(counter)
    counter_dir.mkdir(parents=True, exist_ok=True)
    marker = counter_dir / f"{os.getpid()}-{time.perf_counter_ns()}-{uuid.uuid4().hex}"
    with open(marker, "x", encoding="utf-8"):
        pass

def write_trace(cost=0.01):
    attrs = [{"key": "gen_ai.agent.name", "value": {"stringValue": "helper"}}]
    if cost is not None:
        attrs.append({"key": "faultgate.cost_usd", "value": {"doubleValue": cost}})
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [{
        "traceId": "t1", "spanId": "s1", "name": "run", "parentSpanId": None,
        "startTimeUnixNano": 1, "endTimeUnixNano": 2, "attributes": attrs}]}]}]}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc), encoding="utf-8")

if mode == "ok":
    write_trace()
elif mode == "nofile":
    pass
elif mode == "empty":
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"")
elif mode == "truncated":
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('{"resourceSpans": [', encoding="utf-8")
elif mode == "emptyobj":
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("{}", encoding="utf-8")
elif mode == "exit3":
    sys.exit(3)
elif mode == "trace_then_exit":
    write_trace()
    sys.exit(1)
elif mode == "trace_then_sleep":
    write_trace()
    time.sleep(60)
elif mode == "stderr":
    sys.stderr.buffer.write(b"A" * 3000 + b"B" * 2000)
    sys.stderr.flush()
    sys.exit(1)
elif mode == "nocost":
    write_trace(None)
elif mode == "maybe":
    if os.environ.get("FM_FAIL") == "1":
        sys.exit(1)
    write_trace()
elif mode == "maybe_timeout":
    if os.environ.get("FM_FAIL") == "1":
        time.sleep(60)
    write_trace()
elif mode == "maybe_nofile":
    if os.environ.get("FM_FAIL") != "1":
        write_trace(float(os.environ.get("FM_COST", "0.01")))
elif mode == "cost":
    raw = os.environ["FM_COST"]
    write_trace(None if raw == "none" else float(raw))
elif mode == "orphan":
    grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path(os.environ["FM_PIDFILE"]).write_text(
        json.dumps({"grandchild": grandchild.pid}), encoding="utf-8")
elif mode == "leftover":
    grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path(os.environ["FM_PIDFILE"]).write_text(
        json.dumps({"grandchild": grandchild.pid}), encoding="utf-8")
    write_trace()
elif mode == "dead_middle":
    inner = (
        "import os, subprocess, sys\\n"
        "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\\n"
        "open(os.environ['FM_GRANDPIDFILE'], 'w', encoding='utf-8').write(str(g.pid))\\n"
    )
    child = subprocess.Popen([sys.executable, "-c", inner])
    Path(os.environ["FM_PIDFILE"]).write_text(
        json.dumps({"helper": os.getpid(), "child": child.pid}), encoding="utf-8")
    time.sleep(60)
elif mode == "orphan_grandchild":
    # The grandchild drops FM_*: the psutil fallback finds orphans through FM_OUT, so this is
    # what a job alone can catch. The child dies at once, breaking the ppid chain too.
    inner = (
        "import os, subprocess, sys\\n"
        "env = {k: v for k, v in os.environ.items() if not k.startswith('FM_')}\\n"
        "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], env=env)\\n"
        "open(os.environ['FM_GRANDPIDFILE'], 'w', encoding='utf-8').write(str(g.pid))\\n"
    )
    child = subprocess.Popen([sys.executable, "-c", inner])
    Path(os.environ["FM_PIDFILE"]).write_text(
        json.dumps({"helper": os.getpid(), "child": child.pid}), encoding="utf-8")
    time.sleep(60)
elif mode == "agent_sleep":
    Path(sys.argv[2]).write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    time.sleep(60)
elif mode == "slow":
    time.sleep(1)
    write_trace()
elif mode == "timeout":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path(os.environ["FM_PIDFILE"]).write_text(
        json.dumps({"helper": os.getpid(), "child": child.pid}), encoding="utf-8")
    time.sleep(60)
'''


@pytest.fixture
def helper(tmp_path):
    p = tmp_path / "helper.py"
    p.write_text(HELPER, encoding="utf-8")
    return p


@pytest.fixture(autouse=True)
def reset_job_warning():
    """The warning flag lives for one invocation (process); every test starts a new one."""
    runner_module._job_warned = False
    yield
    runner_module._job_warned = False


def spec(cid="cid1", options=None, scenario="refund-01", seed=0):
    return RunSpec(config_id=cid, options=options or {}, scenario=scenario, seed=seed)


def limits(parallel=1, max_cost_usd=None, max_runs=None, timeout_s=60):
    return Limits(parallel=parallel, max_cost_usd=max_cost_usd, max_runs=max_runs, timeout_s=timeout_s)


def count(counter):
    return len(list(counter.iterdir()))


def error_file(root, s):
    return out_path(root, s).with_suffix(".error.json")


def command(helper, mode, *extra):
    return [sys.executable, str(helper), mode, *extra]


def test_write_atomic_retries_a_windows_sharing_error(tmp_path, monkeypatch):
    target = tmp_path / "out.json"
    real_replace = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError(13, "sharing violation")
        return real_replace(src, dst)

    monkeypatch.setattr(runner_module.os, "replace", flaky)

    runner_module._write_atomic(target, "new bytes")

    assert target.read_text(encoding="utf-8") == "new bytes"
    assert calls["n"] == 3


def test_out_path_layout(tmp_path):
    assert out_path(tmp_path, spec()) == tmp_path / ".fault-matrix" / "runs" / "cid1" / "refund-01" / "0.json"


def test_out_path_layout_includes_the_command_hash(tmp_path):
    s = RunSpec("cid1", {}, "refund-01", 0, command_hash="abcd1234")
    assert out_path(tmp_path, s) == (
        tmp_path / ".fault-matrix" / "runs" / "abcd1234" / "cid1" / "refund-01" / "0.json"
    )


def test_build_argv_substitutes_per_element(tmp_path):
    s = RunSpec("cid1", {"model": "m1"}, "refund-01", 7)
    out = out_path(tmp_path, s)
    argv = build_argv(
        [sys.executable, "h.py", "--model={model}", "&calc", "-rf", "--scenario", "{scenario}", "--seed={seed}", "{out}"],
        s,
        out,
    )
    assert argv == [sys.executable, "h.py", "--model=m1", "&calc", "-rf", "--scenario", "refund-01", "--seed=7", str(out)]


def test_run_one_sets_fm_env(helper, tmp_path, monkeypatch):
    side = tmp_path / "side.json"
    monkeypatch.setenv("FM_SIDE", str(side))
    s = RunSpec("cid1", {"model": "m1"}, "refund-01", 7)
    r = run_one(command(helper, "ok"), s, tmp_path, 30)
    assert r.error is None
    env = json.loads(side.read_text(encoding="utf-8"))["env"]
    assert env["FM_MODEL"] == "m1"
    assert env["FM_SCENARIO"] == "refund-01"
    assert env["FM_SEED"] == "7"
    assert env["FM_OUT"] == str(out_path(tmp_path, s))


def test_metacharacters_reach_the_process_verbatim(helper, tmp_path, monkeypatch):
    side = tmp_path / "side.json"
    monkeypatch.setenv("FM_SIDE", str(side))
    s = spec(options={"model": "m1"})
    r = run_one(command(helper, "ok", "--model={model}", "&calc", "-rf"), s, tmp_path, 30)
    assert r.error is None
    argv = json.loads(side.read_text(encoding="utf-8"))["argv"]
    assert argv[-2:] == ["&calc", "-rf"]
    assert "--model=m1" in argv
    assert list(tmp_path.glob("calc*")) == []


def test_ok_run_reports_cost(helper, tmp_path):
    r = run_one(command(helper, "ok"), spec(), tmp_path, 30)
    assert r.error is None
    assert r.cost_usd == pytest.approx(0.01)
    assert r.cached is False


def test_non_zero_exit(helper, tmp_path):
    assert run_one(command(helper, "exit3"), spec(), tmp_path, 30).error == "NON_ZERO_EXIT"


def test_exit_zero_without_file(helper, tmp_path):
    assert run_one(command(helper, "nofile"), spec(), tmp_path, 30).error == "NO_TRACE"


def test_exit_zero_with_empty_file(helper, tmp_path):
    assert run_one(command(helper, "empty"), spec(), tmp_path, 30).error == "NO_TRACE"


def test_truncated_json_is_bad_trace(helper, tmp_path):
    assert run_one(command(helper, "truncated"), spec(), tmp_path, 30).error == "BAD_TRACE"


def test_empty_object_is_bad_trace(helper, tmp_path):
    assert run_one(command(helper, "emptyobj"), spec(), tmp_path, 30).error == "BAD_TRACE"


def test_stderr_tail_kept(helper, tmp_path):
    s = spec()
    r = run_one(command(helper, "stderr"), s, tmp_path, 30)
    assert r.error == "NON_ZERO_EXIT"
    log = out_path(tmp_path, s).with_suffix(".stderr.txt")
    assert log.read_text(encoding="utf-8") == "B" * 2000


def test_timeout_kills_helper_and_child(helper, tmp_path, monkeypatch):
    pidfile = tmp_path / "pids.json"
    monkeypatch.setenv("FM_PIDFILE", str(pidfile))
    t0 = time.perf_counter()
    try:
        r = run_one(command(helper, "timeout"), spec(), tmp_path, 1)
        elapsed = time.perf_counter() - t0
        assert r.error == "TIMEOUT"
        assert elapsed < 10
        pids = json.loads(pidfile.read_text(encoding="utf-8"))

        assert gone(pids["helper"])
        assert gone(pids["child"])
    finally:
        _cleanup_pid_files(pidfile)


def test_cache_second_run_starts_no_process(helper, tmp_path, monkeypatch):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    specs = [spec(cid=f"c{i}") for i in range(4)]
    cmd = command(helper, "ok")
    first = run_all(cmd, specs, tmp_path, limits(parallel=4), lambda m: None)
    assert first.started == 4
    assert count(counter) == 4
    second = run_all(cmd, specs, tmp_path, limits(parallel=4), lambda m: None)
    assert second.started == 0
    assert count(counter) == 4
    assert all(r.cached is True for r in second.results)
    assert [r.error for r in second.results] == [r.error for r in first.results]


def test_half_written_trace_reruns_exactly_one(helper, tmp_path, monkeypatch):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    specs = [spec(cid="c0"), spec(cid="c1")]
    cmd = command(helper, "ok")
    first = run_all(cmd, specs, tmp_path, limits(parallel=2), lambda m: None)
    assert count(counter) == 2
    out_path(tmp_path, first.results[0].spec).write_text("{", encoding="utf-8")
    second = run_all(cmd, specs, tmp_path, limits(parallel=2), lambda m: None)
    assert count(counter) == 3
    assert second.started == 1
    assert second.results[0].cached is False
    assert second.results[0].error is None
    assert second.results[1].cached is True
    assert not error_file(tmp_path, first.results[0].spec).exists()


def test_stale_file_is_removed_before_the_run(helper, tmp_path):
    s = spec()
    stale = out_path(tmp_path, s)
    stale.parent.mkdir(parents=True)
    stale.write_text("not a trace", encoding="utf-8")
    r = run_one(command(helper, "nofile"), s, tmp_path, 30)
    assert r.error == "NO_TRACE"


def test_failed_run_never_leaves_a_trace(helper, tmp_path, monkeypatch):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    s = spec()
    cmd = command(helper, "trace_then_exit")
    first = run_all(cmd, [s], tmp_path, limits(), lambda m: None)
    assert first.results[0].error == "NON_ZERO_EXIT"
    assert not out_path(tmp_path, first.results[0].spec).exists()
    assert count(counter) == 1
    # NON_ZERO_EXIT is retried on resume, and the retry leaves no trace either.
    second = run_all(cmd, [s], tmp_path, limits(), lambda m: None)
    assert second.started == 1
    assert second.results[0].error == "NON_ZERO_EXIT"
    assert second.results[0].cached is False
    assert not out_path(tmp_path, second.results[0].spec).exists()
    assert count(counter) == 2


def test_error_is_recorded_next_to_the_output(helper, tmp_path):
    s = spec()
    r = run_one(command(helper, "exit3"), s, tmp_path, 30)
    assert r.error == "NON_ZERO_EXIT"
    assert json.loads(error_file(tmp_path, s).read_text(encoding="utf-8")) == {"error": "NON_ZERO_EXIT"}
    assert not out_path(tmp_path, s).exists()


def test_second_run_after_failure_starts_no_process(helper, tmp_path, monkeypatch):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    specs = [spec(cid=f"c{i}") for i in range(3)]
    cmd = command(helper, "nofile")
    first = run_all(cmd, specs, tmp_path, limits(parallel=3), lambda m: None)
    assert first.started == 3
    second = run_all(cmd, specs, tmp_path, limits(parallel=3), lambda m: None)
    assert second.started == 0
    assert count(counter) == 3
    assert [r.error for r in second.results] == ["NO_TRACE"] * 3
    assert all(r.cached for r in second.results)
    assert [r.cost_usd for r in second.results] == [None] * 3


def test_offline_then_real_runs_the_real_command_again(helper, tmp_path, monkeypatch):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    s = spec()
    offline = run_all(command(helper, "ok", "--offline"), [s], tmp_path, limits(), lambda m: None)
    assert offline.started == 1
    real = run_all(command(helper, "ok"), [s], tmp_path, limits(), lambda m: None)
    assert real.started == 1
    assert real.results[0].cached is False
    assert count(counter) == 2
    resumed = run_all(command(helper, "ok"), [s], tmp_path, limits(), lambda m: None)
    assert resumed.started == 0
    assert resumed.results[0].cached is True


def test_two_commands_never_share_a_trace(helper, tmp_path):
    s = spec()
    plain = run_all(command(helper, "ok"), [s], tmp_path, limits(), lambda m: None).results[0]
    offline = run_all(command(helper, "ok", "--offline"), [s], tmp_path, limits(), lambda m: None).results[0]
    plain_path = out_path(tmp_path, plain.spec)
    offline_path = out_path(tmp_path, offline.spec)
    assert plain_path != offline_path
    assert plain_path.is_file() and offline_path.is_file()


def test_the_callers_spec_is_not_mutated_by_the_cache_key(helper, tmp_path):
    s = spec()
    first = run_all(command(helper, "ok"), [s], tmp_path, limits(), lambda m: None).results[0]
    assert s.command_hash == ""
    run_all(command(helper, "ok", "--offline"), [s], tmp_path, limits(), lambda m: None)
    assert first.spec.command_hash != s.command_hash
    assert out_path(tmp_path, first.spec).is_file()


def test_a_result_reads_its_own_trace_after_another_command_reuses_the_spec(helper, tmp_path):
    from fault_matrix.records import record_from_run

    s = spec(options={"cost": "0.99"})
    first = run_all(command(helper, "ok"), [s], tmp_path, limits(), lambda m: None).results[0]
    second = run_all(command(helper, "cost"), [s], tmp_path, limits(), lambda m: None).results[0]
    assert first.spec is not s and second.spec is not s
    assert record_from_run(first, tmp_path, []).cost_usd == pytest.approx(0.01)
    assert record_from_run(second, tmp_path, []).cost_usd == pytest.approx(0.99)


def test_resume_retries_non_zero_exit(helper, tmp_path, monkeypatch):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    cmd = command(helper, "maybe")
    monkeypatch.setenv("FM_FAIL", "1")
    first = run_all(cmd, [spec()], tmp_path, limits(), lambda m: None)
    assert first.results[0].error == "NON_ZERO_EXIT"
    monkeypatch.delenv("FM_FAIL")
    second = run_all(cmd, [spec()], tmp_path, limits(), lambda m: None)
    assert second.started == 1
    assert second.results[0].error is None
    assert second.results[0].cached is False
    assert count(counter) == 2


def test_resume_retries_timeout(helper, tmp_path, monkeypatch):
    cmd = command(helper, "maybe_timeout")
    monkeypatch.setenv("FM_FAIL", "1")
    first = run_all(cmd, [spec()], tmp_path, limits(timeout_s=1), lambda m: None)
    assert first.results[0].error == "TIMEOUT"
    monkeypatch.delenv("FM_FAIL")
    second = run_all(cmd, [spec()], tmp_path, limits(), lambda m: None)
    assert second.started == 1
    assert second.results[0].error is None


@pytest.mark.parametrize("mode,error", [("nofile", "NO_TRACE"), ("truncated", "BAD_TRACE")])
def test_resume_keeps_no_trace_and_bad_trace_cached(helper, tmp_path, monkeypatch, mode, error):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    cmd = command(helper, mode)
    first = run_all(cmd, [spec()], tmp_path, limits(), lambda m: None)
    assert first.results[0].error == error
    second = run_all(cmd, [spec()], tmp_path, limits(), lambda m: None)
    assert second.started == 0
    assert second.results[0].error == error
    assert second.results[0].cached is True
    assert count(counter) == 1


@pytest.mark.parametrize(
    "body", ['{"', '{"error": "NOPE"}', '{"error": "TIMEOUT", "note": "x"}', '["TIMEOUT"]']
)
def test_corrupt_error_file_is_rerun(helper, tmp_path, monkeypatch, body):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    s = spec()
    cmd = command(helper, "nofile")
    first = run_all(cmd, [s], tmp_path, limits(), lambda m: None)
    assert count(counter) == 1
    error_file(tmp_path, first.results[0].spec).write_text(body, encoding="utf-8")
    second = run_all(cmd, [s], tmp_path, limits(), lambda m: None)
    assert second.started == 1
    assert second.results[0].cached is False
    assert second.results[0].error == "NO_TRACE"
    assert count(counter) == 2
    assert json.loads(error_file(tmp_path, second.results[0].spec).read_text(encoding="utf-8")) == {
        "error": "NO_TRACE"
    }


def test_success_after_failure_removes_the_error_file(helper, tmp_path, monkeypatch):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    s = spec()
    cmd = command(helper, "maybe")
    monkeypatch.setenv("FM_FAIL", "1")
    first = run_all(cmd, [s], tmp_path, limits(), lambda m: None)
    assert first.results[0].error == "NON_ZERO_EXIT"
    assert error_file(tmp_path, first.results[0].spec).is_file()
    monkeypatch.delenv("FM_FAIL")
    second = run_all(cmd, [s], tmp_path, limits(), lambda m: None)
    assert second.started == 1
    assert second.results[0].error is None
    assert not error_file(tmp_path, second.results[0].spec).exists()
    assert out_path(tmp_path, second.results[0].spec).is_file()


def test_cached_failure_counts_as_known_zero_cost(helper, tmp_path):
    failed = RunSpec("cfail", {"fail": "1"}, "refund-01", 0)
    paid = RunSpec("cpaid", {"cost": "0.02"}, "refund-01", 0)
    pending = [RunSpec(f"cp{i}", {"cost": "0.02"}, "refund-01", 0) for i in range(3)]
    cmd = command(helper, "maybe_nofile")
    run_all(cmd, [failed], tmp_path, limits(), lambda m: None)
    run_all(cmd, [paid], tmp_path, limits(), lambda m: None)
    report = run_all(
        cmd,
        [failed, paid, *pending],
        tmp_path,
        limits(parallel=2, max_cost_usd=0.04),
        lambda m: None,
    )
    # mean = 0.02 / 2 known results = 0.01, so the next batch of 2 fits; 0.02/1 would not.
    assert report.started == 2
    assert report.stopped == "max_cost_usd"
    assert report.spent_usd == pytest.approx(0.06)


def test_timeout_after_trace_leaves_no_trace(helper, tmp_path):
    s = spec()
    r = run_one(command(helper, "trace_then_sleep"), s, tmp_path, 1)
    assert r.error == "TIMEOUT"
    assert not out_path(tmp_path, s).exists()


def test_stale_stderr_is_removed_and_quiet_run_writes_none(helper, tmp_path):
    s = spec()
    log = out_path(tmp_path, s).with_suffix(".stderr.txt")
    log.parent.mkdir(parents=True)
    log.write_text("stale", encoding="utf-8")
    r = run_one(command(helper, "ok"), s, tmp_path, 30)
    assert r.error is None
    assert not log.exists()


def test_cost_stop(helper, tmp_path):
    specs = [spec(cid=f"c{i}") for i in range(6)]
    report = run_all(
        command(helper, "ok"), specs, tmp_path, limits(parallel=2, max_cost_usd=0.03, timeout_s=30), lambda m: None
    )
    assert report.stopped == "max_cost_usd"
    assert report.started == 2
    assert report.spent_usd == pytest.approx(0.02)
    assert len(report.results) == 2


def test_resume_after_cost_stop_starts_nothing(helper, tmp_path, monkeypatch):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    specs = [spec(cid=f"c{i}") for i in range(6)]
    cmd = command(helper, "ok")
    first = run_all(cmd, specs, tmp_path, limits(parallel=2, max_cost_usd=0.03, timeout_s=30), lambda m: None)
    assert first.started == 2
    assert first.stopped == "max_cost_usd"
    before = count(counter)
    second = run_all(cmd, specs, tmp_path, limits(parallel=2, max_cost_usd=0.03, timeout_s=30), lambda m: None)
    assert second.started == 0
    assert second.stopped == "max_cost_usd"
    assert second.spent_usd == pytest.approx(0.02)
    assert count(counter) == before


def test_cached_spend_above_max_starts_nothing(helper, tmp_path, monkeypatch):
    counter = tmp_path / "counter"
    monkeypatch.setenv("FM_COUNTER", str(counter))
    specs = [spec(cid=f"c{i}") for i in range(6)]
    cmd = command(helper, "ok")
    run_all(cmd, specs[:4], tmp_path, limits(parallel=4, timeout_s=30), lambda m: None)
    before = count(counter)
    report = run_all(cmd, specs, tmp_path, limits(parallel=2, max_cost_usd=0.03, timeout_s=30), lambda m: None)
    assert report.started == 0
    assert report.stopped == "max_cost_usd"
    assert report.spent_usd == pytest.approx(0.04)
    assert count(counter) == before


def test_unknown_cost_counts_as_zero_in_the_stop_projection(helper, tmp_path):
    costs = ["0.02", "none", "0.02", "0.02"]
    specs = [RunSpec(f"c{i}", {"cost": c}, "refund-01", 0) for i, c in enumerate(costs)]
    report = run_all(
        command(helper, "cost"), specs, tmp_path, limits(parallel=1, max_cost_usd=0.05, timeout_s=30), lambda m: None
    )
    assert [r.cost_usd for r in report.results] == [0.02, None, 0.02]
    assert report.started == 3
    assert report.stopped == "max_cost_usd"
    assert report.spent_usd == pytest.approx(0.04)


def test_orphaned_grandchild_holding_stderr_does_not_hang_run_one(helper, tmp_path, monkeypatch):
    """The helper exits 0 but its grandchild keeps the stderr pipe open.

    Closing the run's job ends the leftover, which is also what unblocks the reader.
    """
    pidfile = tmp_path / "pids.json"
    monkeypatch.setenv("FM_PIDFILE", str(pidfile))
    t0 = time.perf_counter()
    try:
        r = run_one(command(helper, "orphan"), spec(), tmp_path, 2)
        elapsed = time.perf_counter() - t0
        assert r.error == "NO_TRACE"
        assert elapsed < 5
        pid = json.loads(pidfile.read_text(encoding="utf-8"))["grandchild"]
        assert gone(pid)
    finally:
        _cleanup_pid_files(pidfile)


def test_leftover_grandchild_is_gone_after_a_normal_run(helper, tmp_path, monkeypatch):
    pidfile = tmp_path / "pids.json"
    monkeypatch.setenv("FM_PIDFILE", str(pidfile))
    r = run_one(command(helper, "leftover"), spec(), tmp_path, 30)
    assert r.error is None
    pid = json.loads(pidfile.read_text(encoding="utf-8"))["grandchild"]
    assert gone(pid)


def test_job_creation_failure_falls_back_to_psutil_and_warns_once(helper, tmp_path, monkeypatch):
    monkeypatch.setattr(runner_module, "_job_create_error", 5)
    warnings = []
    specs = [spec(cid=f"c{i}") for i in range(3)]
    report = run_all(
        command(helper, "ok"), specs, tmp_path, limits(parallel=3, timeout_s=30), warnings.append
    )
    assert report.started == 3
    assert [r.error for r in report.results] == [None, None, None]
    assert len(warnings) == 1
    assert "5" in warnings[0]
    assert "\n" not in warnings[0]


def test_job_warning_is_once_per_invocation_across_run_all_calls(helper, tmp_path, monkeypatch):
    """M2 calls run_all many times per invocation (smoke, race rounds, confirmation)."""
    monkeypatch.setattr(runner_module, "_job_create_error", 5)
    warnings = []
    first = run_all(command(helper, "ok"), [spec(cid="c0")], tmp_path, limits(), warnings.append)
    second = run_all(command(helper, "ok"), [spec(cid="c1")], tmp_path, limits(), warnings.append)
    assert [r.error for r in first.results] == [None]
    assert [r.error for r in second.results] == [None]
    assert len(warnings) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_job_close_failure_does_not_fail_the_run(helper, tmp_path, monkeypatch):
    from fault_matrix import winjob

    def fail(_handle):
        raise OSError("forced CloseHandle failure")

    monkeypatch.setattr(winjob, "_CloseHandle", fail)
    r = run_one(command(helper, "ok"), spec(), tmp_path, 30)
    assert r.error is None
    assert r.cost_usd == pytest.approx(0.01)


def test_dead_middle_parent_timeout_kills_orphaned_grandchild(helper, tmp_path, monkeypatch):
    pidfile = tmp_path / "pids.json"
    grandpidfile = tmp_path / "grandpid.txt"
    monkeypatch.setenv("FM_PIDFILE", str(pidfile))
    monkeypatch.setenv("FM_GRANDPIDFILE", str(grandpidfile))
    t0 = time.perf_counter()
    try:
        r = run_one(command(helper, "dead_middle"), spec(), tmp_path, 2)
        elapsed = time.perf_counter() - t0
        assert r.error == "TIMEOUT"
        assert elapsed < 10
        pids = json.loads(pidfile.read_text(encoding="utf-8"))
        assert gone(pids["helper"])
        for _ in range(50):
            if grandpidfile.exists() and grandpidfile.read_text(encoding="utf-8"):
                break
            time.sleep(0.1)
        grandchild = int(grandpidfile.read_text(encoding="utf-8"))
        assert gone(grandchild)
    finally:
        _cleanup_pid_files(pidfile, grandpidfile)


def test_popen_oserror_is_non_zero_exit_with_stderr(tmp_path):
    s = spec()
    r = run_one([str(tmp_path / "missing.exe")], s, tmp_path, 5)
    assert r.error == "NON_ZERO_EXIT"
    log = out_path(tmp_path, s).with_suffix(".stderr.txt")
    assert "[WinError" in log.read_text(encoding="utf-8")


def test_max_runs_stop(helper, tmp_path):
    specs = [spec(cid=f"c{i}") for i in range(6)]
    report = run_all(
        command(helper, "ok"), specs, tmp_path, limits(parallel=2, max_runs=3, timeout_s=30), lambda m: None
    )
    assert report.stopped == "max_runs"
    assert report.started == 2
    assert len(report.results) == 2


def test_unknown_cost_counts_zero_and_warns_once(helper, tmp_path):
    warnings = []
    specs = [spec(cid=f"c{i}") for i in range(3)]
    report = run_all(command(helper, "nocost"), specs, tmp_path, limits(parallel=1, timeout_s=30), warnings.append)
    assert [r.cost_usd for r in report.results] == [None, None, None]
    assert warnings == ["cost is unknown for some runs; counted as 0"]


def test_failed_runs_never_warn_about_unknown_cost(helper, tmp_path):
    warnings = []
    specs = [
        RunSpec("fail0", {"fail": "1"}, "refund-01", 0),
        RunSpec("paid0", {}, "refund-01", 0),
        RunSpec("fail1", {"fail": "1"}, "refund-01", 0),
        RunSpec("paid1", {}, "refund-01", 0),
    ]
    cmd = command(helper, "maybe_nofile")
    report = run_all(cmd, specs, tmp_path, limits(parallel=2, timeout_s=30), warnings.append)
    assert sorted(r.error or "ok" for r in report.results) == ["NO_TRACE", "NO_TRACE", "ok", "ok"]
    assert all(r.cost_usd == pytest.approx(0.01) for r in report.results if r.error is None)
    assert warnings == []
    cached = run_all(cmd, specs, tmp_path, limits(parallel=2, timeout_s=30), warnings.append)
    assert cached.started == 0
    assert warnings == []


def test_success_without_cost_warns_once_for_new_and_cached(helper, tmp_path):
    specs = [spec(cid=f"c{i}") for i in range(3)]
    cmd = command(helper, "nocost")
    warnings = []
    run_all(cmd, specs, tmp_path, limits(parallel=1, timeout_s=30), warnings.append)
    assert warnings == ["cost is unknown for some runs; counted as 0"]
    cached_warnings = []
    run_all(cmd, specs, tmp_path, limits(parallel=1, timeout_s=30), cached_warnings.append)
    assert cached_warnings == ["cost is unknown for some runs; counted as 0"]


def test_long_out_path_is_rejected(tmp_path):
    long_root = tmp_path / ("a" * 60) / ("b" * 60) / ("c" * 60)
    s = spec()
    absolute = out_path(long_root, s).absolute()
    assert len(str(absolute)) > 250
    with pytest.raises(InputError, match="move the project") as exc:
        check_paths(long_root, [s])
    assert str(absolute) in str(exc.value)
    assert not long_root.exists()


def test_missing_command_is_rejected_before_anything_runs(tmp_path):
    with pytest.raises(InputError, match="not found on PATH"):
        run_all(["fault-matrix-no-such-command-xyz"], [spec()], tmp_path, limits(), lambda m: None)
    assert list(tmp_path.iterdir()) == []


def test_runner_source_never_calls_set_blocking():
    # os.set_blocking only supports pipes on Windows from Python 3.12; the package allows 3.11.
    source = Path(runner_module.__file__).read_text(encoding="utf-8")
    assert "set_blocking" not in source


def test_parallel_runs_overlap(helper, tmp_path):
    specs = [spec(cid=f"c{i}") for i in range(4)]
    t0 = time.perf_counter()
    report = run_all(command(helper, "slow"), specs, tmp_path, limits(parallel=4, timeout_s=30), lambda m: None)
    elapsed = time.perf_counter() - t0
    assert report.started == 4
    assert all(r.error is None for r in report.results)
    assert elapsed < 3


def gone(pid, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if not psutil.Process(pid).is_running():
                return True
        except psutil.Error:
            return True
        time.sleep(0.02)
    return False


def _read_pid(path):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            raw = path.read_text(encoding="utf-8")
            if raw:
                return int(raw)
        except (OSError, ValueError):
            pass
        time.sleep(0.02)
    raise AssertionError(f"no pid written to {path}")


def _cleanup_pid_files(*paths):
    """Kill whatever the helper scripts left behind, so a failed test leaks nothing."""
    for path in paths:
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if data is None:
            try:
                data = int(raw)
            except ValueError:
                continue
        pids = list(data.values()) if isinstance(data, dict) else [data]
        for pid in pids:
            try:
                proc = psutil.Process(pid)
                procs = proc.children(recursive=True) + [proc]
            except psutil.Error:
                continue
            for p in procs:
                try:
                    p.kill()
                except (OSError, psutil.Error):
                    pass


def test_job_kills_orphaned_grandchild_on_timeout(helper, tmp_path, monkeypatch):
    pidfile = tmp_path / "pids.json"
    grandpidfile = tmp_path / "grandpid.txt"
    monkeypatch.setenv("FM_PIDFILE", str(pidfile))
    monkeypatch.setenv("FM_GRANDPIDFILE", str(grandpidfile))
    t0 = time.perf_counter()
    try:
        r = run_one(command(helper, "orphan_grandchild"), spec(), tmp_path, 1)
        elapsed = time.perf_counter() - t0
        assert r.error == "TIMEOUT"
        assert elapsed < 10
        helper_pid = json.loads(pidfile.read_text(encoding="utf-8"))["helper"]
        grandchild_pid = _read_pid(grandpidfile)
        assert gone(helper_pid)
        assert gone(grandchild_pid)
    finally:
        _cleanup_pid_files(pidfile, grandpidfile)


def test_without_the_job_the_orphaned_grandchild_survives(helper, tmp_path, monkeypatch):
    """Negative control: only the job can catch this orphan.

    The grandchild drops FM_* and its middle parent is gone, so the psutil fallback cannot see
    it (with FM_* inherited the fallback does find it, and the control would prove nothing).
    """
    monkeypatch.setattr(runner_module, "_jobs_enabled", False)
    pidfile = tmp_path / "pids.json"
    grandpidfile = tmp_path / "grandpid.txt"
    monkeypatch.setenv("FM_PIDFILE", str(pidfile))
    monkeypatch.setenv("FM_GRANDPIDFILE", str(grandpidfile))
    try:
        r = run_one(command(helper, "orphan_grandchild"), spec(), tmp_path, 1)
        assert r.error == "TIMEOUT"
        grandchild_pid = _read_pid(grandpidfile)
        assert psutil.pid_exists(grandchild_pid)
        assert psutil.Process(grandchild_pid).is_running()
    finally:
        _cleanup_pid_files(pidfile, grandpidfile)


def test_killed_fault_matrix_takes_its_agent_with_it(helper, tmp_path):
    scenarios = tmp_path / "scenarios.json"
    scenarios.write_text(
        json.dumps([{"id": f"refund-{i:02d}", "weight": 1} for i in range(1, 11)]),
        encoding="utf-8",
    )
    pidfile = tmp_path / "agent.json"
    matrix = tmp_path / "matrix.json"
    matrix.write_text(
        json.dumps(
            {
                "command": [sys.executable, str(helper), "agent_sleep", str(pidfile)],
                "factors": {"model": {"m1": {}}},
                "scenarios": "scenarios.json",
                "limits": {"parallel": 1, "timeout_s": 60},
            }
        ),
        encoding="utf-8",
    )
    demand = tmp_path / "demand.json"
    demand.write_text(json.dumps({"volume_per_month": 1000}), encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(runner_module.__file__).resolve().parents[1])
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "fault_matrix.cli",
            "run",
            str(matrix),
            "--demand",
            str(demand),
            "--stage",
            "smoke",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if pidfile.read_text(encoding="utf-8"):
                    break
            except OSError:
                pass
            time.sleep(0.05)
        assert pidfile.exists() and pidfile.read_text(encoding="utf-8"), "the agent never started"
        agent_pid = json.loads(pidfile.read_text(encoding="utf-8"))["pid"]
        # Kill fault-matrix itself (its redirector and its interpreter), never the agent.
        victims = [proc.pid] + [
            p.pid
            for p in psutil.Process(proc.pid).children(recursive=True)
            if "fault_matrix.cli" in " ".join(p.cmdline())
        ]
        assert agent_pid not in victims
        for pid in victims:
            try:
                psutil.Process(pid).kill()
            except (OSError, psutil.Error):
                pass
        assert gone(agent_pid), "the agent outlived fault-matrix"
    finally:
        try:
            proc.kill()
        except (OSError, psutil.Error):
            pass
        _cleanup_pid_files(pidfile)
