/**
 * Display labels for the known API metric identifiers (design A3). Any other
 * name (custom metric, option, fact, scenario id) is shown raw.
 */
const METRIC_LABELS: Record<string, string> = {
  correctness: "Correctness",
  consistency: "Consistency",
  violation_rate: "Violation rate",
  calls_per_run: "Calls per run",
  cost_per_run_usd: "Cost per run",
  monthly_cost_usd: "Monthly cost",
  latency_mean_s: "Mean latency",
  latency_p95_s: "P95 latency",
  net_value_per_month: "Net value per month",
};

export function metricLabel(name: string): string {
  return METRIC_LABELS[name] ?? name;
}
