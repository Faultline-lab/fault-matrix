import type { components } from "../../../api/schema";
import { formatMoney, formatSeconds } from "../../../lib/format";
import type { Domain } from "../../../lib/charts";

/**
 * Chart geometry and text for the configuration detail charts (B2
 * distribution, B4 per-scenario box plots, A8a scenario × seed grid). These
 * functions only map API values to positions and labels; they never derive a
 * statistic.
 */

type Percentiles = components["schemas"]["Percentiles"];
type ScenarioSummary = components["schemas"]["ScenarioSummary"];
type RecordView = components["schemas"]["RecordView"];

/** "p50 0.59 s · p90 0.64 s · p95 0.65 s · p99 0.67 s (n=56)" */
export function percentileLine(
  percentiles: Percentiles | null | undefined,
  format: (value: number) => string
): string {
  if (!percentiles) return "unknown";
  return `p50 ${format(percentiles.p50)} · p90 ${format(percentiles.p90)} · p95 ${format(
    percentiles.p95
  )} · p99 ${format(percentiles.p99)} (n=${percentiles.n})`;
}

export type { Domain };

/** One axis over every five-number summary that has usable latencies. */
export function latencyDomain(summaries: ScenarioSummary[]): Domain | null {
  const values: number[] = [];
  for (const summary of summaries) {
    if (!summary.latency_s) continue;
    values.push(
      summary.latency_s.min,
      summary.latency_s.q1,
      summary.latency_s.median,
      summary.latency_s.q3,
      summary.latency_s.max,
      ...summary.outliers
    );
  }
  if (values.length === 0) return null;
  return [Math.min(...values), Math.max(...values)];
}

export type OutcomeKind = "success" | "failure" | "violation" | "error";

export function outcomeKind(run: RecordView): OutcomeKind {
  if (run.error !== null) return "error";
  if (run.violation === 1) return "violation";
  if (run.success === 1) return "success";
  return "failure";
}

export const OUTCOME_GLYPH: Record<OutcomeKind, string> = {
  success: "✓",
  failure: "✗",
  violation: "⚠",
  error: "⚡",
};

export interface OutcomeRow {
  scenario: string;
  cells: Array<RecordView | null>;
}

/**
 * One table's worth of cells: a phase of the benchmark and the API's scenario
 * order for it. `phase` is null when the results file lists neither a race nor
 * a held-out scenario set.
 */
export interface OutcomeGroup {
  phase: "race" | "held_out" | null;
  scenarios: string[];
  seeds: number[];
  rows: OutcomeRow[];
}

/** The tooltip of a cell with no run in the complete run list. */
export const NOT_RUN_TOOLTIP = "no run with this scenario and seed in the results file";

/**
 * Groups the configuration's runs by evaluation phase, using the inputs'
 * scenario lists for the rows and order. One pass builds the lookup, so the
 * cells cost O(scenarios x seeds), not O(scenarios x seeds x runs).
 */
export function outcomeGroups(
  runs: RecordView[],
  race: string[],
  heldOut: string[]
): OutcomeGroup[] {
  const byCell = new Map<string, RecordView>();
  const seedsByScenario = new Map<string, Set<number>>();
  const scenariosInRuns: string[] = [];

  for (const run of runs) {
    byCell.set(`${run.scenario}\u0000${run.seed}`, run);
    let seeds = seedsByScenario.get(run.scenario);
    if (!seeds) {
      seeds = new Set<number>();
      seedsByScenario.set(run.scenario, seeds);
      scenariosInRuns.push(run.scenario);
    }
    seeds.add(run.seed);
  }

  const group = (
    phase: OutcomeGroup["phase"],
    scenarios: string[]
  ): OutcomeGroup | null => {
    // A phase the inputs list is a group even before it has a run: the caller
    // shows it as "not run", so an unconfirmed phase can never vanish.
    if (scenarios.length === 0) return null;
    const seeds = [
      ...new Set(scenarios.flatMap((scenario) => [...(seedsByScenario.get(scenario) ?? [])])),
    ].sort((a, b) => a - b);
    return {
      phase,
      scenarios,
      seeds,
      rows: scenarios.map((scenario) => ({
        scenario,
        cells: seeds.map((seed) => byCell.get(`${scenario}\u0000${seed}`) ?? null),
      })),
    };
  };

  const listed = new Set([...race, ...heldOut]);
  const groups: OutcomeGroup[] = [];
  const unlisted: string[] = [];
  if (race.length === 0 && heldOut.length === 0) {
    unlisted.push(...scenariosInRuns);
  } else {
    const raceGroup = group("race", race);
    if (raceGroup) groups.push(raceGroup);
    const heldGroup = group("held_out", heldOut);
    if (heldGroup) groups.push(heldGroup);
    unlisted.push(...scenariosInRuns.filter((scenario) => !listed.has(scenario)));
  }
  const unlistedGroup = group(null, unlisted);
  if (unlistedGroup) groups.push(unlistedGroup);

  return groups;
}

/** The cell's accessible name: every value the run carries. */
export function outcomeDetail(run: RecordView): string {
  const parts = [
    `${run.scenario}, seed ${run.seed}`,
    run.error === null ? "no runner error" : `runner error ${run.error}`,
    `success ${run.success}`,
    `violation ${run.violation}`,
    `calls ${run.calls}`,
    run.cost_usd === null ? "cost unknown" : `cost ${formatMoney(run.cost_usd)}`,
    run.latency_s === null ? "latency unknown" : `latency ${formatSeconds(run.latency_s)}`,
    run.checks_fired.length > 0 ? `checks fired ${run.checks_fired.join(", ")}` : "no checks fired",
  ];
  return parts.join(" · ");
}
