import React from "react";
import {
  formatInterval,
  formatIntervalParts,
  formatMetric,
} from "../../lib/format";
import { UnknownValue } from "./UnknownValue";
import type { components } from "../../api/schema";
import { cn } from "../../lib/cn";

type MetricValue = components["schemas"]["MetricValue"];
type MetricInfo = components["schemas"]["MetricInfo"];

export interface IntervalValueProps {
  metric: MetricValue | null | undefined;
  info?: MetricInfo | null;
  className?: string;
  /** Point estimate on one line, the interval on the next (narrow columns). */
  stacked?: boolean;
}

/**
 * Enforces Product Rule e:
 * Every interval is shown with its point estimate, as `0.82 [0.76, 0.87]`
 * in the metric's own format, for example `82.0% [76.0%, 87.0%]`.
 * When value is null, renders <UnknownValue>.
 * When interval is null, shows point alone.
 * When interval_kind is "rate_bound" and scope_label is set, shows the scope label next to it.
 */
export function IntervalValue({
  metric,
  info,
  className,
  stacked = false,
}: IntervalValueProps) {
  if (
    !metric ||
    metric.value === null ||
    metric.value === undefined ||
    typeof metric.value !== "number" ||
    !Number.isFinite(metric.value)
  ) {
    return <UnknownValue className={className} />;
  }

  const pointFmt = (x: number | null | undefined) => formatMetric(x, info);

  if (!metric.interval || metric.interval.length < 2) {
    return <span className={cn("font-mono tabular-nums", className)}>{pointFmt(metric.value)}</span>;
  }

  const text = formatInterval(metric.value, metric.interval, pointFmt);

  const showScopeLabel =
    metric.interval_kind === "rate_bound" && Boolean(metric.scope_label);

  if (stacked) {
    const parts = formatIntervalParts(metric.value, metric.interval, pointFmt);
    if (parts.interval !== null) {
      return (
        <span className={cn("font-mono tabular-nums", className)}>
          <span className="block">{parts.point}</span>{" "}
          <span className="block">
            {parts.interval}
            {showScopeLabel && (
              <span className="ml-1.5 text-xs text-text-muted ">
                ({metric.scope_label})
              </span>
            )}
          </span>
        </span>
      );
    }
  }

  return (
    <span className={cn("font-mono tabular-nums", className)}>
      <span>{text}</span>
      {showScopeLabel && (
        <span className="ml-1.5 text-xs text-text-muted ">
          ({metric.scope_label})
        </span>
      )}
    </span>
  );
}
