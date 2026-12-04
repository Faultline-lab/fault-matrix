import React from "react";
import type { ResultsResponse } from "../api/queries";
import { formatCount, formatRate } from "../lib/format";
import { metricLabel } from "../lib/labels";
import { rateBoundLabel, rateLimitLabel, scopeLabel } from "../lib/wording";
import { Badge } from "./ui/badge";
import { MustStatus } from "./honesty/MustStatus";
import { UnknownValue } from "./honesty/UnknownValue";
import { ScrollRegion } from "./ui/scroll-region";

/** The held-out needs table (report-only): one component for every page. */
export function HeldOutNeeds({ results }: { results: ResultsResponse }) {
  return (
    <div className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs">
      <ScrollRegion label="Held-out needs table">
        <table className="w-full min-w-[760px] border-collapse text-left text-xs">
          <caption className="sr-only">Held-out needs</caption>
          <thead>
            <tr className="bg-surface-raised text-[9px] font-semibold uppercase tracking-[0.075em] text-text-muted">
              <th
                scope="col"
                className="sticky left-0 z-[1] bg-surface-raised py-2 pl-5 pr-4"
              >
                Metric
              </th>
              <th scope="col" className="py-2 px-4">Limit</th>
              <th scope="col" className="py-2 px-4">Scope</th>
              <th scope="col" className="py-2 px-4">Status</th>
              <th scope="col" className="py-2 px-4">Bound</th>
              <th scope="col" className="py-2 px-4">Runs needed</th>
              <th scope="col" className="py-2 pl-4 pr-5">Note</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-hairline font-mono tabular-nums">
            {results.holdout_needs.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-4 text-center font-sans text-text-muted">
                  No held-out needs recorded
                </td>
              </tr>
            ) : (
              results.holdout_needs.map((need, index) => (
                <tr key={`${need.metric}-${index}`} className="group h-[44px] hover:bg-surface-raised">
                  <th
                    scope="row"
                    title={need.metric}
                    className="sticky left-0 z-[1] bg-surface py-1.5 pl-5 pr-4 font-sans text-xs font-semibold text-text-primary group-hover:bg-surface-raised"
                  >
                    {metricLabel(need.metric)}
                  </th>
                  <td className="py-1.5 px-4 whitespace-nowrap text-text-secondary">
                    {rateLimitLabel(need.metric)} {formatRate(need.limit)}
                  </td>
                  <td className="whitespace-nowrap py-1.5 px-4 font-sans text-text-secondary">
                    <span className="inline-flex flex-wrap items-center gap-2">
                      {need.scope_label || scopeLabel(need.scope) || "unknown"}
                      {/* HoldoutNeed.scope is the deciding scope (schema.d.ts). */}
                      <Badge
                        variant="info"
                        className="text-2xs font-bold uppercase tracking-wider"
                      >
                        deciding
                      </Badge>
                    </span>
                  </td>
                  <td className="py-1.5 px-4 font-sans">
                    <MustStatus status={need.status} />
                  </td>
                  <td className="whitespace-nowrap py-1.5 px-4 text-text-secondary">
                    {rateBoundLabel(need.metric)} [{formatRate(need.lower)}, {formatRate(need.upper)}]
                  </td>
                  <td className="py-1.5 px-4 whitespace-nowrap text-text-secondary">
                    {need.needed !== null && need.needed !== undefined ? (
                      `${formatCount(need.needed)} ${need.unit}`
                    ) : (
                      <UnknownValue reason={need.note} />
                    )}
                  </td>
                  <td className="py-1.5 pl-4 pr-5 font-sans text-text-secondary">
                    {need.note === null || need.note === undefined ? (
                      <UnknownValue />
                    ) : (
                      need.note
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </ScrollRegion>
    </div>
  );
}
