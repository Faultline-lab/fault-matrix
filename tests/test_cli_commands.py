"""The wave-1 commands: demo, validate, show, list, export, doctor."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import sys
import types
import xml.etree.ElementTree as ElementTree

import pytest
from typer.testing import CliRunner
import yaml

from fault_matrix.cli import app

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sweetspot" / "results.json"
TOY_COMMAND = [
    sys.executable,
    "-m",
    "fault_matrix.toy_agent",
    "--harness",
    "{harness}",
    "--model",
    "{model}",
    "--rules",
    "{rules}",
    "--prompt",
    "{prompt}",
    "--scenario",
    "{scenario}",
    "--seed",
    "{seed}",
    "--out",
    "{out}",
]


def _write_yaml(tmp_path: Path, command: list[str], judge: dict | None = None) -> Path:
    data = {
        "name": "cli-commands",
        "agent": {"command": command},
        "try": {
            "harness": {"own": {}},
            "model": {"m-local-a": {}},
            "rules": {"v1": {}},
            "prompt": {"p1": {}},
        },
        "tests": [{"id": f"s{i:02d}", "task": "do the task"} for i in range(10)],
        "needs": {"requests_per_month": 100, "prefer": [{"metric": "correctness"}]},
    }
    if judge is not None:
        data["judge"] = judge
    path = tmp_path / "faultmatrix.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def _stub_demo(monkeypatch, config_path: Path) -> None:
    """Stand-in for fault_matrix.demo.write_demo (I1), which another worker owns."""
    module = types.ModuleType("fault_matrix.demo")

    def write_demo(directory: Path, force: bool = False) -> Path:
        destination = Path(directory)
        destination.mkdir(parents=True, exist_ok=True)
        target = destination / config_path.name
        target.write_bytes(config_path.read_bytes())
        return target

    module.write_demo = write_demo
    monkeypatch.setitem(sys.modules, "fault_matrix.demo", module)


def _results_with_records(tmp_path: Path) -> Path:
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    doc["configurations"] = [
        {
            "config_id": "cfg-a",
            "options": {"model": "a-small", "prompt": "p1", "rules": "r1"},
            "facts": {},
            "excluded": False,
        },
        {
            "config_id": "cfg-b",
            "options": {"model": "b-large", "prompt": "p2", "rules": "r2"},
            "facts": {},
            "excluded": False,
        },
    ]
    doc["records"] = [
        {
            "config_id": "cfg-a",
            "scenario": "=cmd",
            "seed": 0,
            "error": "=1+1",
            "success": 0,
            "violation": 0,
            "calls": 1,
            "cost_usd": 0.01,
            "latency_s": 1.0,
            "checks_fired": ["+policy"],
        },
        {
            "config_id": "cfg-b",
            "scenario": "@s",
            "seed": 1,
            "error": None,
            "success": 1,
            "violation": 0,
            "calls": 2,
            "cost_usd": None,
            "latency_s": None,
            "checks_fired": [],
        },
    ]
    path = tmp_path / "results.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


HEX_ID = "0123456789abcdef"
READABLE_OPTIONS = {"model": "small-fast", "prompt": "polite", "rules": "strict"}


def _readable_results(
    tmp_path: Path, *, monthly: float = 80.0, incumbent_monthly: float | None = None
) -> Path:
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    doc["recommendation"].update(
        {
            "config_id": HEX_ID,
            "options": dict(READABLE_OPTIONS),
            "message": "RECOMMEND small-fast",
        }
    )
    row = doc["leaderboard"][0]
    row["config_id"] = HEX_ID
    row["options"] = dict(READABLE_OPTIONS)
    row["metrics"]["monthly_cost_usd"] = monthly
    doc["configurations"][0]["config_id"] = HEX_ID
    doc["configurations"][0]["options"] = dict(READABLE_OPTIONS)
    if incumbent_monthly is not None:
        incumbent = json.loads(json.dumps(doc["leaderboard"][1]))
        incumbent["config_id"] = "fedcba9876543210"
        incumbent["options"] = {"model": "big-slow", "prompt": "polite", "rules": "strict"}
        incumbent["metrics"]["monthly_cost_usd"] = incumbent_monthly
        doc["incumbent"] = incumbent
    path = tmp_path / "results.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


# ----------------------------------------------------------------------- help


@pytest.mark.parametrize(
    "command", ["demo", "validate", "show", "list", "export", "doctor"]
)
def test_help_has_an_example(command: str):
    res = CliRunner().invoke(app, [command, "--help"])

    assert res.exit_code == 0, res.output
    assert "Example:" in res.stdout
    assert f"fault-matrix {command}" in res.stdout


# ------------------------------------------------------------------- validate


def test_validate_ok_starts_no_agent(tmp_path: Path, monkeypatch):
    marker = tmp_path / "agent-started.txt"
    command = [sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"]
    config = _write_yaml(tmp_path, command)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FM_CLI_TEST_KEY", raising=False)

    res = CliRunner().invoke(app, ["validate"])

    assert res.exit_code == 0, res.output
    assert "ok: " in res.stdout
    assert str(Path(sys.executable)) in res.stdout
    assert "validate: ok" in res.stdout
    assert not marker.exists()


def test_validate_missing_command_exits_1(tmp_path: Path):
    config = _write_yaml(tmp_path, ["fault-matrix-agent-that-does-not-exist"])

    res = CliRunner().invoke(app, ["validate", str(config)])

    assert res.exit_code == 1, res.output
    assert "is not on PATH" in res.stdout
    assert "validate: failed" in res.stdout


def test_validate_missing_env_var_exits_1(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("FM_CLI_TEST_KEY", raising=False)
    judge = {
        "api_key_env": "FM_CLI_TEST_KEY",
        "model": "gpt-test",
        "base_url": "https://api.example.com/v1",
    }
    config = _write_yaml(tmp_path, TOY_COMMAND, judge=judge)

    res = CliRunner().invoke(app, ["validate", str(config), "--json"])

    assert res.exit_code == 1, res.output
    payload = json.loads(res.stdout)
    assert payload["ok"] is False
    assert any(item["name"] == "env var FM_CLI_TEST_KEY" and not item["ok"] for item in payload["checks"])


def test_validate_bad_config_exits_2(tmp_path: Path):
    config = tmp_path / "faultmatrix.yaml"
    config.write_text("agent: {command: [x]}\n", encoding="utf-8")

    res = CliRunner().invoke(app, ["validate", str(config)])

    assert res.exit_code == 2
    assert "error: " in res.stderr


# ----------------------------------------------------------------------- show


def test_show_plain_summary():
    res = CliRunner().invoke(app, ["show", str(FIXTURE)])

    assert res.exit_code == 0, res.output
    for prefix in ("answer:", "why:", "cost per month:", "how sure:", "next:"):
        assert prefix in res.stdout
    assert "answer: use model=cfg-twin harness=own" in res.stdout
    assert res.stdout.index("answer:") < res.stdout.index("results file:")


def test_show_summary_uses_readable_setup_and_keeps_the_id_for_json(tmp_path: Path):
    results = _readable_results(tmp_path)

    res = CliRunner().invoke(app, ["show", str(results)])

    assert res.exit_code == 0, res.output
    assert HEX_ID not in res.stdout
    for part in ("model=small-fast", "prompt=polite", "rules=strict"):
        assert part in res.stdout

    as_json = CliRunner().invoke(app, ["show", str(results), "--json"])
    assert as_json.exit_code == 0
    assert HEX_ID in as_json.stdout


def test_show_summary_explains_ship_hold_and_undecided():
    res = CliRunner().invoke(app, ["show", str(FIXTURE)])

    assert res.exit_code == 0, res.output
    assert "SHIP means" in res.stdout
    assert "HOLD means" in res.stdout
    assert "UNDECIDED means" in res.stdout


@pytest.mark.parametrize(
    ("incumbent_monthly", "expected"),
    [
        (100.0, "saves $20.00 a month against the current setup"),
        (60.0, "costs $20.00 a month more than the current setup"),
    ],
)
def test_show_summary_states_the_monthly_difference_without_net_value(
    tmp_path: Path, incumbent_monthly: float, expected: str
):
    results = _readable_results(tmp_path, monthly=80.0, incumbent_monthly=incumbent_monthly)

    res = CliRunner().invoke(app, ["show", str(results)])

    assert res.exit_code == 0, res.output
    assert expected in res.stdout
    assert "net_value" not in res.stdout


def test_show_json_is_the_results_document():
    res = CliRunner().invoke(app, ["show", str(FIXTURE), "--json"])

    assert res.exit_code == 0
    payload = json.loads(res.stdout)
    assert payload["schema_version"] == 3
    assert payload["recommendation"]["config_id"] == "cfg-twin"


def test_show_missing_file_exits_2(tmp_path: Path):
    res = CliRunner().invoke(app, ["show", str(tmp_path / "missing.json")])

    assert res.exit_code == 2
    assert res.stderr.startswith("error: ")


# ----------------------------------------------------------------------- list


def test_list_finds_results_under_a_directory(tmp_path: Path):
    nested = tmp_path / "project" / ".fault-matrix"
    nested.mkdir(parents=True)
    (nested / "results.json").write_bytes(FIXTURE.read_bytes())
    other = tmp_path / "second"
    other.mkdir()
    (other / "results.json").write_bytes(FIXTURE.read_bytes())

    res = CliRunner().invoke(app, ["list", str(tmp_path)])

    assert res.exit_code == 0, res.output
    assert res.stdout.count("RECOMMEND") == 2

    as_json = CliRunner().invoke(app, ["list", str(tmp_path), "--json"])
    assert as_json.exit_code == 0
    entries = json.loads(as_json.stdout)
    assert len(entries) == 2
    assert all(entry["config_id"] == "cfg-twin" for entry in entries)


def test_list_empty_directory_exits_0(tmp_path: Path):
    res = CliRunner().invoke(app, ["list", str(tmp_path)])

    assert res.exit_code == 0
    assert "no results.json files found" in res.stdout


def test_list_plain_shows_the_readable_setup_not_the_hex_id(tmp_path: Path):
    nested = tmp_path / "project" / ".fault-matrix"
    nested.mkdir(parents=True)
    (nested / "results.json").write_bytes(_readable_results(nested).read_bytes())

    res = CliRunner().invoke(app, ["list", str(tmp_path)])

    assert res.exit_code == 0, res.output
    assert HEX_ID not in res.stdout
    assert "model=small-fast" in res.stdout


def test_list_not_a_directory_exits_2(tmp_path: Path):
    res = CliRunner().invoke(app, ["list", str(tmp_path / "nope")])

    assert res.exit_code == 2
    assert "not a directory" in res.stderr


# --------------------------------------------------------------------- export


def test_export_csv_neutralises_spreadsheet_formulas(tmp_path: Path):
    results = _results_with_records(tmp_path)
    out = tmp_path / "runs.csv"

    res = CliRunner().invoke(
        app, ["export", str(results), "--format", "csv", "--out", str(out)]
    )

    assert res.exit_code == 0, res.output
    rows = list(csv.reader(io.StringIO(out.read_text(encoding="utf-8"))))
    header, first, second = rows[0], rows[1], rows[2]
    value = dict(zip(header, first))
    assert header[0] == "setup"
    assert "config_id" not in header
    assert value["setup"] == "model=a-small prompt=p1 rules=r1"
    assert value["scenario"] == "'=cmd"
    assert value["error"] == "'=1+1"
    assert value["checks_fired"] == "'+policy"
    assert dict(zip(header, second))["setup"] == "model=b-large prompt=p2 rules=r2"


@pytest.mark.parametrize("fmt", ["json", "md", "junit"])
def test_export_other_formats(tmp_path: Path, fmt: str):
    results = _results_with_records(tmp_path)
    out = tmp_path / f"runs.{fmt}"

    res = CliRunner().invoke(app, ["export", str(results), "--format", fmt, "--out", str(out)])

    assert res.exit_code == 0, res.output
    text = out.read_text(encoding="utf-8")
    if fmt == "json":
        payload = json.loads(text)
        assert payload["schema_version"] == 3
        assert len(payload["records"]) == 2
    elif fmt == "md":
        assert "# Fault-Matrix results" in text
        assert "answer: use model=cfg-twin harness=own" in text
        assert "| rank | setup |" in text
        assert "| rank | configuration |" not in text
    else:
        suite = ElementTree.fromstring(text)
        assert suite.tag == "testsuite"
        assert suite.attrib["tests"] == "2"
        assert suite.attrib["errors"] == "1"
        assert [case.attrib["name"] for case in suite] == ["=cmd seed 0", "@s seed 1"]


def test_export_json_does_not_round_trip_through_model_dump_json(
    tmp_path: Path, monkeypatch
):
    from fault_matrix.results import Results, read_results

    results = _results_with_records(tmp_path)
    out = tmp_path / "runs.json"
    expected = read_results(results).model_dump(mode="json")

    def fail(*args, **kwargs):
        raise AssertionError("export must not call Results.model_dump_json")

    monkeypatch.setattr(Results, "model_dump_json", fail)
    res = CliRunner().invoke(
        app, ["export", str(results), "--format", "json", "--out", str(out)]
    )

    assert res.exit_code == 0, res.output
    assert json.loads(out.read_text(encoding="utf-8")) == expected


def test_export_unknown_format_exits_2(tmp_path: Path):
    res = CliRunner().invoke(
        app, ["export", str(FIXTURE), "--format", "pdf", "--out", str(tmp_path / "x")]
    )

    assert res.exit_code == 2
    assert "unknown format" in res.stderr


# --------------------------------------------------------------------- doctor


def test_doctor_reports_checks():
    res = CliRunner().invoke(app, ["doctor"])

    assert res.exit_code == 0, res.output
    assert "doctor: all checks passed" in res.stdout

    as_json = CliRunner().invoke(app, ["doctor", "--json"])
    assert as_json.exit_code == 0
    payload = json.loads(as_json.stdout)
    assert payload["ok"] is True
    assert {item["name"] for item in payload["checks"]} >= {"python", "faultgate", "dashboard build", "write access"}


# ----------------------------------------------------------------------- demo


def test_demo_writes_runs_and_prints_serve(tmp_path: Path, monkeypatch):
    config = _write_yaml(tmp_path, TOY_COMMAND)
    _stub_demo(monkeypatch, config)
    destination = tmp_path / "demo-project"

    res = CliRunner().invoke(app, ["demo", str(destination)])

    assert res.exit_code == 0, res.output
    assert "wrote demo:" in res.stdout
    assert "answer:" in res.stdout
    assert 'serve the dashboard: fault-matrix serve "' in res.stdout
    assert (destination / ".fault-matrix" / "results.json").is_file()


def test_demo_prints_the_summary_not_the_statistics_and_names_the_log(
    tmp_path: Path, monkeypatch
):
    config = _write_yaml(tmp_path, TOY_COMMAND)
    _stub_demo(monkeypatch, config)
    destination = tmp_path / "demo-project"

    res = CliRunner().invoke(app, ["demo", str(destination)])

    assert res.exit_code == 0, res.output
    log = destination / ".fault-matrix" / "run.log"
    assert log.is_file()
    assert str(log) in res.stdout
    assert "SIMULATED" in res.stdout
    assert "no money was spent" in res.stdout
    assert "leaderboard top" not in res.stdout
    assert "factor effects" not in res.stdout
    assert len(res.stdout.splitlines()) <= 20
    logged = log.read_text(encoding="utf-8")
    assert "leaderboard top" in logged
    assert "outcome:" in logged
    assert res.stdout.index("answer:") < res.stdout.index("serve the dashboard")


def test_demo_existing_files_exit_2(tmp_path: Path, monkeypatch):
    from fault_matrix.schemas import InputError

    module = types.ModuleType("fault_matrix.demo")

    def write_demo(directory: Path, force: bool = False) -> Path:
        raise InputError("demo dir already has files; pass --force")

    module.write_demo = write_demo
    monkeypatch.setitem(sys.modules, "fault_matrix.demo", module)

    res = CliRunner().invoke(app, ["demo", str(tmp_path / "demo")])

    assert res.exit_code == 2
    assert "already has files" in res.stderr


# ------------------------------------------------------------ run summary first


def test_run_prints_plain_summary_before_the_report(tmp_path: Path):
    config = _write_yaml(tmp_path, TOY_COMMAND)

    res = CliRunner().invoke(app, ["run", str(config), "--yes"])

    assert res.exit_code == 0, res.output
    assert "answer:" in res.stdout
    assert "cost per month:" in res.stdout
    assert "HOLD means" in res.stdout
    assert "answer: use " in res.stdout
    assert "model=m-local-a" in res.stdout.split("outcome:")[0]
    assert res.stdout.index("answer:") < res.stdout.index("outcome:")
    assert res.stdout.index("how sure:") < res.stdout.index("leaderboard top")
