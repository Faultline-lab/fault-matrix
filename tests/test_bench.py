"""Tests for fault-matrix bench: in-process racing and random rows, CLI wiring, one slow SMAC row."""

from __future__ import annotations

import importlib.util
import json
import sys
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from typer.testing import CliRunner

from fault_matrix.bench import _candidate, _summarise, format_table, run_bench
from fault_matrix.cli import app

NOT_INSTALLED = 'SMAC3 is not installed: pip install "fault-matrix[smac]"'
RATE_KEYS = ("true_best_found", "false_drop", "must_breaker_recommended", "gain_claim")
# created_utc is a wall-clock stamp too; the JSON is identical apart from both.
TIME_KEYS = {"wall_time_s", "created_utc"}


def _without_time(value):
    if isinstance(value, dict):
        return {k: _without_time(v) for k, v in value.items() if k not in TIME_KEYS}
    if isinstance(value, list):
        return [_without_time(v) for v in value]
    return value


def _fake_spec(monkeypatch, found: bool) -> None:
    real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *a, **k: (object() if found else None)
        if name == "smac"
        else real(name, *a, **k),
    )


def test_g16_racing_and_random_report_every_metric_with_intervals():
    # One seed per worker: seeds are independent and the report is sorted by seed, so this
    # is the same document one worker gives (pinned by the pool test below).
    doc = run_bench("g16", seeds=3, searchers=["racing", "random"], workers=3)

    assert doc["grid"] == "g16"
    assert doc["configurations"] == 15
    assert doc["race_scenarios"] == 28
    assert doc["seeds_requested"] == 3
    assert doc["python"].startswith("3.")
    assert "smac_version" in doc and doc["created_utc"]
    assert set(doc["searchers"]) == {"racing", "random"}

    exhaustive = 15 * 28 * 2
    for name, entry in doc["searchers"].items():
        assert entry["seeds_used"] == 3
        runs = entry["runs_used"]
        assert runs["exhaustive"] == exhaustive
        assert runs["median"] >= 1 and runs["p90"] >= runs["median"]
        assert 0 < runs["median_ratio"] <= 1 and runs["p90_ratio"] <= 1
        for key in RATE_KEYS:
            rate = entry[key]
            assert set(rate) == {"k", "n", "rate", "lo", "hi"}
            assert rate["n"] == 3
            assert 0.0 <= rate["lo"] <= rate["rate"] <= rate["hi"] <= 1.0
        money = entry["money_left_usd"]
        assert set(money) == {"n", "median", "mean"}
        assert money["n"] <= 3
        assert isinstance(entry["wall_time_s"], float)
        assert "median_seconds_per_trial" not in entry

    table = format_table(doc)
    assert "racing" in table and "random" in table


def test_same_arguments_give_identical_json_apart_from_wall_time():
    # Two independent runs of the same arguments, side by side (each over its own worker
    # pool) instead of back to back: the comparison is the same, the wall clock is halved.
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(run_bench, "g16", seeds=2, searchers=["racing", "random"], workers=2)
            for _ in range(2)
        ]
        first, second = [future.result() for future in futures]
    assert _without_time(first) == _without_time(second)


def test_a_provisional_seed_is_not_counted_as_found_best():
    """G2: found_best is the decision candidate, and PROVISIONAL names none."""
    provisional = types.SimpleNamespace(
        outcome="PROVISIONAL", leaderboard=[types.SimpleNamespace(config_id="best", all_met=True)]
    )
    assert _candidate(provisional) is None, "a provisional seed must not count as found_best"
    recommended = types.SimpleNamespace(
        outcome="RECOMMEND", leaderboard=[types.SimpleNamespace(config_id="best", all_met=True)]
    )
    assert _candidate(recommended) == "best"


def test_no_configurations_leaves_the_run_ratios_empty():
    row = {
        "runs_used": 10,
        "found_best": True,
        "false_drop": False,
        "must_breaker": False,
        "gain_claim": False,
        "money_left_usd": None,
        "seconds_per_trial": None,
        "wall_time_s": 0.1,
    }
    entry = _summarise("random", [row], 0)
    assert entry["runs_used"]["exhaustive"] == 0
    assert entry["runs_used"]["median_ratio"] is None
    assert entry["runs_used"]["p90_ratio"] is None


def test_max_wall_s_stops_before_starting_new_seeds():
    doc = run_bench("g16", seeds=3, searchers=["racing"], max_wall_s=0.0)
    entry = doc["searchers"]["racing"]
    assert entry["seeds_used"] == 0
    assert entry["runs_used"]["median"] is None
    assert entry["runs_used"]["median_ratio"] is None
    assert entry["true_best_found"] == {"k": 0, "n": 0, "rate": 0.0, "lo": 0.0, "hi": 1.0}
    assert entry["money_left_usd"] == {"n": 0, "median": None, "mean": None}


def test_workers_run_seeds_in_a_pool_and_agree_with_one_worker():
    one = run_bench("g16", seeds=2, searchers=["random"], workers=1)
    two = run_bench("g16", seeds=2, searchers=["random"], workers=2)
    assert _without_time(one) == _without_time(two)
    assert two["searchers"]["random"]["seeds_used"] == 2


def test_unknown_grid_exits_2():
    res = CliRunner().invoke(
        app, ["bench", "--grid", "nope", "--seeds", "1", "--searchers", "racing"]
    )
    assert res.exit_code == 2
    assert "unknown grid" in res.stderr


def test_unknown_searcher_exits_2():
    res = CliRunner().invoke(
        app, ["bench", "--grid", "g16", "--seeds", "1", "--searchers", "racing,nope"]
    )
    assert res.exit_code == 2
    assert "nope" in res.stderr


def test_cli_bench_writes_the_json_and_prints_the_table(tmp_path: Path):
    out = tmp_path / "bench.json"
    res = CliRunner().invoke(
        app,
        [
            "bench", "--grid", "g16", "--seeds", "1", "--searchers", "random",
            "--json", str(out),
        ],
    )

    assert res.exit_code == 0, res.stderr
    assert "grid" in res.stdout and "random" in res.stdout
    assert "median" in res.stdout and "ratio" in res.stdout
    assert res.stdout.strip().endswith(f"wrote {out}")
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["grid"] == "g16"
    assert doc["searchers"]["random"]["seeds_used"] == 1


@pytest.mark.parametrize(
    "args",
    [
        ["--seeds", "0", "--searchers", "racing"],
        ["--workers", "0", "--searchers", "racing"],
        ["--searchers", ""],
    ],
)
def test_bad_bench_arguments_exit_2(args):
    res = CliRunner().invoke(app, ["bench", "--grid", "g16", *args])
    assert res.exit_code == 2
    assert res.stderr.startswith("error:")


def test_smac_without_the_extra_exits_2(monkeypatch):
    _fake_spec(monkeypatch, found=False)
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    res = CliRunner().invoke(
        app, ["bench", "--grid", "g16", "--seeds", "1", "--searchers", "racing,smac"]
    )
    assert res.exit_code == 2
    assert res.stderr.strip() == NOT_INSTALLED


def _stub_smac(monkeypatch, made: list) -> None:
    """A Searcher stand-in for fault_matrix.smac_search (the real module needs the extra)."""

    class Stub:
        name = "smac"
        version = "2.4.1"
        seconds_per_trial = 0.25

        def __init__(
            self,
            config_ids,
            plan,
            matrix,
            race,
            weights,
            demand,
            seed,
            *,
            batch,
            n_trials,
            output_dir,
            log_file,
            name,
        ):
            made.append(
                {
                    "config_ids": list(config_ids),
                    "plan": plan,
                    "race": list(race),
                    "seed": seed,
                    "batch": batch,
                    "n_trials": n_trials,
                    "output_dir": Path(output_dir),
                    "log_file": Path(log_file),
                    "name": name,
                }
            )
            self.config_ids = list(config_ids)
            self.done = False
            self.stop_reason = None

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
                config_id: {
                    "status": "never proposed",
                    "round": None,
                    "reason": "never proposed",
                }
                for config_id in self.config_ids
            }

        def close(self):
            pass

    module = types.ModuleType("fault_matrix.smac_search")
    module.SmacSearcher = Stub
    monkeypatch.setitem(sys.modules, "fault_matrix.smac_search", module)


def test_smac_row_gets_a_temporary_output_dir_and_the_budget(monkeypatch):
    made: list = []
    _stub_smac(monkeypatch, made)

    doc = run_bench("g16", seeds=1, searchers=["smac"])

    assert len(made) == 1
    kwargs = made[0]
    assert kwargs["plan"].cs is not None, "SMAC needs the ConfigurationSpace build_space made"
    assert kwargs["seed"] == 0
    assert kwargs["race"]  # the seed's race scenarios
    assert kwargs["n_trials"] == int(0.40 * 15 * 28 * 2)
    assert kwargs["batch"] == 8  # the grid's limits.parallel
    assert len(kwargs["name"]) == 16 and all(c in "0123456789abcdef" for c in kwargs["name"])
    assert kwargs["log_file"] == kwargs["output_dir"] / "smac.log"
    assert not kwargs["output_dir"].exists(), "the TemporaryDirectory is cleaned up"

    entry = doc["searchers"]["smac"]
    assert entry["seeds_used"] == 1
    assert entry["median_seconds_per_trial"] == 0.25
    assert "wall_time_s" in entry


def test_relaunches_under_hashseed_zero_when_smac_is_selected(monkeypatch):
    _fake_spec(monkeypatch, found=True)
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    argv = ["fault-matrix", "bench", "--grid", "g16", "--seeds", "1", "--searchers", "racing,smac"]
    monkeypatch.setattr(sys, "argv", argv)
    calls = []

    def fake_relaunch(args):
        calls.append(args)
        return 7

    monkeypatch.setattr("fault_matrix.cli._relaunch", fake_relaunch)

    res = CliRunner().invoke(app, argv[1:])

    assert res.exit_code == 7
    assert calls == [argv[1:]]


@pytest.mark.slow
def test_toy_five_seeds_racing_and_random_finish_under_five_minutes(tmp_path: Path):
    out = tmp_path / "bench.json"
    started = time.time()
    res = CliRunner().invoke(
        app,
        [
            "bench", "--grid", "toy", "--seeds", "5", "--searchers", "racing,random",
            "--json", str(out),
        ],
    )
    elapsed = time.time() - started

    assert res.exit_code == 0, res.stderr
    assert elapsed < 300, f"bench took {elapsed:.1f} s"
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["grid"] == "toy"
    assert set(doc["searchers"]) == {"racing", "random"}
    assert doc["searchers"]["racing"]["seeds_used"] == 5
    assert doc["searchers"]["random"]["seeds_used"] == 5


# ponytail: too slow to bound in the .venv (SMAC is absent there); kept slow for the probe venv.
@pytest.mark.slow
def test_smac_row_on_g64_is_measured():
    pytest.importorskip("smac")
    started = time.time()
    doc = run_bench("g64", seeds=1, searchers=["smac"])
    elapsed = time.time() - started

    entry = doc["searchers"]["smac"]
    assert entry["seeds_used"] == 1
    assert entry["runs_used"]["exhaustive"] == 63 * 28 * 2
    assert entry["median_seconds_per_trial"] is not None
    assert 0.0 <= entry["true_best_found"]["rate"] <= 1.0
    assert elapsed >= 0
