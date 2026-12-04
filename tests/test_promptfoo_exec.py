"""`agent.executor: promptfoo`: a fake promptfoo on PATH gives traces at the normal {out} paths.

No network and no real Promptfoo: the fake executable is written by the test. The one
``@pytest.mark.promptfoo`` test runs the installed tool when there is one.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import faultgate.formats
import psutil
import pytest
import yaml
from typer.testing import CliRunner

from fault_matrix.cli import app
from fault_matrix.config import load_config
from fault_matrix.importers.promptfoo_exec import PromptfooExecutor
from fault_matrix.runner import RunSpec, out_path, run_all
from fault_matrix.schemas import Limits

REPO_ROOT = Path(__file__).resolve().parents[1]

FAKE = '''\
import json, pathlib, sys, yaml

args = sys.argv[1:]
cfg = pathlib.Path(args[args.index("-c") + 1])
out = pathlib.Path(args[args.index("--output") + 1])
marker = cfg.parent / "invoked.txt"
marker.write_text((marker.read_text(encoding="utf-8") if marker.exists() else "") + "x", encoding="utf-8")

doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
repeat = doc["evaluateOptions"]["repeat"]
rows = []
for test in doc["tests"]:
    for r in range(repeat):
        rows.append({
            "vars": test["vars"],
            "repeat": r,
            "prompt": {"raw": "prompt: " + json.dumps(test["vars"], sort_keys=True)},
            "response": {"output": "ok", "tokenUsage": {"prompt": 10, "completion": 5}},
            "latencyMs": 5,
            "cost": 0.001,
        })
out.write_text("\\n".join(json.dumps(row) for row in rows), encoding="utf-8")
'''


FAKE_RACE = '''\
import json, os, pathlib, sys, time, yaml

args = sys.argv[1:]
cfg = pathlib.Path(args[args.index("-c") + 1])
out = pathlib.Path(args[args.index("--output") + 1])
shared = cfg.parent.parent
marker = shared / ("invoked-" + str(os.getpid()) + ".txt")
marker.write_text("x", encoding="utf-8")
deadline = time.time() + 10
while len(list(shared.glob("invoked-*.txt"))) < 2 and time.time() < deadline:
    time.sleep(0.01)
doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
vars_ = doc["tests"][0]["vars"]
message = vars_.get("message", "")
row = {
    "vars": vars_,
    "repeat": 0,
    "prompt": {"raw": message},
    "response": {"output": "answer to " + message, "tokenUsage": {"prompt": 1, "completion": 1}},
    "latencyMs": 5,
    "cost": 0.001,
}
out.write_text(json.dumps(row), encoding="utf-8")
'''


FAKE_SYSTEM = '''\
import json, os, pathlib, sys, time, yaml

args = sys.argv[1:]
cfg = pathlib.Path(args[args.index("-c") + 1])
out = pathlib.Path(args[args.index("--output") + 1])
shared = cfg.parent.parent
marker = shared / ("invoked-" + str(os.getpid()) + ".txt")
marker.write_text("x", encoding="utf-8")
deadline = time.time() + 10
while len(list(shared.glob("invoked-*.txt"))) < 2 and time.time() < deadline:
    time.sleep(0.01)
doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
system = (doc.get("defaultTest") or {}).get("vars", {}).get("system", "")
message = doc["tests"][0]["vars"].get("message", "")
row = {
    "vars": doc["tests"][0]["vars"],
    "repeat": 0,
    "prompt": {"raw": message},
    "response": {"output": f"answer using {system} to {message}", "tokenUsage": {"prompt": 1, "completion": 1}},
    "latencyMs": 5,
    "cost": 0.001,
}
out.write_text(json.dumps(row), encoding="utf-8")
'''


FAKE_SLOW = '''\
import os, pathlib, sys, time

args = sys.argv[1:]
cfg = pathlib.Path(args[args.index("-c") + 1])
(cfg.parent / "started.txt").write_text(str(os.getpid()), encoding="utf-8")
time.sleep(120)
'''


def _fake_promptfoo(tmp: Path, script: str = FAKE) -> Path:
    binary_dir = tmp / "bin"
    binary_dir.mkdir()
    (binary_dir / "fake_promptfoo.py").write_text(script, encoding="utf-8")
    cmd = binary_dir / "promptfoo.cmd"
    cmd.write_text(
        f'@echo off\r\n"{sys.executable}" "%~dp0fake_promptfoo.py" %*\r\n', encoding="utf-8"
    )
    return binary_dir


def _config_yaml(tmp: Path, *, executor: str = "promptfoo") -> Path:
    prompt = tmp / "prompt.txt"
    prompt.write_text("Say {{message}}\n", encoding="utf-8")
    (tmp / "promptfooconfig.yaml").write_text(
        """providers:
  - openai:gpt-4o
prompts:
  - prompt.txt
defaultTest:
  assert:
    - type: contains
      value: should-be-stripped
evaluateOptions:
  repeat: 9
tests:
  - vars: {message: ignored}
    assert:
      - type: equals
        value: ignored
""",
        encoding="utf-8",
    )
    test_lines = "\n".join(
        f"  - {{id: case-{i:02d}, weight: 1, task: {{message: hello {i}}}, "
        f"expected: 'ok'}}"
        for i in range(1, 11)
    )
    path = tmp / "faultmatrix.yaml"
    path.write_text(
        f"""name: through-promptfoo
agent:
  executor: {executor}
  config: promptfooconfig.yaml
  map:
    model: "{{provider}}"
    prompt: "{{promptfile}}"
current: {{model: alpha}}
try:
  model:
    alpha: {{provider: "openai:alpha", promptfile: "prompt.txt"}}
    beta: {{provider: "openai:beta", promptfile: "prompt.txt"}}
tests:
{test_lines}
needs:
  requests_per_month: 1000
  minimum_correct: 0.9
limits: {{budget_usd: 10, parallel: 2, timeout_s: 60, max_runs: 200}}
""",
        encoding="utf-8",
    )
    return path


def test_each_configuration_gets_its_traces_and_the_run_completes(tmp_path: Path, monkeypatch):
    binary_dir = _fake_promptfoo(tmp_path)
    monkeypatch.setenv("PATH", str(binary_dir) + os.pathsep + os.environ["PATH"])
    _config_yaml(tmp_path)
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["run", "--stage", "smoke"])

    assert res.exit_code == 0, f"{res.output}\n{res.exception}"
    runs = tmp_path / ".fault-matrix" / "runs"
    traces = sorted(runs.glob("*/*/*/0.json"))
    assert len(traces) == 2, f"one trace per configuration: {traces}"
    for path in traces:
        loaded = faultgate.formats.load(path)
        assert loaded and loaded[0].answer == "ok"
        assert loaded[0].key == path.parent.name

    temp_scenarios = set()
    for temp in sorted((tmp_path / ".fault-matrix" / "exec").glob("*/*/promptfooconfig.yaml")):
        doc = yaml.safe_load(temp.read_text(encoding="utf-8"))
        assert "assert" not in json.dumps(doc), "assertions are faultgate's, not Promptfoo's"
        assert doc["evaluateOptions"]["repeat"] == 1  # highest seed (0) + 1
        assert doc["evaluateOptions"]["cache"] is False
        assert len(doc["providers"]) == 1
        assert len(doc["tests"]) == 1
        temp_scenarios.add(doc["tests"][0]["vars"]["faultgate_scenario"])
    assert temp_scenarios == {path.parent.name for path in traces}


def test_overlapping_runs_of_different_rows_never_share_a_working_folder(
    tmp_path: Path, monkeypatch
):
    binary_dir = _fake_promptfoo(tmp_path, FAKE_RACE)
    monkeypatch.setenv("PATH", str(binary_dir) + os.pathsep + os.environ["PATH"])
    _config_yaml(tmp_path)
    conf = load_config(tmp_path / "faultmatrix.yaml")
    monkeypatch.chdir(tmp_path)
    executor = PromptfooExecutor(
        root=tmp_path,
        base=tmp_path,
        config=Path("promptfooconfig.yaml"),
        mapping=conf.agent["map"],
        factors=conf.matrix.factors,
    )
    rows = [
        {"id": "case-01", "weight": 1, "task": {"message": message}}
        for message in ("Q1", "Q2")
    ]
    specs = [
        RunSpec("alpha", {"model": "alpha"}, "case-01", 0, task=row) for row in rows
    ]

    def invoke(spec: RunSpec):
        return executor.run_batch([spec], Limits(timeout_s=60))

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(invoke, specs))

    for spec, message in zip(specs, ("Q1", "Q2")):
        traces = faultgate.formats.load(out_path(tmp_path, spec))
        assert traces[0].answer == f"answer to {message}"


def test_overlapping_runs_of_different_config_bytes_never_share_a_working_folder(
    tmp_path: Path, monkeypatch
):
    binary_dir = _fake_promptfoo(tmp_path, FAKE_SYSTEM)
    monkeypatch.setenv("PATH", str(binary_dir) + os.pathsep + os.environ["PATH"])
    _config_yaml(tmp_path)
    config_path = tmp_path / "promptfooconfig.yaml"
    config_path.write_text(
        "providers:\n  - openai:gpt-4o\nprompts:\n  - prompt.txt\n"
        "defaultTest:\n  vars:\n    system: OLD\n",
        encoding="utf-8",
    )
    conf = load_config(tmp_path / "faultmatrix.yaml")

    def executor() -> PromptfooExecutor:
        return PromptfooExecutor(
            root=tmp_path,
            base=tmp_path,
            config=Path("promptfooconfig.yaml"),
            mapping=conf.agent["map"],
            factors=conf.matrix.factors,
        )

    first = executor()
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace("OLD", "NEW"), encoding="utf-8"
    )
    second = executor()

    row = {"id": "case-01", "weight": 1, "task": {"message": "Q1"}}

    def invoke(item: PromptfooExecutor):
        return run_all(
            ["agent"],
            [RunSpec("alpha", {"model": "alpha"}, "case-01", 0, task=row)],
            tmp_path,
            Limits(parallel=1),
            lambda _m: None,
            executor=item,
        )

    reports: dict[str, object] = {}
    thread = threading.Thread(target=lambda: reports.update(first=invoke(first)))
    thread.start()
    exec_root = tmp_path / ".fault-matrix" / "exec"
    deadline = time.time() + 10
    while not list(exec_root.rglob("invoked-*.txt")) and time.time() < deadline:
        time.sleep(0.01)
    reports["second"] = invoke(second)
    thread.join(timeout=30)
    assert not thread.is_alive()

    old = reports["first"].results[0]
    new = reports["second"].results[0]
    assert old.error is None and new.error is None
    assert faultgate.formats.load(out_path(tmp_path, old.spec))[0].answer == (
        "answer using OLD to Q1"
    )
    assert faultgate.formats.load(out_path(tmp_path, new.spec))[0].answer == (
        "answer using NEW to Q1"
    )


def test_the_config_hash_is_taken_when_the_config_is_loaded(tmp_path: Path, monkeypatch):
    binary_dir = _fake_promptfoo(tmp_path)
    monkeypatch.setenv("PATH", str(binary_dir) + os.pathsep + os.environ["PATH"])
    _config_yaml(tmp_path)
    conf = load_config(tmp_path / "faultmatrix.yaml")
    executor = PromptfooExecutor(
        root=tmp_path,
        base=tmp_path,
        config=Path("promptfooconfig.yaml"),
        mapping=conf.agent["map"],
        factors=conf.matrix.factors,
    )
    before = executor.cache_identity()

    (tmp_path / "promptfooconfig.yaml").write_text(
        "providers: [changed]\nprompts: [prompt.txt]\n", encoding="utf-8"
    )

    assert executor.cache_identity() == before


def test_a_batch_with_every_trace_present_runs_nothing(tmp_path: Path, monkeypatch):
    binary_dir = _fake_promptfoo(tmp_path)
    monkeypatch.setenv("PATH", str(binary_dir) + os.pathsep + os.environ["PATH"])
    _config_yaml(tmp_path)
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    assert runner.invoke(app, ["run", "--stage", "smoke"]).exit_code == 0
    markers = sorted((tmp_path / ".fault-matrix" / "exec").glob("*/*/invoked.txt"))
    assert len(markers) == 2
    calls = sum(len(m.read_text(encoding="utf-8")) for m in markers)

    res = runner.invoke(app, ["run", "--stage", "smoke"])

    assert res.exit_code == 0, res.output
    assert sum(len(m.read_text(encoding="utf-8")) for m in markers) == calls
    assert "0 runs started, 2 cached" in res.output


def test_cancel_event_terminates_a_running_promptfoo_process(tmp_path: Path, monkeypatch):
    binary_dir = _fake_promptfoo(tmp_path, FAKE_SLOW)
    monkeypatch.setenv("PATH", str(binary_dir) + os.pathsep + os.environ["PATH"])
    _config_yaml(tmp_path)
    conf = load_config(tmp_path / "faultmatrix.yaml")
    executor = PromptfooExecutor(
        root=tmp_path,
        base=tmp_path,
        config=Path("promptfooconfig.yaml"),
        mapping=conf.agent["map"],
        factors=conf.matrix.factors,
    )
    task = {"id": "case-01", "weight": 1, "task": {"message": "Q1"}}
    spec = RunSpec("alpha", {"model": "alpha"}, "case-01", 0, task=task)
    cancel = threading.Event()
    reports: list = []
    thread = threading.Thread(
        target=lambda: reports.append(
            run_all(
                ["agent"],
                [spec],
                tmp_path,
                Limits(parallel=1, timeout_s=60),
                lambda _m: None,
                executor=executor,
                cancel_event=cancel,
            )
        ),
        daemon=True,
    )
    thread.start()
    exec_root = tmp_path / ".fault-matrix" / "exec" / "alpha"
    deadline = time.time() + 15
    markers = []
    while not markers and time.time() < deadline:
        markers = list(exec_root.rglob("started.txt"))
        time.sleep(0.01)
    assert markers, "the fake promptfoo never started"
    pid = int(markers[0].read_text(encoding="utf-8"))

    cancel.set()
    thread.join(timeout=20)
    assert not thread.is_alive(), "cancel_event did not stop the promptfoo process"
    assert reports and reports[0].stopped == "cancelled"
    assert reports[0].results == []

    deadline = time.time() + 5
    while psutil.pid_exists(pid) and time.time() < deadline:
        time.sleep(0.05)
    assert not psutil.pid_exists(pid), "the promptfoo child process survived cancellation"


def test_the_install_error_names_the_fix(tmp_path: Path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    _config_yaml(tmp_path)
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["run", "--stage", "smoke"])

    assert res.exit_code == 2, f"{res.output}\n{res.exception}"
    assert "npm i -g promptfoo" in res.output


@pytest.mark.promptfoo
def test_the_real_promptfoo_runs_the_temp_config(tmp_path: Path, monkeypatch):
    """Optional: needs the real tool. Skipped without it (no network, provider `echo`)."""
    import subprocess

    binary = shutil.which("promptfoo")
    if binary is None:
        pytest.skip("promptfoo is not installed")
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("Say {{message}}\n", encoding="utf-8")
    config = tmp_path / "promptfooconfig.yaml"
    config.write_text(
        f"""providers: [echo]
prompts: [{json.dumps(prompt.as_posix())}]
tests:
  - vars: {{message: hello}}
evaluateOptions: {{repeat: 1, showProgressBar: false, cache: false}}
""",
        encoding="utf-8",
    )
    out = tmp_path / "results.jsonl"
    proc = subprocess.run(
        [binary, "eval", "-c", str(config), "--output", str(out), "--no-table"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert out.read_text(encoding="utf-8").strip()
