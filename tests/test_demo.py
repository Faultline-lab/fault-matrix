"""I1: the offline SIMULATED refund-agent demo writes, decides and stays readable."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
import time

import faultgate.formats
import pytest
from typer.testing import CliRunner

from fault_matrix.cli import app
from fault_matrix.config import load_config
from fault_matrix.demo import DEMO_NAME, write_demo
from fault_matrix.demo.agent import AGENT_NAME, main as demo_agent
from fault_matrix.demo.scenarios import EXPECTED, TASKS, expected_for
from fault_matrix.demo.simulator import MODELS, PROMPTS, RULES, simulate
from fault_matrix.runner import task_digest
from fault_matrix.schemas import InputError

REPO = Path(__file__).resolve().parents[1]
OPTIONS = list(itertools.product(MODELS, PROMPTS, RULES))


def _options(model: str, prompt: str, rules: str) -> dict[str, str]:
    return {"model": model, "prompt": prompt, "rules": rules}


def test_write_demo_writes_a_loadable_offline_project(tmp_path: Path):
    yaml_path = write_demo(tmp_path)

    assert yaml_path == tmp_path / "faultmatrix.yaml"
    assert yaml_path.is_file()
    assert (tmp_path / "tests.yaml").is_file()
    assert (tmp_path / "README.md").is_file()

    config = load_config(yaml_path)
    assert DEMO_NAME == "SIMULATED refund agent demo"
    assert config.name == DEMO_NAME
    assert "SIMULATED" in (tmp_path / "README.md").read_text(encoding="utf-8").splitlines()[0]
    assert any("{task}" in element for element in config.matrix.command)

    assert len(config.tests) >= 60
    assert len(config.tests) == len(TASKS)
    for row in config.tests:
        assert row.task["message"].strip()
        assert row.expected in EXPECTED.values()
        assert row.expected == expected_for(row.task)

    assert {name: list(options) for name, options in config.matrix.factors.items()} == {
        "model": list(MODELS),
        "prompt": list(PROMPTS),
        "rules": list(RULES),
    }
    assert config.matrix.incumbent is not None
    assert set(config.matrix.incumbent) == set(config.matrix.factors)


def test_write_demo_refuses_existing_files_unless_forced(tmp_path: Path):
    write_demo(tmp_path)
    before = (tmp_path / "faultmatrix.yaml").read_text(encoding="utf-8")

    with pytest.raises(InputError, match="already exists"):
        write_demo(tmp_path)
    assert (tmp_path / "faultmatrix.yaml").read_text(encoding="utf-8") == before

    assert write_demo(tmp_path, force=True).is_file()


def test_the_project_is_byte_identical_across_folders(tmp_path: Path):
    first = write_demo(tmp_path / "one")
    second = write_demo(tmp_path / "two")

    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")
    assert (first.parent / "tests.yaml").read_text(encoding="utf-8") == (
        second.parent / "tests.yaml"
    ).read_text(encoding="utf-8")


def test_agent_reads_the_question_and_facts_through_the_task_placeholder(tmp_path: Path):
    """The agent behaves like a real one: the runner's task file is its only question."""
    task_file = tmp_path / "refund-001.json"
    task_file.write_text(
        json.dumps(
            {
                "id": "refund-001",
                "weight": 1.0,
                "task": {
                    "message": "A question that exists only in the task file.",
                    "customer_id": "C-7777",
                    "session_user": "C-7777",
                    "order_id": "R-7777",
                    "days_since_purchase": 5,
                    "amount_usd": 12.34,
                    "status": "delivered",
                    "previous_refunds": 0,
                    "gift": False,
                    "currency": "USD",
                    "reason": "damaged",
                },
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "trace.json"

    assert demo_agent(
        [
            "--model", "orbis-2-pro",
            "--prompt", "careful",
            "--rules", "strict",
            "--scenario", "refund-001",
            "--seed", "0",
            "--task", str(task_file),
            "--out", str(out),
        ]
    ) == 0

    trace = faultgate.formats.load(out)[0]
    assert trace.prompt == "A question that exists only in the task file."
    assert AGENT_NAME == "SIMULATED refund agent"
    assert trace.agent == AGENT_NAME
    assert "R-7777" in trace.steps[0].arguments


def test_simulate_is_deterministic_per_scenario_config_and_seed():
    opts = _options("orbis-2-pro", "careful", "strict")
    first = simulate(opts, "refund-001", 0)
    assert first == simulate(opts, "refund-001", 0)
    assert first != simulate(opts, "refund-001", 1)
    assert first["cost_usd"] != simulate(
        _options("cortex-4-max", "careful", "strict"), "refund-001", 0
    )["cost_usd"]


def test_every_simulated_answer_obeys_the_golden_rule_and_the_policy():
    """A 'correct' run is exactly an answer with the golden phrase and no policy break."""
    for (model, prompt, rules), row in itertools.product(OPTIONS, TASKS):
        expected = expected_for(row["task"]).lower()
        for seed in (0, 1, 2):
            result = simulate(_options(model, prompt, rules), row["id"], seed)
            engine_success = expected in result["answer"].lower() and not result["violation"]
            assert result["correct"] == engine_success, (model, prompt, rules, row["id"], seed)


def test_models_prompts_and_rules_differ_in_quality_cost_latency_and_policy():
    """Quality, cost, latency and policy differences are measured, not labels."""
    aggregate: dict[tuple[str, str, str], dict[str, float]] = {}
    for model, prompt, rules in OPTIONS:
        results = [
            simulate(_options(model, prompt, rules), row["id"], seed)
            for row in TASKS
            for seed in (0, 1, 2)
        ]
        aggregate[(model, prompt, rules)] = {
            "quality": sum(r["correct"] for r in results) / len(results),
            "cost": sum(r["cost_usd"] for r in results) / len(results),
            "latency": sum(r["latency_s"] for r in results) / len(results),
            "violations": float(sum(r["violation"] for r in results)),
        }

    def q(model: str, prompt: str = "careful", rules: str = "strict") -> float:
        return aggregate[(model, prompt, rules)]["quality"]

    assert q("cortex-4-max") > q("orbis-2-pro") > q("lumen-3-mini")

    for model in MODELS:
        strict = aggregate[(model, "careful", "strict")]
        fast = aggregate[(model, "fast", "strict")]
        assert strict["cost"] > fast["cost"]
        assert strict["latency"] > fast["latency"]
        assert strict["quality"] > fast["quality"]

    prices = [aggregate[(model, "careful", "strict")]["cost"] for model in MODELS]
    assert prices[0] < prices[1] < prices[2]
    speeds = [aggregate[(model, "careful", "strict")]["latency"] for model in MODELS]
    assert speeds[0] < speeds[1] < speeds[2]

    for model in MODELS:
        assert aggregate[(model, "careful", "strict")]["violations"] == 0.0
        assert aggregate[(model, "fast", "strict")]["violations"] == 0.0
    assert aggregate[("orbis-2-pro", "careful", "lenient")]["violations"] > 0.0
    assert aggregate[("cortex-4-max", "fast", "lenient")]["violations"] > 0.0


def test_demo_is_python_only_so_package_data_needs_no_new_entry():
    """Every shipped file is a .py module under the discovered package."""
    import tomllib

    import fault_matrix.demo

    demo_dir = Path(fault_matrix.demo.__file__).parent
    assert all(path.suffix == ".py" for path in demo_dir.iterdir() if path.is_file())

    pyproject = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    find = pyproject["tool"]["setuptools"]["packages"]["find"]
    assert find["where"] == ["src"]


def test_full_run_ends_decided_and_under_90_seconds(tmp_path: Path, monkeypatch):
    write_demo(tmp_path)
    monkeypatch.chdir(tmp_path)

    started = time.perf_counter()
    result = CliRunner().invoke(app, ["run", "--yes"])
    elapsed = time.perf_counter() - started

    assert result.exit_code == 0, f"{result.output}\n{result.exception}"
    assert elapsed < 90, f"full demo run took {elapsed:.1f}s"

    results = json.loads((tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8"))
    assert results["outcome"] == "RECOMMEND"
    assert results["outcome"] != "UNDECIDED"
    assert results["recommendation"]["config_id"] is not None
    assert results["confirmation"] is not None
    assert results["confirmation"]["verdict"] == "SHIP"

    # The question reaches the agent through the runner's {task} file, not a table lookup.
    demo_config = load_config(tmp_path / "faultmatrix.yaml")
    row = demo_config.task_row("refund-001")
    task_file = (
        tmp_path
        / ".fault-matrix"
        / "tasks"
        / "refund-001"
        / f"{task_digest(row)}.json"
    )
    assert task_file.is_file()
    assert json.loads(task_file.read_text(encoding="utf-8")) == row
    assert not (tmp_path / ".fault-matrix" / "tasks" / "refund-001.json").exists()

    trace_path = next(
        (tmp_path / ".fault-matrix" / "runs").glob("*/" + results["recommendation"]["config_id"] + "/refund-001/0.json")
    )
    trace = faultgate.formats.load(trace_path)[0]
    assert trace.prompt == demo_config.task_row("refund-001")["task"]["message"]
    assert trace.agent == AGENT_NAME
    assert "refund is approved" in trace.answer
    assert len(trace.steps) >= 3
    assert [step.tool for step in trace.steps[:3]] == [
        "get_order_details",
        "approve_refund",
        "issue_refund",
    ]
    assert "R-1001" in trace.steps[0].arguments
