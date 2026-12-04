"""FastAPI app for the Fault-Matrix dashboard: read-only JSON API and static app.

Every handler is a plain `def` (Starlette runs it in its thread pool) and reads
the results snapshot once; every number it returns comes from that snapshot.
"""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
from pathlib import Path
import threading
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path as PathParam, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.security import APIKeyCookie, HTTPAuthorizationCredentials, HTTPBearer

from fault_matrix import __version__, rank, web
from fault_matrix.bounds import Bound, population_bound, scenario_set_bound
from fault_matrix.config import canonical_path
from fault_matrix.demand import Demand, MetricMust, violation_runs_needed
from fault_matrix.metrics import _percentile
from fault_matrix.rank import RerankResult
from fault_matrix.results import ConfigurationEntry, LeaderboardRow, Record, Results, left_out_note
from fault_matrix.schemas import InputError
from fault_matrix.search import CONFIRM_SEEDS, RACE_SEEDS
from fault_matrix.server import errors, evidence, models, security, workspace as ws_mod
from fault_matrix.server.jobs import JobManager
from fault_matrix.server.loading import Snapshot, SnapshotStore, load_snapshot

DIST = Path(web.__file__).parent / "dist"

# The E1 defaults when the demand has no violation_rate need: the level
# stats.interval_of defaults to, and MetricMust's own deciding-scope default.
DEFAULT_CONFIDENCE = 0.95
DEFAULT_SCOPE = MetricMust.model_fields["scope"].default

OPEN_HINT = (
    "<!doctype html><title>Fault-Matrix</title>"
    "<p>open the URL printed by fault-matrix serve</p>"
)

COOKIE = APIKeyCookie(name="fm_session", auto_error=False)
BEARER = HTTPBearer(auto_error=False)

# Every route declares the error responses; the shapes are the same everywhere.
ERROR_RESPONSES: dict[int, dict[str, Any]] = {
    400: {"model": models.ErrorBody, "description": "Host or path rejected"},
    401: {"model": models.ErrorBody, "description": "Missing or wrong token"},
    403: {"model": models.ErrorBody, "description": "Foreign origin or fetch site"},
    404: {"model": models.ErrorBody, "description": "Unknown route or configuration"},
    413: {"model": models.ErrorBody, "description": "Request body over 64 KiB"},
    415: {"model": models.ErrorBody, "description": "Unsupported media type"},
    422: {"model": models.ErrorBody, "description": "Invalid query or body"},
    500: {"model": models.ErrorBody, "description": "Internal error"},
}

OFFSET = Query(0, ge=0, description="Zero-based index of the first item to return")
LIMIT = Query(100, ge=1, le=1000, description="Maximum number of items to return")

# ponytail: 32 entries bounds memory; one demand per click
RANK_CACHE_SIZE = 32


def is_json_media_type(value: str | None) -> bool:
    """application/json, with optional parameters such as charset; nothing else."""
    if value is None:
        return False
    return value.split(";", 1)[0].strip().lower() == "application/json"


def require_json(request: Request) -> None:
    """415 before FastAPI reads a body.

    A dependency, not a route class, so it runs after the token dependency: an
    unauthenticated post is 401 and learns nothing about its body or type.
    """
    if not is_json_media_type(request.headers.get("content-type")):
        raise HTTPException(415, errors.MESSAGES["unsupported_media_type"])


def demand_key(demand: Demand) -> str:
    """SHA-256 of the canonical demand JSON, so equal demands share a cache entry."""
    canonical = json.dumps(
        demand.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def checked_demand(demand: Demand) -> Demand:
    """The file-level checks load_demand runs after model validation, so API and CLI agree."""
    for index, must in enumerate(demand.must):
        if isinstance(must, MetricMust) and must.metric == "violation_rate":
            assert must.max is not None and must.confidence is not None
            try:
                violation_runs_needed(must.max, must.confidence)
            except InputError as exc:
                # Same 422 and message; the loc lets the handler name the field.
                field = "confidence" if "confidence" in str(exc) else "max"
                raise RequestValidationError(
                    [{"type": "value_error", "loc": ("body", "must", index, field), "msg": ""}]
                ) from exc
    return demand


# ---------------------------------------------------------------------------
# Stored values -> API models (no recomputation)
# ---------------------------------------------------------------------------


def metric_value(row: LeaderboardRow, name: str) -> models.MetricValue:
    """One metric of one row: point, interval, and that interval's kind and scope."""
    value = row.metrics.get(name)
    interval = row.intervals.get(name)
    if interval is None:
        return models.MetricValue(value=value)
    for must in row.musts:
        # The bound of a rate need on this metric, with the scope it is a claim about.
        if must.must == name and must.bounds is not None:
            return models.MetricValue(
                value=value,
                interval=interval,
                interval_kind="rate_bound",
                scope=must.scope,
                scope_label=must.scope_label,
            )
    return models.MetricValue(value=value, interval=interval, interval_kind="estimate")


def row_item(
    row: LeaderboardRow, facts: dict[str, list[models.FactValue]] | None = None
) -> models.LeaderboardItem:
    return models.LeaderboardItem(
        config_id=row.config_id,
        options=row.options,
        rank=row.rank,
        tie_group=row.tie_group,
        all_met=row.all_met,
        metrics={name: metric_value(row, name) for name in row.metrics},
        musts=row.musts,
        facts=facts or {},
    )


def flat_facts(entry: ConfigurationEntry) -> dict[str, list[models.FactValue]]:
    """One configuration's facts: every value every declaring factor states.

    A list keeps both values when two factors declare the same fact, so a must
    can reject the configuration when any declared value is outside it. Each
    value keeps its JSON type (D4): boolean true stays true, number 4 stays 4.
    """
    out: dict[str, list[models.FactValue]] = {}
    for per_factor in entry.facts.values():
        for key, value in per_factor.items():
            out.setdefault(key, []).append(value)
    return out


def facts_by_config(
    results: Results,
) -> dict[str, dict[str, list[models.FactValue]]]:
    """Every configuration's facts, keyed by config_id."""
    return {entry.config_id: flat_facts(entry) for entry in results.configurations}


# ---------------------------------------------------------------------------
# Task 35 chart statistics, computed here from the stored records
# ---------------------------------------------------------------------------


def percentiles_view(values: list[float]) -> models.Percentiles | None:
    """Percentiles of one pooled sample with metrics.py's own percentile function."""
    if not values:
        return None
    values = [float(value) for value in values]
    return models.Percentiles(
        n=len(values),
        # write_results stores floats rounded to 6 decimals; the same precision
        # keeps p95 exactly equal to the stored latency_p95_s.
        min=round(min(values), 6),
        p50=round(_percentile(values, 0.50), 6),
        p90=round(_percentile(values, 0.90), 6),
        p95=round(_percentile(values, 0.95), 6),
        p99=round(_percentile(values, 0.99), 6),
        max=round(max(values), 6),
    )


def distribution_view(records: list[Record]) -> models.Distribution:
    """Latency and cost percentiles of non-error runs, null when none is usable.

    Latency follows metrics.config_metrics exactly: if any non-error run lacks a
    latency the metric is null, so the exposed p95 can never disagree with it.
    """
    valid = [record for record in records if record.error is None]
    if any(record.latency_s is None for record in valid):
        latency = None
    else:
        latency = percentiles_view(
            [record.latency_s for record in valid if record.latency_s is not None]
        )
    cost = percentiles_view(
        [record.cost_usd for record in valid if record.cost_usd is not None]
    )
    return models.Distribution(latency_s=latency, cost_usd=cost)


def _group_phase(
    results: Results, phase: Literal["race", "held_out"]
) -> dict[str, list[Record]]:
    """Scan the stored records once for one phase and group them by configuration."""
    held_out = phase == "held_out"
    scenarios = set(results.inputs.held_out if held_out else results.inputs.race)
    seeds = set(CONFIRM_SEEDS if held_out else RACE_SEEDS)
    grouped: dict[str, list[Record]] = {}
    for record in results.records:
        if record.scenario in scenarios and record.seed in seeds:
            grouped.setdefault(record.config_id, []).append(record)
    return grouped


# Grouping is per loaded results object: a reload builds a new Results, so a
# replaced snapshot can never be served the old grouping. The entry holds the
# results object itself, so its id cannot be reused while it is cached.
_grouping_cache: dict[int, tuple[Results, dict[str, dict[str, list[Record]]]]] = {}
_grouping_lock = threading.Lock()
_GROUPING_CACHE_SIZE = 2


def phase_records(results: Results, phase: Literal["race", "held_out"]) -> dict[str, list[Record]]:
    """Records of one phase grouped by configuration, in stored record order."""
    key = id(results)
    with _grouping_lock:
        entry = _grouping_cache.get(key)
        if entry is None or entry[0] is not results:
            entry = (results, {})
            _grouping_cache[key] = entry
            while len(_grouping_cache) > _GROUPING_CACHE_SIZE:
                del _grouping_cache[next(iter(_grouping_cache))]
        grouped = entry[1].get(phase)
    if grouped is None:
        grouped = _group_phase(results, phase)
        entry[1][phase] = grouped
    return grouped


def race_records_by_config(results: Results) -> dict[str, list[Record]]:
    """Race records grouped by configuration (the runs the leaderboard metrics use)."""
    return phase_records(results, "race")


def item_with_distribution(
    row: LeaderboardRow,
    grouped: dict[str, list[Record]],
    facts: dict[str, list[models.FactValue]] | None = None,
) -> models.LeaderboardItem:
    item = row_item(row, facts)
    item.distribution = distribution_view(grouped.get(row.config_id, []))
    return item


def scenario_matrix_view(
    results: Results,
    phase: Literal["race", "held_out"],
    offset: int,
    limit: int,
) -> models.ScenarioMatrixPage:
    """Outcome counts of each configuration on each scenario of one phase."""
    scenarios = list(
        results.inputs.held_out if phase == "held_out" else results.inputs.race
    )
    rows = sorted_rows(results, None, None)
    grouped = phase_records(results, phase)
    if phase == "held_out":
        rows = [row for row in rows if grouped.get(row.config_id)]
    items: list[models.ScenarioMatrixRow] = []
    for row in rows[offset : offset + limit]:
        by_scenario: dict[str, list[Record]] = {}
        for record in grouped.get(row.config_id, []):
            by_scenario.setdefault(record.scenario, []).append(record)
        cells: dict[str, models.ScenarioMatrixCell] = {}
        for scenario in scenarios:
            runs = by_scenario.get(scenario, [])
            valid = [record for record in runs if record.error is None]
            successes = sum(1 for record in runs if record.success)
            cells[scenario] = models.ScenarioMatrixCell(
                runs=len(runs),
                successes=successes,
                violations=sum(record.violation for record in runs),
                errors=len(runs) - len(valid),
                success_rate=successes / len(valid) if valid else None,
            )
        items.append(
            models.ScenarioMatrixRow(
                config_id=row.config_id, options=row.options, cells=cells
            )
        )
    return models.ScenarioMatrixPage(
        scenarios=scenarios,
        items=items,
        total=len(rows),
        offset=offset,
        limit=limit,
    )


def scenario_summary(
    records: list[Record], scenarios: list[str]
) -> list[models.ScenarioSummary]:
    """Per-scenario counts and a Tukey box-plot summary, in the given scenario order."""
    by_scenario: dict[str, list[Record]] = {}
    for record in records:
        by_scenario.setdefault(record.scenario, []).append(record)
    out: list[models.ScenarioSummary] = []
    for scenario in scenarios:
        runs = by_scenario.get(scenario, [])
        latencies = [
            float(record.latency_s)
            for record in runs
            if record.error is None and record.latency_s is not None
        ]
        five = None
        outliers: list[float] = []
        truncated = False
        if latencies:
            q1 = _percentile(latencies, 0.25)
            q3 = _percentile(latencies, 0.75)
            fence = 1.5 * (q3 - q1)
            outside = sorted(
                value for value in latencies if value < q1 - fence or value > q3 + fence
            )
            truncated = len(outside) > 20
            outliers = outside[:20]
            five = models.FiveNumber(
                min=round(min(latencies), 6),
                q1=round(q1, 6),
                median=round(_percentile(latencies, 0.50), 6),
                q3=round(q3, 6),
                max=round(max(latencies), 6),
            )
        out.append(
            models.ScenarioSummary(
                scenario=scenario,
                runs=len(runs),
                successes=sum(1 for record in runs if record.success),
                violations=sum(record.violation for record in runs),
                errors=sum(1 for record in runs if record.error is not None),
                latency_s=five,
                outliers=outliers,
                outliers_truncated=truncated,
            )
        )
    return out


def log_item(
    results: Results, config_id: str, options: dict[str, str] | None
) -> models.SearchLogItem:
    entry = results.search_log[config_id]
    reason = entry.get("reason")
    return models.SearchLogItem(
        config_id=config_id,
        options=options,
        status=entry["status"],
        reason=entry["status"] if reason is None else str(reason),
        round=entry.get("round"),
        trials=entry.get("trials"),
    )


def search_log_items(results: Results) -> list[models.SearchLogItem]:
    options = {entry.config_id: entry.options for entry in results.configurations}
    return [
        log_item(results, config_id, options.get(config_id))
        for config_id in sorted(results.search_log)
    ]


def provisional_reason(results: Results) -> models.ProvisionalReason | None:
    """Why the stored search is provisional: the budget stopped it.

    The runner's only stops are the budget limits (runner.py: max_runs,
    max_cost_usd), so every stored provisional stop is a budget stop. Nothing new
    is persisted.
    """
    return "budget_stop" if results.provisional else None


def _stack_view(results: Results, config_id: str | None) -> models.RunnerUp | None:
    """One stored configuration id as an object, with the options of that configuration."""
    if config_id is None:
        return None
    options = next(
        (entry.options for entry in results.configurations if entry.config_id == config_id),
        {},
    )
    return models.RunnerUp(config_id=config_id, options=options)


def runner_up_view(results: Results) -> models.RunnerUp | None:
    """The stored runner-up id as an object, with the options of that configuration."""
    return _stack_view(results, results.runner_up)


def candidate_view(results: Results) -> models.RunnerUp | None:
    """The candidate the stored confirmation compared, or null when there is none."""
    if results.confirmation is None:
        return None
    return _stack_view(results, results.confirmation.candidate)


def leading_view(results: Results) -> models.LeadingStack | None:
    """The rank-1 stack when nothing is proven and it is not the incumbent.

    FIX5: mirrors the CLI's "leading so far, not proven" row; the browser shows it
    as given and never re-ranks the leaderboard itself.
    """
    verdict = results.confirmation.verdict if results.confirmation is not None else None
    unproven = results.outcome == "UNDECIDED" or verdict in ("REVIEW", "BLOCK")
    if not unproven or not results.leaderboard:
        return None
    top = results.leaderboard[0]
    if results.incumbent is not None and top.config_id == results.incumbent.config_id:
        return None
    return models.LeadingStack(config_id=top.config_id, options=top.options or {})


def _scope_bound(bound: Bound) -> models.ScopeBound:
    return models.ScopeBound(
        label=bound.label,
        lower=bound.lower,
        upper=bound.upper,
        n=bound.n,
        k=bound.k,
        factor_up=bound.factor_up,
        factor_low=bound.factor_low,
    )


def safety_view(results: Results) -> models.SafetyView | None:
    """The violation bound of the recommendation (else the incumbent), E1's two scopes."""
    config_id = results.recommendation.config_id
    if config_id is None and results.incumbent is not None:
        config_id = results.incumbent.config_id
    if config_id is None:
        return None

    records = [record for record in results.records if record.config_id == config_id]
    held_out_set, race_set = set(results.inputs.held_out), set(results.inputs.race)
    held = [
        record
        for record in records
        if record.scenario in held_out_set and record.seed in CONFIRM_SEEDS
    ]
    if held:
        basis, chosen = "held_out", held
    else:
        basis = "race"
        chosen = [
            record
            for record in records
            if record.scenario in race_set and record.seed in RACE_SEEDS
        ]

    # inputs.demand is an untyped object in results.json: a hand-edited file must
    # not turn a readable snapshot into a 500, so fall back to the defaults.
    try:
        demand = Demand.model_validate(results.inputs.demand)
    except ValueError:
        demand = None
    must = None if demand is None else next(
        (m for m in demand.must if isinstance(m, MetricMust) and m.metric == "violation_rate"),
        None,
    )
    confidence = DEFAULT_CONFIDENCE if must is None else must.confidence
    deciding_scope = DEFAULT_SCOPE if must is None else must.scope
    alpha = 1.0 - confidence

    # The same per-scenario bad-run map metrics.bad_runs builds for violation_rate.
    runs: dict[str, list[tuple[int, int]]] = {}
    for record in chosen:
        rows = runs.setdefault(record.scenario, [])
        if record.error is None:
            rows.append((record.seed, int(record.violation)))
    used = {scenario: rows for scenario, rows in runs.items() if rows}

    return models.SafetyView(
        config_id=config_id,
        basis=basis,
        violations=sum(bad for rows in used.values() for _, bad in rows),
        runs=sum(len(rows) for rows in used.values()),
        scenarios=len(used),
        confidence=confidence,
        scenario_set=_scope_bound(scenario_set_bound(runs, alpha, results.inputs.weights)),
        population=_scope_bound(population_bound(runs, alpha, results.inputs.weights)),
        deciding_scope=deciding_scope,
    )


def results_view(results: Results) -> models.ResultsResponse:
    factors: dict[str, set[str]] = {}
    for entry in results.configurations:
        for factor, option in entry.options.items():
            factors.setdefault(factor, set()).add(option)

    confirmation = results.confirmation
    effects = results.factor_effects
    if effects is not None and hasattr(effects, "model_dump"):
        effects = effects.model_dump()

    effects_view = None
    if effects is not None:
        effects_view = models.FactorEffectsView.model_validate(effects)
        effects_view.left_out_note = left_out_note(effects_view.left_out)

    headline = None
    if results.headline is not None:
        headline = models.Headline.model_validate(results.headline)
        config_id = results.headline.get("config_id")
        headline.distribution = distribution_view(
            phase_records(results, "held_out").get(config_id, [])
        )

    return models.ResultsResponse(
        outcome=results.outcome,
        recommendation=results.recommendation,
        runner_up=runner_up_view(results),
        leading=leading_view(results),
        provisional_reason=provisional_reason(results),
        safety=safety_view(results),
        keep_incumbent=results.recommendation.keep_incumbent,
        confirmation=(
            None
            if confirmation is None
            else models.ConfirmationView(
                verdict=confirmation.verdict,
                baseline=confirmation.baseline,
                candidate=candidate_view(results),
                message=confirmation.message,
                compare=confirmation.compare,
            )
        ),
        headline=headline,
        headline_note=results.headline_note,
        holdout_needs=[
            models.HoldoutNeed.model_validate(need) for need in results.holdout_needs
        ],
        selection_note=(
            None
            if results.selection_note is None
            else models.SelectionNote.model_validate(results.selection_note)
        ),
        diagnostics=(
            None
            if results.diagnostics is None
            else models.Diagnostics.model_validate(results.diagnostics)
        ),
        counts=results.counts,
        demand=results.inputs.demand,
        incumbent=(
            None
            if results.incumbent is None
            else item_with_distribution(
                results.incumbent, phase_records(results, "race")
            )
        ),
        factor_effects=effects_view,
        metrics=results.metrics,
        factors={factor: sorted(options) for factor, options in factors.items()},
        inputs=results.inputs,
        racing_rounds=results.racing_rounds,
        judge=judge_view(results),
    )


def judge_view(results: Results) -> models.JudgeView | None:
    """The stored judge block, plus the agent cost the dashboard shows beside the judge cost."""
    if results.judge is None:
        return None
    view = models.JudgeView.model_validate(results.judge)
    if view.agent_cost_usd is None:
        costs = [record.cost_usd for record in results.records if record.cost_usd is not None]
        view.agent_cost_usd = round(sum(costs), 6) if costs else None
    return view


def config_view(results: Results, config_id: str) -> models.ConfigDetail | None:
    entry = next(
        (candidate for candidate in results.configurations if candidate.config_id == config_id),
        None,
    )
    if entry is None:
        return None

    row = next(
        (candidate for candidate in results.leaderboard if candidate.config_id == config_id),
        None,
    )
    incumbent = results.incumbent
    if row is None and incumbent is not None and incumbent.config_id == config_id:
        row = incumbent

    records = [record for record in results.records if record.config_id == config_id]
    by_seed: dict[str, int] = {}
    checks: dict[str, int] = {}
    for record in records:
        seed = str(record.seed)
        by_seed[seed] = by_seed.get(seed, 0) + 1
        for name in record.checks_fired:
            checks[name] = checks.get(name, 0) + 1

    race_set = set(results.inputs.race)
    race_records = [
        record
        for record in records
        if record.scenario in race_set and record.seed in RACE_SEEDS
    ]
    held_out_set = set(results.inputs.held_out)
    held_records = [
        record
        for record in records
        if record.scenario in held_out_set and record.seed in CONFIRM_SEEDS
    ]

    log = results.search_log.get(config_id)
    return models.ConfigDetail(
        config_id=entry.config_id,
        options=entry.options,
        facts=entry.facts,
        excluded=entry.excluded,
        leaderboard=None if row is None else row_item(row, flat_facts(entry)),
        search_log=None if log is None else log_item(results, config_id, entry.options),
        runs=models.RunCounts(
            total=len(records),
            errors=sum(1 for record in records if record.error is not None),
            by_seed=by_seed,
        ),
        failed_scenarios=sorted(
            {record.scenario for record in records if record.success == 0}
        ),
        checks_fired=dict(sorted(checks.items())),
        distribution=distribution_view(race_records),
        scenario_summary=scenario_summary(race_records, results.inputs.race),
        held_out_scenario_summary=(
            scenario_summary(held_records, results.inputs.held_out)
            if held_records
            else None
        ),
    )


def sorted_rows(
    results: Results, sort: str | None, order: Literal["asc", "desc"] | None
) -> list[LeaderboardRow]:
    """Stored order, or sorted by one metric with nulls last and ties stable."""
    rows = list(results.leaderboard)
    if sort is None:
        return rows
    direction = next(info.direction for info in results.metrics if info.name == sort)
    descending = (direction == "higher") if order is None else order == "desc"
    present = [row for row in rows if row.metrics.get(sort) is not None]
    missing = [row for row in rows if row.metrics.get(sort) is None]
    present.sort(key=lambda row: row.metrics[sort], reverse=descending)
    return present + missing


def pareto_front(
    points: list[tuple[str, float | None, float | None]], x_higher: bool, y_higher: bool
) -> list[str]:
    """Keys not beaten on both axes by another point; a null coordinate never qualifies."""
    sign_x = 1.0 if x_higher else -1.0
    sign_y = 1.0 if y_higher else -1.0
    front: list[str] = []
    for key, x, y in points:
        if x is None or y is None:
            continue
        dominated = False
        for other, ox, oy in points:
            if other == key or ox is None or oy is None:
                continue
            better_x = sign_x * ox
            better_y = sign_y * oy
            mine_x = sign_x * x
            mine_y = sign_y * y
            if better_x >= mine_x and better_y >= mine_y and (
                better_x > mine_x or better_y > mine_y
            ):
                dominated = True
                break
        if not dominated:
            front.append(key)
    return front


def tradeoff_view(results: Results, x: str, y: str) -> models.TradeoffResponse:
    directions = {info.name: info.direction for info in results.metrics}
    rows = list(results.leaderboard)
    incumbent = results.incumbent
    if incumbent is not None and all(row.config_id != incumbent.config_id for row in rows):
        rows.append(incumbent)
    recommended = results.recommendation.config_id
    front = set(
        pareto_front(
            [(row.config_id, row.metrics.get(x), row.metrics.get(y)) for row in rows],
            directions[x] == "higher",
            directions[y] == "higher",
        )
    )
    items = [
        models.TradeoffItem(
            config_id=row.config_id,
            options=row.options,
            x=metric_value(row, x),
            y=metric_value(row, y),
            is_incumbent=incumbent is not None and row.config_id == incumbent.config_id,
            is_recommended=row.config_id == recommended,
            all_met=row.all_met,
            pareto=row.config_id in front,
        )
        for row in rows
    ]
    return models.TradeoffResponse(items=items, total=len(items))


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------


def _default_workspace_root(results_path: Path) -> Path:
    resolved = canonical_path(results_path, strict=False)
    if resolved.parent.name == "history" and resolved.parent.parent.name == ".fault-matrix":
        return resolved.parent.parent.parent
    if resolved.parent.name == ".fault-matrix":
        return resolved.parent.parent
    return resolved.parent


def build_app(
    store: SnapshotStore | None,
    token: str,
    *,
    host: str = "127.0.0.1",
    workspace_root: Path | None = None,
) -> FastAPI:
    """The JSON API plus the packaged single-page app, with no token handling of its own."""
    for suffix, kind in (
        (".js", "text/javascript"),
        (".mjs", "text/javascript"),
        (".css", "text/css"),
        (".json", "application/json"),
        (".svg", "image/svg+xml"),
        (".woff2", "font/woff2"),
    ):
        mimetypes.add_type(kind, suffix)

    session_token = token
    write_enabled = security.is_loopback(host)
    if workspace_root is not None:
        ws_root: Path | None = canonical_path(Path(workspace_root), strict=False)
    elif store is not None and store.path is not None:
        ws_root = _default_workspace_root(store.path)
    else:
        ws_root = None

    log = logging.getLogger(__name__)
    app = FastAPI(
        title="Fault-Matrix",
        version=__version__,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    errors.install_handlers(app, log)

    def valid(cookie: str | None, bearer: HTTPAuthorizationCredentials | None) -> bool:
        credential = None if bearer is None else bearer.credentials
        # Either credential is enough: a stale cookie must not hide a valid bearer.
        return security.token_matches(cookie, session_token) or security.token_matches(
            credential, session_token
        )

    def require_token(
        cookie: Annotated[str | None, Depends(COOKIE)],
        bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER)],
    ) -> None:
        if not valid(cookie, bearer):
            raise HTTPException(status_code=401, detail=errors.MESSAGES["unauthorized"])

    def require_localhost() -> None:
        if not write_enabled:
            raise errors.APIError(403, "write_requires_localhost")

    def current() -> Snapshot:
        if store is None:
            raise errors.APIError(404, "not_found")
        snap = store.current_or_none()
        if snap is None:
            raise errors.APIError(404, "not_found")
        return snap

    def results_file() -> Path:
        if store is None or store.path is None or not store.has_results:
            raise errors.APIError(404, "not_found")
        return Path(store.path)

    def metric_names(results: Results) -> set[str]:
        return {info.name for info in results.metrics}

    router = APIRouter(
        prefix="/api",
        dependencies=[Depends(require_token)],
        responses=ERROR_RESPONSES,
    )

    rank_cache: dict[tuple[str, str], RerankResult] = {}
    rank_cache_lock = threading.Lock()

    def clear_caches() -> None:
        with rank_cache_lock:
            rank_cache.clear()

    job_manager = JobManager(
        ws_root,
        store,
        on_results_saved=lambda _path, _snap: clear_caches(),
    )

    def workspace_view() -> models.WorkspaceResponse:
        has_results = bool(store is not None and store.has_results and store.path is not None)
        active_path = store.path if (store is not None and has_results) else None
        if ws_root is not None and active_path is not None:
            active_run_id = ws_mod.active_run_id_for_path(ws_root, active_path)
            active_project = ws_mod.project_rel_from_results(ws_root, active_path)
        else:
            active_run_id = None
            active_project = None
        return models.WorkspaceResponse(
            workspace_name=ws_root.name if ws_root is not None else "",
            active_run_id=active_run_id,
            active_project=active_project,
            has_results=has_results,
            write_enabled=write_enabled,
            active_job_id=job_manager.active_job_id(),
        )

    def cached_rank(snapshot: Snapshot, demand: Demand) -> RerankResult:
        """Re-rank once per (canonical demand, results snapshot); cache 32 of them."""
        key = (demand_key(demand), snapshot.sha256)
        with rank_cache_lock:
            cached = rank_cache.get(key)
        if cached is not None:
            return cached
        result = rank.rerank(snapshot.results, demand)
        with rank_cache_lock:
            # A duplicate miss raced us here: keep the entry it already cached.
            if key not in rank_cache:
                if len(rank_cache) >= RANK_CACHE_SIZE:
                    del rank_cache[next(iter(rank_cache))]
                rank_cache[key] = result
        return result

    @router.get("/status")
    def api_status() -> models.StatusResponse:
        snap = current()
        results = snap.results
        return models.StatusResponse(
            fault_matrix_version=__version__,
            schema_version=results.schema_version,
            sha256=snap.sha256,
            modified_utc=snap.modified_utc,
            provisional=results.provisional,
            provisional_reason=provisional_reason(results),
            searcher=results.searcher,
            warnings=results.warnings,
            reload_warning=None if store is None else store.warning,
        )

    @router.get("/results")
    def api_results() -> models.ResultsResponse:
        return results_view(current().results)

    @router.get("/leaderboard")
    def api_leaderboard(
        sort: str | None = Query(None, description="Metric name to sort by"),
        order: Literal["asc", "desc"] | None = Query(
            None, description="Sort direction; default is the metric's better value first"
        ),
        offset: int = OFFSET,
        limit: int = LIMIT,
    ) -> models.LeaderboardPage:
        results = current().results
        if sort is not None and sort not in metric_names(results):
            raise HTTPException(422, errors.MESSAGES["invalid_request"])
        rows = sorted_rows(results, sort, order)
        grouped = race_records_by_config(results)
        facts = facts_by_config(results)
        return models.LeaderboardPage(
            items=[
                item_with_distribution(row, grouped, facts.get(row.config_id))
                for row in rows[offset : offset + limit]
            ],
            total=len(rows),
            offset=offset,
            limit=limit,
        )

    @router.get("/search-log")
    def api_search_log(
        status: models.SearchLogStatus | None = Query(
            None, description="Keep only entries with this status"
        ),
        offset: int = OFFSET,
        limit: int = LIMIT,
    ) -> models.SearchLogPage:
        items = search_log_items(current().results)
        if status is not None:
            items = [item for item in items if item.status == status]
        return models.SearchLogPage(
            items=items[offset : offset + limit],
            total=len(items),
            offset=offset,
            limit=limit,
        )

    @router.get("/evidence/trace")
    def api_evidence_trace(
        config: str = Query(..., description="Configuration id the run belongs to"),
        scenario: str = Query(..., description="Scenario id the run measured"),
        seed: int = Query(..., description="Random seed of the run"),
        phase: Literal["race", "held_out"] = Query(
            ..., description="Search phase the run belongs to: race or held_out"
        ),
    ) -> models.EvidenceTraceResponse:
        snapshot = current()
        results = snapshot.results
        if not evidence.has_config(results, config):
            raise HTTPException(404, errors.MESSAGES["not_found"])
        path = evidence.trace_path(
            results, results_file(), config, scenario, seed, phase, snapshot.sha256
        )
        if path is None:
            raise HTTPException(404, errors.MESSAGES["not_found"])
        try:
            return evidence.trace_view(path)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            raise HTTPException(422, errors.MESSAGES["invalid_request"]) from None

    @router.get("/evidence")
    def api_evidence(
        scenarios_offset: int = Query(
            0, ge=0, description="Zero-based index of the first scenario to return"
        ),
        scenarios_limit: int = Query(
            20, ge=1, description="Maximum number of scenarios to return"
        ),
        configs: str | None = Query(
            None,
            description=(
                "Comma-separated configuration ids, at most 6; default is the "
                "recommendation, the incumbent and the next ranked setup"
            ),
        ),
    ) -> models.EvidenceResponse:
        snapshot = current()
        results = snapshot.results
        try:
            wanted = evidence.config_ids(results, configs)
        except ValueError:
            raise HTTPException(422, errors.MESSAGES["invalid_request"]) from None
        if any(not evidence.has_config(results, config_id) for config_id in wanted):
            raise HTTPException(404, errors.MESSAGES["not_found"])
        return evidence.view(
            results,
            results_file(),
            wanted,
            scenarios_offset,
            scenarios_limit,
            snapshot.sha256,
        )

    @router.get("/config/{config_id}")
    def api_config(
        config_id: str = PathParam(description="Configuration id to show in detail")
    ) -> models.ConfigDetail:
        detail = config_view(current().results, config_id)
        if detail is None:
            raise HTTPException(404, errors.MESSAGES["not_found"])
        return detail

    @router.get("/scenario-matrix")
    def api_scenario_matrix(
        phase: Literal["race", "held_out"] = Query(
            "race", description="Run phase: race runs or held-out confirmation runs"
        ),
        offset: int = OFFSET,
        limit: int = Query(
            25, ge=1, le=100, description="Maximum number of configurations to return"
        ),
    ) -> models.ScenarioMatrixPage:
        return scenario_matrix_view(current().results, phase, offset, limit)

    @router.get("/runs")
    def api_runs(
        config_id: str = Query(..., description="Configuration id to list runs for"),
        scenario: str | None = Query(None, description="Keep only runs of this scenario"),
        offset: int = OFFSET,
        limit: int = LIMIT,
    ) -> models.RunsPage:
        results = current().results
        if not any(entry.config_id == config_id for entry in results.configurations):
            raise HTTPException(404, errors.MESSAGES["not_found"])
        records = [
            record
            for record in results.records
            if record.config_id == config_id
            and (scenario is None or record.scenario == scenario)
        ]
        return models.RunsPage(
            items=records[offset : offset + limit],
            total=len(records),
            offset=offset,
            limit=limit,
        )

    @router.get("/tradeoff")
    def api_tradeoff(
        x: str = Query("correctness", description="Metric name on the x-axis"),
        y: str = Query("monthly_cost_usd", description="Metric name on the y-axis"),
    ) -> models.TradeoffResponse:
        results = current().results
        names = metric_names(results)
        if x not in names or y not in names:
            raise HTTPException(422, errors.MESSAGES["invalid_request"])
        return tradeoff_view(results, x, y)

    @router.post("/rank", dependencies=[Depends(require_json)])
    def api_rank(demand: Demand) -> models.RankResponse:
        """Re-rank the stored runs against a what-if demand; nothing is recomputed."""
        snapshot = current()
        result = cached_rank(snapshot, checked_demand(demand))
        grouped = race_records_by_config(snapshot.results)
        facts = facts_by_config(snapshot.results)
        return models.RankResponse(
            outcome=result.outcome,
            candidate=result.candidate,
            provisional=result.provisional,
            search_provisional=snapshot.results.provisional,
            provisional_reason=(
                "changed_demand" if result.provisional else provisional_reason(snapshot.results)
            ),
            # The same row -> item function the GET leaderboard uses.
            leaderboard=[
                item_with_distribution(
                    LeaderboardRow.model_validate(row), grouped, facts.get(row["config_id"])
                )
                for row in result.rows
            ],
            runner_up=(
                None
                if result.decision.runner_up is None
                else models.RunnerUp(
                    config_id=result.decision.runner_up,
                    options=next(
                        (
                            row["options"]
                            for row in result.rows
                            if row["config_id"] == result.decision.runner_up
                        ),
                        {},
                    ),
                )
            ),
            runs_needed=result.runs_needed,
            race_again=[
                models.RaceAgain(config_id=config_id, reason=str(reason))
                for config_id, reason in result.race_again
            ],
            newly_allowed=result.newly_allowed,
            warnings=result.warnings,
        )

    @router.get("/workspace")
    def api_workspace() -> models.WorkspaceResponse:
        return workspace_view()

    @router.get("/workspace/runs")
    def api_workspace_runs(
        offset: int = OFFSET,
        limit: int = LIMIT,
    ) -> models.WorkspaceRunsPage:
        if ws_root is None:
            return models.WorkspaceRunsPage(items=[], total=0, offset=offset, limit=limit)
        active_path = store.path if (store is not None and store.has_results) else None
        return ws_mod.list_runs_page(ws_root, active_path, offset, limit)

    @router.post("/workspace/select", dependencies=[Depends(require_localhost), Depends(require_json)])
    def api_workspace_select(req: models.WorkspaceSelectRequest) -> models.WorkspaceResponse:
        if ws_root is None or store is None:
            raise errors.APIError(404, "not_found")
        scan = ws_mod.find_run_by_id(ws_root, req.run_id)
        if scan is None:
            raise errors.APIError(404, "not_found")
        if scan.results is None:
            raise errors.APIError(422, "invalid_request")
        try:
            snap = load_snapshot(scan.path)
        except (InputError, OSError):
            raise errors.APIError(422, "invalid_request") from None
        store.select(scan.path, snap)
        clear_caches()
        return workspace_view()

    @router.get("/compare")
    def api_compare(
        a: str = Query(..., min_length=1, description="Baseline run identifier"),
        b: str = Query(..., min_length=1, description="Comparison run identifier"),
    ) -> models.CompareRunsResponse:
        if ws_root is None:
            raise errors.APIError(404, "not_found")
        active_path = store.path if (store is not None and store.has_results) else None
        return ws_mod.compare_runs(ws_root, active_path, a, b)

    @router.get("/workspace/projects")
    def api_workspace_projects() -> models.WorkspaceProjectsResponse:
        if ws_root is None:
            return models.WorkspaceProjectsResponse(projects=[])
        return ws_mod.list_projects(ws_root)

    @router.get("/workspace/config")
    def api_workspace_get_config(
        project: str = Query(".", description="Workspace-relative POSIX project folder")
    ) -> models.ConfigDocumentResponse:
        if ws_root is None:
            raise errors.APIError(404, "not_found")
        return ws_mod.get_config_document(ws_root, project)

    @router.put("/workspace/config", dependencies=[Depends(require_localhost), Depends(require_json)])
    def api_workspace_put_config(req: models.ConfigSaveRequest) -> models.ConfigSaveResponse:
        if ws_root is None:
            raise errors.APIError(422, "invalid_request")
        return ws_mod.save_config(ws_root, req)

    @router.post("/workspace/validate", dependencies=[Depends(require_localhost), Depends(require_json)])
    def api_workspace_validate(req: models.ConfigValidateRequest) -> models.ConfigValidateResponse:
        if ws_root is None:
            raise errors.APIError(422, "invalid_request")
        return ws_mod.validate_config(ws_root, req)

    @router.post("/workspace/demo", dependencies=[Depends(require_localhost), Depends(require_json)])
    def api_workspace_demo(req: models.WorkspaceDemoRequest) -> models.ConfigSaveResponse:
        if ws_root is None:
            raise errors.APIError(422, "invalid_request")
        return ws_mod.create_demo_project(ws_root, req)

    @router.post("/jobs", status_code=202, dependencies=[Depends(require_localhost), Depends(require_json)])
    def api_start_job(req: models.JobStartRequest) -> models.JobStatusResponse:
        return job_manager.start_job(req)

    @router.get("/jobs/{job_id}")
    def api_get_job(
        job_id: str = PathParam(description="Evaluation job identifier")
    ) -> models.JobStatusResponse:
        return job_manager.get_job(job_id)

    @router.post("/jobs/{job_id}/confirm", dependencies=[Depends(require_localhost), Depends(require_json)])
    def api_confirm_job(
        req: models.JobConfirmRequest,
        job_id: str = PathParam(description="Evaluation job identifier"),
    ) -> models.JobStatusResponse:
        return job_manager.confirm_job(job_id, req)

    @router.post("/jobs/{job_id}/cancel", dependencies=[Depends(require_localhost), Depends(require_json)])
    def api_cancel_job(
        req: models.JobCancelRequest,
        job_id: str = PathParam(description="Evaluation job identifier"),
    ) -> models.JobStatusResponse:
        return job_manager.cancel_job(job_id, req)

    @router.get(
        "/jobs/{job_id}/events",
        responses={
            200: {
                "description": "Server-Sent Events stream of JobEvent frames",
                "content": {"text/event-stream": {"schema": {"type": "string"}}},
            }
        },
    )
    def api_job_events(
        request: Request,
        job_id: str = PathParam(description="Evaluation job identifier"),
        after: int = Query(0, ge=0, description="Return buffered events with seq greater than after"),
    ) -> StreamingResponse:
        effective_after = after
        last_id = request.headers.get("last-event-id")
        if last_id is not None:
            try:
                parsed = int(last_id.strip())
                if parsed >= 0:
                    effective_after = max(after, parsed)
            except ValueError:
                pass
        return StreamingResponse(
            job_manager.iter_sse(job_id, effective_after),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    app.include_router(router)

    # Static routes come after the router so /api/* never falls through to the app.
    def index_file() -> FileResponse:
        return FileResponse(DIST / "index.html")

    @app.get("/", responses=ERROR_RESPONSES)
    def index(
        token: str | None = Query(
            None, description="One-time token printed by fault-matrix serve"
        ),
        cookie: Annotated[str | None, Depends(COOKIE)] = None,
        bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER)] = None,
    ):
        if token is not None:
            if not security.token_matches(token, session_token):
                return HTMLResponse(OPEN_HINT, status_code=401)
            return RedirectResponse(
                "/",
                status_code=303,
                headers={
                    "set-cookie": f"fm_session={session_token}; HttpOnly; "
                    "SameSite=Strict; Path=/"
                },
            )
        if not valid(cookie, bearer):
            raise HTTPException(401, errors.MESSAGES["unauthorized"])
        return index_file()

    @app.get("/{path:path}", responses=ERROR_RESPONSES)
    def static_file(
        path: str = PathParam(description="Static file path inside the packaged app"),
        cookie: Annotated[str | None, Depends(COOKIE)] = None,
        bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER)] = None,
    ):
        if not valid(cookie, bearer):
            raise HTTPException(401, errors.MESSAGES["unauthorized"])
        name = path.removesuffix("/").lower()
        if name == "api" or name.startswith("api/") or name in {
            "docs",
            "redoc",
            "openapi.json",
        }:
            raise HTTPException(404, errors.MESSAGES["not_found"])
        target = (DIST / path).resolve()
        if target.is_relative_to(DIST.resolve()) and target.is_file():
            return FileResponse(target)
        return index_file()

    return app


def asgi_app(
    store: SnapshotStore | None,
    token: str,
    port: int,
    log: logging.Logger,
    host: str = "127.0.0.1",
    *,
    workspace_root: Path | None = None,
):
    """The full ASGI app: security middleware outermost, then the FastAPI app."""
    return security.wrap(
        build_app(store, token, host=host, workspace_root=workspace_root),
        port,
        token,
        log,
        host,
    )


__all__ = [
    "asgi_app",
    "build_app",
    "candidate_view",
    "config_view",
    "distribution_view",
    "facts_by_config",
    "flat_facts",
    "judge_view",
    "metric_value",
    "pareto_front",
    "percentiles_view",
    "provisional_reason",
    "race_records_by_config",
    "results_view",
    "row_item",
    "runner_up_view",
    "safety_view",
    "scenario_matrix_view",
    "scenario_summary",
    "search_log_items",
    "sorted_rows",
    "tradeoff_view",
]
