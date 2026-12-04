"""`plan` and `run` take faultmatrix.yaml, default to it, and `--budget` overrides limits.budget_usd.

The stub agent writes a real trace through ``fault_matrix.trace``; nothing here calls a model.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from typer.testing import CliRunner

from fault_matrix.cli import app

REPO_ROOT = Path(__file__).resolve().parents[1]
TOY_DIR = REPO_ROOT / "examples" / "toy"

STUB_AGENT = '''\
import os, sys
from fault_matrix.trace import TraceRecord, write_trace

write_trace(sys.argv[1], TraceRecord(
    task="task", answer="ok", agent="stub-agent", scenario=os.environ["FM_SCENARIO"],
    model=os.environ.get("FM_MODEL", "alpha"), input_tokens=10, output_tokens=5,
    cost_usd=0.001, latency_s=0.01))
'''


def _config_yaml(
    tmp: Path,
    *,
    models=("alpha", "beta"),
    parallel=2,
    budget=10.0,
    tests=10,
    minimum_correct=0.9,
) -> Path:
    agent = tmp / "agent.py"
    agent.write_text(STUB_AGENT, encoding="utf-8")
    model_lines = "\n".join(f"    {name}: {{}}" for name in models)
    test_lines = "\n".join(
        f"  - {{id: case-{i:02d}, weight: 1, task: {{message: hello {i}}}, "
        f"expected: 'ok'}}"
        for i in range(1, tests + 1)
    )
    path = tmp / "faultmatrix.yaml"
    path.write_text(
        f"""name: tiny
agent:
  command: [{json.dumps(sys.executable)}, {json.dumps(str(agent))}, "{{out}}"]
current: {{model: alpha}}
try:
  model:
{model_lines}
tests:
{test_lines}
needs:
  requests_per_month: 1000
  minimum_correct: {minimum_correct}
limits: {{budget_usd: {budget}, parallel: {parallel}, timeout_s: 60, max_runs: 200}}
""",
        encoding="utf-8",
    )
    return path


def test_plan_defaults_to_faultmatrix_yaml(tmp_path: Path, monkeypatch):
    _config_yaml(tmp_path)
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["plan"])

    assert res.exit_code == 0, res.output
    assert "configurations left: 2" in res.output
    assert (tmp_path / ".fault-matrix" / "matrix.json").is_file()


def test_run_defaults_to_faultmatrix_yaml_and_writes_results(tmp_path: Path, monkeypatch):
    _config_yaml(tmp_path)
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["run", "--yes"])

    assert res.exit_code == 0, f"{res.output}\n{res.exception}"
    results = json.loads((tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8"))
    assert results["outcome"] in ("RECOMMEND", "UNDECIDED", "NONE")
    # traces live under the config's own folder, not under .fault-matrix/.fault-matrix
    assert list((tmp_path / ".fault-matrix" / "runs").glob("*/*/case-*/0.json"))
    assert not (tmp_path / ".fault-matrix" / ".fault-matrix").exists()


def test_12_tests_at_095_say_not_enough_tests_and_never_ship(tmp_path: Path, monkeypatch):
    """Acceptance 6: a set too small for the bar says so and the outcome is never SHIP."""
    from fault_matrix.sizing import size_for_power

    _config_yaml(tmp_path, models=("alpha",), tests=12, minimum_correct=0.95)
    monkeypatch.chdir(tmp_path)

    plan = CliRunner().invoke(app, ["plan"])
    res = CliRunner().invoke(app, ["run", "--yes"])

    limit, alpha = 0.05, 0.05  # one metric must: 1 - 0.95, 0.05 / 1
    needed = -(-size_for_power(limit, (2 / 3) * limit, alpha) // 2)  # runs -> tests (2 race seeds)
    for output in (plan.output, res.output):
        assert "not enough tests to decide" in output
        assert f"needs about {needed} tests; you have 8" in output

    results = json.loads((tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8"))
    assert results["outcome"] != "RECOMMEND"
    assert (results.get("confirmation") or {}).get("verdict") != "SHIP"


def test_run_says_decidable_when_both_sets_certify(tmp_path: Path, monkeypatch):
    """40 tests at 0.9: both sets certify, so run prints the soft power line, not the strong one."""
    from fault_matrix.sizing import size_for_power

    _config_yaml(tmp_path, models=("alpha",), tests=40, minimum_correct=0.9)
    monkeypatch.chdir(tmp_path)

    plan = CliRunner().invoke(app, ["plan"])
    res = CliRunner().invoke(app, ["run", "--yes"])

    needed = -(-size_for_power(0.1, (2 / 3) * 0.1, 0.05) // 2)  # 0.1 = 1 - 0.9, one metric must
    for output in (plan.output, res.output):
        assert output.count("can be certified at this size") == 2
        assert "not enough tests to decide" not in output
        assert (
            "decidable, but only a clearly better option will pass: "
            f"about {needed} tests give an 80% chance when it is close"
        ) in output


def test_budget_flag_overrides_the_config_budget(tmp_path: Path, monkeypatch):
    # parallel 1 so the cost stop sees one measured run before the second batch
    _config_yaml(tmp_path, models=("alpha", "beta", "gamma"), parallel=1, budget=10.0)
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["run", "--stage", "smoke", "--budget", "0.0001"])

    assert res.exit_code == 3, f"{res.output}\n{res.exception}"
    assert "max_cost_usd limit reached" in res.output


def test_the_configured_budget_still_stops_without_the_flag(tmp_path: Path, monkeypatch):
    _config_yaml(tmp_path, models=("alpha", "beta", "gamma"), parallel=1)
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["run", "--stage", "smoke"])

    assert res.exit_code == 0, f"{res.output}\n{res.exception}"
    assert "3 runs started" in res.output


def test_a_json_argument_wins_over_the_yaml_default(tmp_path: Path, monkeypatch):
    _config_yaml(tmp_path)
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(
        app,
        [
            "plan",
            str(TOY_DIR / "matrix.json"),
            "--demand",
            str(TOY_DIR / "demand-safety.json"),
        ],
    )

    assert res.exit_code == 0, res.output
    assert "combinations: 625" in res.output
