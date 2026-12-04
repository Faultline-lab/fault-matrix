import React from "react";
import type { ResultsResponse } from "../api/queries";
import { formatCount, formatRate } from "../lib/format";
import { RECOMMENDATION_WORDING, rateBoundLabel } from "../lib/wording";
import { metricLabel } from "../lib/labels";
import { ScopeBounds } from "./honesty/ScopeBounds";
import { SearchEstimate } from "./honesty/SearchEstimate";
import { Panel } from "./ui/panel";
import { RateBoundEChart } from "./charts/RateBoundChart";
import { cn } from "../lib/cn";

type Safety = NonNullable<ResultsResponse["safety"]>;

export interface SafetyBoundProps {
  safety: Safety;
  /** Violation-rate limit from demand, if set. */
  limit?: number | null;
  /**
   * "cards": the ECharts safety chart + two ScopeBounds cards (Release Assurance).
   * "inline": the ECharts safety chart + compact ScopeBounds summary (Overview).
   * "chart": the dual-scope bound ECharts chart + table (Stress & Reliability).
   */
  layout?: "cards" | "inline" | "chart";
}

/**
 * The safety (violation) bound: the API's counts, ECharts dual-scope bound
 * chart vs limit, both ScopeBounds, and the zero-violations caveat.
 */
export function SafetyBound({ safety, limit, layout = "cards" }: SafetyBoundProps) {
  const counts = (
    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-text-muted">
      <span className="font-semibold text-text-primary">
        {formatCount(safety.violations)} violations
      </span>
      <span aria-hidden="true">·</span>
      <span>{formatCount(safety.runs)} runs</span>
      <span aria-hidden="true">·</span>
      <span>{formatCount(safety.scenarios)} scenarios</span>
      <span aria-hidden="true">·</span>
      <span>{formatRate(safety.confidence)} confidence</span>
      <span aria-hidden="true">·</span>
      <span>
        Basis:{" "}
        {safety.basis === "held_out" ? (
          <span className="font-medium text-text-primary">held-out runs</span>
        ) : (
          <SearchEstimate />
        )}
      </span>
    </div>
  );

  const decidingScope =
    safety.deciding_scope === "population" ? safety.population : safety.scenario_set;
  const exceedsLimit =
    typeof limit === "number" && Number.isFinite(limit) && decidingScope.upper > limit;

  const caveat = safety.violations === 0 ? (
    <p className="text-xs italic text-text-muted">
      {RECOMMENDATION_WORDING.ZERO_VIOLATIONS}
    </p>
  ) : null;

  if (layout === "chart") {
    return (
      <div className={cn("space-y-3")}>
        {counts}
        <RateBoundEChart
          name="violation_rate"
          label={metricLabel("violation_rate")}
          boundLabel={rateBoundLabel("violation_rate")}
          limit={limit}
          scenarioSet={safety.scenario_set}
          population={safety.population}
          decidingScope={safety.deciding_scope}
        />
        {caveat}
      </div>
    );
  }

  const echartBlock = (
    <RateBoundEChart
      name="violation_rate"
      label={metricLabel("violation_rate")}
      boundLabel={rateBoundLabel("violation_rate")}
      limit={limit}
      scenarioSet={safety.scenario_set}
      population={safety.population}
      decidingScope={safety.deciding_scope}
      zoomToBounds
      hideTable
      // The chart gutter is the only scope readout on Overview; the report
      // pages show the weights line on their ScopeBounds cards instead.
      showUnequalNote={layout === "inline"}
      height={layout === "inline" ? 124 : 156}
    />
  );

  const scopeBoundsBlock = (
    <ScopeBounds
      boundLabel={rateBoundLabel("violation_rate")}
      limit={limit}
      scenarioSet={safety.scenario_set}
      population={safety.population}
      decidingScope={safety.deciding_scope}
      format={formatRate}
      layout="cards"
    />
  );

  const footNote =
    typeof limit === "number" && Number.isFinite(limit) ? (
      <p className="text-xs text-text-muted">
        {exceedsLimit
          ? `The deciding upper bound exceeds the ${formatRate(limit)} rule-break limit.`
          : `The deciding upper bound is within the ${formatRate(limit)} rule-break limit.`}
      </p>
    ) : null;

  if (layout === "inline") {
    // The chart gutter already names both scopes, their n/k and the deciding
    // badge, so a second ScopeBounds readout would only repeat them.
    return (
      <div data-scope-bounds className="space-y-2">
        {counts}
        <p className="text-xs font-semibold uppercase tracking-wider text-text-secondary">
          {rateBoundLabel("violation_rate")}
        </p>
        {echartBlock}
        {caveat}
        {footNote}
      </div>
    );
  }

  return (
    <Panel className="space-y-3 rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
      {counts}
      {echartBlock}
      {scopeBoundsBlock}
      <div className="space-y-1 border-t border-border-hairline pt-2">
        {caveat}
        {footNote}
      </div>
    </Panel>
  );
}
