"""`fault-matrix init`: the four questions, the optional judge, --yes, --force, --from.

The wizard's output is checked as the plan's `needs` mapping (section 2.2) without
importing config.py (another worker's file); the integrator's load-through test
(`config.load_config` over the written file) is listed in the report.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

from typer.testing import CliRunner
import pytest
import yaml

from fault_matrix.cli import app
from fault_matrix.demand import Demand

PROMPTFOO_NAMES = ("promptfooconfig.yaml", "promptfooconfig.yml", "promptfooconfig.json")


def _invoke(tmp_path: Path, args: list[str], answers: str = ""):
    out = tmp_path / "faultmatrix.yaml"
    return CliRunner().invoke(app, ["init", "--out", str(out), *args], input=answers)


def _doc(tmp_path: Path) -> dict:
    return yaml.safe_load((tmp_path / "faultmatrix.yaml").read_text(encoding="utf-8"))


def _demand(needs: dict) -> Demand:
    """A Demand from a `needs` section, mapped as plan section 2.2 maps it."""
    must: list[dict] = []
    if "data_may_go" in needs:
        must.append({"fact": "residency", "in": needs["data_may_go"]})
    if "minimum_correct" in needs:
        must.append({"metric": "correctness", "min": needs["minimum_correct"]})
    money = needs.get("money") or {}
    return Demand.model_validate(
        {
            "volume_per_month": needs["requests_per_month"],
            "must": must,
            "prefer": [{"metric": "net_value_per_month"}],
            "money": {
                "value_per_success_usd": money.get("success_usd", 1.0),
                "cost_per_failure_usd": money.get("failure_usd", 0.2),
                "cost_per_violation_usd": money.get("rule_break_usd", 50.0),
            },
        }
    )


# --------------------------------------------------------------- answers → needs


def test_answers_become_needs_and_parse_as_a_demand(tmp_path: Path):
    res = _invoke(tmp_path, [], answers="25000\n0.95\neu\n75\n\n")
    assert res.exit_code == 0, res.output

    doc = _doc(tmp_path)
    needs = doc["needs"]
    assert needs["requests_per_month"] == 25000
    assert needs["minimum_correct"] == 0.95
    assert needs["data_may_go"] == ["eu"]
    assert needs["money"]["rule_break_usd"] == 75
    assert "judge" not in doc
    placeholders = set(re.findall(r"\{([A-Za-z0-9_.-]+)\}", " ".join(doc["agent"]["command"])))
    assert placeholders == {"scenario", "seed", "out"}  # the starter agent reads no test row

    demand = _demand(needs)
    assert demand.volume_per_month == 25000
    assert demand.must[0].in_ == ["eu"]
    assert demand.must[1].min == 0.95
    assert demand.money is not None and demand.money.cost_per_violation_usd == 75


def test_anywhere_writes_no_data_rule(tmp_path: Path):
    res = _invoke(tmp_path, [], answers="10000\n0.90\nanywhere\n50\n\n")
    assert res.exit_code == 0, res.output
    assert "data_may_go" not in _doc(tmp_path)["needs"]


# ------------------------------------------------------------------- --yes/--force


def test_yes_writes_the_defaults_without_stdin(tmp_path: Path):
    res = _invoke(tmp_path, ["--yes"], answers="")
    assert res.exit_code == 0, res.output

    doc = _doc(tmp_path)
    needs = doc["needs"]
    assert needs["requests_per_month"] == 10000
    assert needs["minimum_correct"] == 0.90
    assert "data_may_go" not in needs
    assert needs["money"]["rule_break_usd"] == 50
    assert "judge" not in doc


def test_existing_file_exits_1_without_force_and_force_overwrites(tmp_path: Path):
    assert _invoke(tmp_path, ["--yes"]).exit_code == 0
    path = tmp_path / "faultmatrix.yaml"
    before = path.read_bytes()

    second = _invoke(tmp_path, ["--yes"])
    assert second.exit_code == 1
    assert path.read_bytes() == before

    forced = _invoke(tmp_path, ["--yes", "--force"], answers="")
    assert forced.exit_code == 0
    assert _doc(tmp_path)["needs"]["requests_per_month"] == 10000


def test_force_overwrites_an_edited_file(tmp_path: Path):
    path = tmp_path / "faultmatrix.yaml"
    path.write_text("name: hand-written\n", encoding="utf-8")
    forced = _invoke(tmp_path, ["--yes", "--force"])
    assert forced.exit_code == 0
    assert "name" not in _doc(tmp_path)


# ---------------------------------------------------------------------- the judge


def test_answered_judge_writes_its_three_keys_and_nothing_else(tmp_path: Path):
    answers = (
        "10000\n0.90\nanywhere\n50\n"
        "https://judge.example/v1\nJUDGE_API_KEY\njudge-model\n"
    )
    res = _invoke(tmp_path, [], answers=answers)
    assert res.exit_code == 0, res.output
    assert _doc(tmp_path)["judge"] == {
        "base_url": "https://judge.example/v1",
        "api_key_env": "JUDGE_API_KEY",
        "model": "judge-model",
    }


def test_skipped_judge_writes_no_judge_block(tmp_path: Path):
    res = _invoke(tmp_path, [], answers="10000\n0.90\nanywhere\n50\nnone\n")
    assert res.exit_code == 0, res.output
    assert "judge" not in _doc(tmp_path)


# ------------------------------------------------------------ what init writes


def test_nothing_is_written_outside_out(tmp_path: Path):
    out = tmp_path / "cfg" / "faultmatrix.yaml"
    res = CliRunner().invoke(app, ["init", "--out", str(out), "--yes"])
    assert res.exit_code == 0, res.output
    written = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")}
    # The starter agent is written next to the yaml (inside --out's folder), never elsewhere.
    assert written == {
        "cfg",
        "cfg/faultmatrix.yaml",
        "cfg/run_agent.py",
    }


def test_yes_writes_a_config_that_loads_plans_and_runs(tmp_path: Path, monkeypatch):
    """Acceptance 1 (no-edit half): `init --yes` leaves a config that plan and run accept."""
    from fault_matrix.config import load_config

    res = _invoke(tmp_path, ["--yes"])
    assert res.exit_code == 0, res.output
    path = tmp_path / "faultmatrix.yaml"

    config = load_config(path)
    assert len(config.tests) >= 10  # the split refuses fewer than 10 scenarios
    assert "unknown placeholder" not in res.output
    assert (tmp_path / "run_agent.py").is_file()

    monkeypatch.chdir(tmp_path)
    plan = CliRunner().invoke(app, ["plan", str(path)])
    assert plan.exit_code == 0, plan.output

    run = CliRunner().invoke(app, ["run", str(path), "--yes", "--budget", "0.01"])
    results_path = tmp_path / ".fault-matrix" / "results.json"
    assert results_path.is_file(), run.output
    results = json.loads(results_path.read_text(encoding="utf-8"))
    assert results["outcome"] in ("RECOMMEND", "UNDECIDED", "NONE", "PROVISIONAL")


def test_existing_promptfoo_config_is_offered(tmp_path: Path):
    (tmp_path / PROMPTFOO_NAMES[0]).write_text("prompts: [prompt.txt]\n", encoding="utf-8")
    res = _invoke(tmp_path, ["--yes"])
    assert res.exit_code == 0, res.output
    assert "--from promptfoo" in res.output


# ------------------------------------------------------------------------- --from


def test_from_unknown_tool_exits_2(tmp_path: Path):
    res = CliRunner().invoke(
        app, ["init", "--from", "nosuchtool", "source.yaml", "--out", str(tmp_path)]
    )
    assert res.exit_code == 2
    assert "nosuchtool" in res.stderr


def test_from_without_a_source_exits_2(tmp_path: Path):
    res = CliRunner().invoke(app, ["init", "--from", "promptfoo", "--out", str(tmp_path)])
    assert res.exit_code == 2
    assert "source" in res.stderr


def test_from_dispatches_to_the_importer_and_keeps_its_exit_code(tmp_path: Path, monkeypatch):
    """The contract an importer must meet: main(argv) -> int."""
    seen: list[list[str]] = []

    class FakeImporter:
        @staticmethod
        def main(argv: list[str]) -> int:
            seen.append(argv)
            return 0

    monkeypatch.setitem(sys.modules, "fault_matrix.importers.fake", FakeImporter)
    real_find_spec = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *a, **k: (
            object() if name == "fault_matrix.importers.fake" else real_find_spec(name, *a, **k)
        ),
    )
    out = tmp_path / "imported"
    res = CliRunner().invoke(
        app, ["init", "--from", "fake", "src.yaml", "--out", str(out), "--force"]
    )
    assert res.exit_code == 0, res.output
    # No --force: no importer's parser declares it (they always overwrite their own files), and
    # argparse exits 2 on an unknown flag.
    assert seen == [["src.yaml", "--out", str(out)]]


# --------------------------------------- --from reaches every importer (integration)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.mark.parametrize(
    "tool, source",
    [
        ("promptfoo", Path(__file__).resolve().parents[1] / "examples" / "promptfoo" / "promptfooconfig.yaml"),
        ("inspect", FIXTURES / "inspect" / "log-dump.json"),
        ("langfuse", FIXTURES / "langfuse" / "traces.json"),
        ("braintrust", FIXTURES / "braintrust" / "dataset.json"),
        ("langsmith", FIXTURES / "langsmith" / "dataset.json"),
    ],
)
def test_from_reaches_each_importers_own_main(tmp_path: Path, tool, source):
    """The real importer module, not a fake one: the file it writes is the proof."""
    out = tmp_path / "out"
    res = CliRunner().invoke(app, ["init", "--from", tool, str(source), "--out", str(out)])

    assert res.exit_code in (0, 1), res.output  # 1 = lost assertions, files written anyway
    assert (out / "faultmatrix.yaml").is_file(), res.output
    assert (out / "tests.csv").is_file()
    assert (out / "import-report.md").is_file()
    assert yaml.safe_load((out / "faultmatrix.yaml").read_text(encoding="utf-8"))["tests"]
