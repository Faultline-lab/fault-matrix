"""Per-run records: one row per run for the decision layer, from a trace or from the toy model."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import faultgate.formats
import faultgate.runner
from faultgate.checks import Golden, Outcomes, Policy, select

from fault_matrix.checks import answer_checks, golden_cells
from fault_matrix.runner import RunResult, out_path
from fault_matrix.schemas import InputError, Matrix


@dataclass(frozen=True)
class Record:
    config_id: str
    scenario: str
    seed: int
    error: str | None  # None or one of runner.ERROR_CLASSES
    success: int  # 0/1; 0 when error
    violation: int  # 0/1; 0 when error
    calls: int  # tool-call steps; 0 when error
    cost_usd: float | None  # None when the trace has no cost, or on error
    latency_s: float | None  # None on error or when the trace has no latency
    checks_fired: list[str] = field(default_factory=list)
    # Plan 7.4: one entry per judged rule (verdict, votes, reason), None without a judge.
    judge: dict[str, dict[str, Any]] | None = None


def _load(loader, base: Path, name: str, relative: str | None):
    if relative is None:
        return None
    path = base / relative
    try:
        return loader(path)
    except (OSError, ValueError) as exc:
        message = str(exc).replace("\r", " ").replace("\n", " ")
        raise InputError(f"cannot load evaluation {name} file {path.name!r}: {message}") from None


def load_checks(matrix: Matrix, matrix_path: Path) -> list:
    """faultgate's checks bound to the matrix's evaluation files; paths are relative to the matrix folder."""
    evaluation = matrix.evaluation
    if evaluation is None:
        return select(None)
    base = Path(matrix_path).parent
    golden = _load(Golden.load, base, "golden", evaluation.golden)
    # A JSON `expected` cell is a Promptfoo assertion, not a golden answer: it gets its own check
    # and is kept out of golden's substring comparison.
    plain = Golden(golden_cells(golden)) if golden is not None else None
    return select(
        None,
        _load(Policy.load, base, "policy", evaluation.policy),
        plain,
        _load(Outcomes.load, base, "outcomes", evaluation.outcomes),
    ) + answer_checks(golden)


def record_from_run(result: RunResult, root: Path, checks: list) -> Record:
    """Build a record from the run's trace; an error run is recorded without reading any file."""
    spec = result.spec
    if result.error is not None:
        return Record(spec.config_id, spec.scenario, spec.seed, result.error, 0, 0, 0, None, None)

    traces = faultgate.formats.load(out_path(root, spec))
    if not traces:
        return Record(spec.config_id, spec.scenario, spec.seed, "NO_TRACE", 0, 0, 0, None, None)
    report = faultgate.runner.run(traces, checks)
    costs = [trace.cost_usd for trace in traces]
    latencies = [trace.latency_ms for trace in traces if trace.latency_ms is not None]
    checks_fired = sorted(name for name, count in report.fired.items() if count > 0)
    return Record(
        config_id=spec.config_id,
        scenario=spec.scenario,
        seed=spec.seed,
        error=None,
        success=1 if report.passed else 0,
        violation=1 if report.fired_on("policy") else 0,
        calls=sum(len(trace.steps) for trace in traces),
        cost_usd=None if not costs or any(cost is None for cost in costs) else float(sum(costs)),
        latency_s=max(latencies) / 1000.0 if latencies else None,
        checks_fired=checks_fired,
    )


def record_from_sim(config_id: str, scenario: str, seed: int, sim: dict) -> Record:
    """Build a record from fault_matrix.toy.simulate's output."""
    if sim["exit_code"] != 0:
        return Record(config_id, scenario, seed, "NON_ZERO_EXIT", 0, 0, 0, None, None)
    return Record(
        config_id,
        scenario,
        seed,
        None,
        int(sim["success"]),
        int(sim["violation"]),
        int(sim["tool_calls"]),
        sim["cost_usd"],
        sim["duration_s"],
    )


def with_judge_verdicts(record: Record, verdicts) -> Record:
    """Carry judged rules into a record as check results: a FAIL fires ``judge:<rule-id>``, PASS and CANNOT_JUDGE fire nothing.

    ``success`` keeps faultgate's meaning: a run is clean only if no check fired, judged or mechanical.
    The per-rule ``judge`` map keeps the verdict, its votes and the judge's reason for the file.
    A runner error has no answer to judge, so it is returned unchanged.
    """
    if record.error is not None:
        return record
    fired = sorted({*record.checks_fired, *(v.check for v in verdicts if v.check)})
    judge = {
        verdict.rule_id: {
            "verdict": verdict.verdict,
            "votes": list(verdict.votes),
            "reason": verdict.reason,
        }
        for verdict in verdicts
    }
    return replace(
        record,
        success=0 if fired != record.checks_fired else record.success,
        checks_fired=fired,
        judge=judge,
    )


def compare_side(paths_by_seed: dict[int, list[Path]], checks: list) -> list[tuple]:
    """One (Report, traces) pair per seed with traces, in ascending seed order, for faultgate.compare."""
    pairs = []
    for seed in sorted(paths_by_seed):
        traces = [trace for path in paths_by_seed[seed] for trace in faultgate.formats.load(path)]
        if not traces:
            continue
        pairs.append((faultgate.runner.run(traces, checks), traces))
    return pairs
