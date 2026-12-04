import { describe, it, expect } from "vitest";
import type { components } from "../../../api/schema";
import {
  funnelStages,
  racingRows,
  racingSummary,
  heatmapDetail,
  heatmapFill,
  heatmapMix,
  HEATMAP_MAX_MIX,
  HEATMAP_MIN_MIX,
} from "./builders";

type Counts = components["schemas"]["Counts"];
type RacingRound = components["schemas"]["RacingRound"];
type ScenarioMatrixCell = components["schemas"]["ScenarioMatrixCell"];

/** The toy3 run's counts (examples/toy). */
const TOY_COUNTS: Counts = {
  combinations: 625,
  configurations: 350,
  held_out_scenarios: 12,
  incompatible_smoke: 15,
  race_scenarios: 28,
  removed_by_exclude: 25,
  removed_by_fact_must: [{ count: 250, rule: "residency in [onprem, eu]" }],
  runs_cached: 0,
  runs_confirm: 72,
  runs_race: 18760,
  runs_started: 18847,
};

/** The toy3 run's racing_rounds: four rounds, no configuration eliminated. */
const TOY_ROUNDS: RacingRound[] = [
  { round: 1, scenarios_so_far: 5, alive_before: 335, eliminated: {}, alive_after: 335 },
  { round: 2, scenarios_so_far: 10, alive_before: 335, eliminated: {}, alive_after: 335 },
  { round: 3, scenarios_so_far: 20, alive_before: 335, eliminated: {}, alive_after: 335 },
  { round: 4, scenarios_so_far: 28, alive_before: 335, eliminated: {}, alive_after: 335 },
];

describe("funnelStages (chart A6)", () => {
  it("maps every stage to the API's own count, in the search's order", () => {
    const stages = funnelStages(TOY_COUNTS, 335);
    expect(stages.map((stage) => [stage.key, stage.value, stage.removal])).toEqual([
      ["combinations", 625, false],
      ["fact-must-0", 250, true],
      ["exclude", 25, true],
      ["configurations", 350, false],
      ["smoke", 15, true],
      ["raced", 335, false],
      ["confirm", 72, false],
    ]);
    expect(stages[1]?.detail).toBe("residency in [onprem, eu]");
    expect(stages[6]?.detail).toBe("12 held-out scenarios");
  });

  it("counts configurations up to the race and runs only from confirmation on", () => {
    const stages = funnelStages(TOY_COUNTS, 335);
    expect(stages.filter((stage) => stage.unit === "configurations").map((stage) => stage.key)).toEqual([
      "combinations",
      "fact-must-0",
      "exclude",
      "configurations",
      "smoke",
      "raced",
    ]);
    expect(stages.filter((stage) => stage.unit === "runs").map((stage) => stage.key)).toEqual([
      "confirm",
    ]);
  });

  it("keeps every fact-must rule as its own stage and never sums them", () => {
    const counts: Counts = {
      ...TOY_COUNTS,
      removed_by_fact_must: [
        { count: 200, rule: "residency in [onprem, eu]" },
        { count: 50, rule: "tier in [1]" },
      ],
    };
    const stages = funnelStages(counts, null);
    expect(stages.filter((stage) => stage.removal && stage.key !== "exclude" && stage.key !== "smoke")).toMatchObject([
      { key: "fact-must-0", value: 200 },
      { key: "fact-must-1", value: 50 },
    ]);
    // No raced stage without the API's racing_rounds number.
    expect(stages.some((stage) => stage.key === "raced")).toBe(false);
  });

  it("accepts the numeric removed_by_fact_must form", () => {
    const stages = funnelStages({ ...TOY_COUNTS, removed_by_fact_must: 250 }, 335);
    expect(stages[1]).toMatchObject({ key: "fact-must", value: 250, removal: true });
  });
});

describe("racingRows (chart B5)", () => {
  it("returns one row per round with the toy3 survivors and no eliminations", () => {
    const { rows, allEmpty } = racingRows(TOY_ROUNDS);
    expect(rows.map((row) => [row.round, row.aliveBefore, row.aliveAfter])).toEqual([
      [1, 335, 335],
      [2, 335, 335],
      [3, 335, 335],
      [4, 335, 335],
    ]);
    expect(rows.every((row) => row.eliminated.length === 0)).toBe(true);
    expect(allEmpty).toBe(true);
  });

  it("says exactly that no configuration is eliminated when every round is empty", () => {
    const summary = racingSummary(racingRows(TOY_ROUNDS));
    expect(summary).toContain("No configuration is eliminated in any racing round.");
    expect(summary).toContain("Round 4: 335 alive before, 335 alive after");
  });

  it("lists eliminations by the API's own reason words when a round eliminates", () => {
    const rounds: RacingRound[] = [
      {
        round: 1,
        scenarios_so_far: 5,
        alive_before: 335,
        eliminated: { "lost to leader": 2 },
        alive_after: 333,
      },
    ];
    const data = racingRows(rounds);
    expect(data.allEmpty).toBe(false);
    expect(data.rows[0]?.eliminated).toEqual([{ reason: "lost to leader", count: 2 }]);
    expect(racingSummary(data)).toContain("eliminated lost to leader 2");
    expect(racingSummary(data)).not.toContain("No configuration is eliminated");
  });

  it("names the rounds instead of counting them (rule h: no browser count)", () => {
    const summary = racingSummary(racingRows(TOY_ROUNDS));
    expect(summary).not.toMatch(/Racing rounds: \d/);
    expect(summary).toContain("Round 1: 335 alive before, 335 alive after");
  });

  it("has no rows when the results file carries no racing rounds", () => {
    const data = racingRows(null);
    expect(data.rows).toEqual([]);
    expect(racingSummary(data)).toBe("No racing rounds in this result.");
  });
});

describe("scenario heatmap cells", () => {
  const cell: ScenarioMatrixCell = {
    runs: 2,
    successes: 2,
    violations: 0,
    errors: 0,
    success_rate: 1,
  };

  it("carries the success rate and the API's counts in one text", () => {
    expect(heatmapDetail(cell)).toBe(
      "success rate 100.0% · runs 2, successes 2, violations 0, errors 0"
    );
  });

  it("says unknown, not zero, for a null success rate", () => {
    expect(heatmapDetail({ ...cell, success_rate: null, runs: 1, successes: 0, errors: 1 })).toBe(
      "success rate unknown · runs 1, successes 0, violations 0, errors 1"
    );
  });

  it("turns the rate into a sequential fill step and leaves null unfilled", () => {
    expect(heatmapFill(1)).toBe(100);
    expect(heatmapFill(0.5)).toBe(50);
    expect(heatmapFill(0)).toBe(0);
    expect(heatmapFill(null)).toBeNull();
  });

  it("draws the fill step on a ramp that starts above the bare surface", () => {
    expect(heatmapMix(null)).toBeNull();
    expect(heatmapMix(0)).toBe(HEATMAP_MIN_MIX);
    expect(heatmapMix(50)).toBe(38);
    expect(heatmapMix(100)).toBe(HEATMAP_MAX_MIX);
    expect(HEATMAP_MIN_MIX).toBeGreaterThan(0);
    expect(HEATMAP_MAX_MIX).toBeGreaterThan(HEATMAP_MIN_MIX);
  });
});
