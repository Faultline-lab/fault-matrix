"""Tests for Task E: the non-printing rerank function and the rank command.

The golden files in tests/data/rerank were captured from the rank command before
its body moved into rank.rerank; the command output must stay byte-identical.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

from fault_matrix.demand import Demand, load_demand
from fault_matrix.rank import rerank
from fault_matrix.results import Results, read_results, write_results

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).resolve().parent / "data" / "rerank"
CASES = ("stored", "preference", "must")
ROW_RE = re.compile(
    r"^#(\d+) \(tie group (\d+)\) (\S+)  (all musts met|musts failed|musts unknown)"
)


def _golden(case: str, kind: str) -> str:
    return (DATA / f"{case}.{kind}.txt").read_text(encoding="utf-8")


def _golden_rows(case: str) -> list[tuple[int, int, str, str]]:
    rows = []
    for line in _golden(case, "stdout").splitlines():
        match = ROW_RE.match(line)
        if match:
            rank, tie, cid, label = match.groups()
            rows.append((int(rank), int(tie), cid, label))
    return rows


def _run_rank(results_path: Path, demand_path: Path) -> subprocess.CompletedProcess[str]:
    """Run the real rank command in a fresh interpreter, as a user would."""
    env = os.environ.copy()
    src_dir = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src_dir + (";" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    script = (
        "import sys; sys.argv = ['fault-matrix', 'rank', __RES__, '--demand', __DEM__];"
        "from fault_matrix.cli import app; app()"
    )
    script = script.replace("__RES__", json.dumps(str(results_path))).replace(
        "__DEM__", json.dumps(str(demand_path))
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=300,
    )


# ------------------------------------------------------------------ (1) golden output


@pytest.mark.parametrize("case", CASES)
def test_rank_output_matches_golden(case: str):
    proc = _run_rank(DATA / "results.json", DATA / f"demand-{case}.json")
    assert proc.stdout == _golden(case, "stdout")
    assert proc.stderr == _golden(case, "stderr")
    assert proc.returncode == int(_golden(case, "exit").strip())


# ------------------------------------------------------------------ (2) rerank rows


@pytest.mark.parametrize("case", CASES)
def test_rerank_rows_match_golden_output(case: str, capsys):
    res = read_results(DATA / "results.json")
    result = rerank(res, load_demand(DATA / f"demand-{case}.json"))

    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == "", "rerank must print nothing"

    assert result.decision.leaderboard is result.rows
    assert result.outcome == result.decision.outcome
    assert result.candidate == result.decision.candidate
    assert result.warnings == result.decision.warnings
    assert isinstance(result.runs_needed, dict)

    got = []
    for row in result.rows:
        assert {"rank", "tie_group", "musts", "metrics", "intervals"} <= set(row)
        statuses = [m["status"] for m in row["musts"]]
        if "failed" in statuses:
            label = "musts failed"
        elif "unknown" in statuses:
            label = "musts unknown"
        else:
            label = "all musts met"
        got.append((row["rank"], row["tie_group"], row["config_id"], label))
    assert got == _golden_rows(case)


def test_rerank_reports_provisional_and_race_again():
    res = read_results(DATA / "results.json")

    same = rerank(res, load_demand(DATA / "demand-stored.json"))
    assert same.provisional is False
    assert same.race_again == []
    assert same.newly_allowed == []

    changed = rerank(res, load_demand(DATA / "demand-preference.json"))
    assert changed.provisional is True
    assert changed.race_again == [("cfg_ccc", "inferior point estimate")]

    changed_must = rerank(res, load_demand(DATA / "demand-must.json"))
    assert changed_must.provisional is True
    assert changed_must.race_again == [
        ("cfg_ccc", "inferior point estimate"),
        ("cfg_ddd", "correctness 0.000000 < 0.5"),
    ]


# ------------------------------------------------------------ (3) newly allowed


STORED_FACT_DEMAND = {
    "volume_per_month": 1000,
    "must": [{"fact": "vendor", "in": ["a"]}],
    "prefer": [{"metric": "correctness"}],
}


def _results_with_facts() -> Results:
    """The golden results, with a stored fact must and one excluded configuration."""
    doc = json.loads((DATA / "results.json").read_text(encoding="utf-8"))
    doc["inputs"]["demand"] = STORED_FACT_DEMAND
    vendors = {"cfg_aaa": "a", "cfg_bbb": "b", "cfg_ccc": "c", "cfg_ddd": "b"}
    doc["configurations"] = [
        {
            "config_id": cid,
            "options": {"model": cid[-3:], "rules": "v1"},
            "facts": {"model": {"vendor": vendors[cid]}, "rules": {"tier": "std"}},
            "excluded": cid == "cfg_ddd",
        }
        for cid in sorted(vendors)
    ]
    return Results.model_validate(doc)


def test_newly_allowed_lists_configurations_a_relaxed_fact_must_allows():
    res = _results_with_facts()
    relaxed = Demand.model_validate(
        {
            "volume_per_month": 1000,
            "must": [{"fact": "vendor", "in": ["a", "b"]}],
            "prefer": [{"metric": "correctness"}],
        }
    )
    result = rerank(res, relaxed)
    # cfg_bbb breaks the stored must and passes the new one; cfg_ddd would too
    # but is excluded; cfg_ccc breaks both.
    assert result.newly_allowed == ["cfg_bbb"]


def test_newly_allowed_is_empty_when_fact_musts_are_unchanged():
    res = _results_with_facts()
    result = rerank(res, Demand.model_validate(STORED_FACT_DEMAND))
    assert result.newly_allowed == []


def test_newly_allowed_lists_all_when_fact_musts_are_dropped():
    res = _results_with_facts()
    dropped = Demand.model_validate(
        {"volume_per_month": 1000, "prefer": [{"metric": "correctness"}]}
    )
    result = rerank(res, dropped)
    assert result.newly_allowed == ["cfg_bbb", "cfg_ccc"]


def test_rank_prints_newly_allowed_lines(tmp_path: Path):
    results_path = tmp_path / "results.json"
    write_results(results_path, _results_with_facts())
    demand_path = tmp_path / "demand.json"
    demand_path.write_text(
        json.dumps(
            {
                "volume_per_month": 1000,
                "must": [{"fact": "vendor", "in": ["a", "b"]}],
                "prefer": [{"metric": "correctness"}],
            }
        ),
        encoding="utf-8",
    )
    proc = _run_rank(results_path, demand_path)
    assert proc.returncode == 0, proc.stderr
    assert (
        "removed before running, allowed by the new demand: cfg_bbb" in proc.stdout
    )
    assert "allowed by the new demand: cfg_ddd" not in proc.stdout  # excluded
