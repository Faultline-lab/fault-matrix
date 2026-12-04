import React from "react";
import { formatRate } from "../../lib/format";
import { metricLabel } from "../../lib/labels";
import { rateBoundLabel } from "../../lib/wording";
import { MustStatus } from "./MustStatus";
import { ScopeBounds } from "./ScopeBounds";
import type { ResultsResponse } from "../../lib/recommendation";

export interface RateNeedsProps {
  rateNeeds: NonNullable<ResultsResponse["headline"]>["rate_needs"];
  /** See ScopeBounds: "inline" for the Overview summary, "cards" for the report pages. */
  layout?: "cards" | "inline";
}

/**
 * Every held-out rate need with both scopes and the deciding mark (Product Rule a).
 * The Overview and Release Assurance render the same block, so it is one component.
 */
export function RateNeeds({ rateNeeds, layout = "cards" }: RateNeedsProps) {
  return (
    <div className="space-y-4">
      {Object.entries(rateNeeds).map(([name, need]) => (
        <div key={name} className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <span title={name} className="text-sm font-medium text-text-primary">
              {metricLabel(name)}
            </span>
            <MustStatus status={need.status} />
          </div>
          <ScopeBounds
            boundLabel={rateBoundLabel(name)}
            limit={need.limit}
            scenarioSet={need.scenario_set}
            population={need.population}
            decidingScope={need.deciding_scope}
            format={formatRate}
            layout={layout}
          />
        </div>
      ))}
    </div>
  );
}
