import type { components } from "../../../api/schema";
import { formatRate } from "../../../lib/format";

/**
 * Chart geometry and text for the search-log charts (A6 funnel, B5 racing,
 * scenario heatmap). These functions only map API values to positions and
 * labels; they never derive a statistic, difference or total.
 */

type Counts = components["schemas"]["Counts"];
type RacingRound = components["schemas"]["RacingRound"];
type ScenarioMatrixCell = components["schemas"]["ScenarioMatrixCell"];

export interface FunnelStage {
  key: string;
  label: string;
  /** The API's own rule text (fact must) or count context, or null. */
  detail: string | null;
  value: number | null;
  /** True for a stage that removes combinations from the funnel. */
  removal: boolean;
  /** What the count counts: the funnel mixes configurations and runs. */
  unit: "configurations" | "runs";
}

/** Every funnel stage is one integer the API returns, in the search's order. */
export function funnelStages(
  counts: Counts,
  racedConfigurationCount: number | null
): FunnelStage[] {
  const stages: FunnelStage[] = [
    {
      key: "combinations",
      label: "Matrix product",
      detail: null,
      value: counts.combinations,
      removal: false,
      unit: "configurations",
    },
  ];

  const factMust = counts.removed_by_fact_must;
  if (Array.isArray(factMust)) {
    factMust.forEach((entry, index) => {
      const count = entry.count;
      stages.push({
        key: `fact-must-${index}`,
        label: "Fact must exclusions",
        detail: typeof entry.rule === "string" ? entry.rule : null,
        value: typeof count === "number" && Number.isFinite(count) ? count : null,
        removal: true,
        unit: "configurations",
      });
    });
  } else {
    stages.push({
      key: "fact-must",
      label: "Fact must exclusions",
      detail: null,
      value: factMust,
      removal: true,
      unit: "configurations",
    });
  }

  stages.push(
    {
      key: "exclude",
      label: "Matrix rule exclusions",
      detail: null,
      value: counts.removed_by_exclude,
      removal: true,
      unit: "configurations",
    },
    {
      key: "configurations",
      label: "Planned configurations",
      detail: null,
      value: counts.configurations,
      removal: false,
      unit: "configurations",
    },
    {
      key: "smoke",
      label: "Smoke incompatible",
      detail: null,
      value: counts.incompatible_smoke,
      removal: true,
      unit: "configurations",
    }
  );

  if (racedConfigurationCount !== null) {
    stages.push({
      key: "raced",
      label: "Raced configurations",
      detail: `${counts.race_scenarios} race scenarios`,
      value: racedConfigurationCount,
      removal: false,
      unit: "configurations",
    });
  }

  stages.push({
    key: "confirm",
    label: "Confirmation runs",
    detail: `${counts.held_out_scenarios} held-out scenarios`,
    value: counts.runs_confirm,
    removal: false,
    unit: "runs",
  });

  return stages;
}

export interface RacingRoundRow {
  round: number;
  scenariosSoFar: number;
  aliveBefore: number;
  aliveAfter: number;
  eliminated: Array<{ reason: string; count: number }>;
}

export interface RacingData {
  rows: RacingRoundRow[];
  /** True when no round eliminated anything (the toy3 run). */
  allEmpty: boolean;
}

export function racingRows(rounds: RacingRound[] | null): RacingData {
  const rows = (rounds ?? []).map((round) => ({
    round: round.round,
    scenariosSoFar: round.scenarios_so_far,
    aliveBefore: round.alive_before,
    aliveAfter: round.alive_after,
    eliminated: Object.entries(round.eliminated).map(([reason, count]) => ({
      reason,
      count,
    })),
  }));
  return { rows, allEmpty: rows.every((row) => row.eliminated.length === 0) };
}

export function racingSummary({ rows, allEmpty }: RacingData): string {
  if (rows.length === 0) return "No racing rounds in this result.";
  const parts = rows.map((row) => {
    const eliminated = row.eliminated.length
      ? `, eliminated ${row.eliminated.map((item) => `${item.reason} ${item.count}`).join(", ")}`
      : "";
    return `Round ${row.round}: ${row.aliveBefore} alive before, ${row.aliveAfter} alive after${eliminated}.`;
  });
  const emptyRemark = allEmpty
    ? " No configuration is eliminated in any racing round."
    : "";
  return `Racing rounds. ${parts.join(" ")}${emptyRemark}`;
}

/** The cell's hover/focus text: the API's success rate and integer counts. */
export function heatmapDetail(cell: ScenarioMatrixCell): string {
  const rate =
    cell.success_rate === null
      ? "success rate unknown"
      : `success rate ${formatRate(cell.success_rate)}`;
  return `${rate} · runs ${cell.runs}, successes ${cell.successes}, violations ${cell.violations}, errors ${cell.errors}`;
}

/** The tooltip of a scenario the API returned no cell for: no run at all, not an unknown rate. */
export const NO_RUN_TOOLTIP = "no run with this scenario in the results file";

/** Sequential fill step, 0..100, or null when the API has no rate. */
export function heatmapFill(rate: number | null): number | null {
  if (rate === null) return null;
  return Math.round(Math.max(0, Math.min(1, rate)) * 100);
}

/**
 * The fill ramp's mix bounds, in percent of the recommended chart colour. The
 * lightest fill is deliberately not the bare surface (a 0% cell must still read
 * as a filled cell); the darkest keeps the cell's own text at 4.5:1.
 */
export const HEATMAP_MIN_MIX = 20;
export const HEATMAP_MAX_MIX = 55;

/** The fill step as the colour mix the cell and the legend draw. */
export function heatmapMix(fill: number | null): number | null {
  if (fill === null) return null;
  return Math.round(HEATMAP_MIN_MIX + (fill / 100) * (HEATMAP_MAX_MIX - HEATMAP_MIN_MIX));
}
