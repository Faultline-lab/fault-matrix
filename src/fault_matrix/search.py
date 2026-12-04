"""Search driver: race under a budget, decide, confirm on held-out scenarios, build results."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import statistics
from datetime import datetime, timezone
from importlib import metadata
from math import ceil
from pathlib import Path
import threading
from typing import Any, Callable, Protocol, runtime_checkable

import faultgate.compare

from fault_matrix import __version__ as FAULT_MATRIX_VERSION
from fault_matrix.confirm import Confirmation, confirm
from fault_matrix.decide import decide, factor_effects
from fault_matrix.demand import Demand, MetricMust
from fault_matrix.diagnostics import pairing, selection_note, variance_split
from fault_matrix.metrics import (
    HIGHER_BETTER,
    config_metrics,
    first_preference,
    is_rate_need,
    judge_rate_need,
    metric_info,
    rate_need_limit_alpha,
)
from fault_matrix.racing import Ask, Racing
from fault_matrix.records import Record
from fault_matrix.results import (
    ConfirmationResult,
    Counts,
    Inputs,
    Recommendation,
    Record as ResultRecord,
    Results,
    SearcherInfo,
)
from fault_matrix.runner import BatchReport
from fault_matrix.schemas import InputError, Limits, Matrix
from fault_matrix.sizing import NO_PRACTICAL_SIZE, size_for_power, zero_failure_n
from fault_matrix.space import SpacePlan, all_configurations, removed_configs

Execute = Callable[[list[Ask]], tuple[list[Record], "BatchReport | None"]]

FINALISTS = 5  # ponytail: becomes a setting only when a customer needs it

# The two seed windows the search runs: race rounds ask the first two seeds,
# held-out confirmation the first three. api.safety_view measures the same runs.
RACE_SEEDS = (0, 1)
CONFIRM_SEEDS = (0, 1, 2)


@runtime_checkable
class Searcher(Protocol):
    """Ask/tell searcher the driver can run instead of racing."""

    name: str
    version: str | None
    done: bool
    stop_reason: str | None
    seconds_per_trial: float | None

    def ask(self) -> list[Ask]: ...
    def tell(self, records: list[Record]) -> None: ...
    def stop(self, reason: str) -> None: ...
    def finalists(self) -> list[str]: ...
    def log(self) -> dict[str, dict]: ...
    def close(self) -> None: ...


SearcherFactory = Callable[[list[str]], Searcher]


def _version(distribution: str) -> str:
    try:
        return metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return "unknown"


def _digest(value) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _input_hashes(matrix, demand, weights, race, held_out, sources) -> dict[str, str]:
    """sha256 of matrix, demand, scenarios and every evaluation file the matrix sets."""
    evaluation = matrix.evaluation
    evaluation_names = [
        name
        for name in ("policy", "golden", "outcomes")
        if evaluation is not None and getattr(evaluation, name)
    ]
    names = ["matrix", "demand", "scenarios", *evaluation_names]
    if sources is not None:
        missing = [name for name in names if name not in sources]
        if missing:
            raise InputError(f"sources is missing required input: {', '.join(missing)}")
        return {
            name: hashlib.sha256(Path(sources[name]).read_bytes()).hexdigest()
            for name in names
        }
    hashes = {
        "matrix": _digest(matrix.model_dump()),
        "demand": _digest(demand.model_dump()),
        "scenarios": _digest({"weights": weights, "race": race, "held_out": held_out}),
    }
    for name in evaluation_names:
        hashes[name] = "not hashed (no source path)"
    return hashes


def _mean_known_cost(records: list[Record]) -> float | None:
    costs = [r.cost_usd for r in records if r.cost_usd is not None]
    return statistics.fmean(costs) if costs else None


def _split_values(records: list[Record]) -> dict[str, list[float]]:
    """scenario -> per-seed correctness values, non-error runs only, seed order."""
    values: dict[str, list[float]] = {}
    for record in sorted(
        (r for r in records if r.error is None), key=lambda r: (r.scenario, r.seed)
    ):
        values.setdefault(record.scenario, []).append(float(record.success))
    return values


def _scenario_means(records: list[Record]) -> dict[str, float]:
    """scenario -> mean correctness over its non-error runs."""
    return {
        scenario: statistics.fmean(values)
        for scenario, values in _split_values(records).items()
    }


def _preference_order(config_ids, records_by_config, weights, demand) -> list[str]:
    """Survivors best first on the first preference; unknown values last, config_id breaks ties."""
    pref = first_preference(demand)
    higher = pref.metric in HIGHER_BETTER
    points = {
        config_id: config_metrics(records_by_config.get(config_id, []), weights, demand).get(pref.metric)
        for config_id in config_ids
    }
    known = sorted(
        (c for c in config_ids if points[c] is not None),
        key=lambda c: ((-points[c] if higher else points[c]), c),
    )
    return known + sorted(c for c in config_ids if points[c] is None)


def _fits(keep, uncached_by_config, limits, runs_started, spent, mean_cost) -> bool:
    uncached = sum(uncached_by_config.get(config_id, 0) for config_id in keep)
    if limits.max_runs is not None and runs_started + uncached > limits.max_runs:
        return False
    if limits.max_cost_usd is not None and mean_cost is not None:
        if spent + mean_cost * uncached > limits.max_cost_usd:
            return False
    return True


def search(
    plan: SpacePlan,
    race: list[str],
    held_out: list[str],
    weights: dict[str, float],
    matrix: Matrix,
    demand: Demand,
    execute: Execute,
    side_of: Callable[[str], list[tuple]],
    *,
    smoke_ok: list[str],
    compare=faultgate.compare.compare,
    limits: Limits,
    is_cached: Callable[[Ask], bool] | None = None,
    sources: dict[str, Path] | None = None,
    smoke_runs: tuple[tuple[Ask, bool], ...] = (),
    smoke_mean_cost: float | None = None,
    smoke_spent: float = 0.0,
    interval_metrics: set[str] | None = None,
    searcher_factory: SearcherFactory | None = None,
    judge_gate: dict[str, Any] | None = None,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Results:
    """Race, decide, confirm, and return results. `weights` covers every scenario, race and held-out.

    `sources` maps names to input files (matrix, demand, scenarios and any evaluation
    file the matrix sets; all of them are required when sources is given). Without it
    the hashes are the canonical JSON of the in-memory matrix, demand and scenarios,
    and evaluation files are marked "not hashed (no source path)".

    `smoke_runs` lists the smoke stage's (ask, cached) pairs so its runs join the
    totals; a race ask whose key already ran in smoke is counted once, not again.
    `smoke_mean_cost` and `smoke_spent` are the smoke stage's measured mean cost per
    run and its spend, so the budget check before round 1 projects from smoke (B8).

    `searcher_factory` runs a model search instead of racing: it gets the smoke-ok
    config ids (sorted) and the driver runs its asks until it is done or the budget
    stops it, then measures its finalists on the full race and decides on them alone.
    """
    cached = is_cached or (lambda ask: False)
    seed = matrix.search.seed
    configs = {config.id: config.options for config in plan.configs}
    smoked = [config_id for config_id in configs if config_id in set(smoke_ok)]

    store: dict[str, dict[tuple[str, int], Record]] = {config_id: {} for config_id in configs}

    def records_of(config_id: str) -> list[Record]:
        return list(store[config_id].values())

    def keep_records(records: list[Record]) -> None:
        for record in records:
            store[record.config_id][(record.scenario, record.seed)] = record

    runs_confirm = 0
    unkeyed_started = 0
    counted: dict[Ask, str] = {
        ask: ("cached" if was_cached else "started") for ask, was_cached in smoke_runs
    }
    runs_started = sum(1 for status in counted.values() if status == "started")
    runs_cached = sum(1 for status in counted.values() if status == "cached")
    round_one: list[Record] = []
    provisional = False
    stop_reason: str | None = None
    asked: dict[str, set[Ask]] = {config_id: set() for config_id in smoked}
    smoke_keys = {ask for ask, _ in smoke_runs}

    def spent_total() -> float:
        """Smoke spend plus the cost of runs started in this search (cached runs add none)."""
        total = smoke_spent
        for config_id, runs in store.items():
            for scenario, run_seed in runs:
                ask = (config_id, scenario, run_seed)
                if ask in smoke_keys or counted.get(ask) == "cached":
                    continue
                total += runs[(scenario, run_seed)].cost_usd or 0.0
        return total

    def run_asks(asks: list[Ask]) -> tuple[list[Record], BatchReport | None]:
        """Execute asks and count every unique run once, whatever rounds re-ask it."""
        nonlocal runs_cached, runs_started, unkeyed_started
        fresh = [ask for ask in asks if ask not in counted]
        fresh_set = set(fresh)
        uncached = {ask for ask in fresh if not cached(ask)}
        records, report = execute(asks)
        if report is not None:
            named = {
                (r.spec.config_id, r.spec.scenario, r.spec.seed): r.cached
                for r in report.results
            }
            for ask in fresh:
                if ask in named:
                    counted[ask] = "cached" if named[ask] else "started"
            # Counts the report saw but could not name (a stub report in tests) once.
            named_starts = sum(
                1 for ask, was_cached in named.items() if not was_cached and ask in fresh_set
            )
            unkeyed_started += max(0, report.started - named_starts)
        else:
            returned = {(r.config_id, r.scenario, r.seed) for r in records}
            for ask in fresh:
                if ask in uncached:
                    if ask in returned:
                        counted[ask] = "started"
                else:
                    counted[ask] = "cached"
        runs_started = unkeyed_started + sum(
            1 for status in counted.values() if status == "started"
        )
        runs_cached = sum(1 for status in counted.values() if status == "cached")
        keep_records(records)
        return records, report

    def mark_stopped(round_no: int, reason: str, *, forced: bool = False) -> None:
        """Log the survivors the stop left in place; `forced` stops them even when measured."""
        for config_id in racing.survivors:
            if config_id in racing.log:
                continue
            measured = bool(asked.get(config_id)) and all(
                (scenario, seed) in store[config_id]
                for _, scenario, seed in asked[config_id]
            )
            if measured and not forced:
                racing.log[config_id] = {
                    "status": "survived",
                    "round": None,
                    "reason": "survived",
                }
            else:
                racing.log[config_id] = {
                    "status": "stopped",
                    "round": round_no,
                    "reason": reason,
                }

    def emit(payload: dict[str, Any]) -> None:
        if on_progress is not None:
            on_progress(payload)

    def cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    racing: Racing | None = None
    searcher: Searcher | None = None
    searcher_log: dict[str, dict] = {}
    finalists: list[str] = []
    measured: list[str] = []

    if searcher_factory is None:
        racing = Racing(smoked, race, weights, demand, seed)
        emit(
            {
                "kind": "stage_changed",
                "stage": "race",
                "round": racing.round,
                "total_rounds": racing.rounds,
                "configs_alive": len(racing.survivors),
                "runs_completed": runs_started + runs_cached,
                "runs_cached": runs_cached,
                "spent_usd": spent_total(),
                "runs_total_estimate": len(racing.survivors) * len(race) * 2,
            }
        )

        while not racing.done:
            if cancelled():
                provisional = True
                stop_reason = "cancelled"
                mark_stopped(racing.round, "cancelled", forced=True)
                break
            asks = racing.ask()
            uncached_by_config: dict[str, int] = {}
            for ask in asks:
                if not cached(ask):
                    uncached_by_config[ask[0]] = uncached_by_config.get(ask[0], 0) + 1

            known = [record for records in store.values() for record in records.values()]
            spent = spent_total()
            mean_cost = _mean_known_cost(known)
            if mean_cost is None:
                mean_cost = smoke_mean_cost
            keep = _preference_order(
                racing.survivors,
                {config_id: records_of(config_id) for config_id in racing.survivors},
                weights,
                demand,
            )
            while len(keep) >= 2 and not _fits(
                keep, uncached_by_config, limits, runs_started, spent, mean_cost
            ):
                keep = keep[: ceil(len(keep) / 2)]

            round_no = racing.round
            if len(keep) < len(racing.survivors):
                if len(keep) < 2:
                    # Not even two survivors fit: stop without cutting and decide on what is measured.
                    provisional = True
                    stop_reason = "budget"
                    mark_stopped(round_no, f"budget stop before round {round_no}")
                    break
                racing.cut(keep, round_no)
                asks = racing.ask()

            for ask in asks:
                asked.setdefault(ask[0], set()).add(ask)
            records, report = run_asks(asks)
            if cancelled() or (report is not None and report.stopped == "cancelled"):
                provisional = True
                stop_reason = "cancelled"
                mark_stopped(round_no, "cancelled", forced=True)
                break
            if report is not None and report.stopped:
                provisional = True
                stop_reason = report.stopped
                mark_stopped(
                    round_no,
                    f"runner stop ({report.stopped}) in round {round_no}",
                    forced=True,
                )
                break

            racing.tell(records)
            if round_no == 1:
                round_one = records
            emit(
                {
                    "kind": "round_done",
                    "stage": "race",
                    "round": round_no,
                    "total_rounds": racing.rounds,
                    "configs_alive": len(racing.survivors),
                    "runs_completed": runs_started + runs_cached,
                    "runs_cached": runs_cached,
                    "spent_usd": spent_total(),
                    "runs_total_estimate": max(
                        runs_started + runs_cached,
                        len(racing.survivors) * len(race) * 2,
                    ),
                }
            )

        # A round that mostly failed to run (racing's outage guard) is not evidence
        # about any configuration: report the stop, never an outcome computed from it.
        if racing.stop_reason is not None and not provisional:
            provisional = True
            stop_reason = racing.stop_reason

        # One survivor ends the comparison, but its musts are judged on the full race:
        # finish measuring it on the race scenarios it has not run, budget-checked like a round.
        if not provisional and len(racing.survivors) == 1:
            if cancelled():
                provisional = True
                stop_reason = "cancelled"
            else:
                survivor = racing.survivors[0]
                missing = [
                    (survivor, scenario, run_seed)
                    for scenario in race
                    for run_seed in RACE_SEEDS
                    if (scenario, run_seed) not in store[survivor]
                ]
                if missing:
                    known = [record for records in store.values() for record in records.values()]
                    spent = spent_total()
                    mean_cost = _mean_known_cost(known)
                    if mean_cost is None:
                        mean_cost = smoke_mean_cost
                    uncached_by_config = {
                        survivor: sum(1 for ask in missing if not cached(ask))
                    }
                    if _fits(
                        [survivor],
                        uncached_by_config,
                        limits,
                        runs_started,
                        spent,
                        mean_cost,
                    ):
                        for ask in missing:
                            asked.setdefault(ask[0], set()).add(ask)
                        records, report = run_asks(missing)
                        if cancelled() or (report is not None and report.stopped == "cancelled"):
                            provisional = True
                            stop_reason = "cancelled"
                        elif report is not None and report.stopped:
                            provisional = True
                            stop_reason = report.stopped
                            racing.log[survivor] = {
                                "status": "stopped",
                                "round": racing.round,
                                "reason": f"runner stop ({report.stopped}) after round {racing.round}",
                            }
                    else:
                        provisional = True
                        stop_reason = "budget"
    else:
        searcher = searcher_factory(sorted(smoked))
        emit(
            {
                "kind": "stage_changed",
                "stage": "race",
                "round": 0,
                "total_rounds": None,
                "configs_alive": len(smoked),
                "runs_completed": runs_started + runs_cached,
                "runs_cached": runs_cached,
                "spent_usd": spent_total(),
                "runs_total_estimate": len(smoked) * len(race) * 2,
            }
        )
        batch_no = 0
        try:
            while True:
                if cancelled():
                    provisional = True
                    stop_reason = "cancelled"
                    break
                asks = searcher.ask()
                if not asks:
                    break
                known = [record for records in store.values() for record in records.values()]
                mean_cost = _mean_known_cost(known)
                if mean_cost is None:
                    mean_cost = smoke_mean_cost
                # Keep enough of the budget for every finalist's full race.
                reserve = FINALISTS * len(race) * 2
                uncached_asks = sum(1 for ask in asks if not cached(ask))
                fits = (
                    limits.max_runs is None
                    or runs_started + uncached_asks + reserve <= limits.max_runs
                )
                if (
                    fits
                    and limits.max_cost_usd is not None
                    and mean_cost is not None
                    and spent_total() + mean_cost * (uncached_asks + reserve)
                    > limits.max_cost_usd
                ):
                    fits = False
                if not fits:
                    # The budget is the searcher's normal stop, not a provisional race.
                    searcher.stop("budget")
                    break
                for ask in asks:
                    asked.setdefault(ask[0], set()).add(ask)
                records, report = run_asks(asks)
                if cancelled() or (report is not None and report.stopped == "cancelled"):
                    provisional = True
                    stop_reason = "cancelled"
                    break
                if report is not None and report.stopped:
                    provisional = True
                    stop_reason = report.stopped
                    break
                searcher.tell(records)
                batch_no += 1
                emit(
                    {
                        "kind": "round_done",
                        "stage": "race",
                        "round": batch_no,
                        "total_rounds": None,
                        "configs_alive": len(smoked),
                        "runs_completed": runs_started + runs_cached,
                        "runs_cached": runs_cached,
                        "spent_usd": spent_total(),
                        "runs_total_estimate": max(
                            runs_started + runs_cached,
                            len(smoked) * len(race) * 2,
                        ),
                    }
                )

            # Finalists are named even after a runner stop, so the log stays complete;
            # their missing race asks run only when the search can still finish (D4).
            finalists = searcher.finalists()
            if not provisional:
                if cancelled():
                    provisional = True
                    stop_reason = "cancelled"
                else:
                    missing = [
                        (config_id, scenario, run_seed)
                        for config_id in finalists
                        for scenario in race
                        for run_seed in RACE_SEEDS
                        if (scenario, run_seed) not in store[config_id]
                    ]
                    if missing:
                        known = [
                            record for records in store.values() for record in records.values()
                        ]
                        mean_cost = _mean_known_cost(known)
                        if mean_cost is None:
                            mean_cost = smoke_mean_cost
                        uncached_by_config = {}
                        for ask in missing:
                            if not cached(ask):
                                uncached_by_config[ask[0]] = (
                                    uncached_by_config.get(ask[0], 0) + 1
                                )
                        if _fits(
                            finalists,
                            uncached_by_config,
                            limits,
                            runs_started,
                            spent_total(),
                            mean_cost,
                        ):
                            for ask in missing:
                                asked.setdefault(ask[0], set()).add(ask)
                            records, report = run_asks(missing)
                            if cancelled() or (report is not None and report.stopped == "cancelled"):
                                provisional = True
                                stop_reason = "cancelled"
                            elif report is not None and report.stopped:
                                provisional = True
                                stop_reason = report.stopped
                        else:
                            provisional = True
                            stop_reason = "budget"
            # G2 (CTO): a budget stop that left fewer than two finalists fully measured
            # compared nothing, so the recommendation is provisional rather than confident.
            measured = [
                config_id
                for config_id in finalists
                if all(
                    (scenario, run_seed) in store[config_id]
                    for scenario in race
                    for run_seed in RACE_SEEDS
                )
            ]
            if not provisional and searcher.stop_reason == "budget" and len(measured) < 2:
                provisional = True
                stop_reason = (
                    f"budget too small to compare configurations "
                    f"({len(measured)} fully measured)"
                )
        finally:
            try:
                searcher_log = searcher.log()
            finally:
                searcher.close()

    # B12: decide filters to fully measured configurations itself, so give it every
    # configuration's records (one may have been dropped in the last race round).
    # A model search decides on its finalists alone: no other config is measured.
    finalist_set = set(finalists)
    decision = decide(
        {
            config_id: (
                records_of(config_id)
                if searcher_factory is None or config_id in finalist_set
                else []
            )
            for config_id in configs
        },
        configs,
        race,
        weights,
        demand,
        seed,
        interval_metrics=interval_metrics,
    )
    incumbent_id = next(
        (config.id for config in plan.configs if matrix.incumbent is not None and config.options == matrix.incumbent),
        None,
    )

    confirmation: Confirmation | None = None
    if decision.outcome == "RECOMMEND" and not provisional and decision.candidate is not None:
        if cancelled():
            provisional = True
            stop_reason = "cancelled"
        else:
            candidate = decision.candidate
            baseline = incumbent_id if incumbent_id is not None else decision.runner_up
            if candidate != incumbent_id and baseline not in (None, candidate):
                asks = [
                    (config_id, scenario, run_seed)
                    for config_id in (candidate, baseline)
                    for scenario in held_out
                    for run_seed in CONFIRM_SEEDS
                ]
                uncached_by_config: dict[str, int] = {}
                for ask in asks:
                    if not cached(ask):
                        uncached_by_config[ask[0]] = uncached_by_config.get(ask[0], 0) + 1
                known = [record for records in store.values() for record in records.values()]
                mean_cost = _mean_known_cost(known)
                if mean_cost is None:
                    mean_cost = smoke_mean_cost
                if not _fits(
                    [candidate, baseline],
                    uncached_by_config,
                    limits,
                    runs_started,
                    spent_total(),
                    mean_cost,
                ):
                    provisional = True
                    stop_reason = "confirmation does not fit the budget"
                else:
                    emit(
                        {
                            "kind": "stage_changed",
                            "stage": "confirm",
                            "round": racing.round if racing is not None else 0,
                            "total_rounds": racing.rounds if racing is not None else None,
                            "configs_alive": 2,
                            "runs_completed": runs_started + runs_cached,
                            "runs_cached": runs_cached,
                            "spent_usd": spent_total(),
                            "runs_total_estimate": runs_started + runs_cached + len(asks),
                        }
                    )
                    records, report = run_asks(asks)
                    runs_confirm += len(records)
                    if cancelled() or (report is not None and report.stopped == "cancelled"):
                        provisional = True
                        stop_reason = "cancelled"
                    elif report is not None and report.stopped:
                        provisional = True
                        stop_reason = f"runner stop ({report.stopped}) in confirmation"
            if not provisional:
                confirmation = confirm(
                    candidate, incumbent_id, decision.runner_up, side_of, seed, compare=compare,
                    judge_gate=judge_gate,
                )

    if provisional:
        outcome = "PROVISIONAL"
        candidate = decision.candidate
        message = "PROVISIONAL: search stopped before the race completed"
        if stop_reason:
            message += f": {stop_reason}"
        recommendation = Recommendation(
            config_id=candidate,
            options=configs.get(candidate) if candidate is not None else None,
            keep_incumbent=False,
            message=message,
        )
    elif decision.outcome == "RECOMMEND":
        outcome = "RECOMMEND"
        assert confirmation is not None
        recommendation = Recommendation(
            config_id=confirmation.recommend,
            options=configs.get(confirmation.recommend) if confirmation.recommend is not None else None,
            keep_incumbent=confirmation.keep_incumbent,
            message=confirmation.message,
        )
    elif decision.outcome == "UNDECIDED":
        outcome = "UNDECIDED"
        message = "UNDECIDED: no configuration has every must met"
        needed = ", ".join(
            f"{metric} {runs}" + (" (estimate)" if decision.estimates.get(metric) == "estimate" else "")
            for metric, runs in sorted(decision.runs_needed.items())
        )
        if needed:
            message += f"; runs needed: {needed}"
        cannot_tell = sorted(
            metric for metric, label in decision.estimates.items() if label == "cannot tell at any n"
        )
        if cannot_tell:
            message += f"; cannot tell at any n: {', '.join(cannot_tell)}"
        practical = sorted(
            metric for metric, label in decision.estimates.items() if label == NO_PRACTICAL_SIZE
        )
        if practical:
            message += f"; {NO_PRACTICAL_SIZE}: {', '.join(practical)}"
        recommendation = Recommendation(
            config_id=incumbent_id,
            options=configs.get(incumbent_id) if incumbent_id is not None else None,
            keep_incumbent=incumbent_id is not None,
            message=message,
        )
    else:
        outcome = "NONE"
        reason = decision.reason or "no configuration meets the musts"
        recommendation = Recommendation(message=f"NONE: {reason}")

    warnings: list[str] = []
    if provisional:
        if racing is not None and racing.stop_reason is not None:
            warnings.append(f"provisional: {racing.stop_reason}")
        else:
            warnings.append(
                "provisional: the budget stopped the search; rerun to continue from the cache"
            )
    for warning in decision.warnings:
        if warning not in warnings:
            warnings.append(warning)
    if searcher_factory is not None and len(measured) == 1:
        warnings.append(
            "only one configuration was fully measured: no comparison between configurations "
            "backs this recommendation"
        )

    # ---------------------------------------------------------- held-out headline (E1 req 7)
    # Only the recommended configuration's held-out confirmation runs (seeds 0-2) feed
    # this block; nothing here flows back into decide, the leaderboard or a searcher.
    metric_musts = [m for m in demand.must if isinstance(m, MetricMust)]
    m_count = max(len(metric_musts), 1)
    recommended_id = recommendation.config_id
    race_set, held_out_set = set(race), set(held_out)

    def held_out_records(config_id: str) -> list[Record]:
        return [
            r
            for r in records_of(config_id)
            if r.scenario in held_out_set and r.seed in CONFIRM_SEEDS
        ]

    held = held_out_records(recommended_id) if recommended_id is not None else []
    headline = None
    headline_note = None
    holdout_needs: list[dict] = []
    if not held:
        if provisional:
            reason = "the search stopped before the confirmation runs"
        elif recommended_id is None:
            reason = "no configuration was recommended, so there are no confirmation runs"
        elif outcome == "UNDECIDED":
            # FIX5: nothing was recommended, so the stored pick is not "the
            # recommended configuration"; it is only the stack the search leads with.
            reason = "no setup was proven, so no held-out confirmation ran"
        else:
            reason = (
                "the recommended configuration has no held-out confirmation runs "
                "(the candidate is the incumbent or has no baseline)"
            )
        headline_note = f"headline unavailable: {reason}"
    else:
        rate_needs: dict[str, dict] = {}
        for m_spec in metric_musts:
            if not is_rate_need(m_spec):
                continue
            res = judge_rate_need(m_spec, held, weights, m_count)
            limit, alpha = rate_need_limit_alpha(m_spec, m_count)
            for warning in res.warnings:
                if warning not in warnings:
                    warnings.append(warning)
            bounds = res.bounds or {}
            if not bounds:
                # e.g. a p95 need whose held-out runs have no latency: no bound to state.
                continue
            rate_needs[m_spec.metric] = {
                "limit": limit,
                "alpha": alpha,
                "deciding_scope": m_spec.scope,
                "scope_label": res.scope_label,
                "status": res.status,
                "scenario_set": bounds["scenario_set"],
                "population": bounds["population"],
            }
            bound = bounds[m_spec.scope]
            needed = None
            note = None
            if res.status == "unknown":
                n = int(bound["n"] or 0)
                if n == 0:
                    note = "no held-out runs"
                elif 0.0 < limit < 1.0:
                    observed = float(bound["k"] or 0.0) / n
                    if observed <= 0.0:
                        needed = zero_failure_n(limit, alpha)
                    elif observed < limit:
                        needed = size_for_power(limit, observed, alpha)
                        if needed is None:
                            note = NO_PRACTICAL_SIZE
                    else:
                        note = "cannot tell at any n"
                else:
                    note = "cannot tell at any n"
            holdout_needs.append(
                {
                    "metric": m_spec.metric,
                    "limit": limit,
                    "alpha": alpha,
                    "scope": m_spec.scope,
                    "scope_label": res.scope_label,
                    "status": res.status,
                    "lower": bound["lower"],
                    "upper": bound["upper"],
                    "needed": needed,
                    "unit": "scenarios" if m_spec.scope == "population" else "runs",
                    "note": note,
                }
            )
        headline = {
            "config_id": recommended_id,
            "label": "held-out (confirmation runs only)",
            "scenarios": len({r.scenario for r in held}),
            "runs": len(held),
            "metrics": config_metrics(held, weights, demand),
            "rate_needs": rate_needs,
        }
        for need in holdout_needs:
            if need["status"] == "failed":
                warning = (
                    f"held-out runs fail {need['metric']} ({need['scope_label']}): "
                    "the search estimate was optimistic"
                )
                if warning not in warnings:
                    warnings.append(warning)

    # ---------------------------------------------------------- diagnostics (E1 req 6)
    def variance_of(records: list[Record]) -> dict | None:
        values = _split_values(records)
        return variance_split(values) if values else None

    def race_records(config_id: str) -> list[Record]:
        return [
            r
            for r in records_of(config_id)
            if r.scenario in race_set and r.seed in RACE_SEEDS
        ]

    diagnostics = {
        "recommended": {
            "race": variance_of(race_records(recommended_id)) if recommended_id else None,
            "held_out": (
                variance_of(held_out_records(recommended_id)) if recommended_id else None
            ),
        },
        "incumbent": None,
        "pairing": None,
    }
    if incumbent_id is not None:
        diagnostics["incumbent"] = {
            "race": variance_of(race_records(incumbent_id)),
            "held_out": variance_of(held_out_records(incumbent_id)),
        }
    if recommended_id is not None and incumbent_id not in (None, recommended_id):
        mine = _scenario_means(held_out_records(recommended_id))
        theirs = _scenario_means(held_out_records(incumbent_id))
        if mine and theirs:
            diagnostics["pairing"] = pairing(mine, theirs)

    winner_se = None
    if decision.leaderboard:
        winner_se = (decision.leaderboard[0].get("se") or {}).get(
            first_preference(demand).metric
        )
    selection = selection_note(winner_se, K=len(decision.leaderboard))

    search_log: dict[str, dict] = {}
    smoke_set = set(smoked)
    # Configurations removed by fact musts or excludes have no ids in SpacePlan (counts only),
    # so the log names every configuration that reached smoke, each exactly once.
    for config in plan.configs:
        if config.id not in smoke_set:
            search_log[config.id] = {
                "status": "incompatible",
                "round": None,
                "reason": "incompatible (smoke)",
            }
        elif searcher_factory is None:
            search_log[config.id] = (racing.log if racing is not None else {}).get(
                config.id, {"status": "survived", "round": None, "reason": "survived"}
            )
        else:
            search_log[config.id] = searcher_log.get(
                config.id,
                {"status": "never proposed", "round": None, "reason": "never proposed"},
            )
    if searcher_factory is not None:
        for config_id in finalists:
            search_log[config_id] = {
                **search_log.get(config_id, {}),
                "status": "finalist",
                "round": None,
                "reason": "finalist",
            }
        # A model search names the configurations the space dropped, with the rule.
        for config_id, entry in removed_configs(matrix, demand).items():
            search_log[config_id] = {"round": None, **entry}

    incumbent_row = None
    if incumbent_id is not None:
        incumbent_row = next(
            (row for row in decision.leaderboard if row["config_id"] == incumbent_id), None
        )

    # Unique race runs: a later round re-asks cached scenarios, so count keys once.
    race_ids = set(race)
    runs_race = sum(
        1
        for per_run in store.values()
        for scenario, _run_seed in per_run
        if scenario in race_ids
    )

    results = Results(
        inputs=Inputs(
            sha256=_input_hashes(matrix, demand, weights, race, held_out, sources),
            demand=demand.model_dump(by_alias=True, exclude_none=True),
            weights=dict(weights),
            race=list(race),
            held_out=list(held_out),
            seed=seed,
            faultgate_version=_version("faultgate"),
            fault_matrix_version=FAULT_MATRIX_VERSION,
            created_utc=datetime.now(timezone.utc).isoformat(),
        ),
        counts=Counts(
            combinations=plan.total,
            removed_by_fact_must=[
                {"rule": rule, "count": count} for rule, count in plan.removed_by_rule
            ],
            removed_by_exclude=plan.removed_by_exclude,
            configurations=len(plan.configs),
            incompatible_smoke=len(plan.configs) - len(smoked),
            race_scenarios=len(race),
            held_out_scenarios=len(held_out),
            runs_race=runs_race,
            runs_confirm=runs_confirm,
            runs_started=runs_started,
            runs_cached=runs_cached,
        ),
        outcome=outcome,
        recommendation=recommendation,
        runner_up=decision.runner_up,
        confirmation=ConfirmationResult.model_validate(confirmation) if confirmation else None,
        leaderboard=decision.leaderboard,
        incumbent=incumbent_row,
        factor_effects=factor_effects(
            round_one,
            configs,
            weights,
            demand,
            left_out={
                config_id: entry["must"]
                for config_id, entry in search_log.items()
                if entry.get("status") == "failed must" and entry.get("must")
            },
        ),
        search_log=search_log,
        racing_rounds=None if racing is None else racing.rounds_log,
        records=[
            ResultRecord(**dataclasses.asdict(store[config_id][run]))
            for config_id in sorted(store)
            for run in sorted(store[config_id])
        ],
        warnings=warnings,
        provisional=provisional,
        headline=headline,
        headline_note=headline_note,
        holdout_needs=holdout_needs,
        diagnostics=diagnostics,
        selection_note=selection,
        searcher=(
            SearcherInfo(name="racing", seed=seed, stop_reason=stop_reason)
            if searcher is None
            else SearcherInfo(
                name=searcher.name,
                version=searcher.version,
                seed=seed,
                # E1: a provisional race reports the driver's stop (runner/budget),
                # otherwise the searcher's own (e.g. "n_trials reached").
                stop_reason=stop_reason if provisional else (searcher.stop_reason or stop_reason),
                seconds_per_trial=searcher.seconds_per_trial,
            )
        ),
        configurations=all_configurations(matrix),
        metrics=metric_info(),
    )
    return results


__all__ = ["Execute", "FINALISTS", "Searcher", "SearcherFactory", "search"]
