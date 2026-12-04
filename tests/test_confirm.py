"""Tests for held-out confirmation through faultgate compare (B10)."""

import os
import sys
from pathlib import Path

from fault_matrix.confirm import confirm
from fault_matrix.records import compare_side, load_checks
from fault_matrix.runner import RunSpec, out_path, run_all
from fault_matrix.schemas import Limits, Matrix

REPO_ROOT = Path(__file__).resolve().parents[1]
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
INCUMBENT_OPTIONS = {"harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1"}
CANDIDATE_OPTIONS = {"harness": "graph-b", "model": "m-us-1", "rules": "v2", "prompt": "p2"}


def dimension(label, *, delta=None, budget=0.05, scenarios_needed=None, gates=True):
    return {
        "baseline": 0.5,
        "candidate": 0.6,
        "delta": delta,
        "ci": [0.0, 0.1] if delta is not None else None,
        "budget": budget,
        "gates": gates,
        "label": label,
        "scenarios_needed": scenarios_needed,
        "unit": "rate",
        "note": None,
    }


def compare_result(verdict, *, violations=0, dimensions=None):
    """A dict shaped like faultgate.compare.compare's output."""
    dims = dimensions or {
        "correctness": dimension("SAME", delta=0.0),
        "consistency": dimension("SAME", delta=0.0),
        "approach": dimension("SAME", delta=0.0),
        "cost": dimension("SAME", delta=0.0),
        "speed": dimension("SAME", delta=0.0),
    }
    return {
        "verdict": verdict,
        "exit_code": 1 if verdict == "BLOCK" else 0,
        "seed": 0,
        "resamples": 2000,
        "ci_level": 0.95,
        "n": 3,
        "runs": {"baseline": 3, "candidate": 3},
        "dimensions": dims,
        "safety": {
            "violations": violations,
            "runs": 9,
            "upper_bound_95": 0.0 if not violations else None,
            "label": "BLOCK" if violations else "PASS",
        },
        "cost_per_solved": {"baseline": None, "candidate": None, "delta_pct": None},
        "trajectory_similarity": 1.0,
        "new_tools": [],
        "regressions": [],
        "missing": [],
        "policy_violations": [],
        "check_deltas": {},
        "warnings": [],
        "faultgate_version": "0.5.0",
    }


def stub(sides, result):
    """A compare stub that records its positional arguments and returns result."""
    def fake_compare(baseline, candidate, seed=0):
        sides.append((baseline, candidate, seed))
        return result

    return fake_compare


# ---------------------------------------------------------------- skip paths


def test_candidate_is_the_incumbent_skips_compare():
    def never(*args, **kwargs):
        raise AssertionError("compare must not be called")

    def no_side(config_id):
        raise AssertionError("side_of must not be called")

    out = confirm("same", "same", "runner", no_side, seed=7, compare=never)

    assert out.verdict == "SKIPPED"
    assert out.recommend == "same"
    assert out.keep_incumbent is True
    assert "keep the incumbent" in out.message
    assert out.compare is None
    assert out.baseline is None
    assert out.candidate == "same"


def test_no_runner_up_is_not_confirmed_but_recommends_the_candidate():
    def never(*args, **kwargs):
        raise AssertionError("compare must not be called")

    out = confirm("cand", None, None, lambda config_id: [], seed=0, compare=never)

    assert out.verdict == "SKIPPED"
    assert out.recommend == "cand"
    assert out.keep_incumbent is False
    assert "not confirmed: no runner-up" in out.message
    assert out.candidate == "cand"


def test_too_few_baseline_runs_with_an_incumbent_keeps_it():
    def never(*args, **kwargs):
        raise AssertionError("compare must not be called")

    out = confirm("cand", "inc", None, lambda config_id: [["pair"]], seed=0, compare=never)

    assert out.verdict == "SKIPPED"
    assert out.recommend == "inc"
    assert out.keep_incumbent is True
    assert out.compare is None
    assert "not confirmed: baseline has fewer than 2 complete held-out runs" in out.message
    assert out.candidate == "cand"


def test_too_few_candidate_runs_without_an_incumbent_recommends_nobody():
    def never(*args, **kwargs):
        raise AssertionError("compare must not be called")

    def side_of(config_id):
        return [["pair"]] if config_id == "cand" else [["pair"], ["pair"]]

    out = confirm("cand", None, "runner", side_of, 0, never)

    assert out.verdict == "SKIPPED"
    assert out.recommend is None
    assert out.keep_incumbent is False
    assert out.compare is None
    assert "not confirmed: candidate has fewer than 2 complete held-out runs" in out.message
    assert out.candidate == "cand"


def test_compare_value_error_skips_and_keeps_the_incumbent():
    def raising(baseline, candidate, seed=0):
        raise ValueError("baseline side has 1 run, needs 2")

    out = confirm("cand", "inc", None, lambda config_id: [config_id, "run"], 0, raising)

    assert out.verdict == "SKIPPED"
    assert out.recommend == "inc"
    assert out.keep_incumbent is True
    assert out.compare is None
    assert out.baseline == "inc"
    assert out.message == "SKIPPED: not confirmed: baseline side has 1 run, needs 2"
    assert out.candidate == "cand"


def test_compare_value_error_without_an_incumbent_recommends_nobody():
    def raising(baseline, candidate, seed=0):
        raise ValueError("candidate side is empty")

    out = confirm("cand", None, "runner", lambda config_id: [config_id, "run"], 0, raising)

    assert out.verdict == "SKIPPED"
    assert out.recommend is None
    assert out.keep_incumbent is False
    assert out.message == "SKIPPED: not confirmed: candidate side is empty"
    assert out.candidate == "cand"


# ---------------------------------------------------------------- with incumbent


def test_ship_with_an_incumbent_recommends_the_candidate():
    result = compare_result("SHIP")
    sides = []

    out = confirm("cand", "inc", None, lambda config_id: [config_id, "side"], 0, stub(sides, result))

    assert out.verdict == "SHIP"
    assert out.recommend == "cand"
    assert out.keep_incumbent is False
    assert out.baseline == "inc"
    assert out.compare is result
    assert sides == [(["inc", "side"], ["cand", "side"], 0)]
    assert out.candidate == "cand"


def test_review_with_an_incumbent_keeps_it_and_lists_scenarios_needed():
    result = compare_result(
        "REVIEW",
        dimensions={
            "correctness": dimension("INCONCLUSIVE", scenarios_needed=41),
            "speed_p95": dimension("SAME", delta=0.12, budget=0.2, scenarios_needed=None),
        },
    )
    sides = []

    out = confirm("cand", "inc", None, lambda config_id: [config_id, "run"], 3, stub(sides, result))

    assert out.verdict == "REVIEW"
    assert out.recommend == "inc"
    assert out.keep_incumbent is True
    assert out.baseline == "inc"
    assert out.compare is result
    lines = out.message.splitlines()
    assert "correctness: INCONCLUSIVE, scenarios needed: 41" in lines
    assert "cand" in out.message
    assert "speed_p95" not in out.message
    assert out.candidate == "cand"


def test_block_with_an_incumbent_lists_violations_and_worse_dimensions():
    result = compare_result(
        "BLOCK",
        violations=2,
        dimensions={
            "correctness": dimension("SAME", delta=0.0),
            "cost": dimension("WORSE", delta=0.75, budget=0.05),
        },
    )

    out = confirm("cand", "inc", None, lambda config_id: [config_id, "run"], 0, stub([], result))

    assert out.verdict == "BLOCK"
    assert out.recommend == "inc"
    assert out.keep_incumbent is True
    assert out.baseline == "inc"
    assert out.compare is result
    lines = out.message.splitlines()
    assert "policy violations: 2" in lines
    assert "cost: WORSE, delta 0.75, budget 0.05" in lines
    assert out.candidate == "cand"


# ---------------------------------------------------------------- no incumbent


def test_no_incumbent_compares_against_the_runner_up():
    result = compare_result("SHIP")
    sides = []

    out = confirm("cand", None, "runner", lambda config_id: [config_id, "run"], 0, stub(sides, result))

    assert out.verdict == "SHIP"
    assert out.recommend == "cand"
    assert out.keep_incumbent is False
    assert out.baseline == "runner"
    assert out.message == "SHIP: recommend cand over runner"
    assert sides == [(["runner", "run"], ["cand", "run"], 0)]
    assert out.candidate == "cand"


def test_no_incumbent_review_recommends_candidate_without_saying_recommend():
    result = compare_result(
        "REVIEW", dimensions={"approach": dimension("INCONCLUSIVE", scenarios_needed=12)}
    )

    out = confirm("cand", None, "runner", lambda config_id: [config_id, "run"], 0, stub([], result))

    assert out.verdict == "REVIEW"
    assert out.recommend == "cand"
    assert out.keep_incumbent is False
    assert "REVIEW" in out.message
    assert "approach: INCONCLUSIVE, scenarios needed: 12" in out.message
    assert "recommend" not in out.message.lower()
    assert "cand leads runner" in out.message
    assert "could not separate them" in out.message
    assert out.candidate == "cand"


def test_no_incumbent_block_reports_no_confident_winner():
    result = compare_result(
        "BLOCK",
        violations=1,
        dimensions={"speed": dimension("WORSE", delta=0.4, budget=0.10)},
    )

    out = confirm("cand", None, "runner", lambda config_id: [config_id, "run"], 0, stub([], result))

    assert out.verdict == "BLOCK"
    assert out.recommend is None
    assert out.keep_incumbent is False
    assert out.baseline == "runner"
    assert "no confident winner" in out.message
    assert "policy violations: 1" in out.message
    assert "speed: WORSE, delta 0.4, budget 0.1" in out.message
    assert out.candidate == "cand"


def test_messages_are_plain_ascii_one_item_per_line():
    result = compare_result(
        "BLOCK",
        violations=2,
        dimensions={"cost": dimension("WORSE", delta=0.75, budget=0.05)},
    )

    out = confirm("cand", "inc", None, lambda config_id: [config_id, "run"], 0, stub([], result))

    out.message.encode("ascii")
    assert all(line.strip() and "\n" not in line for line in out.message.splitlines())


# ---------------------------------------------------------------- real end to end


def add_src_to_path(monkeypatch):
    src = str(REPO_ROOT / "src")
    existing = os.environ.get("PYTHONPATH")
    monkeypatch.setenv("PYTHONPATH", src if not existing else f"{src};{existing}")


def test_real_toy_traces_go_through_faultgate_compare(tmp_path, monkeypatch):
    add_src_to_path(monkeypatch)
    scenarios = ["refund-17", "billing-19", "refund-18"]
    seeds = (0, 1, 2)
    configs = {"inc": INCUMBENT_OPTIONS, "cand": CANDIDATE_OPTIONS}
    specs = [
        RunSpec(config_id, options, scenario, seed)
        for config_id, options in configs.items()
        for scenario in scenarios
        for seed in seeds
    ]
    report = run_all(TOY_COMMAND, specs, tmp_path, Limits(parallel=8, timeout_s=60), lambda m: None)
    assert report.started == len(specs)
    assert all(result.error is None for result in report.results)

    matrix = Matrix(command=["x"], factors={"f": {"a": {}}}, scenarios="scenarios.json")
    checks = load_checks(matrix, tmp_path / "matrix.json")
    paths = {config_id: {} for config_id in configs}
    for result in report.results:
        spec = result.spec
        if result.error is None:
            paths[spec.config_id].setdefault(spec.seed, []).append(out_path(tmp_path, spec))

    def side_of(config_id):
        return compare_side(paths[config_id], checks)

    out = confirm("cand", "inc", None, side_of, seed=11)

    assert out.verdict in {"SHIP", "REVIEW", "BLOCK"}
    assert out.baseline == "inc"
    assert out.candidate == "cand"
    assert out.compare is not None
    assert out.compare["verdict"] == out.verdict
    assert out.compare["seed"] == 11
    assert "dimensions" in out.compare
    assert set(out.compare["dimensions"]) >= {"correctness", "consistency", "approach", "cost", "speed"}
    assert out.message.startswith(out.verdict + ":")
    if out.verdict == "SHIP":
        assert out.recommend == "cand"
        assert out.keep_incumbent is False
        assert out.message == "SHIP: recommend cand over inc"
    else:
        assert out.recommend == "inc"
        assert out.keep_incumbent is True
        assert "inc" in out.message
        if out.verdict == "REVIEW":
            assert "cand" in out.message
