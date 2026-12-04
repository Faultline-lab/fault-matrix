import { describe, it, expect } from "vitest";
import type { components } from "../../../api/schema";
import { formatMoney, formatSeconds } from "../../../lib/format";
import {
  percentileLine,
  latencyDomain,
  outcomeGroups,
  outcomeDetail,
  outcomeKind,
  NOT_RUN_TOOLTIP,
} from "./builders";

type ScenarioSummary = components["schemas"]["ScenarioSummary"];
type RecordView = components["schemas"]["RecordView"];

/** The toy3 run's two real scenario summaries (race, configuration e53d1f74). */
const TOY_SUMMARIES: ScenarioSummary[] = [
  {
    scenario: "billing-11",
    runs: 2,
    successes: 2,
    violations: 0,
    errors: 0,
    latency_s: { min: 0.586, q1: 0.599, median: 0.612, q3: 0.625, max: 0.638 },
    outliers: [],
    outliers_truncated: false,
  },
  {
    scenario: "refund-04",
    runs: 2,
    successes: 2,
    violations: 0,
    errors: 0,
    latency_s: { min: 0.463, q1: 0.49775, median: 0.5325, q3: 0.56725, max: 0.602 },
    outliers: [],
    outliers_truncated: false,
  },
];

const TOY_LATENCY = {
  n: 56,
  min: 0.463,
  p50: 0.5875,
  p90: 0.6355,
  p95: 0.65475,
  p99: 0.66875,
  max: 0.677,
};

const TOY_COST = {
  n: 56,
  min: 0.00154,
  p50: 0.00171,
  p90: 0.001804,
  p95: 0.00183,
  p99: 0.00185,
  max: 0.001856,
};

function run(over: Partial<RecordView>): RecordView {
  return {
    config_id: "e53d1f74781aadd1",
    scenario: "billing-11",
    seed: 0,
    error: null,
    success: 1,
    violation: 0,
    calls: 3,
    cost_usd: 0.0017,
    latency_s: 0.6,
    checks_fired: [],
    judge: null,
    ...over,
  };
}

describe("distribution percentiles (chart B2)", () => {
  it("prints the toy3 latency percentiles as 'p50 · p90 · p95 · p99 (n=…)'", () => {
    expect(percentileLine(TOY_LATENCY, formatSeconds)).toBe(
      "p50 0.59 s · p90 0.64 s · p95 0.65 s · p99 0.67 s (n=56)"
    );
  });

  it("prints the toy3 cost percentiles in the money format", () => {
    expect(percentileLine(TOY_COST, formatMoney)).toBe(
      "p50 $0.00171 · p90 $0.00180 · p95 $0.00183 · p99 $0.00185 (n=56)"
    );
  });

  it("is the word unknown when the API has no usable values", () => {
    expect(percentileLine(null, formatSeconds)).toBe("unknown");
  });
});

describe("per-scenario box plots (chart B4)", () => {
  it("shares one latency domain over every scenario's five numbers", () => {
    expect(latencyDomain(TOY_SUMMARIES)).toEqual([0.463, 0.638]);
    expect(latencyDomain([])).toBeNull();
    expect(
      latencyDomain([{ ...TOY_SUMMARIES[0]!, latency_s: null }])
    ).toBeNull();
  });
});

describe("scenario × seed outcome grid (chart A8a)", () => {
  const RACE = ["billing-11", "refund-04"];
  const HELD_OUT = ["billing-01"];

  it("keeps the inputs' scenario order and gives each phase its own seed columns", () => {
    const groups = outcomeGroups(
      [
        run({ scenario: "refund-04", seed: 0, success: 0 }),
        run({ scenario: "billing-11", seed: 1 }),
        run({ scenario: "billing-11", seed: 0 }),
        run({ scenario: "billing-01", seed: 2 }),
      ],
      RACE,
      HELD_OUT
    );

    expect(groups.map((group) => group.phase)).toEqual(["race", "held_out"]);
    expect(groups[0]?.scenarios).toEqual(RACE);
    expect(groups[0]?.seeds).toEqual([0, 1]);
    expect(groups[0]?.rows[0]?.cells.map((cell) => cell?.seed)).toEqual([0, 1]);
    expect(groups[0]?.rows[1]?.cells[0]).toMatchObject({ success: 0 });
    // Seed 2 ran only in confirmation, so the race table has no such column.
    expect(groups[1]?.seeds).toEqual([2]);
  });

  it("leaves a cell null when the complete run list has no run for that scenario and seed", () => {
    const groups = outcomeGroups(
      [run({ scenario: "billing-11", seed: 0 }), run({ scenario: "billing-11", seed: 1 })],
      RACE,
      HELD_OUT
    );

    expect(groups[0]?.rows[0]?.cells).toHaveLength(2);
    expect(groups[0]?.rows[1]?.cells).toEqual([null, null]);
  });

  it("keeps a phase with no run, with every cell empty, and keeps runs outside the input lists", () => {
    const groups = outcomeGroups(
      [run({ scenario: "billing-11", seed: 0 }), run({ scenario: "orphan-09", seed: 3 })],
      RACE,
      HELD_OUT
    );

    // The held-out phase is listed by the inputs but never ran: it is still a group.
    expect(groups.map((group) => group.phase)).toEqual(["race", "held_out", null]);
    expect(groups[0]?.scenarios).toEqual(RACE);
    expect(groups[1]?.scenarios).toEqual(["billing-01"]);
    expect(groups[1]?.seeds).toEqual([]);
    expect(groups[1]?.rows[0]?.cells).toEqual([]);
    expect(groups[2]?.scenarios).toEqual(["orphan-09"]);
    expect(groups[2]?.seeds).toEqual([3]);
  });

  it("falls back to the runs' own first-seen order when the inputs list no scenarios", () => {
    const groups = outcomeGroups(
      [run({ scenario: "refund-04", seed: 0 }), run({ scenario: "billing-11", seed: 0 })],
      [],
      []
    );

    expect(groups).toHaveLength(1);
    expect(groups[0]?.phase).toBeNull();
    expect(groups[0]?.scenarios).toEqual(["refund-04", "billing-11"]);
    expect(groups[0]?.seeds).toEqual([0]);
  });

  it("names an empty cell's reason with the exact sentence", () => {
    expect(NOT_RUN_TOOLTIP).toBe("no run with this scenario and seed in the results file");
  });

  it("formats a run's cost and latency through the format module, never a raw float", () => {
    const detail = outcomeDetail(
      run({ scenario: "billing-11", seed: 0, cost_usd: 0.1234567, latency_s: 1.234567 })
    );
    expect(detail).toContain("cost $0.123");
    expect(detail).toContain("latency 1.23 s");
    expect(detail).not.toContain("0.1234567");
    expect(detail).not.toContain("1.234567");
    expect(outcomeDetail(run({ cost_usd: null, latency_s: null }))).toContain(
      "cost unknown"
    );
  });

  it("classifies a run by error, then violation, then success", () => {
    expect(outcomeKind(run({}))).toBe("success");
    expect(outcomeKind(run({ success: 0 }))).toBe("failure");
    expect(outcomeKind(run({ success: 0, violation: 1 }))).toBe("violation");
    expect(outcomeKind(run({ success: 0, error: "TimeoutError" }))).toBe("error");
  });
});
