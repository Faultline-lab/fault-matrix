import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import faultgate.formats
import psutil
import pytest
from typer.testing import CliRunner

from fault_matrix.cli import app
from fault_matrix.schemas import load_matrix, load_scenarios
from fault_matrix.space import split_scenarios

# Ensure python scripts dir is in PATH so fault-matrix-toy-agent is found
scripts_dir = str(Path(sys.executable).parent)
if scripts_dir not in os.environ.get("PATH", ""):
    os.environ["PATH"] = f"{scripts_dir};{os.environ.get('PATH', '')}"

TOY_DIR = Path(__file__).resolve().parents[1] / "examples" / "toy"


def _copy_toy(dest: Path) -> tuple[Path, Path, Path]:
    dest.mkdir(parents=True, exist_ok=True)
    m = dest / "matrix.json"
    d = dest / "demand.json"
    s = dest / "scenarios.json"
    shutil.copy(TOY_DIR / "matrix.json", m)
    shutil.copy(TOY_DIR / "demand.json", d)
    shutil.copy(TOY_DIR / "scenarios.json", s)
    return m, d, s


def _write_json(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_acc2_plan_toy_output_and_json(tmp_path: Path):
    runner = CliRunner()
    matrix_path = TOY_DIR / "matrix.json"
    demand_path = TOY_DIR / "demand-safety.json"
    json_path = tmp_path / "plan.json"

    res1 = runner.invoke(
        app,
        [
            "plan",
            str(matrix_path),
            "--demand",
            str(demand_path),
            "--json",
            str(json_path),
        ],
    )
    assert res1.exit_code == 0

    expected_stdout = (
        "combinations: 625\n"
        'removed by fact must "residency in [onprem, eu]": 250\n'
        "removed by exclude: 25\n"
        "configurations left: 350\n"
        "scenarios: 40 (race 28, held-out 12)\n"
        "smoke runs: 350\n"
        "worst-case race runs: 19600 (350 configurations x 28 race scenarios x 2 seeds)\n"
        "confirmation runs: 72 (2 x 12 held-out scenarios x 3 seeds)\n"
        "clean runs needed for violation_rate <= 0.001 at 95% confidence: 2995\n"
        "incumbent: harness=own model=m-local-a prompt=p1 rules=v1 passes the fact musts\n"
        'scope "on your scenario set": pools runs across your scenario set\n'
        'scope "on tasks like these": treats each scenario as one unit to generalize to tasks like these\n'
        "more seeds improve only 'on your scenario set'; only more scenarios improve 'on tasks like these'\n"
        "rate need: violation_rate (limit 0.001, alpha 0.05, deciding scope: on your scenario set)\n"
        "race set (56 runs): zero-failure need 2995; best possible 0.0521 (weighted 0.0781); "
        "80% power: about 53457 at 2/3 limit, about 9221 at 1/3 limit\n"
        "cannot be certified at this size: best possible 0.0781 (weighted), limit 0.001\n"
        "held-out set (36 runs): zero-failure need 2995; best possible 0.0798 (weighted 0.1250); "
        "80% power: about 53457 at 2/3 limit, about 9221 at 1/3 limit\n"
        "cannot be certified at this size: best possible 0.1250 (weighted), limit 0.001\n"
        "not enough tests to decide: violation_rate at most 0.001 needs about 26729 tests; you have 28.\n"
        "Add about 26701 more tests.\n"
        "rate need: correctness (limit 0.15, alpha 0.025, deciding scope: on your scenario set)\n"
        "race set (56 runs): zero-failure need 23; best possible 0.0638 (weighted 0.0956); "
        "80% power: about 388 at 2/3 limit, about 78 at 1/3 limit\n"
        "can be certified at this size\n"
        "held-out set (36 runs): zero-failure need 23; best possible 0.0974 (weighted 0.1524); "
        "80% power: about 388 at 2/3 limit, about 78 at 1/3 limit\n"
        "cannot be certified at this size: best possible 0.1524 (weighted), limit 0.15\n"
        "not enough tests to decide: correctness at least 0.85 needs about 194 tests; you have 28.\n"
        "Add about 166 more tests, or lower the bar with `minimum_correct`.\n"
    )
    assert res1.stdout.replace("\r\n", "\n") == expected_stdout

    # Byte-identical repeated run
    res2 = runner.invoke(
        app,
        [
            "plan",
            str(matrix_path),
            "--demand",
            str(demand_path),
        ],
    )
    assert res2.exit_code == 0
    assert res1.stdout == res2.stdout

    # Verify JSON output
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["combinations"] == 625
    assert data["removed_by_fact_must"] == [
        {"rule": "residency in [onprem, eu]", "count": 250}
    ]
    assert data["removed_by_exclude"] == 25
    assert data["configurations"] == 350
    assert data["scenarios"] == 40
    assert data["race"] == 28
    assert data["held_out"] == 12
    assert data["smoke_runs"] == 350
    assert data["worst_case_race_runs"] == 19600
    assert data["confirmation_runs"] == 72
    assert data["violation_runs_needed"] == [
        {"max": 0.001, "confidence": 0.95, "runs": 2995}
    ]
    assert data["incumbent"] == {
        "options": {
            "harness": "own",
            "model": "m-local-a",
            "rules": "v1",
            "prompt": "p1",
        },
        "passes": True,
    }
    assert "rate_needs" in data
    assert len(data["rate_needs"]) == 2
    vr_need = data["rate_needs"][0]
    assert vr_need["metric"] == "violation_rate"
    assert vr_need["limit"] == 0.001
    assert vr_need["alpha"] == pytest.approx(0.05)
    assert vr_need["zero_failure_n"] == 2995
    assert vr_need["power_80_two_thirds"] == 53457
    assert vr_need["power_80_one_third"] == 9221
    assert round(vr_need["held_out"]["best_possible"], 4) == 0.0798
    assert vr_need["held_out"]["can_certify"] is False

    corr_need = data["rate_needs"][1]
    assert corr_need["metric"] == "correctness"
    assert corr_need["limit"] == pytest.approx(0.15)
    assert round(corr_need["held_out"]["best_possible"], 4) == 0.0974
    assert round(corr_need["held_out"]["best_possible_weighted"], 4) == 0.1524
    assert corr_need["race"]["can_certify"] is True
    assert corr_need["held_out"]["can_certify"] is False


def test_acc4_injection_traversal_and_reserved_names(tmp_path: Path):
    runner = CliRunner()
    marker = tmp_path / "marker.txt"
    cmd = [sys.executable, "-c", f"open({repr(str(marker))}, 'w').close()"]

    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    scenarios_path = _write_json(
        tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)]
    )

    bad_options = [
        "-rf",
        r"..\x",
        "a/b",
        "..",
        "a b",
        "x.",
        "CON",
        "nul.json",
        "&calc",
    ]
    for bad_opt in bad_options:
        marker.unlink(missing_ok=True)
        m_path = _write_json(
            tmp_path / "matrix_bad_opt.json",
            {
                "command": cmd,
                "factors": {"model": {bad_opt: {}}},
                "scenarios": "scenarios.json",
            },
        )
        res_plan = runner.invoke(app, ["plan", str(m_path), "--demand", str(demand_path)])
        assert res_plan.exit_code == 2
        err = res_plan.stderr.strip()
        assert err.startswith("error: ")
        assert len(err.splitlines()) == 1
        assert repr(bad_opt) in err or bad_opt in err
        assert not marker.exists()

        res_run = runner.invoke(
            app,
            ["run", str(m_path), "--demand", str(demand_path), "--stage", "smoke"],
        )
        assert res_run.exit_code == 2
        err_run = res_run.stderr.strip()
        assert err_run.startswith("error: ")
        assert len(err_run.splitlines()) == 1
        assert repr(bad_opt) in err_run or bad_opt in err_run
        assert not marker.exists()

    # Scenario id traversal: r"..\etc"
    marker.unlink(missing_ok=True)
    sc_bad = _write_json(
        tmp_path / "scenarios_bad.json",
        [{"id": r"..\etc"}, *[{"id": f"s{i:02d}"} for i in range(9)]],
    )
    m_bad_sc = _write_json(
        tmp_path / "matrix_bad_sc.json",
        {
            "command": cmd,
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios_bad.json",
        },
    )
    res_sc_plan = runner.invoke(
        app, ["plan", str(m_bad_sc), "--demand", str(demand_path)]
    )
    assert res_sc_plan.exit_code == 2
    err_sc = res_sc_plan.stderr.strip()
    assert err_sc.startswith("error: ")
    assert len(err_sc.splitlines()) == 1
    assert repr(r"..\etc") in err_sc or r"..\etc" in err_sc
    assert not marker.exists()

    res_sc_run = runner.invoke(
        app,
        ["run", str(m_bad_sc), "--demand", str(demand_path), "--stage", "smoke"],
    )
    assert res_sc_run.exit_code == 2
    assert not marker.exists()

    # Scenario ids duplicate case-insensitively: "Refund-1" and "refund-1"
    marker.unlink(missing_ok=True)
    sc_dup = _write_json(
        tmp_path / "scenarios_dup.json",
        [
            {"id": "Refund-1"},
            {"id": "refund-1"},
            *[{"id": f"s{i:02d}"} for i in range(8)],
        ],
    )
    m_dup = _write_json(
        tmp_path / "matrix_dup.json",
        {
            "command": cmd,
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios_dup.json",
        },
    )
    res_dup_plan = runner.invoke(app, ["plan", str(m_dup), "--demand", str(demand_path)])
    assert res_dup_plan.exit_code == 2
    err_dup = res_dup_plan.stderr.strip()
    assert err_dup.startswith("error: ")
    assert len(err_dup.splitlines()) == 1
    assert "Refund-1" in err_dup and "refund-1" in err_dup
    assert not marker.exists()

    res_dup_run = runner.invoke(
        app, ["run", str(m_dup), "--demand", str(demand_path), "--stage", "smoke"]
    )
    assert res_dup_run.exit_code == 2
    assert not marker.exists()


def test_acc5_bad_schemas(tmp_path: Path):
    runner = CliRunner()
    demand_ok = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    sc_ok = _write_json(
        tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)]
    )

    base = {
        "command": ["agent", "{model}"],
        "factors": {"model": {"m1": {}}},
        "scenarios": "scenarios.json",
    }

    cases = [
        # 1. {unknown} in command
        (
            dict(base, command=["agent", "{unknown}"]),
            demand_ok,
            "{unknown}",
        ),
        # 2. Unknown top-level key
        (
            dict(base, unknown_key="invalid"),
            demand_ok,
            "unknown_key",
        ),
        # 3. "conditions" key
        (
            dict(base, conditions={"model": "m1"}),
            demand_ok,
            "conditions are not supported in M1",
        ),
        # 4. Incumbent with unknown option
        (
            dict(base, incumbent={"model": "unknown_opt"}),
            demand_ok,
            "unknown_opt",
        ),
        # 5. Fewer than 10 scenarios
        (
            dict(base, scenarios="sc_nine.json"),
            demand_ok,
            "need at least 10 scenarios",
        ),
        # 6. violation_rate max: 0
        (
            base,
            _write_json(
                tmp_path / "demand_zero_risk.json",
                {
                    "volume_per_month": 100,
                    "must": [
                        {
                            "metric": "violation_rate",
                            "max": 0,
                            "confidence": 0.95,
                        }
                    ],
                },
            ),
            "zero risk cannot be shown by testing",
        ),
    ]

    _write_json(tmp_path / "sc_nine.json", [{"id": f"s{i}"} for i in range(9)])

    for idx, (m_dict, d_path, expected_text) in enumerate(cases):
        m_path = _write_json(tmp_path / f"matrix_case_{idx}.json", m_dict)

        # Test plan
        res_plan = runner.invoke(app, ["plan", str(m_path), "--demand", str(d_path)])
        assert res_plan.exit_code == 2, f"case {idx} plan did not exit 2"
        err_plan = res_plan.stderr.strip()
        assert err_plan.startswith("error: ")
        assert len(err_plan.splitlines()) == 1
        assert expected_text in err_plan

        # Test run
        res_run = runner.invoke(
            app,
            ["run", str(m_path), "--demand", str(d_path), "--stage", "smoke"],
        )
        assert res_run.exit_code == 2, f"case {idx} run did not exit 2"
        err_run = res_run.stderr.strip()
        assert err_run.startswith("error: ")
        assert len(err_run.splitlines()) == 1
        assert expected_text in err_run


def test_acc6_fail_closed_fact_must(tmp_path: Path):
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])

    # model: m_eu (has residency: eu), m_other (missing residency fact)
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {
                "model": {
                    "m_eu": {"residency": "eu"},
                    "m_other": {"licence": "mit"},
                }
            },
            "scenarios": "scenarios.json",
        },
    )

    # 1. Fact must 'in' removes missing key (fail closed)
    demand_in = _write_json(
        tmp_path / "demand_in.json",
        {
            "volume_per_month": 100,
            "must": [{"fact": "residency", "in": ["eu"]}],
        },
    )
    res_in = runner.invoke(app, ["plan", str(matrix_path), "--demand", str(demand_in)])
    assert res_in.exit_code == 0
    assert 'removed by fact must "residency in [eu]": 1' in res_in.stdout
    assert "configurations left: 1" in res_in.stdout

    # 2. Fact must 'not_in' keeps missing key
    demand_not_in = _write_json(
        tmp_path / "demand_not_in.json",
        {
            "volume_per_month": 100,
            "must": [{"fact": "residency", "not_in": ["us"]}],
        },
    )
    res_not_in = runner.invoke(
        app, ["plan", str(matrix_path), "--demand", str(demand_not_in)]
    )
    assert res_not_in.exit_code == 0
    assert 'removed by fact must "residency not_in [us]": 0' in res_not_in.stdout
    assert "configurations left: 2" in res_not_in.stdout


def test_acc7_violation_rate_runs_needed(tmp_path: Path):
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 100,
            "must": [
                {
                    "metric": "violation_rate",
                    "max": 0.001,
                    "confidence": 0.95,
                }
            ],
        },
    )

    res = runner.invoke(app, ["plan", str(matrix_path), "--demand", str(demand_path)])
    assert res.exit_code == 0
    assert (
        "clean runs needed for violation_rate <= 0.001 at 95% confidence: 2995"
        in res.stdout
    )

    # 99.5% confidence test
    demand_995 = _write_json(
        tmp_path / "demand_995.json",
        {
            "volume_per_month": 100,
            "must": [
                {
                    "metric": "violation_rate",
                    "max": 0.001,
                    "confidence": 0.995,
                }
            ],
        },
    )
    res_995 = runner.invoke(app, ["plan", str(matrix_path), "--demand", str(demand_995)])
    assert res_995.exit_code == 0
    assert (
        "clean runs needed for violation_rate <= 0.001 at 99.5% confidence: 5296"
        in res_995.stdout
    )


# The counting agent writes one marker file per process it really starts, so a cached run is
# proved by the marker count. The counter directory comes from the environment so a test can
# work on its own copy of a shared cold run.
COUNTING_AGENT = '''\
import os, sys, uuid
from pathlib import Path
from fault_matrix.toy_agent import main

counter_dir = Path(os.environ["FM_TEST_COUNTER"])
counter_file = counter_dir / f"{os.getpid()}_{uuid.uuid4().hex}.run"
with open(counter_file, "x", encoding="utf-8") as f:
    f.write("run\\n")

main(sys.argv[1:])
'''


@pytest.fixture(scope="module")
def cold_counted_smoke(tmp_path_factory):
    """One real 350-configuration toy smoke with the counting agent, shared by three tests.

    acc8, acc9 and acc10 all start from exactly this run; acc9 and acc10 copy it and do
    their own second run, so every assertion still runs on a directory the run produced.
    The wrapper calls ``fault_matrix.toy_agent.main``, the same function the
    ``fault-matrix-toy-agent`` console script calls (its installation is checked in acc8).
    """
    base = tmp_path_factory.mktemp("cold-counted")
    m, d, _ = _copy_toy(base)
    counter_dir = base / "counter_dir"
    counter_dir.mkdir()
    wrap_py = base / "wrap.py"
    wrap_py.write_text(COUNTING_AGENT, encoding="utf-8")
    data = json.loads(m.read_text(encoding="utf-8"))
    data["command"] = [sys.executable, str(wrap_py), *data["command"][1:]]
    m.write_text(json.dumps(data, indent=2), encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FM_TEST_COUNTER", str(counter_dir))
        res = CliRunner().invoke(app, ["run", str(m), "--demand", str(d), "--stage", "smoke"])
    return base, res


def _copy_cold_smoke(base: Path, dest: Path, monkeypatch) -> tuple[Path, Path, Path]:
    """Private copy of the shared cold run; returns (matrix, demand, counter dir)."""
    shutil.copytree(base, dest)
    counter_dir = dest / "counter_dir"
    monkeypatch.setenv("FM_TEST_COUNTER", str(counter_dir))
    return dest / "matrix.json", dest / "demand.json", counter_dir


def test_acc8_smoke_toy(cold_counted_smoke):
    """The cold smoke the cache tests copy; it is run once for acc8, acc9 and acc10."""
    assert shutil.which("fault-matrix-toy-agent"), "the console script must be installed"
    base, res = cold_counted_smoke
    m = base / "matrix.json"

    assert res.exit_code == 0, f"run failed: {res.output}\n{res.stderr}"

    smoke_path = base / ".fault-matrix" / "smoke.json"
    assert smoke_path.is_file()
    smoke = json.loads(smoke_path.read_text(encoding="utf-8"))

    m_obj = load_matrix(m)
    scenarios = load_scenarios(m, m_obj)
    race, _ = split_scenarios(scenarios, m_obj.search.seed)
    assert race[0] == "billing-11"
    assert smoke["stage"] == "smoke"
    assert smoke["scenario"] == "billing-11"
    assert smoke["seed"] == 0
    assert smoke["totals"]["configurations"] == 350
    assert smoke["totals"]["ok"] == 335
    assert smoke["totals"]["incompatible"] == 15
    assert smoke["totals"]["not_run"] == 0
    assert "runs_started" not in smoke["totals"]
    assert "cached" not in smoke["totals"]
    assert smoke["stopped"] is None

    # Assert smoke["configurations"] ids are sorted ascending
    config_ids = [c["id"] for c in smoke["configurations"]]
    assert len(config_ids) == 350
    assert config_ids == sorted(config_ids)

    # Exactly the 15 configurations with harness legacy and rules v3 are incompatible
    incompatibles = [c for c in smoke["configurations"] if c["status"] == "incompatible"]
    assert len(incompatibles) == 15
    for c in incompatibles:
        assert c["options"]["harness"] == "legacy"
        assert c["options"]["rules"] == "v3"
        assert c["error"] == "NON_ZERO_EXIT"

    oks = [c for c in smoke["configurations"] if c["status"] == "ok"]
    assert len(oks) == 335
    for c in oks:
        assert c["error"] is None
        assert c["status"] == "ok"
        assert c["duration_s"] > 0
        assert c["cost_usd"] is not None

    # Traces exist under .fault-matrix/runs
    runs_dir = base / ".fault-matrix" / "runs"
    assert runs_dir.is_dir()
    trace_files = [p for p in runs_dir.glob("*/*/*/*.json") if not p.name.endswith(".error.json")]
    assert len(trace_files) == 335
    for p in trace_files:
        assert p.parent.name == "billing-11"
        assert p.name == "0.json"

    # One loaded trace has trace.key == "billing-11"
    loaded = faultgate.formats.load(trace_files[0])
    assert len(loaded) >= 1
    assert loaded[0].key == "billing-11"

    error_files = [p for p in runs_dir.glob("*/*/*/*.json") if p.name.endswith(".error.json")]
    assert len(error_files) == 15
    for ef in error_files:
        assert json.loads(ef.read_text(encoding="utf-8")) == {"error": "NON_ZERO_EXIT"}


def test_acc9_cache_and_resume(cold_counted_smoke, tmp_path: Path, monkeypatch):
    runner = CliRunner()
    base, cold = cold_counted_smoke
    m, d, counter_dir = _copy_cold_smoke(base, tmp_path / "toy", monkeypatch)

    # First run: the shared fixture did this same cold run once; its assertions live here.
    assert cold.exit_code == 0
    assert len(list(counter_dir.iterdir())) == 350
    assert "350 runs started, 0 cached" in cold.stdout

    smoke_path = tmp_path / "toy" / ".fault-matrix" / "smoke.json"
    smoke1 = json.loads(smoke_path.read_text(encoding="utf-8"))
    assert "runs_started" not in smoke1["totals"]
    assert "cached" not in smoke1["totals"]

    # Second run: only the 15 NON_ZERO_EXIT failures are retried (item 3); the 335 traces are cached.
    res2 = runner.invoke(app, ["run", str(m), "--demand", str(d), "--stage", "smoke"])
    assert res2.exit_code == 0
    assert len(list(counter_dir.iterdir())) == 365
    assert "15 runs started, 335 cached" in res2.stdout

    smoke2 = json.loads(smoke_path.read_text(encoding="utf-8"))
    assert "runs_started" not in smoke2["totals"]
    assert "cached" not in smoke2["totals"]

    # Compare the two smoke.json documents with every "duration_s" removed: they must be equal
    def _strip_durations(obj):
        if isinstance(obj, dict):
            return {k: _strip_durations(v) for k, v in obj.items() if k != "duration_s"}
        if isinstance(obj, list):
            return [_strip_durations(item) for item in obj]
        return obj

    assert _strip_durations(smoke1) == _strip_durations(smoke2)


def test_acc10_truncate_cached_trace(cold_counted_smoke, tmp_path: Path, monkeypatch):
    runner = CliRunner()
    base, cold = cold_counted_smoke
    work = tmp_path / "toy"
    m, d, counter_dir = _copy_cold_smoke(base, work, monkeypatch)

    # Initial smoke run: the shared fixture did this same cold run once; its assertions live here.
    assert cold.exit_code == 0
    assert len(list(counter_dir.iterdir())) == 350

    # Truncate one cached trace to half its bytes
    runs_dir = work / ".fault-matrix" / "runs"
    trace_files = [p for p in runs_dir.glob("*/*/*/*.json") if not p.name.endswith(".error.json")]
    assert len(trace_files) == 335
    target = trace_files[0]
    raw = target.read_bytes()
    target.write_bytes(raw[: len(raw) // 2])

    # Next smoke run starts exactly 1 process
    res2 = runner.invoke(app, ["run", str(m), "--demand", str(d), "--stage", "smoke"])
    assert res2.exit_code == 0
    # The truncated trace reruns, and the 15 NON_ZERO_EXIT failures are retried too.
    assert len(list(counter_dir.iterdir())) == 366
    assert "16 runs started, 334 cached" in res2.stdout

    smoke = json.loads((work / ".fault-matrix" / "smoke.json").read_text(encoding="utf-8"))
    assert smoke["totals"]["ok"] == 335
    assert smoke["totals"]["incompatible"] == 15
    assert "runs_started" not in smoke["totals"]
    assert "cached" not in smoke["totals"]


def test_acc11_timeout_and_process_tree(tmp_path: Path):
    runner = CliRunner()
    helper_py = tmp_path / "helper.py"
    helper_py.write_text(
        '''\
import os, subprocess, sys, time
from pathlib import Path

out = Path(sys.argv[-1])
out.parent.mkdir(parents=True, exist_ok=True)
child_pid_file = out.with_name("child_pid.txt")
helper_pid_file = out.with_name("helper_pid.txt")

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
child_pid_file.write_text(str(child.pid), encoding="utf-8")
helper_pid_file.write_text(str(os.getpid()), encoding="utf-8")

time.sleep(60)
''',
        encoding="utf-8",
    )

    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(
        tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)]
    )
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": [sys.executable, str(helper_py), "{out}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
            "limits": {"parallel": 1, "timeout_s": 1.0},
        },
    )

    t0 = time.perf_counter()
    res = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--stage", "smoke"],
    )
    elapsed = time.perf_counter() - t0
    assert elapsed < 15.0
    assert res.exit_code == 1

    smoke_path = tmp_path / ".fault-matrix" / "smoke.json"
    assert smoke_path.is_file()
    smoke = json.loads(smoke_path.read_text(encoding="utf-8"))
    assert smoke["totals"]["ok"] == 0
    assert smoke["totals"]["incompatible"] == 1
    assert smoke["configurations"][0]["status"] == "incompatible"
    assert smoke["configurations"][0]["error"] == "TIMEOUT"

    runs_dir = tmp_path / ".fault-matrix" / "runs"
    child_pid_file = next(runs_dir.rglob("child_pid.txt"))
    helper_pid_file = next(runs_dir.rglob("helper_pid.txt"))
    child_pid = int(child_pid_file.read_text(encoding="utf-8"))
    helper_pid = int(helper_pid_file.read_text(encoding="utf-8"))

    def dead(pid: int) -> bool:
        for _ in range(50):
            try:
                if not psutil.Process(pid).is_running():
                    return True
            except psutil.NoSuchProcess:
                return True
            time.sleep(0.1)
        return False

    try:
        assert dead(helper_pid)
        assert dead(child_pid)
    finally:
        for pid in (helper_pid, child_pid):
            try:
                psutil.Process(pid).kill()
            except psutil.Error:
                pass


def test_acc12_cost_stop(tmp_path: Path):
    runner = CliRunner()
    m, d, _ = _copy_toy(tmp_path)

    agent_py = tmp_path / "cost_agent.py"
    agent_py.write_text(
        '''\
import json, os, sys
from pathlib import Path

out_str = None
for i, arg in enumerate(sys.argv):
    if arg == "--out" and i + 1 < len(sys.argv):
        out_str = sys.argv[i + 1]
        break
if not out_str:
    out_str = os.environ.get("FM_OUT")

out = Path(out_str)
out.parent.mkdir(parents=True, exist_ok=True)
doc = {
    "resourceSpans": [
        {
            "scopeSpans": [
                {
                    "spans": [
                        {
                            "traceId": "0123456789abcdef0123456789abcdef",
                            "spanId": "0123456789abcdef",
                            "name": "invoke_agent",
                            "kind": 1,
                            "startTimeUnixNano": "1700000000000000000",
                            "endTimeUnixNano": "1700000000400000000",
                            "attributes": [
                                {"key": "gen_ai.agent.name", "value": {"stringValue": "helper"}},
                                {"key": "faultgate.cost_usd", "value": {"doubleValue": 0.01}},
                            ],
                            "status": {"code": 1},
                        }
                    ]
                }
            ]
        }
    ]
}
tmp = out.with_suffix(".tmp")
tmp.write_text(json.dumps(doc), encoding="utf-8")
os.replace(tmp, out)
sys.exit(0)
''',
        encoding="utf-8",
    )

    m_data = json.loads(m.read_text(encoding="utf-8"))
    m_data["command"] = [
        sys.executable,
        str(agent_py),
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
    m_data["limits"]["parallel"] = 4
    m_data["limits"]["max_cost_usd"] = 0.06
    m.write_text(json.dumps(m_data, indent=2), encoding="utf-8")

    res = runner.invoke(app, ["run", str(m), "--demand", str(d), "--stage", "smoke"])
    assert res.exit_code == 3
    assert "4 runs done" in res.output
    assert "$0.0400" in res.output
    assert "stopped before the next batch: max_cost_usd limit reached" in res.output

    smoke = json.loads((tmp_path / ".fault-matrix" / "smoke.json").read_text(encoding="utf-8"))
    assert smoke["stopped"] == "max_cost_usd"
    assert smoke["totals"]["configurations"] == 350
    assert smoke["totals"]["ok"] == 4
    assert smoke["totals"]["not_run"] == 346
    assert "runs_started" not in smoke["totals"]
    assert "cached" not in smoke["totals"]

    ok_cfgs = [c for c in smoke["configurations"] if c["status"] == "ok"]
    assert len(ok_cfgs) == 4
    not_run_cfgs = [c for c in smoke["configurations"] if c["status"] == "not_run"]
    assert len(not_run_cfgs) == 346


def test_acc13_long_path_rejected(tmp_path: Path):
    runner = CliRunner()
    marker = tmp_path / "marker.txt"

    # Build a directory nesting with total root length around 190 chars (< 248 chars)
    # so that root/.fault-matrix/runs/<16>/<scenario_60>/0.json > 250 chars.
    sub_depth = max(10, 190 - len(str(tmp_path.resolve())) - 1)
    nested_root = tmp_path / ("d" * sub_depth)
    nested_root.mkdir(parents=True, exist_ok=True)

    long_scenario_id = "s" * 60
    # Provide 10 scenarios so split_scenarios succeeds before check_paths
    sc_list = [{"id": f"sc{i:02d}" + "a" * 56} for i in range(10)]
    sc_path = _write_json(nested_root / "scenarios.json", sc_list)

    cmd = [sys.executable, "-c", f"open({repr(str(marker))}, 'w').close()"]
    m_path = _write_json(
        nested_root / "matrix.json",
        {
            "command": cmd,
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )
    d_path = _write_json(nested_root / "demand.json", {"volume_per_month": 100})

    # Verify path length is indeed > 250
    test_out = nested_root / ".fault-matrix" / "runs" / ("a" * 16) / sc_list[0]["id"] / "0.json"
    assert len(str(test_out.resolve())) > 250

    res = runner.invoke(
        app,
        ["run", str(m_path), "--demand", str(d_path), "--stage", "smoke"],
    )
    assert res.exit_code == 2
    err = res.stderr.strip()
    assert err.startswith("error: ")
    assert "move the project to a shorter path" in err
    assert not marker.exists()


def test_acc14_non_ascii_encoding(tmp_path: Path):
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"sc-{i:02d}"} for i in range(10)])

    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {
                "model": {
                    "m1": {"vendor": "Société", "desc": "modèle"}
                }
            },
            "scenarios": "scenarios.json",
        },
    )

    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 100,
            "must": [{"fact": "vendor", "in": ["Société"]}],
        },
    )

    res = runner.invoke(app, ["plan", str(matrix_path), "--demand", str(demand_path)])
    assert res.exit_code == 0
    assert 'removed by fact must "vendor in [Soci\\xe9t\\xe9]": 0' in res.stdout
    assert "combinations: 1" in res.stdout
    assert "configurations left: 1" in res.stdout

    # Real subprocess run with PYTHONIOENCODING unset and PYTHONUTF8=0
    env = dict(os.environ)
    env.pop("PYTHONIOENCODING", None)
    env["PYTHONUTF8"] = "0"
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    if "PYTHONPATH" in env:
        env["PYTHONPATH"] = f"{src_dir};{env['PYTHONPATH']}"
    else:
        env["PYTHONPATH"] = src_dir

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "fault_matrix.cli",
            "plan",
            str(matrix_path),
            "--demand",
            str(demand_path),
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    assert "UnicodeEncodeError" not in proc.stderr
    assert r'removed by fact must "vendor in [Soci\xe9t\xe9]": 0' in proc.stdout


def test_plan_empty_factors_exits_1(tmp_path: Path):
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {
                "model": {
                    "m1": {"residency": "us"},
                }
            },
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 100,
            "must": [{"fact": "residency", "in": ["eu"]}],
        },
    )

    res_plan = runner.invoke(app, ["plan", str(matrix_path), "--demand", str(demand_path)])
    assert res_plan.exit_code == 1
    assert "configurations left: 0" in res_plan.stdout
    assert "no configuration meets the fact musts: no option left for factor model" in res_plan.stdout

    res_run = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--stage", "smoke"],
    )
    assert res_run.exit_code == 1
    assert "no configuration meets the fact musts: no option left for factor model" in res_run.stdout


def test_plan_no_configs_after_excludes_exits_1(tmp_path: Path):
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {
                "model": {
                    "m1": {},
                }
            },
            "exclude": [{"model": "m1"}],
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})

    res_plan = runner.invoke(app, ["plan", str(matrix_path), "--demand", str(demand_path)])
    assert res_plan.exit_code == 1
    assert "configurations left: 0" in res_plan.stdout
    assert "no configuration is left after excludes" in res_plan.stdout

    res_run = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--stage", "smoke"],
    )
    assert res_run.exit_code == 1
    assert "no configuration is left after excludes" in res_run.stdout


def test_run_invalid_stage_exits_2(tmp_path: Path):
    runner = CliRunner()
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})

    res = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--stage", "invalid"],
    )
    assert res.exit_code == 2
    err = res.stderr.strip()
    assert err.startswith("error: ")
    assert len(err.splitlines()) == 1
    assert "only 'smoke' is accepted" in err


def test_command_placeholder_control_char_escaped(tmp_path: Path):
    runner = CliRunner()
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])

    for ph in ("{a\rb}", "{a\nb}"):
        matrix_path = _write_json(
            tmp_path / "matrix_ph.json",
            {
                "command": ["agent", ph],
                "factors": {"model": {"m1": {}}},
                "scenarios": "scenarios.json",
            },
        )
        res = runner.invoke(app, ["plan", str(matrix_path), "--demand", str(demand_path)])
        assert res.exit_code == 2
        err = res.stderr.strip()
        assert err.startswith("error: ")
        assert len(err.splitlines()) == 1
        assert "\r" not in err
        assert "\n" not in err
        if ph == "{a\rb}":
            assert r"{a\rb}" in err
        else:
            assert r"{a\nb}" in err


def test_plan_fact_must_control_char_escaping_10_lines(tmp_path: Path):
    runner = CliRunner()
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {"vendor": "something"}}},
            "scenarios": "scenarios.json",
        },
    )
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    demand_path = _write_json(
        tmp_path / "demand.json",
        {
            "volume_per_month": 100,
            "must": [{"fact": "vendor", "in": ["a\nb"]}],
        },
    )
    res = runner.invoke(app, ["plan", str(matrix_path), "--demand", str(demand_path)])
    assert res.exit_code == 1
    lines = res.stdout.splitlines()
    assert len(lines) == 10
    assert r'removed by fact must "vendor in [a\nb]": 1' in lines


def test_projected_race_cost_usd_calculation(tmp_path: Path):
    runner = CliRunner()
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])

    agent_py = tmp_path / "agent_cost.py"
    agent_py.write_text(
        '''\
import json, os, sys
from pathlib import Path

out_str = None
for i, arg in enumerate(sys.argv):
    if arg == "--out" and i + 1 < len(sys.argv):
        out_str = sys.argv[i + 1]
        break
if not out_str:
    out_str = os.environ.get("FM_OUT")

out = Path(out_str)
out.parent.mkdir(parents=True, exist_ok=True)
doc = {
    "resourceSpans": [
        {
            "scopeSpans": [
                {
                    "spans": [
                        {
                            "traceId": "0123456789abcdef0123456789abcdef",
                            "spanId": "0123456789abcdef",
                            "name": "invoke_agent",
                            "kind": 1,
                            "startTimeUnixNano": "1700000000000000000",
                            "endTimeUnixNano": "1700000000400000000",
                            "attributes": [
                                {"key": "gen_ai.agent.name", "value": {"stringValue": "helper"}},
                                {"key": "faultgate.cost_usd", "value": {"doubleValue": 0.25}},
                            ],
                            "status": {"code": 1},
                        }
                    ]
                }
            ]
        }
    ]
}
tmp = out.with_suffix(".tmp")
tmp.write_text(json.dumps(doc), encoding="utf-8")
os.replace(tmp, out)
sys.exit(0)
''',
        encoding="utf-8",
    )

    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": [sys.executable, str(agent_py), "--out", "{out}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )

    res = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--stage", "smoke"],
    )
    assert res.exit_code == 0
    smoke = json.loads((tmp_path / ".fault-matrix" / "smoke.json").read_text(encoding="utf-8"))
    # 1 ok config, trace cost 0.25, 10 scenarios (race 7) -> 0.25 * 1 * 7 * 2 = 3.5
    assert smoke["projected_race_cost_usd"] == 3.5
    assert "projected worst-case race cost: $3.5000" in res.stdout


def test_projected_race_cost_usd_unknown(tmp_path: Path):
    runner = CliRunner()
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])

    agent_py = tmp_path / "agent_no_cost.py"
    agent_py.write_text(
        '''\
import json, os, sys
from pathlib import Path

out_str = None
for i, arg in enumerate(sys.argv):
    if arg == "--out" and i + 1 < len(sys.argv):
        out_str = sys.argv[i + 1]
        break
if not out_str:
    out_str = os.environ.get("FM_OUT")

out = Path(out_str)
out.parent.mkdir(parents=True, exist_ok=True)
doc = {
    "resourceSpans": [
        {
            "scopeSpans": [
                {
                    "spans": [
                        {
                            "traceId": "0123456789abcdef0123456789abcdef",
                            "spanId": "0123456789abcdef",
                            "name": "invoke_agent",
                            "kind": 1,
                            "startTimeUnixNano": "1700000000000000000",
                            "endTimeUnixNano": "1700000000400000000",
                            "attributes": [
                                {"key": "gen_ai.agent.name", "value": {"stringValue": "helper"}},
                            ],
                            "status": {"code": 1},
                        }
                    ]
                }
            ]
        }
    ]
}
tmp = out.with_suffix(".tmp")
tmp.write_text(json.dumps(doc), encoding="utf-8")
os.replace(tmp, out)
sys.exit(0)
''',
        encoding="utf-8",
    )

    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": [sys.executable, str(agent_py), "--out", "{out}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )

    res = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--stage", "smoke"],
    )
    assert res.exit_code == 0
    smoke = json.loads((tmp_path / ".fault-matrix" / "smoke.json").read_text(encoding="utf-8"))
    assert smoke["projected_race_cost_usd"] == "unknown"
    assert "projected worst-case race cost: unknown" in res.stdout
    assert "cost is unknown for some runs; counted as 0" in res.stderr


def test_plan_runs_nothing(tmp_path: Path):
    runner = CliRunner()
    marker = tmp_path / "marker.txt"
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": [sys.executable, "-c", f"open({repr(str(marker))}, 'w').close()"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )

    res = runner.invoke(app, ["plan", str(matrix_path), "--demand", str(demand_path)])
    assert res.exit_code == 0
    assert not marker.exists()


def test_json_path_directory_exits_2(tmp_path: Path):
    runner = CliRunner()
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": ["agent", "{model}"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )
    existing_dir = tmp_path / "existing_dir"
    existing_dir.mkdir()

    res = runner.invoke(
        app,
        [
            "plan",
            str(matrix_path),
            "--demand",
            str(demand_path),
            "--json",
            str(existing_dir),
        ],
    )
    assert res.exit_code == 2
    err = res.stderr.strip()
    assert err.startswith("error: cannot write ")
    assert str(existing_dir) in err
    assert len(err.splitlines()) == 1


def test_run_fault_matrix_file_exits_2_before_process(tmp_path: Path):
    runner = CliRunner()
    marker = tmp_path / "marker.txt"
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])
    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": [sys.executable, "-c", f"open({repr(str(marker))}, 'w').close()"],
            "factors": {"model": {"m1": {}}},
            "scenarios": "scenarios.json",
        },
    )
    fm_file = tmp_path / ".fault-matrix"
    fm_file.write_text("blocking file", encoding="utf-8")

    res = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--stage", "smoke"],
    )
    assert res.exit_code == 2
    err = res.stderr.strip()
    assert err.startswith("error: cannot write ")
    assert ".fault-matrix" in err
    assert len(err.splitlines()) == 1
    assert not marker.exists()


def test_max_runs_stop_exits_3(tmp_path: Path):
    runner = CliRunner()
    demand_path = _write_json(tmp_path / "demand.json", {"volume_per_month": 100})
    _write_json(tmp_path / "scenarios.json", [{"id": f"s{i:02d}"} for i in range(10)])

    agent_py = tmp_path / "agent_mr.py"
    agent_py.write_text(
        '''\
import json, os, sys
from pathlib import Path

out_str = None
for i, arg in enumerate(sys.argv):
    if arg == "--out" and i + 1 < len(sys.argv):
        out_str = sys.argv[i + 1]
        break
if not out_str:
    out_str = os.environ.get("FM_OUT")

out = Path(out_str)
out.parent.mkdir(parents=True, exist_ok=True)
doc = {
    "resourceSpans": [
        {
            "scopeSpans": [
                {
                    "spans": [
                        {
                            "traceId": "0123456789abcdef0123456789abcdef",
                            "spanId": "0123456789abcdef",
                            "name": "invoke_agent",
                            "kind": 1,
                            "startTimeUnixNano": "1700000000000000000",
                            "endTimeUnixNano": "1700000000400000000",
                            "attributes": [
                                {"key": "gen_ai.agent.name", "value": {"stringValue": "helper"}},
                                {"key": "faultgate.cost_usd", "value": {"doubleValue": 0.05}},
                            ],
                            "status": {"code": 1},
                        }
                    ]
                }
            ]
        }
    ]
}
tmp = out.with_suffix(".tmp")
tmp.write_text(json.dumps(doc), encoding="utf-8")
os.replace(tmp, out)
sys.exit(0)
''',
        encoding="utf-8",
    )

    matrix_path = _write_json(
        tmp_path / "matrix.json",
        {
            "command": [sys.executable, str(agent_py), "--out", "{out}"],
            "factors": {"model": {"m1": {}, "m2": {}}},
            "scenarios": "scenarios.json",
            "limits": {"parallel": 1, "max_runs": 1},
        },
    )

    res = runner.invoke(
        app,
        ["run", str(matrix_path), "--demand", str(demand_path), "--stage", "smoke"],
    )
    assert res.exit_code == 3
    assert "max_runs" in res.output
    assert "stopped before the next batch: max_runs limit reached" in res.output

    smoke = json.loads((tmp_path / ".fault-matrix" / "smoke.json").read_text(encoding="utf-8"))
    assert smoke["stopped"] == "max_runs"
    assert smoke["totals"]["configurations"] == 2
    assert smoke["totals"]["ok"] == 1
    assert smoke["totals"]["not_run"] == 1


def test_plan_with_no_inputs_and_no_faultmatrix_yaml_exits_2(tmp_path: Path, monkeypatch):
    """With no argument and no faultmatrix.yaml, the JSON path still needs both files."""
    monkeypatch.chdir(tmp_path)

    res = CliRunner().invoke(app, ["plan"])

    assert res.exit_code == 2
    assert "no faultmatrix.yaml" in res.output
