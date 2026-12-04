import type { components } from "./api/schema";

/** Read array element i, throwing if missing (noUncheckedIndexedAccess in tests). */
export function at<T>(a: readonly T[], i: number): T {
  const v = a[i];
  if (v === undefined) throw new Error("missing index " + i);
  return v;
}

/** Latency and cost percentiles for a fixture run set. */
export function testDistribution(): components["schemas"]["Distribution"] {
  return {
    cost_usd: { n: 20, min: 0.001, p50: 0.003, p90: 0.006, p95: 0.007, p99: 0.009, max: 0.01 },
    latency_s: { n: 20, min: 1.2, p50: 1.8, p90: 2.4, p95: 2.7, p99: 3.1, max: 3.4 },
  };
}
