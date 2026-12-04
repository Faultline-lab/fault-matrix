export type ProvisionalReason = "budget_stop" | "changed_demand" | null;

export const PROVISIONAL_TEXT = {
  budget_stop: "Provisional: the search stopped at its budget before it finished. Run fault-matrix run again to continue from the cache.",
  changed_demand: "Provisional: the demand differs from the one that was searched.",
  null: "Provisional: reason unknown.",
} as const;

export function getProvisionalText(reason?: ProvisionalReason | string | null): string {
  if (reason === "budget_stop" || reason === "changed_demand") {
    return PROVISIONAL_TEXT[reason];
  }
  return PROVISIONAL_TEXT.null;
}

export const RECOMMENDATION_WORDING = {
  REPORT_ONLY: "report only: it does not change the recommendation",
  ZERO_VIOLATIONS: "Zero violations seen is not zero risk",
  NO_RUNS_SAFETY: "no runs for a recommended or incumbent configuration",
  NO_CONFIRMATION_RUN: "No confirmation was run.",
  NO_CONFIRMATION_SCORECARD_PREFIX: "No confirmation scorecard: ",
  NO_COMPARED_CANDIDATE: "the results file does not name the compared candidate",
} as const;

/** The honesty label of held-out confirmation numbers (rule b's counterpart). */
export const HELD_OUT_LABEL = "held-out (confirmation runs only)";

/**
 * Every rate bound is a bound on the BAD-EVENT share (src/fault_matrix/cli.py
 * `_rate_bound_label`): only violation_rate's bound is the metric itself;
 * correctness and latency_p95_s bounds are failure rates, so calling them
 * "bound" invites reading them as the metric.
 */
export function rateBoundLabel(metric: string): string {
  return metric === "violation_rate" ? "bound" : "failure-rate bound";
}

/** The same label for the limit column ("failure-rate limit 15.0%"). */
export function rateLimitLabel(metric: string): string {
  return metric === "violation_rate" ? "limit" : "failure-rate limit";
}

/** The API's labels for a demand's raw scope enum (ScopeBound.label's wording). */
export const SCOPE_LABELS = {
  scenario_set: "on your scenario set",
  population: "on tasks like these",
} as const;

export function scopeLabel(scope: string | null | undefined): string | null {
  if (scope === "scenario_set" || scope === "population") {
    return SCOPE_LABELS[scope];
  }
  return null;
}

