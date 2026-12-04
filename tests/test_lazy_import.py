"""Requirement 1: plan, run --searcher racing, and rank must not import smac or its chain.

smac is imported only inside the SMAC searcher (wave 3), so a base install never
pays for smac, dask, distributed, pynisher, sklearn or emcee.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from typer.testing import CliRunner

from fault_matrix.cli import app

REPO_ROOT = Path(__file__).resolve().parents[1]
TOY_DIR = REPO_ROOT / "examples" / "toy"
BLOCKED = ("smac", "dask", "distributed", "pynisher", "sklearn", "emcee")
# Serve is the only command that may import these; every other command stays cheap.
WEB = ("fastapi", "starlette", "uvicorn")

_SCRIPT = """
import sys
sys.argv = ["fault-matrix"] + __ARGS__
from fault_matrix.cli import app
code = 0
try:
    app()
except SystemExit as exc:
    code = exc.code if isinstance(exc.code, int) else 1
heavy = [m for m in __BLOCKED__ if m in sys.modules]
web = [m for m in __WEB__ if m in sys.modules]
print("RESULT", code, ",".join(heavy), ",".join(web), sep="|")
"""


def _cli(args: list[str]) -> tuple[int, list[str], list[str]]:
    """Run one CLI command in a fresh interpreter; return (exit code, blocked, web modules)."""
    script = (
        _SCRIPT.replace("__ARGS__", json.dumps(args))
        .replace("__BLOCKED__", repr(BLOCKED))
        .replace("__WEB__", repr(WEB))
    )
    env = os.environ.copy()
    src_dir = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src_dir + (";" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, env=env, timeout=300
    )
    assert proc.returncode == 0, f"child failed: {proc.stdout}\n{proc.stderr}"
    line = next(ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT|"))
    _, code, mods, web = line.split("|")
    return int(code), [m for m in mods.split(",") if m], [m for m in web.split(",") if m]


def _toy_copy(dest: Path) -> tuple[Path, Path]:
    """Copy examples/toy, use this interpreter for the agent, and cap runs at 8."""
    matrix_src = TOY_DIR / "matrix.json"
    doc = json.loads(matrix_src.read_text(encoding="utf-8"))
    doc["command"] = [sys.executable, "-m", "fault_matrix.toy_agent"] + doc["command"][1:]
    doc["limits"] = {"parallel": 8, "timeout_s": 60, "max_runs": 8}
    (dest / "matrix.json").write_text(json.dumps(doc), encoding="utf-8")
    for name in ("demand.json", "scenarios.json", "policy.json"):
        (dest / name).write_bytes((TOY_DIR / name).read_bytes())
    return dest / "matrix.json", dest / "demand.json"


def test_plan_smoke_run_rank_do_not_import_smac_or_web(tmp_path: Path):
    matrix, demand = _toy_copy(tmp_path)

    # plan writes nothing and smoke runs in its own interpreter, so they can go together.
    with ThreadPoolExecutor(max_workers=2) as pool:
        plan = pool.submit(_cli, ["plan", str(matrix), "--demand", str(demand)])
        smoke = pool.submit(
            _cli, ["run", str(matrix), "--demand", str(demand), "--stage", "smoke"]
        )

        code, mods, web = plan.result()
        assert code == 0
        assert mods == [], f"plan imported {mods}"
        assert web == [], f"plan imported {web}"

        code, mods, web = smoke.result()
        assert code in (0, 1, 3), f"smoke must not fail on input, got {code}"
        assert mods == [], f"smoke run imported {mods}"
        assert web == [], f"smoke run imported {web}"

    code, mods, web = _cli(
        ["run", str(matrix), "--demand", str(demand), "--searcher", "racing", "--yes"]
    )
    assert code == 3, f"budget stop must be provisional, got {code}"
    assert mods == [], f"run imported {mods}"
    assert web == [], f"run imported {web}"

    results = tmp_path / ".fault-matrix" / "results.json"
    assert results.is_file()

    code, mods, web = _cli(["rank", str(results), "--demand", str(demand)])
    assert code in (0, 1), f"rank must not fail on input, got {code}"
    assert mods == [], f"rank imported {mods}"
    assert web == [], f"rank imported {web}"


# --------------------------------------------------- --searcher smac without the extra


def _tiny_matrix(tmp_path: Path, searcher: str | None = None) -> tuple[Path, Path]:
    (tmp_path / "scenarios.json").write_text(
        json.dumps([{"id": f"s{i:02d}"} for i in range(10)]), encoding="utf-8"
    )
    doc: dict = {
        "command": [sys.executable, "-c", "pass"],
        "factors": {"model": {"m1": {}}},
        "scenarios": "scenarios.json",
    }
    if searcher is not None:
        doc["search"] = {"searcher": searcher}
    matrix = tmp_path / "matrix.json"
    matrix.write_text(json.dumps(doc), encoding="utf-8")
    demand = tmp_path / "demand.json"
    demand.write_text(json.dumps({"volume_per_month": 100}), encoding="utf-8")
    return matrix, demand


def _hide_smac(monkeypatch) -> None:
    real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *a, **k: None if name == "smac" else real(name, *a, **k),
    )


def test_searcher_smac_without_extra_exits_2(tmp_path: Path, monkeypatch):
    _hide_smac(monkeypatch)
    matrix, demand = _tiny_matrix(tmp_path)
    res = CliRunner().invoke(
        app, ["run", str(matrix), "--demand", str(demand), "--searcher", "smac", "--yes"]
    )
    assert res.exit_code == 2
    assert res.stderr.strip() == 'SMAC3 is not installed: pip install "fault-matrix[smac]"'


def test_matrix_searcher_smac_without_extra_exits_2(tmp_path: Path, monkeypatch):
    _hide_smac(monkeypatch)
    matrix, demand = _tiny_matrix(tmp_path, searcher="smac")
    res = CliRunner().invoke(app, ["run", str(matrix), "--demand", str(demand), "--yes"])
    assert res.exit_code == 2
    assert res.stderr.strip() == 'SMAC3 is not installed: pip install "fault-matrix[smac]"'


# The with-extra path (relaunch under PYTHONHASHSEED=0) is covered in tests/test_cli_m3.py.
