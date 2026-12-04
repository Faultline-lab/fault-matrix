"""Fault-Matrix M4a API Pydantic models.

Request and response models for the read-only dashboard server endpoints:
/api/status, /api/results, /api/leaderboard, /api/search-log, /api/config/{id},
/api/runs, /api/tradeoff, /api/rank, and standardized error responses.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from fault_matrix.demand import Demand, FactMust, KnownMetric, MetricMust, Money, Prefer
from fault_matrix.results import (
    SEARCH_LOG_STATUSES,
    Counts,
    Inputs,
    MetricInfo,
    MustResult,
    Recommendation,
    Record,
    SearcherInfo,
)

# Response schemas: a field the server always sends is in `required`, so a client
# generates `x: T | null` and never `x?: T`. from_attributes lets the response
# views below wrap the stored results.py models without a copy.
RESPONSE_CONFIG = ConfigDict(
    extra="forbid",
    from_attributes=True,
    json_schema_serialization_defaults_required=True,
)


def _facts_optional(schema: dict[str, Any], model: type[BaseModel]) -> None:
    """Keep `facts` optional in the schema: it is configuration data, not a measurement.

    RESPONSE_CONFIG marks every defaulted field required (a response always sends
    it); `facts` is the one field a client may leave out, so it leaves `required`.
    """
    required = schema.get("required")
    if isinstance(required, list) and "facts" in required:
        required.remove("facts")


# A fact's declared value keeps its JSON type end to end (D4): true stays true,
# 4 stays 4, never "true"/"4", and a catalogue price map stays a map. Any is the
# JSON value (string, number, boolean, null, list, object); 3.11 cannot alias a
# recursive JSON union, and the values only ever come from the stored file.
FactValue = Any


class RecordView(Record):
    """Per-run record as a response: every field is always present."""

    model_config = RESPONSE_CONFIG


class MustResultView(MustResult):
    """Judged must as a response: every field is always present."""

    model_config = RESPONSE_CONFIG


class RecommendationView(Recommendation):
    """Search recommendation as a response: every field is always present."""

    model_config = RESPONSE_CONFIG


class SearcherInfoView(SearcherInfo):
    """Search provenance as a response: every field is always present."""

    model_config = RESPONSE_CONFIG


# ---------------------------------------------------------------------------
# Error models
# ---------------------------------------------------------------------------

ErrorCode = Literal[
    "bad_host",
    "bad_path",
    "bad_origin",
    "unauthorized",
    "write_requires_localhost",
    "not_found",
    "already_exists",
    "job_already_running",
    "invalid_job_state",
    "too_large",
    "unsupported_media_type",
    "invalid_request",
    "internal",
]


class FieldError(BaseModel):
    """One body field a 422 rejected, named without echoing user input."""

    model_config = RESPONSE_CONFIG

    path: str = Field(description="Dotted schema path of the field, empty for the whole body")
    message: str = Field(description="Fixed short error message without echoing user input")


class ErrorDetail(BaseModel):
    """Structured error information with code and human-readable message."""

    # The one response property the server sends only sometimes: `fields` names
    # the fields of a rejected POST /api/rank body and is absent on every other 422.
    model_config = ConfigDict(extra="forbid")

    code: ErrorCode = Field(description="Standardized error code classification")
    message: str = Field(description="Fixed short error message without echoing user input")
    fields: list[FieldError] | None = Field(
        default=None,
        description="Rejected body fields of a POST /api/rank 422, absent on other errors",
    )


class ErrorBody(BaseModel):
    """Error response envelope returned by all HTTP error responses."""

    model_config = RESPONSE_CONFIG

    error: ErrorDetail = Field(description="Error details payload")


# ---------------------------------------------------------------------------
# Status model
# ---------------------------------------------------------------------------

ProvisionalReason = Literal["budget_stop", "changed_demand"]


class StatusResponse(BaseModel):
    """System and results file status information."""

    model_config = RESPONSE_CONFIG

    fault_matrix_version: str = Field(description="Installed Fault-Matrix package version")
    schema_version: int = Field(description="Schema version of the loaded results file")
    sha256: str = Field(description="SHA-256 digest of the loaded results.json file")
    modified_utc: str = Field(
        description="Last modified timestamp in UTC ISO 8601 format ending in Z"
    )
    provisional: bool = Field(description="Whether the loaded search results are provisional")
    provisional_reason: ProvisionalReason | None = Field(
        default=None,
        description="Why the loaded results are provisional, or null when they are confident",
    )
    searcher: SearcherInfoView | None = Field(
        default=None,
        description="Search algorithm provenance and stop reason if available",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Warnings accumulated during search execution",
    )
    reload_warning: str | None = Field(
        default=None,
        description="Warning message if an automatic reload of results.json failed",
    )


# ---------------------------------------------------------------------------
# Metric Value & Leaderboard models
# ---------------------------------------------------------------------------


class MetricValue(BaseModel):
    """Metric point estimate and confidence interval with scope metadata."""

    model_config = RESPONSE_CONFIG

    value: float | None = Field(
        default=None,
        description="Point estimate of the metric or None if unmeasured",
    )
    interval: list[float] | None = Field(
        default=None,
        description="Two-element confidence interval or rate bound [lower, upper] or None",
    )
    interval_kind: Literal["rate_bound", "estimate"] | None = Field(
        default=None,
        description="Kind of interval: rate_bound or estimate",
    )
    scope: str | None = Field(
        default=None,
        description="Evaluation scope identifier: scenario_set or population",
    )
    scope_label: str | None = Field(
        default=None,
        description="Human-readable label describing what the interval is a claim about",
    )

    @field_validator("interval")
    @classmethod
    def _validate_interval(cls, v: list[float] | None) -> list[float] | None:
        if v is not None and len(v) != 2:
            raise ValueError("interval must contain exactly 2 items: [lower, upper]")
        return v


class Percentiles(BaseModel):
    """Percentiles of one measurement over the runs a view is built from."""

    model_config = RESPONSE_CONFIG

    n: int = Field(description="Number of runs used")
    min: float = Field(description="Smallest value")
    p50: float = Field(description="Median, the 50th percentile")
    p90: float = Field(description="90th percentile")
    p95: float = Field(description="95th percentile")
    p99: float = Field(description="99th percentile")
    max: float = Field(description="Largest value")


class Distribution(BaseModel):
    """Latency and cost percentiles of the runs one view is built from."""

    model_config = RESPONSE_CONFIG

    latency_s: Percentiles | None = Field(
        description="Latency percentiles in seconds, or null when there are no usable values"
    )
    cost_usd: Percentiles | None = Field(
        description="Cost percentiles in USD per run, or null when there are no usable values"
    )


class LeaderboardItem(BaseModel):
    """Leaderboard entry for a fully measured configuration."""

    # `facts` is the one optional field here: a client must not require it.
    model_config = ConfigDict(**RESPONSE_CONFIG, json_schema_extra=_facts_optional)

    config_id: str = Field(description="Unique configuration identifier")
    options: dict[str, str] = Field(
        description="Factor to chosen option mapping for this configuration"
    )
    rank: int = Field(description="1-based rank assigned by the decision layer")
    tie_group: int = Field(description="Tie group number, starting at 1")
    all_met: bool = Field(description="Whether all metric and fact must constraints are met")
    metrics: dict[str, MetricValue] = Field(
        description="Metric values and intervals keyed by metric name"
    )
    facts: dict[str, list[FactValue]] = Field(
        default_factory=dict,
        description="Every declared value of every fact, keyed by fact name, each value keeping its JSON type (a fact two factors declare keeps both values)",
    )
    musts: list[MustResultView] = Field(
        default_factory=list,
        description="Evaluation results for all defined must constraints",
    )
    distribution: Distribution = Field(
        default_factory=lambda: Distribution(latency_s=None, cost_usd=None),
        description="Latency and cost percentiles of this configuration's race runs (search estimate (optimistic))",
    )


class LeaderboardPage(BaseModel):
    """Paginated list of fully measured leaderboard configurations."""

    model_config = RESPONSE_CONFIG

    items: list[LeaderboardItem] = Field(
        description="Leaderboard items for the current page"
    )
    total: int = Field(description="Total count of fully measured configurations")
    offset: int = Field(description="Zero-based item offset of the current page")
    limit: int = Field(description="Maximum number of items returned per page")


# ---------------------------------------------------------------------------
# Search Log models
# ---------------------------------------------------------------------------

SearchLogStatus = Literal[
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
]


class SearchLogItem(BaseModel):
    """Lifecycle or elimination log entry for one configuration."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Unique configuration identifier")
    options: dict[str, str] | None = Field(
        default=None,
        description="Factor to chosen option mapping if known",
    )
    status: SearchLogStatus = Field(description="Search lifecycle or elimination status")
    reason: str = Field(description="Reason describing why the status was assigned")
    round: int | None = Field(
        default=None,
        description="Race round in which the configuration was evaluated or dropped",
    )
    trials: int | None = Field(
        default=None,
        description="SMAC trials executed for this configuration if applicable",
    )


class SearchLogPage(BaseModel):
    """Paginated list of search log entries."""

    model_config = RESPONSE_CONFIG

    items: list[SearchLogItem] = Field(description="Search log items for the current page")
    total: int = Field(description="Total count of logged configurations")
    offset: int = Field(description="Zero-based item offset of the current page")
    limit: int = Field(description="Maximum number of items returned per page")


# ---------------------------------------------------------------------------
# Runs model
# ---------------------------------------------------------------------------


class RunsPage(BaseModel):
    """Paginated list of per-run records."""

    model_config = RESPONSE_CONFIG

    items: list[RecordView] = Field(
        description="Per-run execution records for the current page"
    )
    total: int = Field(description="Total count of matching run records")
    offset: int = Field(description="Zero-based item offset of the current page")
    limit: int = Field(description="Maximum number of items returned per page")


# ---------------------------------------------------------------------------
# Configuration Detail models
# ---------------------------------------------------------------------------


class RunCounts(BaseModel):
    """Aggregated run counts for one configuration."""

    model_config = RESPONSE_CONFIG

    total: int = Field(description="Total number of runs executed for this configuration")
    errors: int = Field(description="Number of runs that terminated in runner errors")
    by_seed: dict[str, int] = Field(
        default_factory=dict,
        description="Run counts broken down by random seed string",
    )


class FiveNumber(BaseModel):
    """Five-number latency summary of one scenario's runs."""

    model_config = RESPONSE_CONFIG

    min: float = Field(description="Smallest latency in seconds")
    q1: float = Field(description="First quartile, the 25th percentile")
    median: float = Field(description="Median, the 50th percentile")
    q3: float = Field(description="Third quartile, the 75th percentile")
    max: float = Field(description="Largest latency in seconds")


class ScenarioSummary(BaseModel):
    """Run counts and latency box-plot summary for one scenario."""

    model_config = RESPONSE_CONFIG

    scenario: str = Field(description="Scenario identifier")
    runs: int = Field(description="Number of runs on this scenario")
    successes: int = Field(description="Number of runs that passed every check")
    violations: int = Field(description="Number of runs with a policy violation")
    errors: int = Field(description="Number of runs that ended in a runner error")
    latency_s: FiveNumber | None = Field(
        description="Latency five-number summary in seconds, or null when there are no usable values"
    )
    outliers: list[float] = Field(
        default_factory=list,
        description="Latency values outside 1.5 times the interquartile range, at most 20",
    )
    outliers_truncated: bool = Field(
        default=False,
        description="Whether more than 20 values lay outside the Tukey fences",
    )


class ConfigDetail(BaseModel):
    """Comprehensive detail view for one configuration."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Unique configuration identifier")
    options: dict[str, str] = Field(description="Factor to chosen option mapping")
    facts: dict[str, dict[str, Any]] = Field(
        description="Factor to fact mapping for the chosen options"
    )
    excluded: bool = Field(
        description="Whether this configuration was excluded by matrix rules"
    )
    leaderboard: LeaderboardItem | None = Field(
        default=None,
        description="Leaderboard entry if this configuration was fully measured",
    )
    search_log: SearchLogItem | None = Field(
        default=None,
        description="Search log entry recording lifecycle or elimination reason",
    )
    runs: RunCounts = Field(
        description="Aggregated run counts including total, errors, and seed breakdown"
    )
    failed_scenarios: list[str] = Field(
        default_factory=list,
        description="Unique scenario names that had runner errors or failed checks",
    )
    checks_fired: dict[str, int] = Field(
        default_factory=dict,
        description="Aggregated count of fired faultgate checks by check name",
    )
    distribution: Distribution = Field(
        default_factory=lambda: Distribution(latency_s=None, cost_usd=None),
        description="Latency and cost percentiles of this configuration's race runs (search estimate (optimistic))",
    )
    scenario_summary: list[ScenarioSummary] = Field(
        default_factory=list,
        description="Per-scenario run counts and latency box-plot summary over race runs, in stored race scenario order",
    )
    held_out_scenario_summary: list[ScenarioSummary] | None = Field(
        default=None,
        description="The same per-scenario summary over held-out confirmation runs (held-out), or null when this configuration has none",
    )


# ---------------------------------------------------------------------------
# Scenario outcome matrix models
# ---------------------------------------------------------------------------


class ScenarioMatrixCell(BaseModel):
    """Outcome counts of one configuration on one scenario."""

    model_config = RESPONSE_CONFIG

    runs: int = Field(description="Number of runs on this scenario")
    successes: int = Field(description="Number of runs that passed every check")
    violations: int = Field(description="Number of runs with a policy violation")
    errors: int = Field(description="Number of runs that ended in a runner error")
    success_rate: float | None = Field(
        description=(
            "Successes divided by the runs on this scenario that ended without a "
            "runner error (errors are counted in errors and left out of the "
            "denominator, as metrics.py does for correctness), or null when no run "
            "was error-free. Unlike correctness, this is a plain per-scenario share, "
            "not a weighted mean across scenarios"
        )
    )


class ScenarioMatrixRow(BaseModel):
    """One configuration's outcome cells across every scenario of a phase."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Unique configuration identifier")
    options: dict[str, str] = Field(description="Factor to chosen option mapping")
    cells: dict[str, ScenarioMatrixCell] = Field(
        description="Outcome cells keyed by scenario id, in the stored scenario order"
    )


class ScenarioMatrixPage(BaseModel):
    """Paginated scenario-by-configuration outcome matrix."""

    model_config = RESPONSE_CONFIG

    scenarios: list[str] = Field(description="Scenario ids in the order the results file stores them")
    items: list[ScenarioMatrixRow] = Field(
        description="Configurations of the current page in leaderboard default order"
    )
    total: int = Field(description="Total count of configurations in this phase")
    offset: int = Field(description="Zero-based configuration offset of the current page")
    limit: int = Field(description="Maximum number of configurations returned per page")


# ---------------------------------------------------------------------------
# Tradeoff models
# ---------------------------------------------------------------------------


class TradeoffItem(BaseModel):
    """One configuration plotted in a two-metric trade-off space."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Unique configuration identifier")
    options: dict[str, str] = Field(description="Factor to chosen option mapping")
    x: MetricValue = Field(description="Metric value and interval on the x-axis")
    y: MetricValue = Field(description="Metric value and interval on the y-axis")
    is_incumbent: bool = Field(description="Whether this configuration is the incumbent stack")
    is_recommended: bool = Field(
        description="Whether this configuration is recommended by the search"
    )
    all_met: bool = Field(description="Whether all must constraints are satisfied")
    pareto: bool = Field(
        description="Whether this configuration lies on the computed Pareto frontier"
    )


class TradeoffResponse(BaseModel):
    """Trade-off response containing all fully measured configurations."""

    model_config = RESPONSE_CONFIG

    items: list[TradeoffItem] = Field(
        description="Trade-off items for all fully measured configurations"
    )
    total: int = Field(description="Total count of configurations in the trade-off space")


# ---------------------------------------------------------------------------
# Confirmation, Headline, HoldoutNeed, SelectionNote, Diagnostics, FactorEffects
# ---------------------------------------------------------------------------


class RunnerUp(BaseModel):
    """Second configuration in the all-musts-met order."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Unique configuration identifier")
    options: dict[str, str] = Field(description="Factor to chosen option mapping")


class LeadingStack(BaseModel):
    """A configuration named by the results, for a labelled header row."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Unique configuration identifier")
    options: dict[str, str] = Field(description="Factor to chosen option mapping")


class ConfirmationView(BaseModel):
    """Held-out confirmation result view."""

    model_config = RESPONSE_CONFIG

    verdict: Literal["SHIP", "REVIEW", "BLOCK", "SKIPPED"] = Field(
        description="Held-out confirmation verdict"
    )
    baseline: str | None = Field(
        default=None,
        description="Baseline configuration identifier used for comparison",
    )
    candidate: RunnerUp | None = Field(
        default=None,
        description="Candidate configuration the comparison was about, or null",
    )
    message: str = Field(
        default="",
        description="Summary message describing confirmation outcome",
    )
    compare: dict[str, Any] | None = Field(
        default=None,
        description="Detailed comparison data from faultgate",
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_input(cls, data: Any) -> Any:
        if hasattr(data, "model_dump"):
            return data.model_dump()
        if hasattr(data, "__dataclass_fields__"):
            return {
                "verdict": getattr(data, "verdict", None),
                "baseline": getattr(data, "baseline", None),
                "message": getattr(data, "message", ""),
                "compare": getattr(data, "compare", None),
            }
        return data


class ScopeBound(BaseModel):
    """Exact bound calculated for one evaluation scope."""

    model_config = RESPONSE_CONFIG

    label: str = Field(description="Scope description label")
    lower: float = Field(description="Lower confidence or concentration bound")
    upper: float = Field(description="Upper confidence or concentration bound")
    n: int = Field(description="Sample size count")
    k: float | None = Field(default=None, description="Observed bad events count")
    factor_up: float = Field(description="Multiplier applied to upper bound")
    factor_low: float = Field(description="Multiplier applied to lower bound")


class SafetyView(BaseModel):
    """Violation bound of one configuration, with the bounds of both E1 scopes."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Configuration the bound is about")
    basis: Literal["held_out", "race"] = Field(
        description="Runs the bound is computed on: held-out or race runs"
    )
    violations: int = Field(description="Runs with a policy violation")
    runs: int = Field(description="Non-error runs the bound counts")
    scenarios: int = Field(description="Scenarios those runs cover")
    confidence: float = Field(description="Confidence level of both bounds")
    scenario_set: ScopeBound = Field(description="Bound over the scenario set")
    population: ScopeBound = Field(description="Bound over tasks like these")
    deciding_scope: Literal["scenario_set", "population"] = Field(
        description="Scope the violation rate need decides on"
    )


class RateNeedEntry(BaseModel):
    """Rate need bounds and status for one metric on held-out runs."""

    model_config = RESPONSE_CONFIG

    limit: float = Field(description="Bad-event rate threshold limit")
    alpha: float = Field(description="Significance level alpha")
    deciding_scope: str = Field(description="Deciding scope name: scenario_set or population")
    scope_label: str | None = Field(
        default=None,
        description="Human-readable label of deciding scope",
    )
    status: Literal["met", "failed", "unknown"] = Field(
        description="Must evaluation status under deciding scope"
    )
    scenario_set: ScopeBound = Field(description="Bound evaluated over scenario set")
    population: ScopeBound = Field(description="Bound evaluated over task population")


class Headline(BaseModel):
    """Held-out confirmation headline summary for the recommended configuration."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Recommended configuration identifier")
    label: str = Field(description="Headline label describing confirmation context")
    scenarios: int = Field(description="Number of unique held-out scenarios evaluated")
    runs: int = Field(description="Total number of held-out confirmation runs")
    metrics: dict[str, float | None] = Field(
        description="Point estimates of metrics on held-out runs"
    )
    rate_needs: dict[str, RateNeedEntry] = Field(
        default_factory=dict,
        description="Rate need bounds and status per metric",
    )
    distribution: Distribution = Field(
        default_factory=lambda: Distribution(latency_s=None, cost_usd=None),
        description="Latency and cost percentiles of the held-out confirmation runs (held-out)",
    )


class HoldoutNeed(BaseModel):
    """Held-out sample size and bound details for one rate need."""

    model_config = RESPONSE_CONFIG

    metric: str = Field(description="Rate need metric name")
    limit: float = Field(description="Bad-event rate threshold limit")
    alpha: float = Field(description="Significance level alpha")
    scope: str = Field(description="Deciding scope name: scenario_set or population")
    scope_label: str | None = Field(
        default=None,
        description="Human-readable label of deciding scope",
    )
    status: Literal["met", "failed", "unknown"] = Field(
        description="Must evaluation status on held-out runs"
    )
    lower: float = Field(description="Lower bound on bad-event rate")
    upper: float = Field(description="Upper bound on bad-event rate")
    needed: int | None = Field(
        default=None,
        description="Estimated sample size still needed to reach verdict",
    )
    unit: str = Field(description="Sample size unit: scenarios or runs")
    note: str | None = Field(
        default=None,
        description="Explanation note when sample size cannot be calculated",
    )


class SelectionNote(BaseModel):
    """Winner's curse optimism adjustment note."""

    model_config = RESPONSE_CONFIG

    optimism: float = Field(description="Expected optimism adjustment on first preference")
    z_K: float = Field(description="Normal distribution quantile for K configurations")
    K: int = Field(description="Number of evaluated configurations considered")
    label: str = Field(default="indicative", description="Label marking adjustment as indicative")


class VarianceSplit(BaseModel):
    """Correctness variance split across scenarios and seeds."""

    model_config = RESPONSE_CONFIG

    sigma_w2: float | None = Field(
        default=None,
        description="Mean of within-scenario sample variances",
    )
    tau2: float | None = Field(
        default=None,
        description="Sample variance between scenario means",
    )
    icc: float | None = Field(
        default=None,
        description="Intraclass correlation coefficient",
    )
    design_effect: float | None = Field(
        default=None,
        description="Design effect 1 + (M - 1) * icc",
    )
    scenarios: int = Field(description="Number of usable scenarios")
    seeds: int = Field(description="Common minimum number of seeds per scenario")


class DiagnosticsPartition(BaseModel):
    """Partitioned variance diagnostics for race and held-out scenarios."""

    model_config = RESPONSE_CONFIG

    race: VarianceSplit | None = Field(
        default=None,
        description="Variance split across race scenarios",
    )
    held_out: VarianceSplit | None = Field(
        default=None,
        description="Variance split across held-out scenarios",
    )


class PairingDiagnostics(BaseModel):
    """Pairing analysis between candidate and incumbent on shared scenarios."""

    model_config = RESPONSE_CONFIG

    s1_2: float | None = Field(
        default=None,
        description="Sample variance of candidate scenario means",
    )
    s2_2: float | None = Field(
        default=None,
        description="Sample variance of incumbent scenario means",
    )
    rho: float | None = Field(
        default=None,
        description="Correlation between candidate and incumbent scenario means",
    )
    variance_ratio: float | None = Field(
        default=None,
        description="Ratio of paired variance to independent variance",
    )
    removed_pct: float | None = Field(
        default=None,
        description="Percentage of variance removed by scenario pairing",
    )


class Diagnostics(BaseModel):
    """Variance and pairing diagnostics across candidate and incumbent."""

    model_config = RESPONSE_CONFIG

    recommended: DiagnosticsPartition | None = Field(
        default=None,
        description="Diagnostics for recommended configuration",
    )
    incumbent: DiagnosticsPartition | None = Field(
        default=None,
        description="Diagnostics for incumbent configuration",
    )
    pairing: PairingDiagnostics | None = Field(
        default=None,
        description="Pairing analysis between recommended and incumbent",
    )


class FactorOptionEffectView(BaseModel):
    """Indicative effect for one factor: mean per option and option range."""

    model_config = RESPONSE_CONFIG

    by_option: dict[str, float] = Field(description="Mean metric value per option")
    range: float = Field(description="Range between maximum and minimum option means")


class FactorLeftOutView(BaseModel):
    """A configuration left out of the option means because it failed a must."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Configuration left out of the option means")
    must: str = Field(description="The must the configuration failed")


class FactorEffectsView(BaseModel):
    """Indicative factor effects calculated from round 1 balanced records."""

    model_config = RESPONSE_CONFIG

    factors: dict[str, FactorOptionEffectView] = Field(
        default_factory=dict,
        description="Factor effects keyed by factor name",
    )
    metric: str = Field(description="Metric name used for factor evaluation")
    note: str = Field(default="indicative", description="Note marking factor effects as indicative")
    left_out: list[FactorLeftOutView] = Field(
        default_factory=list,
        description="Configurations left out of the option means because they failed a must",
    )
    left_out_note: str | None = Field(
        default=None,
        description="One-line sentence naming the left-out configurations, or null when none",
    )

    @field_validator("left_out", mode="before")
    @classmethod
    def _empty_left_out(cls, value: Any) -> Any:
        # An older results file stores null (or no key) when nothing was left out.
        return [] if value is None else value

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if hasattr(data, "model_dump"):
            data = data.model_dump()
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


# ---------------------------------------------------------------------------
# ResultsResponse model
# ---------------------------------------------------------------------------


class RacingRound(BaseModel):
    """Survivors of one racing round, recorded by the racing searcher itself."""

    model_config = RESPONSE_CONFIG

    round: int = Field(description="Race round number, starting at 1")
    scenarios_so_far: int = Field(
        description="Race scenarios evaluated by the end of this round"
    )
    alive_before: int = Field(description="Configurations alive before the round")
    eliminated: dict[str, int] = Field(
        description="Configurations eliminated in this round, counted by search-log status"
    )
    alive_after: int = Field(description="Configurations alive after the round")


class JudgeRuleView(BaseModel):
    """Pass rate of one judged rule over its judged answers."""

    model_config = RESPONSE_CONFIG

    judged: int = Field(
        description="Answers this rule judged PASS or FAIL; CANNOT_JUDGE and judge errors are excluded"
    )
    passed: int = Field(description="Judged answers this rule passed")
    pass_rate: float | None = Field(
        default=None,
        description="Share of the rule's judged answers that passed, or null when nothing was judged",
    )


class JudgeView(BaseModel):
    """The judge that graded the run: identity, counts, calibration, cost and the SHIP cap."""

    model_config = RESPONSE_CONFIG

    model: str = Field(description="Judge model name exactly as configured")
    host: str = Field(description="Host of the judge endpoint")
    prompt_sha256: str = Field(description="SHA-256 digest of the shipped judge system prompt")
    repeats: int = Field(description="Gradings per judged answer")
    answers: int = Field(description="Judged answers in the run")
    splits: int = Field(description="Judged answers with a non-unanimous vote")
    cannot: int = Field(description="Judged answers the judge withheld as CANNOT_JUDGE")
    errors: int = Field(description="Judged answers whose vote was withheld as a judge error")
    split_rate: float = Field(description="Share of judged answers with a non-unanimous vote")
    cannot_rate: float = Field(description="Share of judged answers marked CANNOT_JUDGE")
    error_rate: float = Field(description="Share of judged answers withheld as a judge error")
    calibrated: bool = Field(
        description="Whether a human-graded calibration file was graded for this run"
    )
    agreement: float | None = Field(
        default=None, description="Judge agreement with the human grades, or null when not calibrated"
    )
    kappa: float | None = Field(
        default=None,
        description="Cohen's kappa between judge and human grades, or null when not calibrated or not computable",
    )
    kappa_ci: list[float] | None = Field(
        default=None,
        description="95% bootstrap interval of kappa, or null when not computed",
    )
    cost_usd: float | None = Field(
        default=None,
        description="Judge cost in USD, separate from agent cost, or null when the judge price is unknown",
    )
    agent_cost_usd: float | None = Field(
        default=None,
        description="Total agent cost of the runs in this file that report a cost, or null when none does",
    )
    allow_ship: bool = Field(description="Whether the calibration gate allows a SHIP verdict")
    ship_cap_reason: str = Field(
        description="Why SHIP is capped at REVIEW, or an empty string when the gate allows SHIP"
    )
    vendor_warnings: list[str] = Field(
        default_factory=list,
        description="Judge fairness warnings, such as a vendor shared with a tried option",
    )
    honest_limit: str = Field(
        description="The published limit of the numbers when a judge is used (rule m)"
    )
    rules: dict[str, JudgeRuleView] = Field(
        default_factory=dict,
        description="Pass rate per judged rule, keyed by rule id, empty when the run wrote none",
    )


class ResultsResponse(BaseModel):
    """Complete results view for the dashboard overview screen."""

    model_config = RESPONSE_CONFIG

    outcome: Literal["RECOMMEND", "UNDECIDED", "NONE", "PROVISIONAL"] = Field(
        description="Search outcome verdict"
    )
    recommendation: RecommendationView = Field(description="Search recommendation details")
    runner_up: RunnerUp | None = Field(
        default=None,
        description="Second all-musts-met configuration, or null when there is none",
    )
    leading: LeadingStack | None = Field(
        default=None,
        description="Rank-1 configuration when nothing is proven and it is not the incumbent, else null",
    )
    provisional_reason: ProvisionalReason | None = Field(
        default=None,
        description="Why the results are provisional, or null when they are confident",
    )
    safety: SafetyView | None = Field(
        default=None,
        description="Violation bound of the recommended (or incumbent) configuration",
    )
    keep_incumbent: bool = Field(description="Whether incumbent was kept over candidate")
    confirmation: ConfirmationView | None = Field(
        default=None,
        description="Held-out confirmation result",
    )
    headline: Headline | None = Field(
        default=None,
        description="Held-out confirmation headline metrics and bounds",
    )
    headline_note: str | None = Field(
        default=None,
        description="Note when confirmation headline is unavailable",
    )
    holdout_needs: list[HoldoutNeed] = Field(
        default_factory=list,
        description="Sample sizes and bounds for rate needs",
    )
    selection_note: SelectionNote | None = Field(
        default=None,
        description="Winner's curse selection optimism note",
    )
    diagnostics: Diagnostics | None = Field(
        default=None,
        description="Variance and pairing diagnostics",
    )
    counts: Counts = Field(description="Summary counts across search stages")
    demand: dict[str, Any] = Field(
        description="Demand specification used during search"
    )
    incumbent: LeaderboardItem | None = Field(
        default=None,
        description="Incumbent configuration leaderboard row",
    )
    factor_effects: FactorEffectsView | None = Field(
        default=None,
        description="Indicative factor effects from round 1",
    )
    metrics: list[MetricInfo] = Field(
        default_factory=list,
        description="Known metrics metadata in order",
    )
    factors: dict[str, list[str]] = Field(
        description="Search matrix factors and available option names",
    )
    inputs: Inputs = Field(description="Provenance metadata and run inputs")
    racing_rounds: list[RacingRound] | None = Field(
        default=None,
        description="Racing survivors after each round, or null when the searcher did not race or the file predates the field",
    )
    judge: JudgeView | None = Field(
        default=None,
        description="The judge that graded this run, or null when no judge was configured",
    )


# ---------------------------------------------------------------------------
# Evidence models (I3)
# ---------------------------------------------------------------------------


class EvidenceSetup(BaseModel):
    """One setup column of the output grid."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Unique configuration identifier")
    options: dict[str, str] = Field(description="Factor to chosen option mapping")
    rank: int | None = Field(
        description="Leaderboard rank of this setup, or null when it was not ranked"
    )


class EvidenceCell(BaseModel):
    """One setup's runs on one scenario, with the agent's answer and trace state."""

    model_config = RESPONSE_CONFIG

    seed: int = Field(description="Random seed of the run")
    phase: Literal["race", "held_out"] = Field(
        description="Search phase the run belongs to: race or held_out"
    )
    answer: str | None = Field(
        description="The agent's final answer, capped at 64 KiB, or null when the trace is missing or unreadable"
    )
    success: bool = Field(description="Whether the run passed every check")
    violation: bool = Field(description="Whether the policy check fired")
    checks_fired: list[str] = Field(
        description="Sorted names of the faultgate checks that fired"
    )
    cost_usd: float | None = Field(
        description="Run cost in USD, or null when the trace has no cost or the run errored"
    )
    latency_s: float | None = Field(
        description="Slowest run latency in seconds, or null when unknown or the run errored"
    )
    error: str | None = Field(
        description="Runner error class, or null when the run ended without a runner error"
    )
    steps: int = Field(description="Number of tool-call steps in the run")
    trace_available: bool = Field(
        description="Whether the run's trace can be read from the results file's runs folder"
    )


class EvidenceRow(BaseModel):
    """One scenario row of the output grid."""

    model_config = RESPONSE_CONFIG

    scenario: str = Field(description="Scenario identifier")
    task: str | None = Field(
        description="The task text the agent received, or null when it is not stored"
    )
    expected: str | None = Field(
        description="The expected answer, or null when the run stored none"
    )
    weight: float | None = Field(
        description="Scenario weight in the decision, or null when it is not stored"
    )
    cells: dict[str, list[EvidenceCell]] = Field(
        description="Runs keyed by configuration id, in seed order"
    )


class EvidenceResponse(BaseModel):
    """One page of the scenario by setup output grid."""

    model_config = RESPONSE_CONFIG

    total_scenarios: int = Field(description="Total number of scenarios in the results file")
    configs: list[EvidenceSetup] = Field(
        description="Setup columns in the requested order, with rank when the setup was ranked"
    )
    rows: list[EvidenceRow] = Field(description="Scenario rows for the current page")


class EvidenceTraceStep(BaseModel):
    """One span of a run's trace, as the evidence drawer shows it."""

    model_config = RESPONSE_CONFIG

    name: str = Field(description="Span name")
    kind: str = Field(
        description="Operation kind: invoke_agent, chat, execute_tool, or span when absent"
    )
    input: str = Field(description="Span input text, capped at 64 KiB")
    output: str = Field(description="Span output text, capped at 64 KiB")
    error: str | None = Field(
        description="Span error message, or null when the span did not fail"
    )


class EvidenceTraceResponse(BaseModel):
    """Every span of one run plus its final answer."""

    model_config = RESPONSE_CONFIG

    steps: list[EvidenceTraceStep] = Field(
        description="Trace spans in start order, root first"
    )
    answer: str = Field(description="The run's final answer, capped at 64 KiB")
    truncated: bool = Field(
        description="Whether any text field was shortened to the 64 KiB cap"
    )


# ---------------------------------------------------------------------------
# Rank models
# ---------------------------------------------------------------------------


class RaceAgain(BaseModel):
    """Configuration dropped earlier that should be re-evaluated under a new demand."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Configuration identifier to race again")
    reason: str = Field(description="Reason the configuration should be raced again")


class RankResponse(BaseModel):
    """Response payload for re-ranking what-if queries."""

    model_config = RESPONSE_CONFIG

    outcome: Literal["RECOMMEND", "UNDECIDED", "NONE", "PROVISIONAL"] = Field(
        description="Re-ranking outcome verdict"
    )
    candidate: str | None = Field(
        default=None,
        description="Top recommended configuration identifier, if any",
    )
    runner_up: RunnerUp | None = Field(
        default=None,
        description="Second all-musts-met configuration, or null when there is none",
    )
    provisional: bool = Field(
        description="Whether ranking is provisional because demand differs from search demand"
    )
    search_provisional: bool = Field(
        description="Whether underlying results file was marked provisional"
    )
    provisional_reason: ProvisionalReason | None = Field(
        default=None,
        description="changed_demand when the posted demand differs, else the stored reason",
    )
    leaderboard: list[LeaderboardItem] = Field(
        default_factory=list,
        description="Re-ranked leaderboard items",
    )
    runs_needed: dict[str, int | str] = Field(
        default_factory=dict,
        description="Runs needed to settle unknown musts, or explanation string",
    )
    race_again: list[RaceAgain] = Field(
        default_factory=list,
        description="Dropped configurations to race again",
    )
    newly_allowed: list[str] = Field(
        default_factory=list,
        description="Configurations previously excluded by fact musts now allowed",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Warnings generated during re-ranking",
    )


class RankRequest(Demand):
    """Demand payload for what-if ranking."""

    model_config = ConfigDict(extra="forbid")

    volume_per_month: float = Field(gt=0, description="Estimated monthly production call volume")
    must: list[FactMust | MetricMust] = Field(
        default_factory=list,
        description="List of hard fact and metric constraints",
    )
    prefer: list[Prefer] = Field(
        default_factory=list,
        description="Ordered optimization preferences with optional tie tolerances",
    )
    money: Money | None = Field(
        default=None,
        description="Financial parameters for net value calculations",
    )


RankDemand = RankRequest


# ---------------------------------------------------------------------------
# Wave 2: Workspace, Compare, Setup/Config, and Live Execution Jobs
# ---------------------------------------------------------------------------

RunOutcome = Literal["RECOMMEND", "UNDECIDED", "NONE", "PROVISIONAL"]
RunVerdict = Literal["SHIP", "REVIEW", "KEEP", "STOP"]
ScenarioOutcome = Literal["pass", "fail", "violation", "error", "unknown"]
ScenarioChangeKind = Literal["improved", "regressed", "unchanged"]
JobStatus = Literal[
    "awaiting_smoke_confirmation",
    "smoke",
    "awaiting_confirmation",
    "searching",
    "confirming",
    "completed",
    "failed",
    "cancelled",
]
JobStage = Literal[
    "pre_smoke",
    "smoke",
    "awaiting_confirmation",
    "race",
    "confirm",
    "completed",
    "failed",
    "cancelled",
]
JobEventKind = Literal[
    "job_started",
    "stage_changed",
    "run_done",
    "round_done",
    "awaiting_confirmation",
    "confirmed",
    "job_completed",
    "job_failed",
    "job_cancelled",
]


class WorkspaceResponse(BaseModel):
    """Current workspace status, active run selection, and write capability."""

    model_config = RESPONSE_CONFIG

    workspace_name: str = Field(description="Folder name of the active workspace")
    active_run_id: str | None = Field(
        default=None, description="Run identifier of the currently selected run, or null"
    )
    active_project: str | None = Field(
        default=None, description="Workspace-relative POSIX path of the active project, or null"
    )
    has_results: bool = Field(description="True when a run is loaded in SnapshotStore")
    write_enabled: bool = Field(
        description="True when writes are allowed; false on a non-loopback bind, matching the 403 guard"
    )
    active_job_id: str | None = Field(
        default=None, description="Identifier of the currently active job, or null"
    )


class RunSummary(BaseModel):
    """Summary metadata for one active or archived evaluation run."""

    model_config = RESPONSE_CONFIG

    run_id: str = Field(description="Unique run identifier (16-char SHA-256 prefix, disambiguated on collision)")
    project: str = Field(description="Workspace-relative POSIX path of the project ('.' for root)")
    name: str = Field(description="Project name from faultmatrix.yaml or folder name")
    is_latest: bool = Field(description="True for project/.fault-matrix/results.json; false for history archives")
    is_active: bool = Field(description="True for the run currently active in SnapshotStore")
    created_utc: str = Field(description="ISO-8601 UTC creation timestamp from results inputs")
    outcome: RunOutcome = Field(description="Search outcome status")
    verdict: RunVerdict | None = Field(default=None, description="Held-out confirmation verdict mapped for display")
    recommended_setup: str | None = Field(default=None, description="Readable option summary of the recommended setup")
    config_id: str | None = Field(default=None, description="Recommended configuration ID, if any")
    configurations: int = Field(description="Total evaluated configuration count")
    runs_started: int = Field(description="Total individual agent runs started")
    provisional: bool = Field(description="True when the search stopped early or results are provisional")
    sha256: str = Field(description="Full lowercase SHA-256 hex digest of the results JSON bytes")


class WorkspaceRunsPage(BaseModel):
    """Paginated list of runs across the workspace."""

    model_config = RESPONSE_CONFIG

    items: list[RunSummary] = Field(description="Sorted page of workspace run summaries")
    total: int = Field(description="Total number of valid runs discovered in the workspace")
    offset: int = Field(description="Zero-based index of the first item in this page")
    limit: int = Field(description="Requested maximum page size")


class WorkspaceSelectRequest(BaseModel):
    """Body selecting an active run from the workspace."""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, description="Workspace run identifier to activate")


class SetupSummary(BaseModel):
    """Focused configuration options and metrics for one side of a comparison."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Focused configuration identifier")
    options: dict[str, str] = Field(description="Factor options for this configuration")
    metrics: dict[str, float | None] = Field(description="Measured metric values for this configuration")


class MetricDelta(BaseModel):
    """Side-by-side delta for one metric between run A and run B."""

    model_config = RESPONSE_CONFIG

    metric: str = Field(description="Metric name")
    direction: Literal["higher", "lower"] = Field(description="Optimization direction for this metric")
    value_a: float | None = Field(default=None, description="Metric value in run A")
    value_b: float | None = Field(default=None, description="Metric value in run B")
    delta: float | None = Field(default=None, description="value_b minus value_a when both are present")
    improved: bool | None = Field(default=None, description="Whether delta represents an improvement")


class SharedConfigDelta(BaseModel):
    """Comparison row for a configuration tested in both runs."""

    model_config = RESPONSE_CONFIG

    config_id: str = Field(description="Configuration identifier present in both runs")
    options: dict[str, str] = Field(description="Factor options for this configuration")
    rank_a: int | None = Field(default=None, description="Leaderboard rank in run A, if ranked")
    rank_b: int | None = Field(default=None, description="Leaderboard rank in run B, if ranked")
    all_met_a: bool | None = Field(default=None, description="Whether all musts passed in run A")
    all_met_b: bool | None = Field(default=None, description="Whether all musts passed in run B")
    correctness_a: float | None = Field(default=None, description="Correctness in run A")
    correctness_b: float | None = Field(default=None, description="Correctness in run B")
    violation_rate_a: float | None = Field(default=None, description="Policy violation rate in run A")
    violation_rate_b: float | None = Field(default=None, description="Policy violation rate in run B")
    monthly_cost_usd_a: float | None = Field(default=None, description="Monthly cost USD in run A")
    monthly_cost_usd_b: float | None = Field(default=None, description="Monthly cost USD in run B")
    net_value_per_month_a: float | None = Field(default=None, description="Monthly net value USD in run A")
    net_value_per_month_b: float | None = Field(default=None, description="Monthly net value USD in run B")


class ScenarioChangeItem(BaseModel):
    """Changed scenario outcome between focus setups in run A and run B."""

    model_config = RESPONSE_CONFIG

    scenario: str = Field(description="Scenario identifier")
    status_a: ScenarioOutcome = Field(description="Outcome in run A")
    status_b: ScenarioOutcome = Field(description="Outcome in run B")
    change: ScenarioChangeKind = Field(
        description="Whether the scenario regressed or improved; items never carry unchanged"
    )
    checks_a: list[str] = Field(description="Fired check names in run A")
    checks_b: list[str] = Field(description="Fired check names in run B")


class ScenarioChanges(BaseModel):
    """Summary and capped list of shared scenario changes."""

    model_config = RESPONSE_CONFIG

    total_shared: int = Field(description="Count of scenarios present in both runs")
    improved: int = Field(description="Count of shared scenarios that improved")
    regressed: int = Field(description="Count of shared scenarios that regressed")
    unchanged: int = Field(description="Count of shared scenarios with unchanged pass/fail class")
    items: list[ScenarioChangeItem] = Field(
        description="Shared scenarios whose pass/fail class changed, capped at 200 items"
    )


class CompareRunsResponse(BaseModel):
    """Read-only comparison of two workspace runs."""

    model_config = RESPONSE_CONFIG

    run_a: RunSummary = Field(description="Summary of baseline run A")
    run_b: RunSummary = Field(description="Summary of comparison run B")
    summary_a: SetupSummary | None = Field(default=None, description="Focused setup summary for run A")
    summary_b: SetupSummary | None = Field(default=None, description="Focused setup summary for run B")
    metric_deltas: list[MetricDelta] = Field(description="Per-metric comparison rows between focus setups")
    shared_configs: list[SharedConfigDelta] = Field(description="Configurations present in both runs")
    scenario_changes: ScenarioChanges = Field(description="Shared scenario outcome changes")


class WorkspaceProjectItem(BaseModel):
    """One project directory inside the workspace."""

    model_config = RESPONSE_CONFIG

    project: str = Field(description="Workspace-relative POSIX project path")
    name: str = Field(description="Project name from config or folder name")
    has_config: bool = Field(description="True if faultmatrix.yaml exists in this project")
    has_results: bool = Field(description="True if .fault-matrix/results.json exists in this project")
    config_file: str = Field(description="Project-relative config filename")


class WorkspaceProjectsResponse(BaseModel):
    """List of known projects in the workspace."""

    model_config = RESPONSE_CONFIG

    projects: list[WorkspaceProjectItem] = Field(description="Discovered workspace projects")


class PriceSpec(BaseModel):
    """Token price per million tokens for a built-in provider."""

    model_config = ConfigDict(extra="forbid")

    input_per_mtok: float = Field(ge=0, description="USD per million input tokens")
    output_per_mtok: float = Field(ge=0, description="USD per million output tokens")


class PriceView(BaseModel):
    """Response view of token price per million tokens."""

    model_config = RESPONSE_CONFIG

    input_per_mtok: float = Field(ge=0, description="USD per million input tokens")
    output_per_mtok: float = Field(ge=0, description="USD per million output tokens")


class ProviderSpec(BaseModel):
    """Built-in provider request specification (key env var name only, never raw secrets)."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["openai", "http"] = Field(description="Provider protocol type")
    base_url: str = Field(min_length=1, description="HTTP or HTTPS endpoint URL")
    api_key_env: str = Field(default="", description="Environment variable holding the API key")
    model: str = Field(default="", description="Model name or factor placeholder")
    system: str = Field(default="", description="System prompt or factor placeholder")
    timeout_s: float = Field(default=60.0, gt=0, description="HTTP timeout per call in seconds")
    allow_insecure_http: bool = Field(default=False, description="Allow plain HTTP to non-loopback hosts")
    price: PriceSpec | None = Field(default=None, description="Optional token pricing")


class ProviderView(BaseModel):
    """Response view of a parsed built-in provider specification."""

    model_config = RESPONSE_CONFIG

    type: Literal["openai", "http"] = Field(description="Provider protocol type")
    base_url: str = Field(description="HTTP or HTTPS endpoint URL")
    api_key_env: str = Field(default="", description="Environment variable holding the API key")
    model: str = Field(default="", description="Model name or factor placeholder")
    system: str = Field(default="", description="System prompt or factor placeholder")
    timeout_s: float = Field(default=60.0, description="HTTP timeout per call in seconds")
    allow_insecure_http: bool = Field(default=False, description="Allow plain HTTP to non-loopback hosts")
    price: PriceView | None = Field(default=None, description="Optional token pricing")


class JudgeRuleSpec(BaseModel):
    """Request model for one rubric rule attached to a test scenario."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, description="Plain-language rule criterion")
    pass_if: str | None = Field(default=None, description="Optional sufficient pass condition")
    fail_if: str | None = Field(default=None, description="Optional immediate fail condition")


class JudgeRuleView(BaseModel):
    """Response view of one rubric rule attached to a test scenario."""

    model_config = RESPONSE_CONFIG

    text: str = Field(description="Plain-language rule criterion")
    pass_if: str | None = Field(default=None, description="Optional sufficient pass condition")
    fail_if: str | None = Field(default=None, description="Optional immediate fail condition")


class TestRowSpec(BaseModel):
    """Request model for one test scenario row."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, description="Unique scenario identifier")
    weight: float = Field(default=1.0, gt=0, description="Relative scenario weight")
    task: Any | None = Field(default=None, description="Task payload passed to the agent")
    expected: str | None = Field(default=None, description="Expected output substring or reference answer")
    judge: list[JudgeRuleSpec] = Field(default_factory=list, description="Plain-language rubric rules")


class TestRowView(BaseModel):
    """Response view of one parsed test scenario row."""

    model_config = RESPONSE_CONFIG

    id: str = Field(description="Unique scenario identifier")
    weight: float = Field(description="Relative scenario weight")
    task: Any | None = Field(default=None, description="Task payload passed to the agent")
    expected: str | None = Field(default=None, description="Expected output substring or reference answer")
    judge: list[JudgeRuleView] = Field(description="Plain-language rubric rules")


class AgentFormSpec(BaseModel):
    """Agent configuration for step-form setup creation."""

    model_config = ConfigDict(extra="forbid")

    provider: ProviderSpec | None = Field(default=None, description="Built-in HTTP/OpenAI provider settings")
    command: list[str] | None = Field(default=None, description="Argv command template (no shell strings)")
    free: bool = Field(default=False, description="Marks a local command agent as free of paid API calls")

    @model_validator(mode="after")
    def _validate_agent(self) -> AgentFormSpec:
        has_provider = self.provider is not None
        has_command = self.command is not None
        if has_provider == has_command:
            raise ValueError("Provide exactly one of 'provider' or 'command'")
        if has_provider and self.free:
            raise ValueError("'free' cannot be true when using 'provider'")
        if self.command is not None and not self.command:
            raise ValueError("'command' must not be empty")
        return self


class MoneyFormSpec(BaseModel):
    """Financial cost/value parameters in the faultmatrix.yaml needs.money shape."""

    model_config = ConfigDict(extra="forbid")

    success_usd: float = Field(default=1.0, ge=0, description="Value per successful run in USD")
    failure_usd: float = Field(default=0.2, ge=0, description="Cost per failed run in USD")
    rule_break_usd: float = Field(default=50.0, ge=0, description="Cost per policy violation in USD")


class NeedsFormSpec(BaseModel):
    """Production needs block for step-form setup creation."""

    model_config = ConfigDict(extra="forbid")

    requests_per_month: float = Field(gt=0, description="Expected monthly call volume")
    minimum_correct: float | None = Field(default=None, description="Minimum acceptable correctness fraction")
    data_may_go: list[str] | None = Field(default=None, description="Allowed data residency zones")
    max_rule_breaks: float | None = Field(default=None, description="Maximum acceptable violation rate")
    must: list[FactMust | MetricMust] = Field(default_factory=list, description="Explicit must constraints")
    prefer: list[Prefer] = Field(default_factory=list, description="Ordered optimization preferences")
    money: MoneyFormSpec | None = Field(default=None, description="Financial outcome values")


class LimitsFormSpec(BaseModel):
    """Resource and budget caps for step-form setup creation."""

    model_config = ConfigDict(extra="forbid")

    budget_usd: float | None = Field(default=None, gt=0, description="Maximum spend budget in USD")
    parallel: int = Field(default=4, ge=1, le=64, description="Maximum concurrent agent invocations")
    timeout_s: float = Field(default=300.0, gt=0, description="Timeout per agent run in seconds")
    max_runs: int | None = Field(default=None, ge=1, description="Maximum evaluation runs")


class JudgeFormSpec(BaseModel):
    """Request model for LLM judge configuration."""

    model_config = ConfigDict(extra="forbid")

    base_url: str = Field(min_length=1, description="OpenAI-compatible judge endpoint URL")
    api_key_env: str = Field(
        description="Environment variable holding the judge API key; empty when the endpoint needs none"
    )
    model: str = Field(min_length=1, description="Judge model name")
    repeats: int = Field(default=3, ge=1, le=9, description="Voting repeats per rule (1-9)")
    timeout_s: float = Field(default=60.0, gt=0, description="HTTP timeout per judge call in seconds")
    calibration: str | None = Field(
        default=None, description="Project-relative calibration CSV/JSON path inside the workspace"
    )


class JudgeFormView(BaseModel):
    """Response view of parsed judge configuration."""

    model_config = RESPONSE_CONFIG

    base_url: str = Field(description="OpenAI-compatible judge endpoint URL")
    api_key_env: str = Field(description="Environment variable holding the judge API key")
    model: str = Field(description="Judge model name")
    repeats: int = Field(description="Voting repeats per rule")
    timeout_s: float = Field(description="HTTP timeout per judge call in seconds")
    calibration: str | None = Field(default=None, description="Project-relative calibration file path, if any")


class FactMustView(BaseModel):
    """Response view of a fact constraint inside parsed demand."""

    model_config = ConfigDict(**RESPONSE_CONFIG, populate_by_name=True)

    fact: str = Field(description="Fact name constrained by this rule")
    in_: list[Any] | None = Field(
        default=None,
        alias="in",
        serialization_alias="in",
        description="Allowed fact values, or null",
    )
    not_in: list[Any] | None = Field(default=None, description="Forbidden fact values, or null")


class MetricMustView(BaseModel):
    """Response view of a metric threshold constraint inside parsed demand."""

    model_config = RESPONSE_CONFIG

    metric: KnownMetric = Field(description="Metric name this must constrains")
    min: float | None = Field(default=None, description="Minimum acceptable value, or null")
    max: float | None = Field(default=None, description="Maximum acceptable value, or null")
    confidence: float | None = Field(default=None, description="Confidence level in (0, 1), or null")
    scope: Literal["scenario_set", "population"] = Field(description="Statistical deciding scope")


class PreferView(BaseModel):
    """Response view of an optimization preference."""

    model_config = RESPONSE_CONFIG

    metric: KnownMetric = Field(description="Metric to optimize")
    tie: float | None = Field(default=None, description="Tie tolerance width, or null")


class MoneyView(BaseModel):
    """Response view of compiled financial parameters."""

    model_config = RESPONSE_CONFIG

    value_per_success_usd: float = Field(description="Value per successful run in USD")
    cost_per_failure_usd: float = Field(description="Cost per failed run in USD")
    cost_per_violation_usd: float = Field(description="Cost per policy violation in USD")


class DemandView(BaseModel):
    """Response view of compiled demand constraints."""

    model_config = RESPONSE_CONFIG

    volume_per_month: float = Field(description="Expected monthly call volume")
    must: list[FactMustView | MetricMustView] = Field(description="Compiled must constraints")
    prefer: list[PreferView] = Field(description="Compiled optimization preferences")
    money: MoneyView | None = Field(default=None, description="Financial parameters, or null")


class LimitsView(BaseModel):
    """Response view of compiled execution limits."""

    model_config = RESPONSE_CONFIG

    max_cost_usd: float | None = Field(default=None, description="Maximum spend allowed in USD, or null")
    max_runs: int | None = Field(default=None, description="Maximum evaluation runs, or null")
    parallel: int = Field(description="Maximum concurrent invocations")
    timeout_s: float = Field(description="Timeout per invocation in seconds")


class ConfigFormSpec(BaseModel):
    """Structured setup form payload that renders to valid faultmatrix.yaml."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, description="Human-readable project name")
    agent: AgentFormSpec = Field(description="Agent connection or command specification")
    try_factors: dict[str, dict[str, dict[str, FactValue]]] = Field(
        description="Factor-to-option-to-facts map under 'try'"
    )
    current: dict[str, str] | None = Field(default=None, description="Incumbent factor assignment")
    exclude: list[dict[str, str]] = Field(default_factory=list, description="Excluded factor combinations")
    tests: list[TestRowSpec] = Field(min_length=1, description="Inline test scenarios")
    never: list[dict[str, Any]] | dict[str, Any] | None = Field(
        default=None, description="Forbidden policy rules or faultgate policy object"
    )
    needs: NeedsFormSpec = Field(description="Production needs, musts, and financial assumptions")
    limits: LimitsFormSpec | None = Field(default=None, description="Optional run and budget limits")
    judge: JudgeFormSpec | None = Field(default=None, description="Optional LLM judge specification")


class ConfigCheck(BaseModel):
    """Single preflight validation check result."""

    model_config = RESPONSE_CONFIG

    name: str = Field(description="Check identifier")
    ok: bool = Field(description="True when the check passed")
    detail: str = Field(description="Concise explanation without secrets")


class PlanSummary(BaseModel):
    """Search space size and run budget estimates derived without running any agent."""

    model_config = RESPONSE_CONFIG

    combinations: int = Field(description="Cartesian combinations before excludes")
    configurations: int = Field(description="Eligible configurations after excludes")
    race_scenarios: int = Field(description="Scenario count in the race split")
    held_out_scenarios: int = Field(description="Scenario count in the held-out split")
    smoke_runs: int = Field(description="Single-scenario smoke runs across configurations")
    worst_case_race_runs: int = Field(description="Maximum possible race runs without early elimination")
    confirmation_runs: int = Field(description="Held-out confirmation runs across candidate and incumbent")


class ParsedConfig(BaseModel):
    """Parsed structure of faultmatrix.yaml for inspecting or editing in the UI."""

    model_config = RESPONSE_CONFIG

    name: str = Field(description="Project name")
    agent_mode: Literal["provider", "command", "promptfoo"] = Field(description="Configured agent execution mode")
    agent_free: bool = Field(description="True only when command or promptfoo agent declares free: true")
    provider: ProviderView | None = Field(default=None, description="Parsed provider config iff agent_mode == 'provider'")
    command: list[str] | None = Field(default=None, description="Argv command iff agent_mode == 'command'")
    factors: dict[str, dict[str, dict[str, FactValue]]] = Field(description="Matrix factor and option definitions")
    incumbent: dict[str, str] | None = Field(default=None, description="Incumbent option per factor")
    exclude: list[dict[str, str]] = Field(description="Excluded option combinations")
    tests: list[TestRowView] = Field(description="All loaded test scenario rows")
    never: list[dict[str, Any]] | dict[str, Any] | None = Field(default=None, description="Raw policy rules block, or null")
    needs: DemandView = Field(description="Compiled demand specification")
    limits: LimitsView = Field(description="Compiled run limits")
    judge: JudgeFormView | None = Field(default=None, description="Parsed judge settings, or null")


class ConfigDocumentResponse(BaseModel):
    """Current faultmatrix.yaml text, optional companion tests file, and parsed representation."""

    model_config = RESPONSE_CONFIG

    project: str = Field(description="Workspace-relative POSIX project path")
    yaml_text: str = Field(description="Raw text of faultmatrix.yaml")
    tests_file: str | None = Field(
        default=None, description="Project-relative POSIX path to single tests file, if applicable"
    )
    tests_yaml: str | None = Field(
        default=None, description="Text of tests_file when single-file and readable, else null"
    )
    parsed: ParsedConfig | None = Field(
        default=None, description="Parsed config view, or null if YAML currently fails validation"
    )


class ConfigSaveRequest(BaseModel):
    """Save faultmatrix.yaml from either raw YAML text or structured form specification."""

    model_config = ConfigDict(extra="forbid")

    project: str = Field(min_length=1, description="Workspace-relative project directory")
    yaml_text: str | None = Field(default=None, description="Raw faultmatrix.yaml content")
    spec: ConfigFormSpec | None = Field(default=None, description="Structured setup form specification")
    tests_yaml: str | None = Field(
        default=None, description="Optional companion tests YAML content when yaml_text uses a relative file"
    )
    overwrite: bool = Field(default=True, description="Allow overwriting an existing faultmatrix.yaml")

    @model_validator(mode="after")
    def _validate_source(self) -> ConfigSaveRequest:
        has_yaml = self.yaml_text is not None
        has_spec = self.spec is not None
        if has_yaml == has_spec:
            raise ValueError("Provide exactly one of 'yaml_text' or 'spec'")
        if self.tests_yaml is not None and not has_yaml:
            raise ValueError("'tests_yaml' is only allowed together with 'yaml_text'")
        return self


class ConfigSaveResponse(BaseModel):
    """Response after saving faultmatrix.yaml or creating demo files."""

    model_config = RESPONSE_CONFIG

    project: str = Field(description="Workspace-relative POSIX project path")
    yaml_text: str = Field(description="Written faultmatrix.yaml text")
    valid: bool = Field(description="True if all preflight checks pass")
    checks: list[ConfigCheck] = Field(description="Preflight check details")
    plan: PlanSummary | None = Field(default=None, description="Planned run counts when valid")


class ConfigValidateRequest(BaseModel):
    """Dry-run validation request for a stored project, raw YAML, or form spec."""

    model_config = ConfigDict(extra="forbid")

    project: str = Field(min_length=1, description="Workspace-relative project directory")
    yaml_text: str | None = Field(default=None, description="Optional unsaved faultmatrix.yaml text")
    tests_yaml: str | None = Field(default=None, description="Optional unsaved companion tests file text")
    spec: ConfigFormSpec | None = Field(default=None, description="Optional unsaved structured form specification")

    @model_validator(mode="after")
    def _validate_inputs(self) -> ConfigValidateRequest:
        if self.yaml_text is not None and self.spec is not None:
            raise ValueError("Provide at most one of 'yaml_text' or 'spec'")
        if self.tests_yaml is not None and self.yaml_text is None:
            raise ValueError("'tests_yaml' is only allowed together with 'yaml_text'")
        return self


class ConfigValidateResponse(BaseModel):
    """Dry-run validation result without creating files or starting processes."""

    model_config = RESPONSE_CONFIG

    ok: bool = Field(description="True when config validation and all preflight checks passed")
    checks: list[ConfigCheck] = Field(description="Preflight check details")
    plan: PlanSummary | None = Field(default=None, description="Planned run counts when config parses")
    error: str | None = Field(default=None, description="Validation failure detail, or null")


class WorkspaceDemoRequest(BaseModel):
    """Create the zero-cost simulated demo project inside the workspace."""

    model_config = ConfigDict(extra="forbid")

    project: str = Field(default="fault-matrix-demo", min_length=1, description="Workspace-relative destination folder")
    force: bool = Field(default=False, description="Overwrite existing demo files when true")


class PreSmokeEstimate(BaseModel):
    """Estimated run scope shown before starting smoke tests."""

    model_config = RESPONSE_CONFIG

    smoke_runs: int = Field(description="Number of configurations tested in smoke")
    worst_case_race_runs: int = Field(description="Worst-case race runs across all configurations")
    confirmation_runs: int = Field(description="Held-out confirmation runs")
    agent_mode: Literal["provider", "command", "promptfoo"] = Field(description="Configured agent mode")
    may_be_paid: bool = Field(description="True when running may incur third-party API spend")
    budget_usd: float | None = Field(default=None, description="Configured spend limit in USD, or null")


class SmokeEstimate(BaseModel):
    """Measured smoke outcome and cost projection before confirming full search."""

    model_config = RESPONSE_CONFIG

    ok: int = Field(description="Configurations passing smoke without runtime error")
    incompatible: int = Field(description="Configurations dropped as incompatible during smoke")
    not_run: int = Field(description="Configurations skipped (for example by budget stop)")
    cost_usd: float | None = Field(default=None, description="Measured USD spent during smoke, or null")
    mean_cost_per_run_usd: float | None = Field(
        default=None, description="Mean USD cost per measured smoke run, or null"
    )
    projected_worst_case_cost_usd: float | None = Field(
        default=None, description="Projected USD cost for worst-case race and confirmation runs, or null"
    )
    worst_case_race_runs: int = Field(description="Maximum race runs estimated from surviving configurations")
    confirmation_runs: int = Field(description="Estimated held-out confirmation runs")


class JobEvent(BaseModel):
    """Structured progress event emitted during job lifecycle and streamed via SSE."""

    model_config = RESPONSE_CONFIG

    seq: int = Field(description="Monotonically increasing 1-based sequence number")
    ts_utc: str = Field(description="ISO-8601 UTC event timestamp")
    kind: JobEventKind = Field(description="Structured event category")
    status: JobStatus = Field(description="Job status at the time of this event")
    stage: JobStage = Field(description="Execution stage at the time of this event")
    round: int = Field(description="Current racing or search round number")
    total_rounds: int = Field(description="Estimated total rounds for this stage")
    configs_alive: int = Field(description="Surviving candidate configuration count")
    runs_completed: int = Field(description="Total agent runs finished or replayed so far")
    runs_total_estimate: int = Field(description="Estimated total agent runs for the job")
    runs_cached: int = Field(description="Completed runs served from trace cache")
    spent_usd: float = Field(description="Cumulative measured USD cost")
    message: str = Field(description="Short human-readable progress line")
    detail: dict[str, Any] = Field(description="Structured event payload for the event kind")


class JobStatusResponse(BaseModel):
    """Full state snapshot of a background search job."""

    model_config = RESPONSE_CONFIG

    job_id: str = Field(description="Unique job identifier")
    project: str = Field(description="Workspace-relative POSIX path of the project being tested")
    status: JobStatus = Field(description="Current lifecycle status")
    stage: JobStage = Field(description="Current execution stage")
    searcher: Literal["auto", "racing", "smac"] = Field(description="Selected searcher algorithm")
    started_utc: str = Field(description="ISO-8601 UTC creation timestamp")
    finished_utc: str | None = Field(default=None, description="ISO-8601 UTC terminal completion timestamp")
    round: int = Field(description="Current round counter")
    total_rounds: int = Field(description="Estimated total rounds")
    configs_total: int = Field(description="Total configurations evaluated")
    configs_alive: int = Field(description="Currently surviving configurations")
    runs_completed: int = Field(description="Runs completed so far")
    runs_total_estimate: int = Field(description="Estimated total runs")
    runs_cached: int = Field(description="Runs served from cache")
    spent_usd: float = Field(description="Cumulative USD spent")
    pre_smoke: PreSmokeEstimate | None = Field(default=None, description="Pre-smoke estimate details")
    smoke: SmokeEstimate | None = Field(default=None, description="Measured smoke results and cost projection")
    result_run_id: str | None = Field(default=None, description="Published run_id on completion")
    outcome: RunOutcome | None = Field(default=None, description="Search outcome on completion")
    error: str | None = Field(default=None, description="Failure explanation when status == 'failed'")
    events: list[JobEvent] = Field(description="Recorded progress event stream for this job")


class JobStartRequest(BaseModel):
    """Start a new evaluation job for a workspace project."""

    model_config = ConfigDict(extra="forbid")

    project: str = Field(default=".", min_length=1, description="Workspace-relative project directory")
    searcher: Literal["auto", "racing", "smac"] | None = Field(
        default=None, description="Optional searcher choice; defaults to auto"
    )
    budget_usd: float | None = Field(default=None, gt=0, description="Optional USD budget override")


class JobConfirmRequest(BaseModel):
    """Confirm continuing a paused job before smoke or before search."""

    model_config = ConfigDict(extra="forbid")

    confirm: bool = Field(description="True to proceed with execution, false to cancel")
    budget_usd: float | None = Field(default=None, gt=0, description="Optional updated USD budget cap")


class JobCancelRequest(BaseModel):
    """Cancel an active job cleanly."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, description="Optional cancellation note")


__all__ = [
    "AgentFormSpec",
    "CompareRunsResponse",
    "ConfigCheck",
    "ConfigDetail",
    "ConfigDocumentResponse",
    "ConfigFormSpec",
    "ConfigSaveRequest",
    "ConfigSaveResponse",
    "ConfigValidateRequest",
    "ConfigValidateResponse",
    "ConfirmationView",
    "DemandView",
    "Diagnostics",
    "DiagnosticsPartition",
    "Distribution",
    "ErrorBody",
    "ErrorCode",
    "ErrorDetail",
    "EvidenceCell",
    "EvidenceResponse",
    "EvidenceRow",
    "EvidenceSetup",
    "EvidenceTraceResponse",
    "EvidenceTraceStep",
    "FactMustView",
    "FactorEffectsView",
    "FactorOptionEffectView",
    "FieldError",
    "FiveNumber",
    "Headline",
    "HoldoutNeed",
    "JobCancelRequest",
    "JobConfirmRequest",
    "JobEvent",
    "JobEventKind",
    "JobStage",
    "JobStartRequest",
    "JobStatus",
    "JobStatusResponse",
    "JudgeFormSpec",
    "JudgeFormView",
    "JudgeRuleSpec",
    "JudgeRuleView",
    "LeaderboardItem",
    "LeaderboardPage",
    "LimitsFormSpec",
    "LimitsView",
    "MetricDelta",
    "MetricMustView",
    "MetricValue",
    "MoneyFormSpec",
    "MoneyView",
    "MustResultView",
    "NeedsFormSpec",
    "PairingDiagnostics",
    "ParsedConfig",
    "Percentiles",
    "PlanSummary",
    "PreSmokeEstimate",
    "PreferView",
    "PriceSpec",
    "PriceView",
    "ProviderSpec",
    "ProviderView",
    "ProvisionalReason",
    "RaceAgain",
    "RacingRound",
    "RankDemand",
    "RankRequest",
    "RankResponse",
    "RateNeedEntry",
    "RecommendationView",
    "RecordView",
    "ResultsResponse",
    "RunCounts",
    "RunOutcome",
    "RunSummary",
    "RunVerdict",
    "RunnerUp",
    "RunsPage",
    "SafetyView",
    "ScenarioChangeItem",
    "ScenarioChangeKind",
    "ScenarioChanges",
    "ScenarioMatrixCell",
    "ScenarioMatrixPage",
    "ScenarioMatrixRow",
    "ScenarioOutcome",
    "ScenarioSummary",
    "ScopeBound",
    "SearchLogItem",
    "SearchLogPage",
    "SearchLogStatus",
    "SelectionNote",
    "SearcherInfoView",
    "SetupSummary",
    "SharedConfigDelta",
    "SmokeEstimate",
    "StatusResponse",
    "TestRowSpec",
    "TestRowView",
    "TradeoffItem",
    "TradeoffResponse",
    "VarianceSplit",
    "WorkspaceDemoRequest",
    "WorkspaceProjectItem",
    "WorkspaceProjectsResponse",
    "WorkspaceResponse",
    "WorkspaceRunsPage",
    "WorkspaceSelectRequest",
]
