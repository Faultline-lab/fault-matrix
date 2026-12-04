"""M3 acceptance: the shared run cache between racing and SMAC, an identical rerun, no ports.

Every test here is slow by design: real SMAC3, the real toy agent in a subprocess, and a
copy of examples/toy in tmp_path.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil
import sys

import psutil
import pytest
from typer.testing import CliRunner

from fault_matrix.cli import app
from fault_matrix.results import read_results

TOY = Path(__file__).resolve().parents[1] / "examples" / "toy"
SRC = Path(__file__).resolve().parents[1] / "src"
STARTS = "agent-starts"


@pytest.fixture(autouse=True)
def needs_smac():
    pytest.importorskip("smac")


def _copy_toy(tmp_path: Path, monkeypatch) -> tuple[Path, Path, Path]:
    """A copy of examples/toy whose agent counts its own starts; returns matrix, demand, starts.

    The wrapper notes "<config> <scenario> <seed>" before handing the same arguments to the
    real toy agent, so the counter and the run cache name the same runs. One file per start
    because the runner starts agents in parallel.
    """
    monkeypatch.setenv("PYTHONHASHSEED", "0")
    shutil.copytree(TOY, tmp_path, dirs_exist_ok=True)
    starts = tmp_path / STARTS
    starts.mkdir()
    wrapper = tmp_path / "counting_agent.py"
    wrapper.write_text(
        "import os\n"
        "import sys\n"
        "import time\n"
        f"sys.path.insert(0, {str(SRC)!r})\n"
        "from pathlib import Path\n"
        "from fault_matrix.toy_agent import main\n"
        "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
        f"note = Path({str(starts)!r}) / (\n"
        "    f'{out.parent.parent.name} {out.parent.name} {out.stem}'\n"
        "    f' {os.getpid()} {time.time_ns()}'\n"
        ")\n"
        "note.write_text('', encoding='utf-8')\n"
        "main(sys.argv[1:])\n",
        encoding="utf-8",
    )
    matrix = tmp_path / "matrix.json"
    doc = json.loads(matrix.read_text(encoding="utf-8"))
    doc["limits"]["max_runs"] = 3000
    doc["command"] = [
        sys.executable,
        str(wrapper),
        "--harness", "{harness}",
        "--model", "{model}",
        "--rules", "{rules}",
        "--prompt", "{prompt}",
        "--scenario", "{scenario}",
        "--seed", "{seed}",
        "--out", "{out}",
    ]
    matrix.write_text(json.dumps(doc), encoding="utf-8")
    return matrix, tmp_path / "demand.json", starts


def _run(matrix: Path, demand: Path, searcher: str):
    return CliRunner().invoke(
        app, ["run", str(matrix), "--demand", str(demand), "--searcher", searcher, "--yes"]
    )


def _starts(starts: Path) -> list[str]:
    """The "<config> <scenario> <seed>" of every agent start, oldest first."""
    files = sorted(starts.iterdir(), key=lambda path: path.stat().st_mtime_ns)
    return [" ".join(path.name.split(" ")[:3]) for path in files]


def _stripped(doc: dict) -> dict:
    """results.json without the wall-clock fields and the counters a rerun changes."""
    doc = copy.deepcopy(doc)
    doc["inputs"].pop("created_utc", None)
    for key in ("runs_started", "runs_cached"):
        doc["counts"].pop(key, None)
    if doc.get("searcher"):
        doc["searcher"].pop("seconds_per_trial", None)  # wall time, like created_utc
    return doc


def _listening_sockets() -> list:
    return [
        conn
        for conn in psutil.Process().net_connections(kind="inet")
        if conn.status == psutil.CONN_LISTEN
    ]


@pytest.mark.slow
def test_a6_a_smac_run_never_repeats_a_racing_run(tmp_path: Path, monkeypatch):
    """Racing then SMAC on the same files: no agent start of the SMAC run repeats racing's."""
    matrix, demand, starts = _copy_toy(tmp_path, monkeypatch)

    racing = _run(matrix, demand, "racing")
    assert racing.exit_code in (0, 3), racing.stdout[-3000:] + racing.stderr[-3000:]
    racing_starts = _starts(starts)
    assert racing_starts

    smac = _run(matrix, demand, "smac")
    assert smac.exit_code in (0, 3), smac.stdout[-3000:] + smac.stderr[-3000:]
    assert "searcher: smac (--searcher smac)" in smac.stdout
    smac_starts = _starts(starts)[len(racing_starts):]

    assert set(smac_starts).isdisjoint(racing_starts)
    results = read_results(tmp_path / ".fault-matrix" / "results.json")
    assert results.searcher is not None
    assert results.searcher.name == "smac"
    # Every agent start of the SMAC run was a fresh run: the rest came from racing's cache.
    assert results.counts.runs_started == len(smac_starts)


@pytest.mark.slow
def test_a8b_a_second_identical_smac_run_starts_no_agent(tmp_path: Path, monkeypatch):
    """The second identical SMAC run reads the whole trajectory from the cache."""
    matrix, demand, starts = _copy_toy(tmp_path, monkeypatch)

    first = _run(matrix, demand, "smac")
    assert first.exit_code in (0, 3), first.stdout[-3000:] + first.stderr[-3000:]
    before = _starts(starts)
    assert before
    first_doc = json.loads(
        (tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8")
    )

    second = _run(matrix, demand, "smac")
    assert second.exit_code == first.exit_code, second.stdout[-3000:] + second.stderr[-3000:]
    assert _starts(starts) == before
    second_doc = json.loads(
        (tmp_path / ".fault-matrix" / "results.json").read_text(encoding="utf-8")
    )
    assert second_doc["counts"]["runs_started"] == 0
    assert _stripped(second_doc) == _stripped(first_doc)


@pytest.mark.slow
def test_a13_a_smac_search_opens_no_listening_socket(tmp_path: Path, monkeypatch):
    """SMAC runs in-process; no LISTEN socket exists at any tell, nor after the search."""
    from test_confirm import compare_result
    from test_smac_search import Runner, wide_world

    from fault_matrix import smac_search
    from fault_matrix.schemas import Limits
    from fault_matrix.search import search

    monkeypatch.setenv("PYTHONHASHSEED", "0")
    plan, matrix, demand, race, held_out, weights = wide_world()
    options = {config.id: config.options for config in plan.configs}
    runner = Runner(options)
    cache: dict = {}
    tells: list[int] = []
    seen: list = []

    class WatchedSmac(smac_search.SmacSearcher):
        def tell(self, records):
            super().tell(records)
            tells.append(len(records))
            seen.extend(_listening_sockets())

    def factory(config_ids):
        return WatchedSmac(
            config_ids,
            plan,
            matrix,
            race,
            weights,
            demand,
            matrix.search.seed,
            batch=8,
            n_trials=150,
            output_dir=tmp_path / "smac",
            log_file=tmp_path / "smac" / "smac.log",
            name="a13",
        )

    def execute(asks):
        records = []
        for ask in asks:
            if ask not in cache:
                cache[ask] = runner(ask)
            records.append(cache[ask])
        return records, None

    results = search(
        plan,
        race,
        held_out,
        weights,
        matrix,
        demand,
        execute,
        lambda config_id: [{"config": config_id, "seed": seed} for seed in (0, 1, 2)],
        smoke_ok=sorted(options),
        compare=lambda baseline, candidate, seed=0: compare_result("SHIP"),
        limits=Limits(max_runs=400, parallel=1, timeout_s=10),
        is_cached=lambda ask: ask in cache,
        searcher_factory=factory,
    )

    assert tells, "no tell ran: the socket check never executed"
    assert results.searcher is not None
    assert results.searcher.name == "smac"
    assert seen == []
    assert _listening_sockets() == []
