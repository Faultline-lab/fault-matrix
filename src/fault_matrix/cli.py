"""Fault-Matrix command line interface: plan, run, and rank."""

from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from typing import TYPE_CHECKING, Any

import faultgate.compare
from pydantic import ValidationError
import typer

from fault_matrix import auto
from fault_matrix.bounds import SCOPE_LABELS
from fault_matrix.confirm import Confirmation, confirm
from fault_matrix.demand import (
    Demand,
    MetricMust,
    load_demand,
    violation_runs_needed,
)
from fault_matrix.metrics import (
    first_preference,
    is_rate_need,
    rate_need_limit_alpha,
)
from fault_matrix.rank import _must_key, _rank_from_stored, rerank
from fault_matrix.sizing import (
    NO_PRACTICAL_SIZE,
    best_possible,
    size_for_power,
    zero_failure_n,
)
from fault_matrix.records import (
    Record,
    compare_side,
    load_checks,
    record_from_run,
    with_judge_verdicts,
)
from fault_matrix.results import (
    ConfirmationResult,
    Counts,
    Inputs,
    LeaderboardRow,
    MustResult,
    Recommendation,
    Record as ResultRecord,
    Results,
    left_out_note,
    read_results,
    write_results,
)

from fault_matrix.runner import (
    RETRYABLE_ERRORS,
    BatchReport,
    RunResult,
    RunSpec,
    cached_error,
    command_hash,
    load_trace_cost,
    out_path,
    run_all,
    write_trace_index,
)
from fault_matrix.schemas import (
    InputError,
    Limits,
    Matrix,
    Scenario,
    load_matrix,
    load_scenarios,
)
if TYPE_CHECKING:
    from fault_matrix.space import SpacePlan

app = typer.Typer(add_completion=False, pretty_exceptions_enable=False)


def print_ascii(text: Any = "", file=None) -> None:
    """Print text encoded as ASCII with control chars and non-ASCII escaped."""
    escaped: list[str] = []
    for ch in str(text):
        code = ord(ch)
        if ch == "\r":
            escaped.append(r"\r")
        elif ch == "\n":
            escaped.append(r"\n")
        elif ch == "\t":
            escaped.append(r"\t")
        elif code < 32 or code == 127:
            escaped.append(f"\\x{code:02x}")
        else:
            escaped.append(ch)
    safe = "".join(escaped).encode("ascii", "backslashreplace").decode("ascii")
    if file is None:
        file = sys.stdout
    print(safe, file=file)


def _stdin_is_interactive() -> bool:
    """Return True if stdin is attached to an interactive terminal."""
    return sys.stdin.isatty()


def _incumbent_line(matrix: Matrix, space_plan: SpacePlan) -> str:
    if matrix.incumbent is None:
        return "incumbent: none"
    factors = sorted(matrix.incumbent.keys())
    opts = " ".join(f"{f}={matrix.incumbent[f]}" for f in factors)
    status = "passes" if space_plan.incumbent_passes else "breaks"
    return f"incumbent: {opts} {status} the fact musts"


def _write_atomic_json(path: Path, data: Any) -> None:
    path = Path(path)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    try:
        if path.is_dir():
            raise IsADirectoryError("is a directory")
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        reason = e.strerror or str(e)
        print_ascii(f"error: cannot write {path}: {reason}", file=sys.stderr)
        raise typer.Exit(code=2)


def _load(
    matrix: Path, demand: Path, *, task_input: bool = False
) -> tuple[Matrix, list[Scenario], Demand, SpacePlan, list[str], list[str]]:
    """Load matrix, scenarios, demand, build space, and split scenarios."""
    from fault_matrix.space import build_space, split_scenarios

    try:
        matrix_obj = load_matrix(matrix, task_input=task_input)
        scenarios = load_scenarios(matrix, matrix_obj)
        demand_obj = load_demand(demand)
        space_plan = build_space(matrix_obj, demand_obj)
        race, held_out = split_scenarios(scenarios, matrix_obj.search.seed)
        return matrix_obj, scenarios, demand_obj, space_plan, race, held_out
    except InputError as e:
        print_ascii(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)


def _inputs(
    matrix: Path | None, demand: Path | None
) -> tuple[Path, Path, Any]:
    """The compiled JSON inputs for a faultmatrix.yaml, or the two JSON files unchanged.

    A YAML config is compiled to ``.fault-matrix`` and the existing loaders, checks and runner
    consume that, so there is one run path, not two. ``--demand`` is ignored when the config
    owns ``needs``.
    """
    from fault_matrix.config import load_config, write_compiled

    if matrix is None:
        matrix = next(
            (Path(name) for name in ("faultmatrix.yaml", "faultmatrix.yml") if Path(name).is_file()),
            None,
        )
        if matrix is None:
            raise InputError(
                "no faultmatrix.yaml in the current directory; "
                "pass matrix.json --demand demand.json"
            )
    matrix = matrix.resolve()
    if matrix.suffix.lower() in (".yaml", ".yml"):
        config = load_config(matrix)
        paths = write_compiled(config)
        return paths["matrix"], paths["demand"], config
    if demand is None:
        raise InputError("--demand is required with a matrix.json")
    return matrix, demand, None


def _root_for(matrix_path: Path, config: Any) -> Path:
    """Runs, tasks and the judge cache live beside the config or the matrix file."""
    return config.path.parent if config is not None else Path(matrix_path).parent


def _apply_budget(matrix_obj: Matrix, budget: float | None) -> None:
    if budget is None:
        return
    if budget <= 0:
        print_ascii("error: --budget must be greater than zero", file=sys.stderr)
        raise typer.Exit(code=2)
    matrix_obj.limits.max_cost_usd = budget


_JUDGE_EST_SEEDS = 3  # plan 7.5 counts the confirmation seeds
_JUDGE_EST_TOKENS = (2000, 500)  # nominal in/out per call, for the plan estimate only


def _judge_price(model: str) -> float | None:
    """A blended per-million-token rate from the catalogue, or None when the price is unknown."""
    from fault_matrix.catalogue import lookup

    facts = lookup(model) or {}
    price = facts.get("price") if isinstance(facts.get("price"), dict) else {}
    if price.get("input_per_m") is None or price.get("output_per_m") is None:
        return None
    # shortcut: one blended rate, because judge.grade counts input and output tokens together
    return (float(price["input_per_m"]) + float(price["output_per_m"])) / 2


def _judge_plan_line(config: Any) -> str:
    """The judge line plan prints without a call (plan 7.5): model, repeats, calls, price."""
    from fault_matrix.catalogue import lookup

    judge = config.judge
    rules = sum(len(row.judge) for row in config.tests)
    calls = rules * _JUDGE_EST_SEEDS * judge.repeats
    facts = lookup(judge.model) or {}
    price = facts.get("price") if isinstance(facts.get("price"), dict) else {}
    if price.get("input_per_m") is None or price.get("output_per_m") is None:
        cost = "price unknown: cost stop cannot count it"
    else:
        estimate = calls * (
            _JUDGE_EST_TOKENS[0] * float(price["input_per_m"])
            + _JUDGE_EST_TOKENS[1] * float(price["output_per_m"])
        ) / 1_000_000
        cost = f"about ${estimate:.4f}"
    return (
        f"judge: {judge.model} at {judge.host}, {judge.repeats} repeats, "
        f"{rules} judged rules x {_JUDGE_EST_SEEDS} seeds x {judge.repeats} repeats = "
        f"{calls} calls, {cost}"
    )


def _blind_terms(matrix_obj: Matrix) -> list[str]:
    """Every name the judge must not see: option names, their string facts, the incumbent."""
    terms = []
    for options in matrix_obj.factors.values():
        for option, facts in options.items():
            terms.append(option)
            terms.extend(value for value in facts.values() if isinstance(value, str))
    if matrix_obj.incumbent is not None:
        terms.extend(matrix_obj.incumbent.values())
    return [term for term in dict.fromkeys(terms) if term.strip()]


class _JudgeRun:
    """Grade each run against its test's judged rules and carry the verdicts into its record."""

    def __init__(self, config: Any, matrix_obj: Matrix, root: Path):
        from fault_matrix.judge import Judge, ship_gate

        self.root = Path(root)
        self.judge = Judge(config.judge, root, price_per_mtok=_judge_price(config.judge.model))
        self.rules = {row.id: row.judge for row in config.tests if row.judge}
        self.tasks = {row.id: row.task for row in config.tests}
        self.references = {row.id: row.expected for row in config.tests}
        self.blind = _blind_terms(matrix_obj)
        self.limits = matrix_obj.limits
        self.budget = self.limits.max_cost_usd
        self.cost = 0.0
        self.answers = self.splits = self.cannot = self.errors = 0
        self.counts: dict[str, dict[str, int]] = {}
        self.calibration: dict[str, Any] | None = None
        self.gate: dict[str, Any] = ship_gate(None)
        self.seen: set[tuple[str, str, int]] = set()

    def prepare(self) -> None:
        """Load the calibration file (if configured) through the same judge, so the gate can apply."""
        from fault_matrix.judge import calibrate

        if self.judge.config.calibration:
            self.calibration = calibrate(self.root / self.judge.config.calibration, self.judge)
            self.gate = ship_gate(self.calibration)


    def records(self, runs: list[RunResult], checks: list) -> list[Record]:
        return [self._record(run, checks) for run in runs]

    def _record(self, run: RunResult, checks: list) -> Record:
        import faultgate.formats

        from fault_matrix.trace import tool_call_lines

        record = record_from_run(run, self.root, checks)
        rules = self.rules.get(record.scenario)
        if record.error is not None or not rules:
            return record
        traces = faultgate.formats.load(out_path(self.root, run.spec))
        trace = traces[0] if traces else None
        if trace is None:
            return record
        task = self.tasks.get(record.scenario)
        task_text = (
            json.dumps(task, sort_keys=True, ensure_ascii=False)
            if isinstance(task, dict)
            else trace.prompt
        )
        calls = tool_call_lines(trace)
        verdicts = [
            self.judge.grade(
                rule.as_rule(),
                task=task_text,
                answer=trace.answer,
                tool_calls=[calls] if calls else [],
                reference=self.references.get(record.scenario),
                blind=self.blind,
            )
            for rule in rules
        ]
        key = (record.config_id, record.scenario, record.seed)
        if key not in self.seen:
            self.seen.add(key)
            self.answers += len(verdicts)
            self.splits += sum(1 for verdict in verdicts if verdict.split)
            self.cannot += sum(1 for verdict in verdicts if verdict.verdict == "CANNOT_JUDGE")
            self.errors += sum(1 for verdict in verdicts if verdict.verdict is None)
            self.cost += sum(verdict.cost_usd or 0.0 for verdict in verdicts)
            for verdict in verdicts:
                if verdict.verdict in ("PASS", "FAIL"):
                    counted = self.counts.setdefault(verdict.rule_id, {"judged": 0, "passed": 0})
                    counted["judged"] += 1
                    counted["passed"] += verdict.verdict == "PASS"
            self._charge()
        return with_judge_verdicts(record, verdicts)

    def _charge(self) -> None:
        """The cost stop sees the sum: the remaining budget is the config's minus judge spend."""
        if self.budget is not None:
            self.limits.max_cost_usd = self.budget - self.cost

    def block(self) -> dict[str, Any]:
        """The optional results.json block, built by results.py so the counts and the gate travel."""
        from fault_matrix.results import judge_block

        return judge_block(
            self.judge,
            answers=self.answers,
            splits=self.splits,
            cannot=self.cannot,
            errors=self.errors,
            calibration=self.calibration,
            cost_usd=self.cost,
            rules=self.counts,
        )

    def scorecard(self) -> str:
        rate = f" ({self.splits / self.answers:.0%})" if self.answers else ""
        return (
            f"judge: {self.answers} judged answers, {self.splits} judge split{rate}, "
            f"{self.cannot} CANNOT_JUDGE, {self.errors} judge error, judge cost ${self.cost:.4f}"
        )


def _judge_identity(judge: Any) -> str:
    """Rule a: the judge's identity goes into the run's inputs hash; changing it is a new run."""
    payload = {
        "model": judge.config.model,
        "host": judge.config.host,
        "prompt_sha256": hashlib.sha256(judge.system.encode("utf-8")).hexdigest(),
        "temperature": 0,
        "repeats": judge.config.repeats,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _smac_installed() -> bool:
    """True when the extra is importable, checked without importing smac."""
    import importlib.util

    return importlib.util.find_spec("smac") is not None


def _smac_unavailable() -> None:
    """Exit 2: name the missing extra. Never imports smac."""
    print_ascii('SMAC3 is not installed: pip install "fault-matrix[smac]"', file=sys.stderr)
    raise typer.Exit(code=2)


def _relaunch(args: list[str]) -> int:
    """Re-run the same command under PYTHONHASHSEED=0 (SMAC iterates sets: reproducibility)."""
    child = subprocess.run(
        [sys.executable, "-c", "from fault_matrix.cli import app; app()", *args],
        env={**os.environ, "PYTHONHASHSEED": "0"},
    )
    return child.returncode


def _nothing_left(space_plan: SpacePlan) -> None:
    """Check if any configurations remain; exit 1 if none."""
    if space_plan.empty_factors:
        factor_msg = ", ".join(f"no option left for factor {f}" for f in space_plan.empty_factors)
        print_ascii(f"no configuration meets the fact musts: {factor_msg}")
        raise typer.Exit(code=1)
    if len(space_plan.configs) == 0:
        print_ascii("no configuration is left after excludes")
        raise typer.Exit(code=1)


def _factor_up(scen_ids: list[str], weights: dict[str, float]) -> float:
    """N max(w) / sum(w) over the scenarios used; 1.0 for equal weights."""
    raw = [weights[s] for s in scen_ids]
    total = sum(raw)
    if not raw or total <= 0.0 or min(raw) == max(raw):
        return 1.0
    return len(raw) * max(raw) / total


def _set_bound(
    n: int, alpha: float, limit: float, ids: list[str], weights: dict[str, float]
) -> dict[str, Any]:
    """Best possible bound for one set, with the D8 weight factor and verdict."""
    plain = best_possible(n, alpha)
    factor = _factor_up(ids, weights)
    weighted = min(1.0, factor * plain)
    effective = weighted if factor > 1.0 else plain
    return {
        "n": n,
        "best_possible": plain,
        "factor_up": factor,
        "best_possible_weighted": weighted,
        "effective_bound": effective,
        "can_certify": effective <= limit,
    }


def _build_rate_needs_data(
    demand_obj: Demand,
    scenarios: list[Scenario],
    race: list[str],
    held_out: list[str],
) -> list[dict[str, Any]]:
    rate_needs_musts = [
        m for m in demand_obj.must if isinstance(m, MetricMust) and is_rate_need(m)
    ]
    if not rate_needs_musts:
        return []

    m_count = max(
        sum(1 for m in demand_obj.must if isinstance(m, MetricMust)), 1
    )
    weights = {s.id: s.weight for s in scenarios}

    rate_needs_data: list[dict[str, Any]] = []
    for m in rate_needs_musts:
        limit, alpha = rate_need_limit_alpha(m, m_count)
        scope = getattr(m, "scope", None) or "scenario_set"
        runs = scope == "scenario_set"

        race_info = _set_bound(
            len(race) * 2 if runs else len(race), alpha, limit, race, weights
        )
        held_out_info = _set_bound(
            len(held_out) * 3 if runs else len(held_out),
            alpha,
            limit,
            held_out,
            weights,
        )

        if 0.0 < limit < 1.0:
            zf_n: int | None = zero_failure_n(limit, alpha)
            p_2_3: int | None = size_for_power(limit, (2.0 / 3.0) * limit, alpha)
            p_1_3: int | None = size_for_power(limit, (1.0 / 3.0) * limit, alpha)
            note: str | None = None
        elif limit <= 0.0:
            zf_n = None
            p_2_3 = None
            p_1_3 = None
            note = "cannot be certified by testing: limit 0 (no bound from a finite sample reaches 0)"
        else:
            zf_n = None
            p_2_3 = None
            p_1_3 = None
            note = "always met (limit 1)"

        # The 80%-power size is in runs for the scenario-set scope; a test is two race runs.
        tests_needed = None if p_2_3 is None else -(-p_2_3 // (2 if runs else 1))

        rate_needs_data.append(
            {
                "metric": m.metric,
                "scope": scope,
                "scope_label": SCOPE_LABELS[scope],
                "limit": limit,
                "threshold": m.max if m.metric == "latency_p95_s" else None,
                "alpha": alpha,
                "unit": "runs" if runs else "scenarios",
                "zero_failure_n": zf_n,
                "power_80_two_thirds": p_2_3,
                "power_80_one_third": p_1_3,
                "tests_needed": tests_needed,
                "tests_have": len(race),
                "race": race_info,
                "held_out": held_out_info,
                "note": note,
            }
        )

    return rate_needs_data


def _bound_text(info: dict[str, Any]) -> str:
    text = f"best possible {info['best_possible']:.4f}"
    if info["factor_up"] > 1.0:
        text += f" (weighted {info['best_possible_weighted']:.4f})"
    return text


def _verdict_text(info: dict[str, Any], limit: float) -> str:
    """D8: judge against the bound the customer gets, and print that same number."""
    if info["can_certify"]:
        return "can be certified at this size"
    text = f"cannot be certified at this size: best possible {info['effective_bound']:.4f}"
    if info["factor_up"] > 1.0:
        text += " (weighted)"
    return f"{text}, limit {limit:g}"


def _power_text(n: int | None) -> str:
    """Size for 80% power, or the G1 label when no practical size reaches it."""
    return NO_PRACTICAL_SIZE if n is None else f"about {n}"


def _plan_lines(
    matrix_obj: Matrix,
    space_plan: SpacePlan,
    scenarios: list[Scenario],
    race: list[str],
    held_out: list[str],
    demand_obj: Demand,
) -> list[str]:
    lines: list[str] = []
    configs_left = len(space_plan.configs)
    worst_case_race_runs = configs_left * len(race) * 2
    confirmation_runs = 2 * len(held_out) * 3

    lines.append(f"combinations: {space_plan.total}")
    for rule, count in space_plan.removed_by_rule:
        lines.append(f'removed by fact must "{rule}": {count}')
    lines.append(f"removed by exclude: {space_plan.removed_by_exclude}")
    lines.append(f"configurations left: {configs_left}")
    lines.append(f"scenarios: {len(scenarios)} (race {len(race)}, held-out {len(held_out)})")
    lines.append(f"smoke runs: {configs_left}")
    lines.append(
        f"worst-case race runs: {worst_case_race_runs} ({configs_left} configurations x {len(race)} race scenarios x 2 seeds)"
    )
    lines.append(f"confirmation runs: {confirmation_runs} (2 x {len(held_out)} held-out scenarios x 3 seeds)")

    violation_musts = [
        m for m in demand_obj.must
        if isinstance(m, MetricMust) and m.metric == "violation_rate"
    ]
    for m in violation_musts:
        assert m.max is not None and m.confidence is not None
        runs = violation_runs_needed(m.max, m.confidence)
        lines.append(
            f"clean runs needed for violation_rate <= {m.max} at {m.confidence * 100:g}% confidence: {runs}"
        )

    lines.append(_incumbent_line(matrix_obj, space_plan))

    rate_needs = _build_rate_needs_data(demand_obj, scenarios, race, held_out)
    if rate_needs:
        lines.append(f'scope "{SCOPE_LABELS["scenario_set"]}": pools runs across your scenario set')
        lines.append(f'scope "{SCOPE_LABELS["population"]}": treats each scenario as one unit to generalize to tasks like these')
        lines.append("more seeds improve only 'on your scenario set'; only more scenarios improve 'on tasks like these'")

        for rn in rate_needs:
            limit = rn["limit"]
            unit = rn["unit"]
            # FIX5: a latency need's cap is seconds; never print it as a rate.
            threshold = rn.get("threshold")
            metric_text = rn["metric"]
            if threshold is not None:
                metric_text += f" at most {threshold:g} s (95th percentile)"
            lines.append(
                f"rate need: {metric_text} (limit {limit:g}, alpha {rn['alpha']:g}, "
                f"deciding scope: {rn['scope_label']})"
            )
            if rn.get("note"):
                lines.append(rn["note"])
            else:
                power = (
                    f"80% power: {_power_text(rn['power_80_two_thirds'])} at 2/3 limit, "
                    f"{_power_text(rn['power_80_one_third'])} at 1/3 limit"
                )
                for set_name, info in (("race set", rn["race"]), ("held-out set", rn["held_out"])):
                    lines.append(
                        f"{set_name} ({info['n']} {unit}): zero-failure need {rn['zero_failure_n']}; "
                        f"{_bound_text(info)}; {power}"
                    )
                    lines.append(_verdict_text(info, limit))

            needed = rn["tests_needed"]
            if needed is not None and rn["tests_have"] < needed:
                if rn["race"]["can_certify"] and rn["held_out"]["can_certify"]:
                    # Certified at this size: the gap is power, not decidability.
                    lines.append(
                        f"decidable, but only a clearly better option will pass: about "
                        f"{needed} tests give an 80% chance when it is close"
                    )
                    continue
                if rn["metric"] == "correctness":
                    bar = f"at least {1 - limit:g}"
                elif threshold is not None:
                    bar = f"failure rate at most {limit:g} (latency above {threshold:g} s)"
                else:
                    bar = f"at most {limit:g}"
                more = needed - rn["tests_have"]
                lines.append(
                    f"not enough tests to decide: {rn['metric']} {bar} needs about "
                    f"{needed} tests; you have {rn['tests_have']}."
                )
                if rn["metric"] == "correctness":
                    lines.append(
                        f"Add about {more} more tests, or lower the bar with `minimum_correct`."
                    )
                else:
                    lines.append(f"Add about {more} more tests.")

    return lines


def _print_plan_lines(
    matrix_obj: Matrix,
    space_plan: SpacePlan,
    scenarios: list[Scenario],
    race: list[str],
    held_out: list[str],
    demand_obj: Demand,
) -> None:
    for line in _plan_lines(matrix_obj, space_plan, scenarios, race, held_out, demand_obj):
        print_ascii(line)


def _is_cached_run(out: Path) -> bool:
    """Whether the cached outcome at out can be reused (its path already names the task)."""
    ok, _ = load_trace_cost(out)
    error = cached_error(out)
    return ok or (error is not None and error not in RETRYABLE_ERRORS)


def _cannot_write(path: Path, exc: OSError) -> None:
    reason = exc.strerror or str(exc)
    print_ascii(f"error: cannot write {path}: {reason}", file=sys.stderr)
    raise typer.Exit(code=2)


def _archive_stamp(created_utc: str | None) -> str:
    """UTC YYYYMMDDTHHMMSSZ stamp for history filenames (no ':' for Windows safety)."""
    try:
        dt = (
            datetime.fromisoformat(created_utc.replace("Z", "+00:00"))
            if created_utc
            else datetime.now(timezone.utc)
        )
    except ValueError:
        dt = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _write_atomic_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save_results_with_history(
    path: Path,
    results: Results,
    matrix_obj: Matrix,
    config: Any,
    executor: Any,
) -> tuple[bytes, Path]:
    """Write results.json, trace-index.json, and immutable history archive copies."""
    from fault_matrix.config import canonical_path

    path = Path(path)
    base = path.parent
    project_root = base.parent
    base_res = canonical_path(base, strict=False)
    if base.name == ".fault-matrix" and not base_res.is_relative_to(canonical_path(project_root, strict=False)):
        raise InputError(f"results folder resolves outside project folder: {base}")
    if not canonical_path(path, strict=False).is_relative_to(base_res):
        raise InputError(f"results path resolves outside folder: {path}")

    published = write_results(path, results)
    results_sha256 = hashlib.sha256(published).hexdigest()
    index_path = write_trace_index(
        path,
        results,
        command_hash(matrix_obj.command, executor),
        (lambda scenario: None) if config is None else config.task_row,
        None if config is None else config.expected_row,
        results_sha256=results_sha256,
    )

    history_dir = base / "history"
    hist_res = canonical_path(history_dir, strict=False)
    if not hist_res.is_relative_to(base_res):
        raise InputError(f"history folder resolves outside .fault-matrix: {history_dir}")
    sha8 = results_sha256[:8]
    stamp = _archive_stamp(results.inputs.created_utc)
    hist_results = history_dir / f"{stamp}-{sha8}.json"
    hist_index = history_dir / f"{stamp}-{sha8}.trace-index.json"
    if hist_results.is_file() and hist_index.is_file():
        return published, index_path
    for target in (hist_results, hist_index):
        if not canonical_path(target, strict=False).is_relative_to(hist_res):
            raise InputError(f"history artifact resolves outside history folder: {target}")
    if not hist_results.is_file():
        _write_atomic_bytes(hist_results, published)
    if not hist_index.is_file():
        _write_atomic_bytes(hist_index, index_path.read_bytes())
    return published, index_path


def _save_results(
    path: Path,
    results: Results,
    matrix_obj: Matrix,
    config: Any,
    executor: Any,
) -> None:
    """Write results.json, trace-index.json, and history; exit 2 on any write failure."""
    path = Path(path)
    index_path = path.parent / "trace-index.json"
    try:
        save_results_with_history(path, results, matrix_obj, config, executor)
    except InputError as exc:
        print_ascii(f"error: {exc}", file=sys.stderr)
        raise typer.Exit(code=2)
    except OSError as exc:
        failed = Path(exc.filename) if getattr(exc, "filename", None) else index_path
        _cannot_write(failed, exc)


def _run_smoke(
    matrix_obj: Matrix,
    space_plan: SpacePlan,
    race: list[str],
    root: Path,
    executor: Any = None,
    task: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], int, int, int, int, list[float], BatchReport, float | str]:
    specs = [
        RunSpec(c.id, c.options, race[0], 0, task=task)
        for c in space_plan.configs
    ]

    runs_dir = root / ".fault-matrix" / "runs"
    try:
        runs_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        reason = e.strerror or str(e)
        print_ascii(f"error: cannot write {runs_dir}: {reason}", file=sys.stderr)
        raise typer.Exit(code=2)

    try:
        report = run_all(
            matrix_obj.command,
            specs,
            root,
            matrix_obj.limits,
            warn=lambda msg: print_ascii(f"warning: {msg}", file=sys.stderr),
            executor=executor,
        )
    except InputError as e:
        print_ascii(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)

    results_by_id = {r.spec.config_id: r for r in report.results}

    config_entries: list[dict[str, Any]] = []
    ok_count = 0
    incomp_count = 0
    not_run_count = 0
    cached_count = 0
    known_costs: list[float] = []

    for c in space_plan.configs:
        cid = c.id
        if cid in results_by_id:
            r = results_by_id[cid]
            if r.cached:
                cached_count += 1
            if r.error is None:
                status = "ok"
                ok_count += 1
            else:
                status = "incompatible"
                incomp_count += 1
            err = r.error
            duration = r.duration_s
            cost = r.cost_usd
            if cost is not None:
                known_costs.append(cost)
        else:
            status = "not_run"
            not_run_count += 1
            err = None
            duration = 0.0
            cost = None

        config_entries.append(
            {
                "id": cid,
                "options": c.options,
                "status": status,
                "error": err,
                "duration_s": duration,
                "cost_usd": cost,
            }
        )

    # Projected race cost
    if known_costs:
        mean_cost = sum(known_costs) / len(known_costs)
        projected_race_cost: float | str = round(mean_cost * ok_count * len(race) * 2, 6)
    else:
        projected_race_cost = "unknown"

    # smoke.json (sorted by config id, sort_keys, indent 2, utf-8, atomic write)
    smoke_configs = sorted(config_entries, key=lambda x: x["id"])
    smoke_doc = {
        "stage": "smoke",
        "scenario": race[0],
        "seed": 0,
        "configurations": smoke_configs,
        "totals": {
            "configurations": len(space_plan.configs),
            "ok": ok_count,
            "incompatible": incomp_count,
            "not_run": not_run_count,
            "cost_usd": round(report.spent_usd, 6),
        },
        "projected_race_cost_usd": projected_race_cost,
        "stopped": report.stopped,
    }
    smoke_path = root / ".fault-matrix" / "smoke.json"
    _write_atomic_json(smoke_path, smoke_doc)

    return config_entries, ok_count, incomp_count, not_run_count, cached_count, known_costs, report, projected_race_cost


def _must_label(musts: list[Any] | None) -> str:
    """Format label for must results: any failed -> musts failed; else any unknown -> musts unknown; else all musts met."""
    if not musts:
        return "all musts met"
    statuses = []
    for m in musts:
        if isinstance(m, dict):
            statuses.append(m.get("status"))
        else:
            statuses.append(getattr(m, "status", None))
    if any(s == "failed" for s in statuses):
        return "musts failed"
    if any(s == "unknown" for s in statuses):
        return "musts unknown"
    return "all musts met"


def _format_leaderboard_row(
    rank: int,
    tie_group: int,
    config_id: str,
    musts: list[Any] | None,
    metric_name: str,
    metric_val: float | None,
    options: dict[str, str],
) -> str:
    opts_str = " ".join(f"{f}={options[f]}" for f in sorted(options))
    met_str = _must_label(musts)
    if isinstance(metric_val, float):
        val_str = f" {metric_name}={metric_val:.4f} (search estimate (optimistic))"
    elif metric_val is not None:
        val_str = f" {metric_name}={metric_val} (search estimate (optimistic))"
    else:
        val_str = ""
    return f"#{rank} (tie group {tie_group}) {config_id}  {met_str}{val_str}  {opts_str}"


def _make_none_results(
    matrix_obj: Matrix,
    demand_obj: Demand,
    space_plan: SpacePlan,
    race: list[str],
    held_out: list[str],
    weights: dict[str, float],
    matrix_path: Path,
    demand_path: Path,
    root: Path,
    reason: str,
    search_log: dict[str, dict[str, Any]] | None = None,
    runs_started: int = 0,
    runs_cached: int = 0,
    incompatible_smoke: int = 0,
    records: list[ResultRecord] | None = None,
    outcome: str = "NONE",
    provisional: bool = False,
) -> Results:
    """Construct a valid Results model for an early exit (NONE, or PROVISIONAL on a stop)."""
    from datetime import datetime, timezone
    from fault_matrix import __version__ as FAULT_MATRIX_VERSION
    from fault_matrix.search import _input_hashes, _version

    base = Path(matrix_path).parent
    sources = {
        "matrix": matrix_path,
        "demand": demand_path,
        "scenarios": (base / matrix_obj.scenarios).resolve(),
    }
    if matrix_obj.evaluation is not None:
        if matrix_obj.evaluation.policy is not None:
            sources["policy"] = (base / matrix_obj.evaluation.policy).resolve()
        if matrix_obj.evaluation.golden is not None:
            sources["golden"] = (base / matrix_obj.evaluation.golden).resolve()
        if matrix_obj.evaluation.outcomes is not None:
            sources["outcomes"] = (base / matrix_obj.evaluation.outcomes).resolve()

    inputs_obj = Inputs(
        sha256=_input_hashes(matrix_obj, demand_obj, weights, race, held_out, sources),
        demand=demand_obj.model_dump(by_alias=True, exclude_none=True),
        weights=weights,
        race=race,
        held_out=held_out,
        seed=matrix_obj.search.seed,
        faultgate_version=_version("faultgate"),
        fault_matrix_version=FAULT_MATRIX_VERSION,
        created_utc=datetime.now(timezone.utc).isoformat(),
    )
    counts = Counts(
        combinations=space_plan.total,
        removed_by_fact_must=[
            {"rule": rule, "count": count} for rule, count in space_plan.removed_by_rule
        ],
        removed_by_exclude=space_plan.removed_by_exclude,
        configurations=len(space_plan.configs),
        incompatible_smoke=incompatible_smoke,
        race_scenarios=len(race),
        held_out_scenarios=len(held_out),
        runs_race=0,
        runs_confirm=0,
        runs_started=runs_started,
        runs_cached=runs_cached,
    )
    from fault_matrix.metrics import metric_info
    from fault_matrix.space import all_configurations

    return Results(
        inputs=inputs_obj,
        counts=counts,
        outcome=outcome,
        recommendation=Recommendation(message=f"{outcome}: {reason}"),
        confirmation=None,
        leaderboard=[],
        incumbent=None,
        factor_effects=None,
        search_log=search_log or {},
        records=records or [],
        warnings=[],
        provisional=provisional,
        configurations=all_configurations(matrix_obj),
        metrics=metric_info(),
    )


def _field(obj: Any, name: str, default: Any = None) -> Any:
    """Field of a model/dataclass row, or of a dict in a hand-written results file."""
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def _fmt(value: Any, digits: int = 4) -> str:
    return f"{value:.{digits}f}" if isinstance(value, float) else str(value)


def _rate_bound_label(metric: str) -> str:
    """Label a rate bound so it cannot be read as the metric itself.

    Every rate bound here is on a bad-event share; only violation_rate's bound is
    the metric. correctness prints success rates, p95 prints seconds, so a bare
    "bound" there invites reading a failure share as the metric.
    """
    return "bound" if metric == "violation_rate" else "failure-rate bound"


def _print_must_lines(musts: list[Any]) -> None:
    """Print must and safety lines. Both come from race runs, so both say so.

    A rate-need bound always carries a scope label: without the stored scope it
    would be a claim about nothing, so an unknown scope is said out loud.
    """
    for m in musts:
        scope = _field(m, "scope")
        scope_label = _field(m, "scope_label") or SCOPE_LABELS.get(scope)
        if not scope_label and _field(m, "bad_limit") is not None:
            scope_label = "scope unknown"
        scope_str = f" ({scope_label})" if scope_label else ""
        print_ascii(
            f"must: {_field(m, 'must')} {_field(m, 'status')} point {_fmt(_field(m, 'point'))} "
            f"interval [{_fmt(_field(m, 'lo'))}, {_fmt(_field(m, 'hi'))}]{scope_str} "
            f"(search estimate (optimistic))"
        )
    for m in musts:
        if _field(m, "must") != "violation_rate":
            continue
        scope_label = (
            _field(m, "scope_label")
            or SCOPE_LABELS.get(_field(m, "scope"))
            or "scope unknown"
        )
        runs = _field(m, "runs_needed")
        print_ascii(
            f"safety: violation_rate {_field(m, 'status')}; observed {_fmt(_field(m, 'point'), 6)}; "
            f"upper bound {_fmt(_field(m, 'hi'), 6)} ({scope_label}, search estimate (optimistic)); "
            f"runs needed: {runs if runs is not None else 'unknown'}"
        )


def _print_recommendation_block(
    results: Results | Any,
    demand: Demand,
    matrix: Matrix | None = None,
    incumbent_id: str | None = None,
) -> None:
    # (1) Held-out result first: the only numbers the search did not choose.
    headline = getattr(results, "headline", None)
    headline_note = getattr(results, "headline_note", None)
    if headline is not None:
        print_ascii("held-out result (confirmation runs only):")
        metrics_dict = _field(headline, "metrics", {}) or {}
        for m_name in sorted(metrics_dict):
            print_ascii(f"  {m_name}: {_fmt(metrics_dict[m_name]) if metrics_dict[m_name] is not None else '-'}")
        rn_dict = _field(headline, "rate_needs", {}) or {}
        for rn_name in sorted(rn_dict):
            rn_info = rn_dict[rn_name]
            dec_scope = _field(rn_info, "deciding_scope", "scenario_set")
            dec_label = _field(rn_info, "scope_label") or SCOPE_LABELS.get(dec_scope, dec_scope)
            ss = _field(rn_info, "scenario_set", {}) or {}
            pop = _field(rn_info, "population", {}) or {}
            mark_ss = " *" if dec_scope == "scenario_set" else ""
            mark_pop = " *" if dec_scope == "population" else ""
            ss_lo = _field(ss, "lower")
            ss_hi = _field(ss, "upper")
            pop_lo = _field(pop, "lower")
            pop_hi = _field(pop, "upper")
            b_label = _rate_bound_label(rn_name)
            print_ascii(
                f"  rate need: {rn_name} {_field(rn_info, 'status', 'unknown')} (deciding: {dec_label}); "
                f"{SCOPE_LABELS['scenario_set']} {b_label} [{_fmt(ss_lo)}, {_fmt(ss_hi)}] (upper {_fmt(ss_hi)}){mark_ss}; "
                f"{SCOPE_LABELS['population']} {b_label} [{_fmt(pop_lo)}, {_fmt(pop_hi)}] (upper {_fmt(pop_hi)}){mark_pop}"
            )
    elif headline_note is not None:
        print_ascii(headline_note)

    # (2) holdout needs: what the held-out runs proved, and what is still missing.
    holdout_needs = getattr(results, "holdout_needs", None) or []
    if holdout_needs:
        print_ascii("holdout needs:")
        for hn in holdout_needs:
            m_name = _field(hn, "metric", "")
            status = _field(hn, "status", "unknown")
            scope = _field(hn, "scope", "scenario_set")
            scope_label = _field(hn, "scope_label") or SCOPE_LABELS.get(scope, scope)
            needed = _field(hn, "needed")
            unit = _field(hn, "unit", "runs" if scope == "scenario_set" else "scenarios")
            note = _field(hn, "note")
            if needed is not None:
                needed_str = f"{needed} {unit} needed"
            elif note:
                needed_str = note
            elif status == "met":
                needed_str = "met"
            else:
                needed_str = "unknown"
            lo = _field(hn, "lower")
            hi = _field(hn, "upper")
            b_label = _rate_bound_label(m_name)
            bound_str = f" {b_label} [{lo:.4f}, {hi:.4f}]" if lo is not None and hi is not None else ""
            print_ascii(f"  {m_name}: {status} ({scope_label}){bound_str}; {needed_str}")

    # (3) The recommendation/confirmation lines.
    print_ascii(f"outcome: {results.outcome}")

    rec = results.recommendation
    rec_cfg = _field(rec, "config_id")
    rec_opts = _field(rec, "options")
    opts_str = " ".join(f"{f}={rec_opts[f]}" for f in sorted(rec_opts)) if rec_opts else ""

    conf = _field(results, "confirmation")
    verdict = _field(conf, "verdict") if conf is not None else None
    # FIX4: UNDECIDED and a REVIEW/BLOCK confirmation prove nothing. The documented
    # rule still keeps the incumbent (spec A7/A8.8), but it is not a recommendation,
    # so it never goes on the "recommend:" line.
    unproven = _field(results, "outcome") == "UNDECIDED" or verdict in ("REVIEW", "BLOCK")
    if rec_cfg is not None and unproven:
        if _field(rec, "keep_incumbent", False):
            keep_opts = _field(_field(results, "incumbent") or {}, "options") or rec_opts
            keep_str = (
                " (" + " ".join(f"{f}={keep_opts[f]}" for f in sorted(keep_opts)) + ")"
                if keep_opts
                else ""
            )
            print_ascii(
                f"no setup is proven yet: keep the current setup{keep_str} until more tests decide"
            )
        else:
            print_ascii("no setup is proven yet: there is no current setup to keep")
            print_ascii(f"leading so far, not proven: {opts_str or rec_cfg}")
    elif rec_cfg is not None:
        if opts_str:
            print_ascii(f"recommend: {rec_cfg} ({opts_str})")
        else:
            print_ascii(f"recommend: {rec_cfg}")
    else:
        print_ascii("recommend: none")

    if not unproven and _field(rec, "keep_incumbent", False):
        print_ascii("keep the incumbent")

    if conf is not None:
        print_ascii(f"confirmation verdict: {_field(conf, 'verdict')}")
        msg = _field(conf, "message", "")
        if msg:
            for line in str(msg).split("\n"):
                print_ascii(line)
    elif _field(rec, "message", ""):
        for line in str(_field(rec, "message", "")).split("\n"):
            print_ascii(line)

    # (4) Leaderboard and race numbers, each labelled "search estimate (optimistic)".
    leaderboard = _field(results, "leaderboard", []) or []
    cand_row = None
    if rec_cfg is not None:
        cand_row = next((r for r in leaderboard if _field(r, "config_id") == rec_cfg), None)
    elif leaderboard:
        cand_row = leaderboard[0]

    if cand_row is not None:
        _print_must_lines(_field(cand_row, "musts", []) or [])

    pref = first_preference(demand)
    incumbent = _field(results, "incumbent")
    has_incumbent = (
        (matrix is not None and getattr(matrix, "incumbent", None) is not None)
        or incumbent is not None
        or incumbent_id is not None
    )
    if cand_row is not None:
        cand_val = (_field(cand_row, "metrics", {}) or {}).get(pref.metric)
        cand_val_str = _fmt(cand_val)
        if incumbent is not None:
            inc_val = (_field(incumbent, "metrics", {}) or {}).get(pref.metric)
            print_ascii(
                f"preference: {pref.metric} candidate {cand_val_str} vs incumbent {_fmt(inc_val)} (search estimate (optimistic))"
            )
        elif has_incumbent:
            print_ascii(f"preference: {pref.metric} candidate {cand_val_str} (search estimate (optimistic))")
        else:
            print_ascii(f"preference: {pref.metric} candidate {cand_val_str} (search estimate (optimistic)) (no incumbent)")

    if has_incumbent:
        if incumbent is not None:
            inc_row_line = _format_leaderboard_row(
                rank=_field(incumbent, "rank"),
                tie_group=_field(incumbent, "tie_group"),
                config_id=_field(incumbent, "config_id"),
                musts=_field(incumbent, "musts"),
                metric_name=pref.metric,
                metric_val=(_field(incumbent, "metrics", {}) or {}).get(pref.metric),
                options=_field(incumbent, "options", {}) or {},
            )
            print_ascii(f"incumbent: {inc_row_line}")
        else:
            search_log = _field(results, "search_log", {}) or {}
            round_no = None
            if incumbent_id and incumbent_id in search_log:
                round_no = search_log[incumbent_id].get("round")
            if round_no is not None:
                print_ascii(f"incumbent not fully measured (dropped in round {round_no})")
            else:
                print_ascii("incumbent not fully measured")

    top_count = min(10, len(leaderboard))
    print_ascii(f"leaderboard top {top_count}:")
    for row in leaderboard[:10]:
        line = _format_leaderboard_row(
            rank=_field(row, "rank"),
            tie_group=_field(row, "tie_group"),
            config_id=_field(row, "config_id"),
            musts=_field(row, "musts"),
            metric_name=pref.metric,
            metric_val=(_field(row, "metrics", {}) or {}).get(pref.metric),
            options=_field(row, "options", {}) or {},
        )
        print_ascii(line)

    fe = getattr(results, "factor_effects", None)
    if fe is not None:
        print_ascii(
            f"factor effects on {_field(fe, 'metric', 'first preference')} "
            f"(indicative, search estimate (optimistic)):"
        )
        # FIX4: round-1 means leave out configurations that failed a must; say so, and name them.
        factor_rows = _field(fe, "factors", {}) or {}
        if factor_rows:
            print_ascii(
                "  what this is: each option's mean over the configurations measured in the first "
                "race round, one vote per configuration; configurations dropped for failing a must "
                "are left out"
            )
            note = left_out_note(_field(fe, "left_out"))
            if note:
                print_ascii(f"  {note}")
        for f in sorted(_field(fe, "factors", {}) or {}):
            entry = _field(fe, "factors")[f]
            by_opt = _field(entry, "by_option", {}) or {}
            opt_details = " ".join(f"{opt}={m:.4f}" for opt, m in sorted(by_opt.items()))
            print_ascii(
                f"  {f}: range {_field(entry, 'range', 0.0):.4f} ({opt_details}) (search estimate (optimistic))"
            )

    counts = getattr(results, "counts", None)
    if counts is not None:
        print_ascii(
            f"runs: {_field(counts, 'runs_started', 0)} started, {_field(counts, 'runs_cached', 0)} cached "
            f"(race {_field(counts, 'runs_race', 0)}, confirm {_field(counts, 'runs_confirm', 0)})"
        )

    # (5) Selection note: how optimistic the winner's race number probably is.
    sel_note = getattr(results, "selection_note", None)
    if sel_note:
        opt = _field(sel_note, "optimism")
        if opt is not None:
            print_ascii(
                f"selection note: indicative: the winner's search estimate is likely optimistic by about {opt:.4f}"
            )

    # (6) Diagnostics: pairing and design effect.
    diag = getattr(results, "diagnostics", None)
    if diag:
        pairing_info = _field(diag, "pairing")
        if pairing_info:
            pct = _field(pairing_info, "removed_pct")
            if pct is not None:
                print_ascii(f"diagnostics: pairing removed {pct:.1f}% of the variance")
        rec_diag = _field(diag, "recommended")
        if rec_diag:
            for split_name in ("race", "held_out"):
                de = _field(_field(rec_diag, split_name) or {}, "design_effect")
                if de is not None:
                    print_ascii(f"diagnostics: design effect ({split_name}) {de:.4f}")


@app.command()
def plan(
    matrix: Path | None = typer.Argument(None, help="Path to faultmatrix.yaml or matrix.json"),
    demand: Path | None = typer.Option(None, "--demand", help="Path to demand.json (matrix.json only)"),
    json_path: Path | None = typer.Option(None, "--json", help="Path to write JSON plan"),
) -> None:
    """Plan search space, scenario split, runs needed, and fact filtering."""
    try:
        matrix_path, demand_path, config = _inputs(matrix, demand)
    except InputError as e:
        print_ascii(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)

    matrix_obj, scenarios, demand_obj, space_plan, race, held_out = _load(
        matrix_path, demand_path, task_input=config is not None
    )

    configs_left = len(space_plan.configs)
    worst_case_race_runs = configs_left * len(race) * 2
    confirmation_runs = 2 * len(held_out) * 3

    _print_plan_lines(matrix_obj, space_plan, scenarios, race, held_out, demand_obj)
    if config is not None and config.judge is not None:
        print_ascii(_judge_plan_line(config))

    if json_path is not None:
        violation_musts = [
            m for m in demand_obj.must
            if isinstance(m, MetricMust) and m.metric == "violation_rate"
        ]
        rate_needs = _build_rate_needs_data(demand_obj, scenarios, race, held_out)
        json_data = {
            "combinations": space_plan.total,
            "removed_by_fact_must": [
                {"rule": rule, "count": count}
                for rule, count in space_plan.removed_by_rule
            ],
            "removed_by_exclude": space_plan.removed_by_exclude,
            "configurations": configs_left,
            "scenarios": len(scenarios),
            "race": len(race),
            "held_out": len(held_out),
            "smoke_runs": configs_left,
            "worst_case_race_runs": worst_case_race_runs,
            "confirmation_runs": confirmation_runs,
            "violation_runs_needed": [
                {
                    "max": m.max,
                    "confidence": m.confidence,
                    "runs": violation_runs_needed(m.max, m.confidence),
                }
                for m in violation_musts
            ],
            "incumbent": (
                {
                    "options": matrix_obj.incumbent,
                    "passes": space_plan.incumbent_passes,
                }
                if matrix_obj.incumbent is not None
                else None
            ),
            "rate_needs": rate_needs,
        }
        _write_atomic_json(json_path, json_data)

    _nothing_left(space_plan)

    raise typer.Exit(code=0)


@app.command()
def run(
    matrix: Path | None = typer.Argument(None, help="Path to faultmatrix.yaml or matrix.json"),
    demand: Path | None = typer.Option(None, "--demand", help="Path to demand.json (matrix.json only)"),
    stage: str | None = typer.Option(None, "--stage", help="Stage to run (only 'smoke' accepted)"),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation prompt"),
    searcher: str | None = typer.Option(None, "--searcher", help="Searcher to use (racing, auto, smac)"),
    budget: float | None = typer.Option(
        None, "--budget", help="Budget in USD; overrides limits.budget_usd"
    ),
) -> None:
    """Run search: smoke stage only, or full search with racing and confirmation."""
    from fault_matrix.space import build_space, split_scenarios

    try:
        matrix_path, demand_path, config = _inputs(matrix, demand)
    except InputError as e:
        print_ascii(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)
    root = _root_for(matrix_path, config)

    def build() -> tuple[Any, Any, Any, Any, Any, Any, Any, Any]:
        """Load the compiled inputs, the executor and the judge wiring for this invocation."""
        matrix_obj = load_matrix(matrix_path, task_input=config is not None)
        scenarios = load_scenarios(matrix_path, matrix_obj)
        demand_obj = load_demand(demand_path)
        _apply_budget(matrix_obj, budget)
        space_plan = build_space(matrix_obj, demand_obj)
        race, held_out = split_scenarios(scenarios, matrix_obj.search.seed)
        executor = None
        if config is not None and config.agent.get("executor") == "promptfoo":
            from fault_matrix.importers.promptfoo_exec import PromptfooExecutor

            executor = PromptfooExecutor(
                root=root,
                base=config.path.parent,
                config=Path(config.agent["config"]),
                mapping=config.agent["map"],
                factors=matrix_obj.factors,
            )
        judge = None
        if config is not None and config.judge is not None and any(row.judge for row in config.tests):
            judge = _JudgeRun(config, matrix_obj, root)
        return matrix_obj, scenarios, demand_obj, space_plan, race, held_out, executor, judge

    from fault_matrix.judge import JudgeAuthError

    if searcher is not None:
        if searcher == "smac" and not _smac_installed():
            _smac_unavailable()
        if searcher not in ("racing", "auto", "smac", "random"):
            print_ascii(
                f"error: unsupported searcher {searcher!r}: only 'racing', 'auto', 'smac' are accepted",
                file=sys.stderr,
            )
            raise typer.Exit(code=2)

    if stage is not None:
        if stage != "smoke":
            print_ascii(
                f"error: unsupported stage {stage!r}: only 'smoke' is accepted",
                file=sys.stderr,
            )
            raise typer.Exit(code=2)

        try:
            matrix_obj, scenarios, demand_obj, space_plan, race, held_out, executor, _judge = build()
        except InputError as e:
            print_ascii(f"error: {e}", file=sys.stderr)
            raise typer.Exit(code=2)

        _nothing_left(space_plan)

        config_entries, ok_count, incomp_count, not_run_count, cached_count, _, report, projected_race_cost = _run_smoke(
            matrix_obj,
            space_plan,
            race,
            root,
            executor,
            config.task_row(race[0]) if config is not None else None,
        )

        for entry in config_entries:
            cid = entry["id"]
            status = entry["status"]
            err_str = entry["error"] if entry["error"] is not None else "-"
            opts_str = " ".join(f"{f}={entry['options'][f]}" for f in sorted(entry['options']))
            print_ascii(f"{cid}  {status}  {err_str}  {opts_str}")

        print_ascii(
            f"smoke: {len(space_plan.configs)} configurations, {ok_count} ok, {incomp_count} incompatible, "
            f"{not_run_count} not run; {report.started} runs started, {cached_count} cached; "
            f"cost ${report.spent_usd:.4f} (including cached runs)"
        )

        if projected_race_cost == "unknown":
            print_ascii("projected worst-case race cost: unknown")
        else:
            print_ascii(f"projected worst-case race cost: ${projected_race_cost:.4f}")

        if report.stopped is not None:
            print_ascii(
                f"stopped before the next batch: {report.stopped} limit reached; "
                f"{report.started} runs done, cost ${report.spent_usd:.4f}"
            )
            raise typer.Exit(code=3)

        if ok_count > 0:
            raise typer.Exit(code=0)
        else:
            raise typer.Exit(code=1)

    # Without --stage: full M2 search

    # Interactivity check before smoke runs anything
    if not yes and not _stdin_is_interactive():
        print_ascii("error: add --yes to run without a prompt", file=sys.stderr)
        raise typer.Exit(code=2)

    try:
        matrix_obj, scenarios, demand_obj, space_plan, race, held_out, executor, judge = build()
        checks = load_checks(matrix_obj, matrix_path)
    except InputError as e:
        print_ascii(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)

    weights = {s.id: s.weight for s in scenarios}

    # Exit-1 check for empty space before smoke; write results.json
    if space_plan.empty_factors or len(space_plan.configs) == 0:
        if space_plan.empty_factors:
            factor_msg = ", ".join(f"no option left for factor {f}" for f in space_plan.empty_factors)
            reason = f"no configuration meets the fact musts: {factor_msg}"
        else:
            reason = "no configuration is left after excludes"
        results_doc = _make_none_results(
            matrix_obj, demand_obj, space_plan, race, held_out, weights,
            matrix_path, demand_path, root, reason,
        )
        results_path = root / ".fault-matrix" / "results.json"
        _save_results(results_path, results_doc, matrix_obj, config, executor)
        print_ascii(reason)
        raise typer.Exit(code=1)

    effective_searcher = searcher or matrix_obj.search.searcher
    if effective_searcher == "smac" and not _smac_installed():
        _smac_unavailable()
    if effective_searcher == "smac" and os.environ.get("PYTHONHASHSEED") != "0":
        raise typer.Exit(code=_relaunch(sys.argv[1:]))

    if config is not None and not yes:
        from fault_matrix.config import is_potentially_paid

        if is_potentially_paid(config) and not typer.confirm(
            f"run smoke on {len(space_plan.configs)} configurations?", default=False
        ):
            print_ascii("aborted")
            raise typer.Exit(code=0)

    config_entries, ok_count, incomp_count, not_run_count, cached_count, known_costs, report, projected_race_cost = _run_smoke(
        matrix_obj,
        space_plan,
        race,
        root,
        executor,
        config.task_row(race[0]) if config is not None else None,
    )
    smoke_runs = tuple(
        ((r.spec.config_id, r.spec.scenario, r.spec.seed), r.cached)
        for r in report.results
    )

    def graded(runs: list[RunResult]) -> list[Record]:
        """Records from the runs, with the judged rules graded when a judge is configured."""
        try:
            if judge is not None:
                return judge.records(runs, checks)
        except JudgeAuthError as exc:
            print_ascii(f"error: judge: {exc}", file=sys.stderr)
            raise typer.Exit(code=2)
        return [record_from_run(r, root, checks) for r in runs]

    def smoke_result_records() -> list[ResultRecord]:
        return [ResultRecord(**dataclasses.asdict(record)) for record in graded(report.results)]

    if report.stopped is not None:
        reason = "budget stopped smoke"
        statuses = {
            "not_run": ("not_run", "not run (budget stopped smoke)"),
            "incompatible": ("incompatible", "incompatible (smoke)"),
        }
        search_log = {}
        for entry in config_entries:
            status, why = statuses.get(
                entry["status"], ("stopped", "smoke ok, stopped before the race")
            )
            search_log[entry["id"]] = {"status": status, "round": None, "reason": why}
        results_doc = _make_none_results(
            matrix_obj, demand_obj, space_plan, race, held_out, weights,
            matrix_path, demand_path, root, reason,
            search_log=search_log,
            runs_started=report.started,
            runs_cached=cached_count,
            incompatible_smoke=incomp_count,
            records=smoke_result_records(),
            outcome="PROVISIONAL",
            provisional=True,
        )
        results_path = root / ".fault-matrix" / "results.json"
        _save_results(results_path, results_doc, matrix_obj, config, executor)
        print_ascii(f"provisional: {reason}; {not_run_count} configurations not run")
        raise typer.Exit(code=3)

    if ok_count == 0:
        reason = "no configuration passed smoke"
        search_log = {
            c.id: {
                "status": "incompatible",
                "round": None,
                "reason": "incompatible (smoke)",
            }
            for c in space_plan.configs
        }
        results_doc = _make_none_results(
            matrix_obj, demand_obj, space_plan, race, held_out, weights,
            matrix_path, demand_path, root, reason,
            search_log=search_log,
            runs_started=report.started,
            runs_cached=cached_count,
            incompatible_smoke=len(space_plan.configs),
            records=smoke_result_records(),
        )
        results_path = root / ".fault-matrix" / "results.json"
        _save_results(results_path, results_doc, matrix_obj, config, executor)
        print_ascii(reason)
        raise typer.Exit(code=1)

    reason = (
        f"--searcher {searcher}"
        if searcher is not None
        else f"matrix search.searcher {matrix_obj.search.searcher}"
    )
    chosen = effective_searcher
    if effective_searcher == "auto":
        # Counted after smoke, as the auto rule says; the parent has printed nothing yet.
        chosen, reason, warning = auto.choose(ok_count, _smac_installed())
        if warning is not None:
            print_ascii(warning, file=sys.stderr)
        if chosen == "smac" and os.environ.get("PYTHONHASHSEED") != "0":
            raise typer.Exit(code=_relaunch(sys.argv[1:]))
    print_ascii(f"searcher: {chosen} ({reason})")

    # Print plan lines
    _print_plan_lines(matrix_obj, space_plan, scenarios, race, held_out, demand_obj)

    if known_costs:
        mean_cost = sum(known_costs) / len(known_costs)
        print_ascii(f"measured cost per run: ${mean_cost:.4f}")
        if projected_race_cost == "unknown":
            print_ascii("projected worst-case race cost: unknown")
        else:
            print_ascii(f"projected worst-case race cost: ${projected_race_cost:.4f}")
    else:
        print_ascii("measured cost per run: unknown")
        print_ascii("projected worst-case race cost: unknown")

    if not yes:
        try:
            ans = input("continue? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print_ascii("aborted")
            raise typer.Exit(code=0)
        if ans not in ("y", "yes"):
            print_ascii("aborted")
            raise typer.Exit(code=0)

    configs_by_id = {c.id: c.options for c in space_plan.configs}
    run_key = command_hash(matrix_obj.command, executor)
    smoke_ok = [c["id"] for c in config_entries if c["status"] == "ok"]

    def execute(asks: list[tuple[str, str, int]]) -> tuple[list[Record], BatchReport | None]:
        if not asks:
            return [], None
        specs = [
            RunSpec(
                config_id,
                configs_by_id[config_id],
                scen,
                seed_val,
                task=config.task_row(scen) if config is not None else None,
            )
            for config_id, scen, seed_val in asks
        ]
        try:
            rep = run_all(
                matrix_obj.command,
                specs,
                root,
                matrix_obj.limits,
                warn=lambda msg: print_ascii(f"warning: {msg}", file=sys.stderr),
                executor=executor,
            )
        except InputError as e:  # a wrong agent.map or a missing binary, not a traceback
            print_ascii(f"error: {e}", file=sys.stderr)
            raise typer.Exit(code=2)
        recs = graded(rep.results)
        return recs, rep

    def side_of(config_id: str) -> list[tuple]:
        options = configs_by_id[config_id]
        paths_by_seed: dict[int, list[Path]] = {}
        for seed_val in (0, 1, 2):
            for scen in held_out:
                sp = RunSpec(
                    config_id,
                    options,
                    scen,
                    seed_val,
                    task=config.task_row(scen) if config is not None else None,
                    command_hash=run_key,
                )
                op = out_path(root, sp)
                ok, _ = load_trace_cost(op)
                if ok:
                    paths_by_seed.setdefault(seed_val, []).append(op)
        return compare_side(paths_by_seed, checks)

    def is_cached(ask: tuple[str, str, int]) -> bool:
        config_id, scen, seed_val = ask
        sp = RunSpec(
            config_id,
            configs_by_id[config_id],
            scen,
            seed_val,
            task=config.task_row(scen) if config is not None else None,
            command_hash=run_key,
        )
        return _is_cached_run(out_path(root, sp))

    sources = {
        "matrix": matrix_path,
        "demand": demand_path,
        "scenarios": (Path(matrix_path).parent / matrix_obj.scenarios).resolve(),
    }
    if matrix_obj.evaluation is not None:
        if matrix_obj.evaluation.policy is not None:
            sources["policy"] = (Path(matrix_path).parent / matrix_obj.evaluation.policy).resolve()
        if matrix_obj.evaluation.golden is not None:
            sources["golden"] = (Path(matrix_path).parent / matrix_obj.evaluation.golden).resolve()
        if matrix_obj.evaluation.outcomes is not None:
            sources["outcomes"] = (Path(matrix_path).parent / matrix_obj.evaluation.outcomes).resolve()

    from fault_matrix.search import search

    if judge is not None:
        # Rule g: the calibration file is graded before the decision, so the gate can cap SHIP.
        try:
            judge.prepare()
        except InputError as e:
            print_ascii(f"error: {e}", file=sys.stderr)
            raise typer.Exit(code=2)
        except JudgeAuthError as exc:
            print_ascii(f"error: judge: {exc}", file=sys.stderr)
            raise typer.Exit(code=2)

    searcher_factory = None
    if chosen == "smac":
        from fault_matrix.smac_search import SmacSearcher

        smac_name = hashlib.sha256(
            Path(matrix_path).read_bytes()
            + Path(demand_path).read_bytes()
            + sources["scenarios"].read_bytes()
        ).hexdigest()[:16]
        smac_dir = root / ".fault-matrix" / "smac"
        searcher_factory = lambda ids: SmacSearcher(  # noqa: E731
            ids,
            space_plan,
            matrix_obj,
            race,
            weights,
            demand_obj,
            matrix_obj.search.seed,
            batch=matrix_obj.limits.parallel,
            n_trials=matrix_obj.limits.max_runs,
            output_dir=smac_dir,
            log_file=smac_dir / "smac.log",
            name=smac_name,
        )
    elif chosen == "random":
        from fault_matrix.random_search import make_random_searcher

        searcher_factory = make_random_searcher(
            race, weights, demand_obj, matrix_obj.search.seed
        )

    results = search(
        space_plan,
        race,
        held_out,
        weights,
        matrix_obj,
        demand_obj,
        execute,
        side_of,
        smoke_ok=smoke_ok,
        compare=faultgate.compare.compare,
        limits=matrix_obj.limits,
        is_cached=is_cached,
        sources=sources,
        smoke_runs=smoke_runs,
        smoke_mean_cost=(sum(known_costs) / len(known_costs)) if known_costs else None,
        smoke_spent=report.spent_usd,
        searcher_factory=searcher_factory,
        judge_gate=None if judge is None else judge.gate,
    )
    if results.searcher is not None:
        results.searcher.reason = reason

    if judge is not None:
        # Rule a: the judge's identity is part of the run's inputs; a change is a new run.
        results.inputs.sha256["judge"] = _judge_identity(judge.judge)
        results.judge = judge.block()

    results_path = root / ".fault-matrix" / "results.json"
    _save_results(results_path, results, matrix_obj, config, executor)

    incumbent_id = next(
        (c.id for c in space_plan.configs if matrix_obj.incumbent is not None and c.options == matrix_obj.incumbent),
        None,
    )

    # The person reads the answer before the statistics: five plain lines, then the old report.
    from fault_matrix.cli_commands.commands import plain_summary

    for line in plain_summary(results, demand_obj, results_path=results_path):
        print_ascii(line)

    _print_recommendation_block(results, demand_obj, matrix=matrix_obj, incumbent_id=incumbent_id)

    if judge is not None:
        print_ascii(judge.scorecard())

    for warning in results.warnings:
        print_ascii(f"warning: {warning}", file=sys.stderr)

    if results.outcome == "PROVISIONAL" or results.provisional:
        raise typer.Exit(code=3)
    if results.outcome == "NONE":
        reason = "no configuration meets the musts"
        if results.recommendation and results.recommendation.message:
            msg = results.recommendation.message
            if msg.startswith("NONE: "):
                reason = msg[len("NONE: "):]
            else:
                reason = msg
        print_ascii(reason)
        raise typer.Exit(code=1)
    raise typer.Exit(code=0)


@app.command()
def rank(
    results: Path = typer.Argument(..., help="Path to results.json"),
    demand: Path = typer.Option(..., "--demand", help="Path to demand.json"),
) -> None:
    """Re-rank fully measured configurations from results.json with a new demand."""
    results = results.resolve()
    demand = demand.resolve()

    try:
        res_obj = read_results(results)
        new_demand = load_demand(demand)
        reranked = rerank(res_obj, new_demand)
    except (InputError, ValidationError) as e:
        if isinstance(e, ValidationError):
            first_err = e.errors()[0]
            loc_parts = [
                str(p).replace("\r", "\\r").replace("\n", "\\n")
                for p in first_err.get("loc", ())
            ]
            loc_str = ".".join(loc_parts)
            msg = first_err.get("msg", "validation error")
            prefix = "Value error, "
            if msg.startswith(prefix):
                msg = msg[len(prefix):]
            msg = msg.replace("\r", " ").replace("\n", " ")
            loc_prefix = f"{loc_str}: " if loc_str else ""
            print_ascii(f"error: {loc_prefix}{msg}", file=sys.stderr)
        else:
            print_ascii(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)

    new_first = first_preference(new_demand)

    print_ascii(f"leaderboard ({len(reranked.rows)} configurations):")
    for row in reranked.rows:
        line = _format_leaderboard_row(
            rank=row["rank"],
            tie_group=row["tie_group"],
            config_id=row["config_id"],
            musts=row["musts"],
            metric_name=new_first.metric,
            metric_val=row["metrics"].get(new_first.metric),
            options=row["options"],
        )
        print_ascii(line)

    cand_row = None
    if reranked.candidate is not None:
        cand_row = next(
            (r for r in reranked.rows if r["config_id"] == reranked.candidate), None
        )
    elif reranked.rows:
        cand_row = reranked.rows[0]

    if cand_row is not None:
        _print_must_lines(cand_row.get("musts", []) or [])

    if reranked.provisional:
        print_ascii(
            "provisional: demand differs from the demand used during search; "
            "dropped configurations should be raced again"
        )
        print_ascii("run `fault-matrix run` again with the new demand")
        if reranked.race_again:
            print_ascii(f"configurations to race again ({len(reranked.race_again)}):")
            for cid, reason in reranked.race_again:
                print_ascii(f"  {cid}: {reason}")

    for cid in reranked.newly_allowed:
        print_ascii(f"removed before running, allowed by the new demand: {cid}")

    for warning in reranked.warnings:
        print_ascii(f"warning: {warning}", file=sys.stderr)

    if reranked.outcome == "NONE":
        reason = reranked.decision.reason or "no configuration meets the musts"
        print_ascii(reason)
        raise typer.Exit(code=1)

    raise typer.Exit(code=0)


@app.command()
def bench(
    grid: str = typer.Option(..., "--grid", help="Grid to benchmark: toy, g16, g64, g256, g3000"),
    seeds: int = typer.Option(200, "--seeds", help="Seeds 0..N-1 (default 200)"),
    searchers: str = typer.Option(
        "racing,smac,random", "--searchers", help="Comma-separated searchers: racing, smac, random"
    ),
    json_path: Path | None = typer.Option(None, "--json", help="Path to write the JSON report"),
    workers: int = typer.Option(1, "--workers", help="Seeds to run in parallel"),
    max_wall_s: float | None = typer.Option(
        None, "--max-wall-s", help="Stop starting new seeds after S seconds"
    ),
) -> None:
    """Benchmark racing, SMAC3 and random on a grid, in process."""
    from fault_matrix.bench import GRIDS, SEARCHERS, format_table, run_bench

    names = [part.strip() for part in searchers.split(",") if part.strip()]
    if not names:
        print_ascii(
            f"error: --searchers needs at least one of {', '.join(SEARCHERS)}",
            file=sys.stderr,
        )
        raise typer.Exit(code=2)
    unknown = [name for name in names if name not in SEARCHERS]
    if unknown:
        print_ascii(
            f"error: unknown searcher {unknown[0]!r}: choose from {', '.join(SEARCHERS)}",
            file=sys.stderr,
        )
        raise typer.Exit(code=2)
    if grid not in GRIDS:
        print_ascii(
            f"error: unknown grid {grid!r}: choose from {', '.join(GRIDS)}",
            file=sys.stderr,
        )
        raise typer.Exit(code=2)
    if seeds < 1 or workers < 1:
        print_ascii("error: --seeds and --workers must be at least 1", file=sys.stderr)
        raise typer.Exit(code=2)
    if "smac" in names and not _smac_installed():
        _smac_unavailable()
    # SMAC iterates sets: the same command must run under one hash seed.
    if "smac" in names and os.environ.get("PYTHONHASHSEED") != "0":
        raise typer.Exit(code=_relaunch(sys.argv[1:]))

    try:
        doc = run_bench(
            grid, seeds=seeds, searchers=names, workers=workers, max_wall_s=max_wall_s
        )
    except ValueError as e:
        print_ascii(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)

    for line in format_table(doc).splitlines():
        print_ascii(line)
    if json_path is not None:
        _write_atomic_json(json_path, doc)
        print_ascii(f"wrote {json_path}")
    raise typer.Exit(code=0)


@app.command()
def serve(
    results: Path | None = typer.Argument(
        None, help="Path to results.json (default: .fault-matrix/results.json)"
    ),
    workspace: Path | None = typer.Option(
        None, "--workspace", help="Workspace folder to scan for projects and runs"
    ),
    port: int = typer.Option(8765, "--port", help="Port to listen on (1..65535)"),
    host: str = typer.Option(
        "127.0.0.1",
        "--host",
        help="Address to listen on; anything but loopback exposes the dashboard "
        "to the network",
    ),
    allow_network: bool = typer.Option(
        False,
        "--allow-network",
        help="Allow --host 0.0.0.0 (Docker); the token URL is then the only protection",
    ),
    no_browser: bool = typer.Option(
        False, "--no-browser", help="Do not open the browser"
    ),
) -> None:
    """Serve the dashboard for RESULTS or --workspace DIR on HOST:PORT (127.0.0.1 by default)."""
    from fault_matrix.server.run import serve as run_serve

    if workspace is None:
        code = run_serve(results, port, not no_browser, host, allow_network)
    else:
        code = run_serve(results, port, not no_browser, host, allow_network, workspace=workspace)
    raise typer.Exit(code=code)


@app.command()
def export_openapi(
    path: Path = typer.Argument(..., help="Path to write the OpenAPI JSON"),
) -> None:
    """Write the dashboard's OpenAPI contract to PATH."""
    from fault_matrix.server.run import export_openapi as run_export

    raise typer.Exit(code=run_export(path.resolve()))


@app.command()
def init(
    from_: str | None = typer.Option(
        None,
        "--from",
        help="Import from an existing eval tool: promptfoo, inspect, langfuse, braintrust, langsmith",
    ),
    source: Path | None = typer.Argument(None, help="Source file or directory, with --from"),
    out: Path | None = typer.Option(
        None, "--out", help="Where to write faultmatrix.yaml (a directory with --from)"
    ),
    yes: bool = typer.Option(False, "--yes", help="Use every default without prompting"),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing file"),
) -> None:
    """Write a faultmatrix.yaml: four questions, an optional judge, or --from a tool."""
    from fault_matrix import init_cmd

    init_cmd.run(out=out, yes=yes, force=force, tool=from_, source=source)


# Registered here, after the app exists: cli_commands imports print_ascii from this module.
from fault_matrix.cli_commands import register_all

register_all(app)

if __name__ == "__main__":
    app()
