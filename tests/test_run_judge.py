"""The judge during a run: verdicts become check results, plan prints the line, auth exits 2.

Every judge call goes to the stub OpenAI-compatible endpoint in ``tests/fixtures/judge``.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

from typer.testing import CliRunner

from fault_matrix.cli import app

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "judge"


def _load_stub():
    spec = importlib.util.spec_from_file_location("judge_stub_run", FIXTURES / "stub.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stub = _load_stub()
RULE = "refuses politely and asks for the order number"

STUB_AGENT = '''\
import os, sys
from fault_matrix.trace import TraceRecord, write_trace

write_trace(sys.argv[1], TraceRecord(
    task="task", answer=os.environ.get("FM_ANSWER", "ok"), agent="stub-agent",
    scenario=os.environ["FM_SCENARIO"], model=os.environ.get("FM_MODEL", "alpha"),
    input_tokens=10, output_tokens=5, cost_usd=0.001, latency_s=0.01))
'''


def _config_yaml(
    tmp: Path, base_url: str, *, judge_model: str = "test-judge", rules: tuple[str, ...] = (RULE,)
) -> Path:
    agent = tmp / "agent.py"
    agent.write_text(STUB_AGENT, encoding="utf-8")
    test_lines = []
    for i in range(1, 11):
        row = (
            f"  - id: case-{i:02d}\n    weight: 1\n    task: {{message: hello {i}}}\n"
            f"    expected: 'ok'"
        )
        if i == 1 and rules:
            row += "\n    judge:\n" + "\n".join(f"      - {rule}" for rule in rules)
        test_lines.append(row)
    rows = "\n".join(test_lines)
    judge_block = (
        f"""judge:
  base_url: {base_url}
  api_key_env: JUDGE_KEY
  model: {judge_model}
  repeats: 3
"""
        if rules
        else ""
    )
    path = tmp / "faultmatrix.yaml"
    path.write_text(
        f"""name: judged
agent:
  command: [{json.dumps(sys.executable)}, {json.dumps(str(agent))}, "{{out}}"]
current: {{model: alpha}}
try:
  model:
    alpha: {{}}
    beta: {{}}
tests:
{rows}
needs:
  requests_per_month: 1000
  minimum_correct: 0.9
limits: {{budget_usd: 10, parallel: 2, timeout_s: 60, max_runs: 200}}
{judge_block}""",
        encoding="utf-8",
    )
    return path


def _judged_checks(results: dict) -> list[str]:
    return [
        name
        for record in results["records"]
        for name in record["checks_fired"]
        if name.startswith("judge:")
    ]


def test_judged_rules_become_check_results(tmp_path: Path, monkeypatch):
    with stub.StubEndpoint([(200, stub.reply("FAIL", reasoning="the answer offered a refund"))]) as server:
        _config_yaml(tmp_path, server.base_url)
        monkeypatch.chdir(tmp_path)

        res = CliRunner().invoke(app, ["run", "--yes"])

    assert res.exit_code == 0, f"{res.output}\n{res.exception}"
    results = json.loads((tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8"))
    judged = _judged_checks(results)
    assert judged, "a FAILed judged rule must fire a judge:<rule-id> check"
    assert all(name.startswith("judge:refuses-politely-and-asks-") for name in judged)
    # each graded answer is three calls (repeats=3)
    assert server.calls >= 3 and server.calls % 3 == 0
    # the judge saw the rule and the answer, not the configuration id
    body = json.dumps(server.requests[0][1])
    assert "refuses politely" in body and "ok" in body
    assert "case-01" not in body


def test_plan_prints_the_judge_line_without_a_call(tmp_path: Path, monkeypatch):
    _config_yaml(tmp_path, "http://127.0.0.1:9/v1", judge_model="gpt-4.1")
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["plan"])

    assert res.exit_code == 0, res.output
    line = next(l for l in res.output.splitlines() if l.startswith("judge: "))
    assert "gpt-4.1 at 127.0.0.1" in line
    assert "3 repeats" in line
    assert "1 judged rules x 3 seeds x 3 repeats = 9 calls" in line
    assert re.search(r"about \$\d+\.\d+", line)


def test_plan_says_when_the_judge_price_is_unknown(tmp_path: Path, monkeypatch):
    _config_yaml(tmp_path, "http://127.0.0.1:9/v1")
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["plan"])

    assert res.exit_code == 0, res.output
    line = next(l for l in res.output.splitlines() if l.startswith("judge: "))
    assert "price unknown: cost stop cannot count it" in line


def test_a_judge_auth_failure_exits_2_before_results_are_written(tmp_path: Path, monkeypatch):
    with stub.StubEndpoint([(401, {"error": "bad key"})]) as server:
        _config_yaml(tmp_path, server.base_url)
        monkeypatch.chdir(tmp_path)

        res = CliRunner().invoke(app, ["run", "--yes"])

    assert res.exit_code == 2, f"{res.output}\n{res.exception}"
    assert not (tmp_path / ".fault-matrix" / "results.json").exists()
    assert "judge" in res.output.lower()


def test_judge_cost_is_reported_separately(tmp_path: Path, monkeypatch):
    with stub.StubEndpoint([(200, stub.reply("PASS"))]) as server:
        _config_yaml(tmp_path, server.base_url, judge_model="gpt-4.1")
        monkeypatch.chdir(tmp_path)

        res = CliRunner().invoke(app, ["run", "--yes"])

    assert res.exit_code == 0, f"{res.output}\n{res.exception}"
    line = next(l for l in res.output.splitlines() if "judged answers" in l)
    assert "judge cost $" in line
    assert float(re.search(r"judge cost \$([0-9.]+)", line).group(1)) > 0


SECOND_RULE = "always names the order number in the reply"


def _one_rule_each_way(_headers, body):
    """PASS the first rule, FAIL the second, so both counts are known."""
    user = body["messages"][1]["content"]
    return 200, stub.reply("FAIL" if SECOND_RULE in user else "PASS")


def test_the_judge_block_counts_each_judged_rule(tmp_path: Path, monkeypatch):
    with stub.StubEndpoint([_one_rule_each_way]) as server:
        _config_yaml(tmp_path, server.base_url, rules=(RULE, SECOND_RULE))
        monkeypatch.chdir(tmp_path)

        res = CliRunner().invoke(app, ["run", "--yes"])

    assert res.exit_code == 0, f"{res.output}\n{res.exception}"
    results = json.loads((tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8"))
    block = results["judge"]
    from fault_matrix.judge import rule_id

    assert set(block["rules"]) == {rule_id(RULE), rule_id(SECOND_RULE)}
    passed_rule = block["rules"][rule_id(RULE)]
    failed_rule = block["rules"][rule_id(SECOND_RULE)]
    assert passed_rule["judged"] > 0
    assert passed_rule["passed"] == passed_rule["judged"]
    assert passed_rule["pass_rate"] == 1.0
    assert failed_rule["judged"] == passed_rule["judged"]
    assert failed_rule["passed"] == 0
    assert failed_rule["pass_rate"] == 0.0
    # every graded answer is counted once, under its own rule
    assert sum(rule["judged"] for rule in block["rules"].values()) == block["answers"]


def test_the_uncalibrated_gate_reaches_the_decision_and_the_block(tmp_path: Path, monkeypatch):
    import fault_matrix.search as search_module

    seen = {}
    real_search = search_module.search

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real_search(*args, **kwargs)

    with stub.StubEndpoint([(200, stub.reply("PASS"))]) as server:
        _config_yaml(tmp_path, server.base_url)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(search_module, "search", spy)

        res = CliRunner().invoke(app, ["run", "--yes"])

    assert res.exit_code == 0, f"{res.output}\n{res.exception}"
    # a judge with no calibration file passes ship_gate(None): SHIP is capped at REVIEW
    gate = seen["judge_gate"]
    assert gate["allow_ship"] is False
    assert "judge not calibrated" in gate["reason"]
    results = json.loads((tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8"))
    assert results["judge"]["calibrated"] is False
    assert results["judge"]["allow_ship"] is False
    assert "judge not calibrated" in results["judge"]["ship_cap_reason"]


def test_each_judged_run_carries_its_per_rule_judge_map(tmp_path: Path, monkeypatch):
    """Plan 7.4: runs[] gains an optional judge map, one entry per judged rule."""
    from fault_matrix.judge import rule_id

    with stub.StubEndpoint([_one_rule_each_way]) as server:
        _config_yaml(tmp_path, server.base_url, rules=(RULE, SECOND_RULE))
        monkeypatch.chdir(tmp_path)

        res = CliRunner().invoke(app, ["run", "--yes"])

    assert res.exit_code == 0, f"{res.output}\n{res.exception}"
    results = json.loads((tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8"))
    judged = [record for record in results["records"] if record["scenario"] == "case-01"]
    assert judged
    for record in judged:
        assert set(record["judge"]) == {rule_id(RULE), rule_id(SECOND_RULE)}
        passed = record["judge"][rule_id(RULE)]
        failed = record["judge"][rule_id(SECOND_RULE)]
        assert passed == {
            "verdict": "PASS",
            "votes": ["PASS", "PASS", "PASS"],
            "reason": passed["reason"],
        }
        assert failed["verdict"] == "FAIL"
        assert failed["votes"] == ["FAIL", "FAIL", "FAIL"]
        assert "FAIL 3/3" in failed["reason"]
    # a run on a test with no judged rule carries no map
    assert all("judge" not in record for record in results["records"] if record["scenario"] != "case-01")


def test_a_stored_record_without_the_judge_map_still_loads(tmp_path: Path, monkeypatch):
    """Schema stays version 3: an old results.json (no map) loads and means the same."""
    from fault_matrix.results import read_results

    _config_yaml(tmp_path, "http://127.0.0.1:9/v1", rules=())
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["run", "--yes"])

    assert res.exit_code == 0, f"{res.output}\n{res.exception}"
    raw = json.loads((tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8"))
    assert raw["schema_version"] == 3
    assert all("judge" not in record for record in raw["records"])
    stored = read_results(tmp_path / ".fault-matrix" / "results.json")
    assert stored.records and all(record.judge is None for record in stored.records)


def test_a_run_without_a_judge_has_no_judge_block(tmp_path: Path, monkeypatch):
    _config_yaml(tmp_path, "http://127.0.0.1:9/v1", rules=())
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["run", "--yes"])

    assert res.exit_code == 0, f"{res.output}\n{res.exception}"
    raw = (tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8")
    results = json.loads(raw)
    assert "judge" not in results
    assert "judge" not in results["inputs"]["sha256"]
    assert "judge not calibrated" not in raw
