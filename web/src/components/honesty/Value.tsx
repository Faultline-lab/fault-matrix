import React from "react";
import { formatMetric } from "../../lib/format";
import { UnknownValue } from "./UnknownValue";
import type { components } from "../../api/schema";

type MetricInfo = components["schemas"]["MetricInfo"];

export interface ValueProps {
  value: number | null | undefined;
  info?: MetricInfo | null;
  reason?: string | null;
  className?: string;
}

/**
 * Enforces Product Rule c & h:
 * Formats a metric with formatMetric, or delegates to <UnknownValue> if null or undefined.
 * Never renders 0, "-", blank or "$0.00" for missing values.
 */
export function Value({ value, info, reason, className }: ValueProps) {
  if (value === null || value === undefined || typeof value !== "number" || !Number.isFinite(value)) {
    return <UnknownValue reason={reason} className={className} />;
  }

  return <span className={className}>{formatMetric(value, info)}</span>;
}
