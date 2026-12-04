"""Tests for M3 run wiring: --searcher smac/random, the relaunch, auto, and results.searcher."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import types

import pytest
from typer.testing import CliRunner

from fault_matrix import auto
from fault_matrix.cli import _relaunch, app
from fault_matrix.results import read_results

NOT_INSTALLED = 'SMAC3 is not installed: pip install "fault-matrix[smac]"'


def _toy_project(tmp_path: Path) -> tuple[Path, Path]:
    """One configuration on the toy agent over 10 scenarios: a full run in a few seconds."""
    (tmp_path / "scenarios.json").write_text(
        json.dumps([{"id": f"s{i:02d}"} for i in range(10)]), encoding="utf-8"
    )
    matrix = tmp_path / "matrix.json"
    matrix.write_text(
        json.dumps(
            {
                "command": [
                    sys.executable,
                    "-m",
                    "fault_matrix.toy_agent",
                    "--harness", "{harness}",
                    "--model", "{model}",
                    "--rules", "{rules}",
                    "--prompt", "{prompt}",
                    "--scenario", "{scenario}",
                    "--seed", "{seed}",
                    "--out", "{out}",
                ],
                "factors": {
                    "harness": {"own": {}},
                    "model": {"m-local-a": {}},
                    "rules": {"v1": {}},
                    "prompt": {"p1": {}},
                },
                "scenarios": "scenarios.json",
            }
        ),
        encoding="utf-8",
    )
    demand = tmp_path / "demand.json"
    demand.write_text(
        json.dumps({"volume_per_month": 1000, "prefer": [{"metric": "correctness"}]}),
        encoding="utf-8",
    )
    return matrix, demand


def _fake_spec(monkeypatch, found: bool) -> None:
    real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *a, **k: (object() if found else None)
        if name == "smac"
        else real(name, *a, **k),
    )


def _stub_searcher(name: str, made: list) -> type:
    """A Searcher whose only batch is empty and whose finalist is its first config."""

    class Stub:
        def __init__(self, config_ids, *args, **kwargs):
            made.append({"ids": list(config_ids), "args": args, "kwargs": kwargs})
            self.config_ids = list(config_ids)
            self.done = False
            self.stop_reason = None
            self.seconds_per_trial = None
            self.closed = False

        def ask(self):
            self.done = True
            self.stop_reason = "nothing new to propose"
            return []

        def tell(self, records):  # pragma: no cover - no batch is asked
            raise AssertionError("no batch was asked")

        def stop(self, reason):
            self.done = True
            self.stop_reason = reason

        def finalists(self):
            return self.config_ids[:1]

        def log(self):
            return {
                config_id: {"status": "never proposed", "round": None, "reason": "never proposed"}
                for config_id in self.config_ids
            }

        def close(self):
            self.closed = True

    Stub.name = name
    Stub.version = None
    return Stub


def _install(monkeypatch, module_name: str, class_name: str, stub: type) -> None:
    module = types.ModuleType(module_name)
    setattr(module, class_name, stub)
    monkeypatch.setitem(sys.modules, module_name, module)


# ------------------------------------------------------------------ auto choices


def test_auto_no_threshold_runs_racing(monkeypatch):
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", None)
    assert auto.choose(350, True) == ("racing", "auto: no threshold set (racing)", None)


def test_auto_at_or_below_threshold_runs_racing(monkeypatch):
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", 256)
    assert auto.choose(256, True) == (
        "racing",
        "auto: 256 configurations <= threshold 256",
        None,
    )


def test_auto_above_threshold_runs_smac(monkeypatch):
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", 256)
    assert auto.choose(3000, True) == (
        "smac",
        "auto: 3000 configurations > threshold 256",
        None,
    )


def test_auto_above_threshold_without_the_extra_warns_once(monkeypatch):
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", 16)
    assert auto.choose(350, False) == (
        "racing",
        "auto: 350 configurations > threshold 16",
        "warning: auto chose smac but SMAC3 is not installed; using racing",
    )


# ------------------------------------------------------------------ relaunch


def test_relaunch_runs_the_same_command_in_a_child(monkeypatch):
    """The helper alone builds the child argv and env; one direct call, no CLI."""
    calls = []
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return types.SimpleNamespace(returncode=7)

    monkeypatch.setattr("fault_matrix.cli.subprocess.run", fake_run)

    assert _relaunch(["run", "m.json", "--yes"]) == 7
    args, kwargs = calls[0]
    assert args == [
        sys.executable,
        "-c",
        "from fault_matrix.cli import app; app()",
        "run",
        "m.json",
        "--yes",
    ]
    assert kwargs["env"]["PYTHONHASHSEED"] == "0"
    assert set(kwargs) == {"env"}, "stdio must be inherited"


def test_smac_relaunches_the_same_command_under_hashseed_zero(tmp_path: Path, monkeypatch):
    matrix, demand = _toy_project(tmp_path)
    calls = []
    argv = ["fault-matrix", "run", str(matrix), "--demand", str(demand), "--searcher", "smac", "--yes"]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    _fake_spec(monkeypatch, found=True)

    def fake_relaunch(args):
        calls.append(args)
        return 7

    monkeypatch.setattr("fault_matrix.cli._relaunch", fake_relaunch)

    res = CliRunner().invoke(app, argv[1:])

    assert res.exit_code == 7
    assert calls == [argv[1:]]
    # Relaunch happens before smoke: nothing ran.
    assert not (tmp_path / ".fault-matrix").exists()


def test_no_relaunch_when_hashseed_is_already_zero(tmp_path: Path, monkeypatch):
    matrix, demand = _toy_project(tmp_path)
    monkeypatch.setenv("PYTHONHASHSEED", "0")
    _fake_spec(monkeypatch, found=False)
    monkeypatch.setattr(
        "fault_matrix.cli._relaunch", lambda *a, **k: pytest.fail("must not relaunch")
    )

    res = CliRunner().invoke(
        app, ["run", str(matrix), "--demand", str(demand), "--searcher", "smac", "--yes"]
    )

    assert res.exit_code == 2
    assert res.stderr.strip() == NOT_INSTALLED


def test_auto_relaunches_only_once_it_chooses_smac(tmp_path: Path, monkeypatch):
    matrix, demand = _toy_project(tmp_path)
    argv = ["fault-matrix", "run", str(matrix), "--demand", str(demand), "--searcher", "auto", "--yes"]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", 0)
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    _fake_spec(monkeypatch, found=True)
    calls = []

    def fake_relaunch(args):
        calls.append(args)
        return 0

    monkeypatch.setattr("fault_matrix.cli._relaunch", fake_relaunch)

    res = CliRunner().invoke(app, argv[1:])

    assert res.exit_code == 0
    assert calls == [argv[1:]]
    # Smoke ran before auto chose smac, so smoke.json was written.
    assert (tmp_path / ".fault-matrix" / "smoke.json").exists()


# ------------------------------------------------------------------ full runs


def test_random_searcher_runs_with_the_real_class(tmp_path: Path, monkeypatch):
    """No stub: the real RandomSearcher over a toy copy must run and write results.json."""
    matrix, demand = _toy_project(tmp_path)
    doc = json.loads(matrix.read_text(encoding="utf-8"))
    doc["limits"] = {"max_runs": 200, "parallel": 1, "timeout_s": 60}
    matrix.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    monkeypatch.setattr(
        "fault_matrix.cli._relaunch", lambda *a, **k: pytest.fail("random must not relaunch")
    )

    res = CliRunner().invoke(
        app, ["run", str(matrix), "--demand", str(demand), "--searcher", "random", "--yes"]
    )

    assert res.exit_code in (0, 3), res.stdout[-3000:] + res.stderr[-3000:]
    results = read_results(tmp_path / ".fault-matrix" / "results.json")
    assert results.searcher is not None
    assert results.searcher.name == "random"
    assert results.searcher.reason == "--searcher random"
    assert results.searcher.seed == 0  # the matrix's default search seed
    assert results.counts.runs_race > 0, "the real searcher proposed nothing"
    assert "finalist" in {entry["status"] for entry in results.search_log.values()}
    # One configuration is all this toy has: the run says so instead of implying a comparison.
    warning = (
        "only one configuration was fully measured: no comparison between configurations "
        "backs this recommendation"
    )
    assert warning in results.warnings
    assert warning in res.stdout + res.stderr


def test_auto_smac_relaunch_happens_before_the_prompt(tmp_path: Path, monkeypatch):
    """Without --yes the parent relaunches instead of asking; the child asks once."""
    matrix, demand = _toy_project(tmp_path)
    argv = ["fault-matrix", "run", str(matrix), "--demand", str(demand), "--searcher", "auto"]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", 0)
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    _fake_spec(monkeypatch, found=True)
    monkeypatch.setattr("fault_matrix.cli._stdin_is_interactive", lambda: True)
    prompts: list[str] = []

    def fake_input(text=""):
        prompts.append(text)
        return "y"

    monkeypatch.setattr("builtins.input", fake_input)
    calls: list[list[str]] = []
    monkeypatch.setattr(
        "fault_matrix.cli._relaunch", lambda args: (calls.append(args), 0)[1]
    )

    res = CliRunner().invoke(app, argv[1:], input="y\n")

    assert res.exit_code == 0, res.stdout[-3000:] + res.stderr[-3000:]
    assert calls == [argv[1:]]
    assert prompts == [], "the parent must relaunch before asking; the child asks once"


def test_smac_searcher_gets_the_contract_arguments(tmp_path: Path, monkeypatch):
    matrix, demand = _toy_project(tmp_path)
    made: list = []
    stub = _stub_searcher("smac", made)
    stub.version = "2.4.1"
    _install(monkeypatch, "fault_matrix.smac_search", "SmacSearcher", stub)
    monkeypatch.setenv("PYTHONHASHSEED", "0")
    _fake_spec(monkeypatch, found=True)

    res = CliRunner().invoke(
        app, ["run", str(matrix), "--demand", str(demand), "--searcher", "smac", "--yes"]
    )

    assert res.exit_code == 0, res.stderr
    assert res.stdout.count("searcher: smac (--searcher smac)") == 1
    assert made, "the smac searcher was never built"
    kwargs = made[0]["kwargs"]
    smac_dir = tmp_path / ".fault-matrix" / "smac"
    assert kwargs["output_dir"] == smac_dir
    assert kwargs["log_file"] == smac_dir / "smac.log"
    assert kwargs["batch"] == 4  # limits.parallel default
    assert kwargs["n_trials"] is None  # limits.max_runs default
    scenarios = (tmp_path / "scenarios.json").read_bytes()
    assert kwargs["name"] == hashlib.sha256(
        matrix.read_bytes() + demand.read_bytes() + scenarios
    ).hexdigest()[:16]
    results = read_results(tmp_path / ".fault-matrix" / "results.json")
    assert results.searcher is not None
    assert (results.searcher.name, results.searcher.version) == ("smac", "2.4.1")
    assert results.searcher.reason == "--searcher smac"


def test_auto_default_no_threshold_runs_racing_without_relaunch(tmp_path: Path, monkeypatch):
    matrix, demand = _toy_project(tmp_path)
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", None)
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    monkeypatch.setattr(
        "fault_matrix.cli._relaunch", lambda *a, **k: pytest.fail("racing must not relaunch")
    )

    res = CliRunner().invoke(
        app, ["run", str(matrix), "--demand", str(demand), "--searcher", "auto", "--yes"]
    )

    assert res.exit_code == 0, res.stderr
    assert res.stderr.strip() == ""
    assert res.stdout.count("searcher: racing (auto: no threshold set (racing))") == 1
    results = read_results(tmp_path / ".fault-matrix" / "results.json")
    assert results.searcher is not None
    assert (results.searcher.name, results.searcher.version) == ("racing", None)
    assert results.searcher.reason == "auto: no threshold set (racing)"
    assert {entry["status"] for entry in results.search_log.values()} == {"survived"}


def test_auto_falls_back_to_racing_with_one_warning_line(tmp_path: Path, monkeypatch):
    matrix, demand = _toy_project(tmp_path)
    monkeypatch.setattr(auto, "AUTO_SMAC_ABOVE", 0)
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    _fake_spec(monkeypatch, found=False)
    monkeypatch.setattr(
        "fault_matrix.cli._relaunch", lambda *a, **k: pytest.fail("racing must not relaunch")
    )

    res = CliRunner().invoke(
        app, ["run", str(matrix), "--demand", str(demand), "--searcher", "auto", "--yes"]
    )

    assert res.exit_code == 0, res.stderr
    warning = "warning: auto chose smac but SMAC3 is not installed; using racing"
    assert [ln for ln in res.stderr.splitlines() if ln.startswith("warning: auto")] == [warning]
    assert res.stdout.count("searcher: racing (auto: 1 configurations > threshold 0)") == 1
    results = read_results(tmp_path / ".fault-matrix" / "results.json")
    assert results.searcher is not None
    assert (results.searcher.name, results.searcher.version) == ("racing", None)
    assert results.searcher.reason == "auto: 1 configurations > threshold 0"
    # The racing path, unchanged: its own "survived" statuses, not the model search's.
    assert {entry["status"] for entry in results.search_log.values()} == {"survived"}


def test_help_does_not_advertise_random():
    res = CliRunner().invoke(app, ["run", "--help"])
    assert res.exit_code == 0
    assert "racing, auto, smac" in res.stdout
    assert "random" not in res.stdout


def test_unsupported_searcher_rejected(tmp_path: Path):
    matrix, demand = _toy_project(tmp_path)
    res = CliRunner().invoke(
        app, ["run", str(matrix), "--demand", str(demand), "--searcher", "invalid", "--yes"]
    )
    assert res.exit_code == 2
    assert "error: unsupported searcher 'invalid': only 'racing', 'auto', 'smac' are accepted" in res.stderr


@pytest.mark.slow
def test_real_smac_runs_the_toy_end_to_end(tmp_path: Path, monkeypatch):
    """Real SMAC3, real toy agent: one full run writes a valid, finalist-carrying results.json."""
    toy = Path(__file__).resolve().parents[1] / "examples" / "toy"
    shutil.copytree(toy, tmp_path, dirs_exist_ok=True)
    matrix = tmp_path / "matrix.json"
    doc = json.loads(matrix.read_text(encoding="utf-8"))
    doc["limits"]["max_runs"] = 3000  # SMAC stops itself well before: 350 configurations
    matrix.write_text(json.dumps(doc), encoding="utf-8")
    demand = tmp_path / "demand.json"
    before = {path.name for path in tmp_path.iterdir()}
    # The toy's command is the installed script; make sure this interpreter's venv has it.
    monkeypatch.setenv("PATH", f"{Path(sys.executable).parent};{os.environ['PATH']}")
    monkeypatch.setenv("PYTHONHASHSEED", "0")

    res = CliRunner().invoke(
        app, ["run", str(matrix), "--demand", str(demand), "--searcher", "smac", "--yes"]
    )

    assert res.exit_code in (0, 3), res.stdout[-3000:] + res.stderr[-3000:]
    assert "searcher: smac (--searcher smac)" in res.stdout
    results = read_results(tmp_path / ".fault-matrix" / "results.json")
    assert results.searcher is not None
    assert results.searcher.name == "smac"
    statuses = [entry["status"] for entry in results.search_log.values()]
    assert "never proposed" in statuses
    assert "finalist" in statuses
    assert {path.name for path in tmp_path.iterdir()} - before == {".fault-matrix"}
    assert (tmp_path / ".fault-matrix" / "smac" / "smac.log").stat().st_size > 0
