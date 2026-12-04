"""Fault-Matrix results schema, serialization, and persistence.

Results are persisted to `.fault-matrix/results.json` as a versioned Pydantic v2 model
with schema_version = 3. A version-1 or version-2 file is rejected by read_results with
a re-run message; every M2/M3 field keeps its name and meaning.

Note on list sorting:
write_results preserves the exact order of lists (records, leaderboard, warnings) as provided.
Sorting is the caller's responsibility (records sorted by (config_id, scenario, seed);
leaderboard sorted by rank) before creating or writing the Results instance.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from fault_matrix.schemas import InputError

SEARCH_LOG_STATUSES = (
    "survived",
    "stopped",
    "incompatible",
    "failed must",
    "lost to leader",
    "budget-cut",
    "not_run",
    "finalist",
    "fact must",
    "excluded",
    "proposed",
    "never proposed",
)


class Record(BaseModel):
    """Per-run record for Fault-Matrix."""

    model_config = ConfigDict(extra="forbid")

    config_id: str = Field(description="Configuration id this run was measured on")
    scenario: str = Field(description="Scenario id this run was measured on")
    seed: int = Field(description="Random seed of the run")
    error: str | None = Field(
        default=None, description="Run error class, or null when the run succeeded"
    )
    success: int = Field(description="1 when the run passed every check, else 0")
    violation: int = Field(description="1 when the policy check fired, else 0")
    calls: int = Field(description="Number of tool-call steps in the run")
    cost_usd: float | None = Field(
        default=None,
        description="Total run cost in USD, or null when the trace has no cost or the run errored",
    )
    latency_s: float | None = Field(
        default=None,
        description="Slowest latency of the run in seconds, or null when unknown or the run errored",
    )
    checks_fired: list[str] = Field(
        default_factory=list,
        description="Sorted names of faultgate checks that fired on that run",
    )
    judge: dict[str, dict[str, Any]] | None = Field(
        default=None,
        description="Per judged rule: verdict, votes and the judge's reason, or null when the run was not judged",
    )


RecordItem = Record


class ConfigurationEntry(BaseModel):
    """One configuration combination from the search matrix."""

    model_config = ConfigDict(extra="forbid")

    config_id: str = Field(description="Canonical configuration id")
    options: dict[str, str] = Field(description="Factor to chosen option mapping")
    facts: dict[str, dict[str, Any]] = Field(
        description="Factor to fact mapping for the chosen option"
    )
    excluded: bool = Field(
        description="Whether the configuration matches a matrix exclude entry"
    )


class MetricInfo(BaseModel):
    """Specification and defaults for a known metric."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Metric name")
    direction: Literal["higher", "lower"] = Field(
        description="Optimization direction: higher or lower"
    )
    unit: str = Field(description="Unit of measurement")
    default_tie: float = Field(description="Default tie allowance")
    default_tie_relative: bool = Field(
        description="Whether default tie allowance is relative"
    )
    kind: Literal["rate", "mean", "money", "count"] = Field(
        description="Kind of metric: rate, mean, money, or count"
    )


class MustResult(BaseModel):
    """Result of judging one metric must."""

    model_config = ConfigDict(extra="forbid")

    must: str = Field(description="Metric name this must applies to")
    status: Literal["met", "failed", "unknown"] = Field(
        description="Must verdict: met, failed, or unknown"
    )
    point: float | None = Field(
        default=None, description="Point estimate of the metric, or null when not measured"
    )
    lo: float | None = Field(
        default=None,
        description="Lower bound of the metric interval, or null when not available",
    )
    hi: float | None = Field(
        default=None,
        description="Upper bound of the metric interval, or null when not available",
    )
    runs_needed: int | None = Field(
        default=None,
        description="Extra runs needed to decide the must, or null when not computed",
    )
    note: str | None = Field(
        default=None, description="Human-readable note on the verdict, or null"
    )
    # E1 rate needs: deciding scope, its label, the bad-event limit, and the
    # exact bounds of both scopes (label, lower, upper, n, k, factor_up, factor_low).
    scope: str | None = Field(
        default=None,
        description="Scope used to decide a rate need, or null for a plain metric must",
    )
    scope_label: str | None = Field(
        default=None,
        description="Label of the deciding scope, or null for a plain metric must",
    )
    bad_limit: float | None = Field(
        default=None,
        description="Allowed bad-event rate of the deciding scope, or null when not a rate need",
    )
    bounds: dict[str, Any] | None = Field(
        default=None,
        description="Bounds of both scopes for a rate need, or null when not a rate need",
    )
    warnings: list[str] = Field(
        default_factory=list, description="Warnings raised while judging this must"
    )


class LeaderboardRow(BaseModel):
    """One row in the leaderboard of fully measured configurations."""

    model_config = ConfigDict(extra="forbid")

    config_id: str = Field(description="Configuration id of this row")
    options: dict[str, str] = Field(description="Factor to chosen option mapping")
    metrics: dict[str, float | None] = Field(
        description="Metric value by metric name, null when not measured"
    )
    # A null interval means the metric has a point estimate only (e.g. latency_p95_s).
    intervals: dict[str, list[float] | None] = Field(
        description="Bootstrap interval by metric name, null when the metric has a point estimate only"
    )
    musts: list[MustResult] = Field(
        default_factory=list, description="Judged musts for this configuration"
    )
    all_met: bool = Field(description="Whether every must was met")
    tie_group: int = Field(
        description="Tie group number, shared by configurations that are statistically tied"
    )
    rank: int = Field(description="Rank of the row, 1 is best")
    # Bootstrap standard error on the first preference (E1 selection note).
    se: dict[str, float | None] = Field(
        default_factory=dict,
        description="Bootstrap standard error of the first preference by metric name, null when not computed",
    )


class Inputs(BaseModel):
    """Inputs and provenance metadata for the search run."""

    model_config = ConfigDict(extra="forbid")

    sha256: dict[str, str] = Field(
        description="SHA-256 digest of every input file, keyed by input name"
    )
    demand: dict[str, Any] = Field(description="Demand document as written by the user")
    # Scenario weights for every scenario (race and held-out) and the split in
    # race order, so `rank` can reproduce `run` without re-deriving them.
    weights: dict[str, float] = Field(
        description="Scenario weight for every race and held-out scenario, keyed by scenario id"
    )
    race: list[str] = Field(description="Race scenario ids in race order")
    held_out: list[str] = Field(
        description="Held-out scenario ids reserved for confirmation"
    )
    seed: int = Field(description="Global random seed of the run")
    faultgate_version: str = Field(
        description="Version of faultgate used for the runs"
    )
    fault_matrix_version: str = Field(
        description="Version of fault-matrix that wrote this file"
    )
    created_utc: str = Field(
        description="Creation time in UTC ISO 8601, ending in Z"
    )

    @field_validator("demand", mode="before")
    @classmethod
    def _coerce_demand(cls, v: Any) -> Any:
        if isinstance(v, BaseModel):
            return v.model_dump(by_alias=True, exclude_none=True)
        return v


class Counts(BaseModel):
    """Summary counts across configuration planning, smoke, race, and confirm."""

    model_config = ConfigDict(extra="forbid")

    combinations: int = Field(
        description="Number of combinations in the full product of the matrix factors"
    )
    removed_by_fact_must: int | list[dict[str, Any]] = Field(
        description="Number of combinations removed by a fact must, or the list of those removals"
    )
    removed_by_exclude: int = Field(
        description="Number of combinations removed by a matrix exclude entry"
    )
    configurations: int = Field(
        description="Number of configurations left to search after removals"
    )
    incompatible_smoke: int = Field(
        description="Number of configurations rejected by the smoke check as incompatible"
    )
    race_scenarios: int = Field(description="Number of race scenarios in the search split")
    held_out_scenarios: int = Field(
        description="Number of held-out scenarios reserved for confirmation"
    )
    # Unique race runs: (config_id, scenario, seed) counted once, even when a
    # later race round re-asks a scenario that is already cached.
    runs_race: int = Field(
        description="Number of unique race runs, counted once per configuration, scenario and seed"
    )
    runs_confirm: int = Field(
        description="Number of confirmation runs on held-out scenarios"
    )
    runs_started: int = Field(
        description="Number of runs started, including runs served from the cache"
    )
    runs_cached: int = Field(
        description="Number of runs served from the run cache instead of executed"
    )


class Recommendation(BaseModel):
    """Final recommendation outcome."""

    model_config = ConfigDict(extra="forbid")

    config_id: str | None = Field(
        default=None, description="Recommended configuration id, or null when nothing is recommended"
    )
    options: dict[str, str] | None = Field(
        default=None,
        description="Factor to chosen option mapping of the recommendation, or null",
    )
    keep_incumbent: bool = Field(
        default=False, description="Whether the incumbent should be kept"
    )
    message: str = Field(default="", description="One-line explanation of the outcome")


class ConfirmationResult(BaseModel):
    """Held-out confirmation result from faultgate compare."""

    model_config = ConfigDict(extra="forbid")

    verdict: Literal["SHIP", "REVIEW", "BLOCK", "SKIPPED"] = Field(
        description="Held-out verdict: SHIP, REVIEW, BLOCK, or SKIPPED"
    )
    baseline: str | None = Field(
        default=None,
        description="Baseline configuration id the confirmation compared against, or null",
    )
    candidate: str | None = Field(
        default=None,
        description="Candidate configuration id the confirmation compared, or null",
    )
    message: str = Field(default="", description="One-line confirmation message")
    compare: dict[str, Any] | None = Field(
        default=None,
        description="Raw faultgate compare document, or null when confirmation was skipped",
    )

    @model_validator(mode="before")
    @classmethod
    def _from_dataclass(cls, data: Any) -> Any:
        if hasattr(data, "__dataclass_fields__"):
            return {
                "verdict": getattr(data, "verdict", None),
                "baseline": getattr(data, "baseline", None),
                "candidate": getattr(data, "candidate", None),
                "message": getattr(data, "message", ""),
                "compare": getattr(data, "compare", None),
            }
        return data


class FactorOptionEffect(BaseModel):
    """Indicative effect for one factor: mean per option and option range."""

    model_config = ConfigDict(extra="forbid")

    by_option: dict[str, float] = Field(
        description="Mean metric value for every option of the factor"
    )
    range: float = Field(
        description="Difference between the best and worst option mean"
    )


class SearcherInfo(BaseModel):
    """Which searcher produced the results, and why."""

    model_config = ConfigDict(extra="forbid")

    name: Literal["racing", "smac", "random"] = Field(
        description="Searcher that produced the results: racing, smac, or random"
    )
    version: str | None = Field(
        default=None, description="Searcher version, or null when not reported"
    )
    seed: int = Field(description="Random seed used by the searcher")
    reason: str | None = Field(
        default=None, description="Why this searcher was selected, or null"
    )
    stop_reason: str | None = Field(
        default=None, description="Why the searcher stopped, or null"
    )
    seconds_per_trial: float | None = Field(
        default=None,
        description="Seconds spent per trial, or null when not measured",
    )


class FactorLeftOut(BaseModel):
    """A configuration left out of the option means because it failed a must."""

    model_config = ConfigDict(extra="forbid")

    config_id: str = Field(description="Configuration left out of the option means")
    must: str = Field(description="The must the configuration failed")


class FactorEffects(BaseModel):
    """Indicative factor effects calculated from round 1."""

    model_config = ConfigDict(extra="forbid")

    factors: dict[str, FactorOptionEffect] = Field(
        default_factory=dict, description="Indicative effect by factor name"
    )
    metric: str = Field(description="Metric the effects were calculated for")
    note: str = Field(
        default="indicative",
        description="Always indicative: the effects come from round 1 only",
    )
    left_out: list[FactorLeftOut] | None = Field(
        default=None,
        description=(
            "Configurations left out of the option means because they failed a must, "
            "or null when none were left out"
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if "factors" in data:
            return data
        if "factor" in data and isinstance(data["factor"], dict):
            data["factors"] = data.pop("factor")
            return data
        factors: dict[str, Any] = {}
        remaining: dict[str, Any] = {}
        for k, v in data.items():
            if k in ("metric", "note"):
                remaining[k] = v
            elif isinstance(v, dict) and ("by_option" in v or "range" in v):
                factors[k] = v
            else:
                remaining[k] = v
        if factors:
            remaining["factors"] = factors
            return remaining
        return data


def left_out_note(entries: Any) -> str | None:
    """The one line naming the configurations left out for a failed must (CLI and dashboard)."""
    if not entries:
        return None
    musts: list[str] = []
    for entry in entries:
        must = entry.get("must") if isinstance(entry, dict) else getattr(entry, "must", None)
        if must and must not in musts:
            musts.append(must)
    if not musts:
        return None
    count = len(entries)
    noun = "configuration" if count == 1 else "configurations"
    return f"left out: {count} {noun} dropped for failing a must (e.g. {musts[0]})"


class Results(BaseModel):
    """Fault-Matrix results document (.fault-matrix/results.json)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[3] = Field(
        default=3, description="Results schema version, currently 3"
    )
    inputs: Inputs = Field(description="Inputs and provenance metadata of the run")
    counts: Counts = Field(
        description="Summary counts of planning, smoke, race, and confirm"
    )
    outcome: Literal["RECOMMEND", "UNDECIDED", "NONE", "PROVISIONAL"] = Field(
        description="Decision outcome: RECOMMEND, UNDECIDED, NONE, or PROVISIONAL"
    )
    recommendation: Recommendation = Field(description="Final recommendation")
    runner_up: str | None = Field(
        default=None,
        description="Second configuration in the all-musts-met order, or null when there is none",
    )
    confirmation: ConfirmationResult | None = Field(
        default=None,
        description="Held-out confirmation result, or null when the run was not confirmed",
    )
    leaderboard: list[LeaderboardRow] = Field(
        default_factory=list,
        description="Fully measured configurations sorted by rank",
    )
    incumbent: LeaderboardRow | None = Field(
        default=None,
        description="Leaderboard row of the incumbent, or null when it was not measured",
    )
    factor_effects: FactorEffects | dict[str, Any] | None = Field(
        default=None,
        description="Indicative factor effects, or null when not computed",
    )
    search_log: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="Per configuration search status, keyed by config_id",
    )
    racing_rounds: list[dict[str, Any]] | None = Field(
        default=None,
        description="Racing survivors after each round, or null for a file written before this field or by a searcher that does not race",
    )
    records: list[Record] = Field(
        default_factory=list,
        description="Per-run records sorted by config_id, scenario, and seed",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Human-readable warnings collected during the run",
    )
    provisional: bool = Field(
        default=False, description="Whether the outcome is provisional"
    )
    searcher: SearcherInfo | None = Field(
        default=None,
        description="Searcher that produced the results, or null when not recorded",
    )
    # E1 requirement 7: the recommended configuration's held-out confirmation runs
    # (headline) with both scopes' bounds, the size still needed per rate need, the
    # variance/pairing diagnostics, and the winner's-curse selection note.
    headline: dict[str, Any] | None = Field(
        default=None,
        description="Held-out headline of the recommended configuration, or null when not confirmed",
    )
    headline_note: str | None = Field(
        default=None, description="One-line note explaining the headline, or null"
    )
    holdout_needs: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Rate needs and the held-out runs still needed, empty when none",
    )
    diagnostics: dict[str, Any] | None = Field(
        default=None,
        description="Variance and pairing diagnostics, or null when not computed",
    )
    selection_note: dict[str, Any] | None = Field(
        default=None,
        description="Winner's-curse selection note, or null when not computed",
    )
    configurations: list[ConfigurationEntry] = Field(
        default_factory=list,
        description="Every combination of the matrix sorted by config_id",
    )
    metrics: list[MetricInfo] = Field(
        default_factory=list,
        description="Known metrics metadata in KNOWN_METRICS order",
    )
    judge: dict[str, Any] | None = Field(
        default=None,
        description="The judge that graded this run (identity, counts, calibration, SHIP cap), or null when no judge was configured",
    )


def judge_block(
    judge: Any,
    *,
    answers: int,
    splits: int,
    cannot: int,
    errors: int,
    calibration: dict[str, Any] | None = None,
    cost_usd: float | None = None,
    vendor_warnings: Any = (),
    rules: dict[str, dict[str, int]] | None = None,
) -> dict[str, Any]:
    """The optional ``judge`` block of results.json (plan 7.4/7.5), written only when a judge ran.

    ``answers`` is the number of judged answers (one per run and judged rule), ``splits`` the
    non-unanimous ones, ``cannot`` the CANNOT_JUDGE verdicts and ``errors`` the withheld votes.
    ``rules`` maps a rule id to its counted ``judged`` (PASS + FAIL) and ``passed`` answers; the
    pass rate is computed here, never in the dashboard. The block carries the gate's reason for
    capping SHIP so the file says why the outcome is at most REVIEW, and rule m's honest-limit line.
    Every key is additive: a reader that does not know the block ignores it.
    """
    from fault_matrix.judge import judge_block as engine_block, ship_gate

    block = engine_block(
        judge,
        answers=answers,
        splits=splits,
        cannot=cannot,
        errors=errors,
        calibration=calibration,
        cost_usd=cost_usd,
        vendor_warnings=vendor_warnings,
    )
    gate = ship_gate(calibration)
    block.update(
        answers=answers,
        splits=splits,
        cannot=cannot,
        errors=errors,
        allow_ship=gate["allow_ship"],
        ship_cap_reason="" if gate["allow_ship"] else gate["reason"],
        rules={
            rule_id: {
                "judged": counted["judged"],
                "passed": counted["passed"],
                "pass_rate": (
                    round(counted["passed"] / counted["judged"], 4) if counted["judged"] else None
                ),
            }
            for rule_id, counted in (rules or {}).items()
        },
    )
    return block


def _round_floats(obj: Any) -> Any:
    """Recursively round floats to 6 decimal places."""
    if isinstance(obj, float):
        return round(obj, 6)
    if isinstance(obj, dict):
        return {k: _round_floats(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_round_floats(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(_round_floats(v) for v in obj)
    return obj


def write_results(path: Path | str, results: Results | dict[str, Any]) -> bytes:
    """Write results to results.json atomically with rounded floats; return the bytes written.

    Creates parent directories if necessary.
    Floats are rounded to 6 decimal places.
    JSON is formatted with indent=2, sort_keys=True, ensure_ascii=False, UTF-8.
    Written via a temporary file and os.replace.

    Lists keep the order they were given; sorting (e.g. records by
    (config_id, scenario, seed); leaderboard by rank) is the caller's job.
    """
    path = Path(path)
    if isinstance(results, BaseModel):
        data = results.model_dump()
    elif isinstance(results, dict):
        validated = Results.model_validate(results)
        data = validated.model_dump()
    else:
        raise TypeError(
            f"results must be a Results model or dict, got {type(results).__name__}"
        )

    # Matrix facts must stay exact: fact musts are re-applied to the stored facts.
    configurations = data.pop("configurations", None)
    # The judge block is written only when a judge ran (plan 7.4), so a judge-free
    # run keeps the bytes it wrote before the field existed.
    if data.get("judge") is None:
        data.pop("judge", None)
    # Same rule for each run's per-rule judge map: no judge, no key, byte-identical files.
    for record in data.get("records") or []:
        if record.get("judge") is None:
            record.pop("judge", None)
    # And for factor effects' left-out list: no failed-must drop, no key (FIX4).
    effects = data.get("factor_effects")
    if isinstance(effects, dict) and not effects.get("left_out"):
        effects.pop("left_out", None)
    data = _round_floats(data)
    if configurations is not None:
        data["configurations"] = configurations
    payload = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    try:
        tmp.write_bytes(payload)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return payload


def parse_results(data: bytes, name: str) -> Results:
    """Validate JSON bytes into a Results model.

    Raises InputError (single line naming the file or source) on invalid JSON,
    duplicate keys, or schema mismatch.
    """
    try:
        text = data.decode("utf-8-sig")
    except Exception as e:
        msg = str(e).replace("\r", " ").replace("\n", " ")
        raise InputError(f"{name}: cannot read file: {msg}")

    def _detect_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        res: dict[str, Any] = {}
        for k, v in pairs:
            if k in res:
                raise InputError(f"{name}: duplicate key {k!r} in JSON object")
            res[k] = v
        return res

    try:
        raw = json.loads(text, object_pairs_hook=_detect_duplicate_keys)
    except json.JSONDecodeError as e:
        msg = str(e).replace("\r", " ").replace("\n", " ")
        raise InputError(f"{name}: invalid JSON: {msg}")

    if not isinstance(raw, dict):
        raise InputError(f"{name}: top-level JSON must be an object")

    # Schema 1 and 2 are from older tool versions: say so before model validation
    # would report a bare "schema_version: Input should be 3". bool is an int
    # subclass, so True/False must fall through to validation.
    version = raw.get("schema_version")
    if isinstance(version, int) and not isinstance(version, bool) and version in (1, 2):
        raise InputError(
            "results.json is from an older version: run fault-matrix run again "
            "(cached runs are reused)"
        )

    try:
        return Results.model_validate(raw)
    except ValidationError as e:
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
        raise InputError(f"{name}: {loc_prefix}{msg}")


def read_results(path: Path | str) -> Results:
    """Read results.json and validate into a Results model.

    Raises InputError (single line naming the file) on invalid JSON
    or schema mismatch.
    """
    path = Path(path)
    if not path.exists():
        raise InputError(f"{path.name}: file does not exist")
    if path.is_dir():
        raise InputError(f"{path.name}: path is a directory, not a file")

    try:
        data = path.read_bytes()
    except Exception as e:
        msg = str(e).replace("\r", " ").replace("\n", " ")
        raise InputError(f"{path.name}: cannot read file: {msg}")

    return parse_results(data, path.name)


__all__ = [
    "ConfirmationResult",
    "ConfigurationEntry",
    "Counts",
    "FactorEffects",
    "FactorOptionEffect",
    "InputError",
    "Inputs",
    "LeaderboardRow",
    "MetricInfo",
    "MustResult",
    "Recommendation",
    "Record",
    "RecordItem",
    "Results",
    "SEARCH_LOG_STATUSES",
    "SearcherInfo",
    "judge_block",
    "parse_results",
    "read_results",
    "write_results",
]
