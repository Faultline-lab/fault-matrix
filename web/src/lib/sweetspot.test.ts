import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  computeSweetSpot,
  convert,
  factLabel,
  frontier,
  setupsFromLeaderboard,
  type Inputs,
  type SetupIn,
  type SetupOut,
} from "./sweetspot";

// ---------------------------------------------------------------------------
// Fixtures: numbers only, never invented measurements outside a setup literal.
// ---------------------------------------------------------------------------

function inputs(over: Partial<Inputs> = {}): Inputs {
  return {
    volume: 10_000,
    money: { valuePerSuccess: 2, costPerFailure: 10, costPerViolation: 100 },
    limits: {},
    factMusts: [],
    ...over,
  };
}

function setup(over: Partial<SetupIn> & { configId: string }): SetupIn {
  const { configId, ...rest } = over;
  return {
    configId,
    label: configId,
    options: {},
    facts: {},
    tieGroup: null,
    correctness: 0.9,
    violationRate: 0.001,
    costPerRun: 0.01,
    latencyP95: 1,
    consistency: 0.9,
    ...rest,
  };
}

/** Deterministic pseudo-random numbers: no jsdom Date/Math.random in fixtures. */
function lcg(seed: number): () => number {
  let state = seed % 2147483647;
  if (state <= 0) state += 2147483646;
  return () => {
    state = (state * 16807) % 2147483647;
    return (state - 1) / 2147483646;
  };
}

function generatedSetups(count: number, seed = 1234): SetupIn[] {
  const rand = lcg(seed);
  const out: SetupIn[] = [];
  for (let i = 0; i < count; i += 1) {
    out.push(
      setup({
        configId: `cfg-${String(i).padStart(3, "0")}`,
        correctness: 0.5 + rand() * 0.5,
        violationRate: rand() * 0.2,
        costPerRun: 0.0005 + rand() * 0.02,
        latencyP95: 0.1 + rand() * 5,
        consistency: 0.3 + rand() * 0.7,
        facts: { residency: [rand() < 0.5 ? "EU" : "US"] },
        tieGroup: 1 + Math.floor(rand() * 3),
      })
    );
  }
  return out;
}

function byId(result: ReturnType<typeof computeSweetSpot>, id: string): SetupOut {
  const found = result.setups.find((s) => s.configId === id);
  if (!found) throw new Error(`no setup ${id}`);
  return found;
}

// ---------------------------------------------------------------------------
// Formulas: exactly bench.py's net_value_per_month, to the cent.
// ---------------------------------------------------------------------------

describe("computeSweetSpot formulas", () => {
  it("computes running, failure, violation, total and net to the cent", () => {
    const result = computeSweetSpot(
      [setup({ configId: "a", correctness: 0.875, violationRate: 0.0125, costPerRun: 0.0125 })],
      inputs({
        volume: 40_000,
        money: { valuePerSuccess: 3, costPerFailure: 20, costPerViolation: 40 },
      })
    );
    const a = byId(result, "a");
    // running 40000 * 0.0125 = 500
    expect(a.runningCost).toBeCloseTo(500, 2);
    // failure 40000 * 0.125 * 20 = 100000
    expect(a.failureCost).toBeCloseTo(100_000, 2);
    // violation 40000 * 0.0125 * 40 = 20000
    expect(a.violationCost).toBeCloseTo(20_000, 2);
    expect(a.poorQualityCost).toBeCloseTo(120_000, 2);
    expect(a.totalCost).toBeCloseTo(120_500, 2);
    // 40000 * 0.875 * 3 - 120500 = -15500
    expect(a.netValue).toBeCloseTo(-15_500, 2);
    expect(a.measured).toBe(true);
    expect(a.excluded).toBe(false);
    expect(a.excludedBy).toEqual([]);
  });

  it("keeps float arithmetic to the cent", () => {
    const result = computeSweetSpot(
      [
        setup({
          configId: "a",
          correctness: 0.937,
          violationRate: 0.0137,
          costPerRun: 0.0833333,
          latencyP95: 0.42,
          consistency: 0.71,
        }),
      ],
      inputs({
        volume: 123_457,
        money: { valuePerSuccess: 4.25, costPerFailure: 17.31, costPerViolation: 63.5 },
      })
    );
    const a = byId(result, "a");
    expect(a.runningCost).toBeCloseTo(10_288.08, 2);
    expect(a.failureCost).toBeCloseTo(134_633.56, 2);
    expect(a.violationCost).toBeCloseTo(107_401.42, 2);
    expect(a.poorQualityCost).toBeCloseTo(242_034.98, 2);
    expect(a.totalCost).toBeCloseTo(252_323.06, 2);
    expect(a.netValue).toBeCloseTo(239_313.58, 2);
  });

  it("sorts measured setups by correctness ascending", () => {
    const result = computeSweetSpot(
      [
        setup({ configId: "high", correctness: 0.95 }),
        setup({ configId: "low", correctness: 0.6 }),
        setup({ configId: "mid", correctness: 0.8 }),
      ],
      inputs()
    );
    expect(result.setups.map((s) => s.configId)).toEqual(["low", "mid", "high"]);
  });

  it("lists a setup missing any of the five numbers as not fully measured", () => {
    const result = computeSweetSpot(
      [
        setup({ configId: "full" }),
        setup({ configId: "no-latency", latencyP95: null }),
        setup({ configId: "no-consistency", consistency: null }),
        setup({ configId: "no-cost", costPerRun: null }),
        setup({ configId: "no-violation", violationRate: null }),
        setup({ configId: "no-correctness", correctness: null }),
      ],
      inputs()
    );
    expect(result.setups.map((s) => s.configId)).toEqual(["full"]);
    expect(result.notMeasured.map((s) => s.configId)).toEqual([
      "no-latency",
      "no-consistency",
      "no-cost",
      "no-violation",
      "no-correctness",
    ]);
    expect(result.sweetSpot).toBe("full");
  });
});

// ---------------------------------------------------------------------------
// Exclusion: fact musts first, then each limit.
// ---------------------------------------------------------------------------

describe("computeSweetSpot exclusion", () => {
  it("excludes a setup whose facts break a fact must", () => {
    const result = computeSweetSpot(
      [
        setup({ configId: "eu", correctness: 0.8, facts: { residency: ["EU"], licence: ["apache"] } }),
        setup({ configId: "us", correctness: 0.99, facts: { residency: ["US"], licence: ["apache"] } }),
      ],
      inputs({ factMusts: [{ fact: "residency", allowed: ["EU"] }] })
    );
    expect(byId(result, "us").excluded).toBe(true);
    expect(byId(result, "us").excludedBy).toEqual(["residency"]);
    expect(byId(result, "eu").excluded).toBe(false);
    // The higher-net setup is crossed out, so the lower-net one wins.
    expect(result.sweetSpot).toBe("eu");
  });

  it("excludes a setup whose fact is not exposed (the server's all_met needs met, not unknown)", () => {
    const result = computeSweetSpot(
      [setup({ configId: "bare", facts: {} })],
      inputs({ factMusts: [{ fact: "residency", allowed: ["EU", "US"] }] })
    );
    expect(byId(result, "bare").excludedBy).toEqual(["residency"]);
    expect(result.sweetSpot).toBeNull();
  });

  it("excludes by each limit, inclusively at the limit (the budget caps running cost)", () => {
    const result = computeSweetSpot(
      [
        // running = 10000 * 0.01 = 100, exactly at the cap; failure and violation
        // costs are business losses, not spend (D1), so they never touch the cap.
        setup({ configId: "base", correctness: 0.9, violationRate: 0.001, costPerRun: 0.01, latencyP95: 2 }),
        setup({ configId: "slow", correctness: 0.9, latencyP95: 3 }),
        // running = 200: over the cap as well as under the correctness floor.
        setup({ configId: "cheap-quality", correctness: 0.7, costPerRun: 0.02, latencyP95: 1 }),
      ],
      inputs({
        limits: { maxMonthlyCost: 100, maxLatencyP95: 2, minCorrectness: 0.9 },
      })
    );
    expect(byId(result, "base").excludedBy).toEqual([]);
    expect(byId(result, "slow").excludedBy).toEqual(["max p95 latency"]);
    // Over budget as well as under the correctness floor: both are reported.
    expect(byId(result, "cheap-quality").excludedBy).toEqual([
      "max monthly budget",
      "min correctness",
    ]);
    expect(result.sweetSpot).toBe("base");
  });

  it("lets a $950 running / $1,050 all-in setup meet a $1,000 cap (D1)", () => {
    // 1,000 tasks; the 90% setup spends $950 to run and costs
    // $1,050 counting failures, the 80% setup $700/$900. Both fit $1,000.
    const result = computeSweetSpot(
      [
        setup({ configId: "high", correctness: 0.9, violationRate: 0, costPerRun: 0.95 }),
        setup({ configId: "low", correctness: 0.8, violationRate: 0, costPerRun: 0.7 }),
      ],
      inputs({
        volume: 1_000,
        money: { valuePerSuccess: 10, costPerFailure: 1, costPerViolation: 0 },
        limits: { maxMonthlyCost: 1_000 },
      })
    );
    expect(byId(result, "high").runningCost).toBeCloseTo(950, 6);
    expect(byId(result, "high").totalCost).toBeCloseTo(1_050, 6);
    expect(byId(result, "high").excludedBy).toEqual([]);
    expect(byId(result, "low").excludedBy).toEqual([]);
    expect(result.sweetSpot).toBe("high");
  });

  it("lets cfg-eco through a $300 cap although its all-in cost is $810 (D1)", () => {
    // The golden fixture's cfg-eco: running $10, poor quality $800, total $810.
    const result = computeSweetSpot(
      [setup({ configId: "cfg-eco", correctness: 0.9, violationRate: 0.02, costPerRun: 0.001 })],
      inputs({
        volume: 10_000,
        money: { valuePerSuccess: 0.02, costPerFailure: 0.4, costPerViolation: 2 },
        limits: { maxMonthlyCost: 300 },
      })
    );
    const eco = byId(result, "cfg-eco");
    expect(eco.runningCost).toBeCloseTo(10, 6);
    expect(eco.totalCost).toBeCloseTo(810, 6);
    expect(eco.excluded).toBe(false);
    expect(result.sweetSpot).toBe("cfg-eco");
  });

  it("decides a half-cent budget exactly as the shared cents rule does ($0.125 vs $0.12)", () => {
    // cents(x) = floor(x * 100 + 0.5): cents(0.125) = 13 > cents(0.12) = 12.
    const result = computeSweetSpot(
      [setup({ configId: "half", correctness: 0.9, violationRate: 0, costPerRun: 0.125 })],
      inputs({
        volume: 1,
        money: { valuePerSuccess: 0, costPerFailure: 0, costPerViolation: 0 },
        limits: { maxMonthlyCost: 0.12 },
      })
    );
    expect(byId(result, "half").runningCost).toBeCloseTo(0.125, 6);
    expect(byId(result, "half").excludedBy).toEqual(["max monthly budget"]);
  });

  it("applies a stored net_value_per_month must too (D5)", () => {
    // running 100, failure 10000, violation 1000: net 18000 - 11100 = 6900.
    const result = computeSweetSpot(
      [setup({ configId: "a" })],
      inputs({ metricMusts: [{ metric: "net_value_per_month", max: 1_000 }] })
    );
    expect(result.setups[0]?.excludedBy).toEqual(["net_value_per_month"]);
  });

  it("applies a stored monthly_cost_usd must to the running cost (D5)", () => {
    // the browser skipped this stored must entirely.
    const result = computeSweetSpot(
      [
        setup({ configId: "over", correctness: 0.99, costPerRun: 0.0075 }), // running 75
        setup({ configId: "under", correctness: 0.9, costPerRun: 0.006 }), // running 60
      ],
      inputs({ metricMusts: [{ metric: "monthly_cost_usd", max: 62 }] })
    );
    expect(byId(result, "over").excludedBy).toEqual(["monthly_cost_usd"]);
    expect(byId(result, "under").excludedBy).toEqual([]);
    expect(result.sweetSpot).toBe("under");
  });

  it("reports every broken must and limit in order", () => {
    const result = computeSweetSpot(
      [
        setup({
          configId: "bad",
          correctness: 0.5,
          costPerRun: 1,
          latencyP95: 9,
          facts: { residency: ["US"] },
        }),
      ],
      inputs({
        limits: { maxMonthlyCost: 100, maxLatencyP95: 1, minCorrectness: 0.8 },
        factMusts: [{ fact: "residency", allowed: ["EU"] }],
      })
    );
    expect(byId(result, "bad").excludedBy).toEqual([
      "residency",
      "max monthly budget",
      "max p95 latency",
      "min correctness",
    ]);
  });

  it("applies a stored metric must the form does not edit (violation_rate)", () => {
    const result = computeSweetSpot(
      [
        setup({ configId: "dirty", violationRate: 0.02, correctness: 0.99 }),
        setup({ configId: "clean", violationRate: 0.001, correctness: 0.9 }),
      ],
      inputs({ metricMusts: [{ metric: "violation_rate", max: 0.01 }] })
    );
    expect(byId(result, "dirty").excludedBy).toEqual(["violation_rate"]);
    expect(result.sweetSpot).toBe("clean");
  });

  it("never picks an excluded setup as the sweet spot", () => {    const result = computeSweetSpot(
      [
        setup({ configId: "best-but-banned", correctness: 0.99, facts: { residency: ["US"] } }),
        setup({ configId: "ok", correctness: 0.6, facts: { residency: ["EU"] } }),
      ],
      inputs({ factMusts: [{ fact: "residency", allowed: ["EU"] }] })
    );
    expect(result.sweetSpot).toBe("ok");
  });

  it("compares money at the cent: an exact-budget setup qualifies", () => {
    // 180.00000000000006 > 180 excluded cfg-twin at a $180 budget.
    const result = computeSweetSpot(
      [
        setup({
          configId: "cfg-twin",
          correctness: 0.98,
          violationRate: 0,
          costPerRun: 0.018,
          latencyP95: 0.8,
        }),
      ],
      inputs({
        volume: 10_000,
        money: { valuePerSuccess: 0, costPerFailure: 0, costPerViolation: 0 },
        limits: { maxMonthlyCost: 180 },
      })
    );
    expect(byId(result, "cfg-twin").totalCost).toBeCloseTo(180, 6);
    expect(byId(result, "cfg-twin").excluded).toBe(false);
    expect(result.empty).not.toBe("all-excluded");
  });

  it("compares non-money limits exactly, not at the cent (D3)", () => {
    // 0.945 and 0.946 both round to 95 cents, but correctness and latency are
    // not money: value >= min and value <= max decide them exactly.
    const result = computeSweetSpot(
      [
        setup({ configId: "near", correctness: 0.945, latencyP95: 0.3 }),
        setup({ configId: "exact", correctness: 0.946, latencyP95: 0.296 }),
      ],
      inputs({ limits: { minCorrectness: 0.946, maxLatencyP95: 0.296 } })
    );
    expect(byId(result, "near").excludedBy).toEqual([
      "max p95 latency",
      "min correctness",
    ]);
    expect(byId(result, "exact").excludedBy).toEqual([]);
    expect(result.sweetSpot).toBe("exact");
  });

  it("compares a stored violation_rate max exactly at the boundary (D3)", () => {
    const result = computeSweetSpot(
      [
        setup({ configId: "over", violationRate: 0.3 }),
        setup({ configId: "exact", violationRate: 0.296 }),
      ],
      inputs({ metricMusts: [{ metric: "violation_rate", max: 0.296 }] })
    );
    expect(byId(result, "over").excludedBy).toEqual(["violation_rate"]);
    expect(byId(result, "exact").excludedBy).toEqual([]);
    expect(result.sweetSpot).toBe("exact");
  });

  it("does not let float noise make an exact-budget setup overflow", () => {
    const result = computeSweetSpot(
      [
        setup({
          configId: "noisy",
          correctness: 0.98,
          violationRate: 0,
          costPerRun: 0.018000000000000006,
        }),
      ],
      inputs({
        volume: 10_000,
        money: { valuePerSuccess: 0, costPerFailure: 0, costPerViolation: 0 },
        limits: { maxMonthlyCost: 180 },
      })
    );
    expect(byId(result, "noisy").excluded).toBe(false);
  });
});

describe("net-value ordering (D3: cents, no relative epsilon)", () => {
  it("lets a far higher net value win over a 1e-9 relative tie ($900,000,000 and 40 cents)", () => {
    // a 1e-9 relative epsilon called 40 cents on $900m a tie and
    // let the lower-net setup win on the total-cost tie-break. Cents are the only
    // grain: 89999999950 > 89999999910.
    const result = computeSweetSpot(
      [
        // gross 900,000,000.0 - running 0.5 = net 899,999,999.50, total 0.5
        setup({ configId: "dime", correctness: 1, violationRate: 0, costPerRun: 5e-9 }),
        // gross 899,999,999.1 - 0 = net 899,999,999.10, total 0
        setup({ configId: "cheaper", correctness: 1 - 1e-9, violationRate: 0, costPerRun: 0 }),
      ],
      inputs({
        volume: 100_000_000,
        money: { valuePerSuccess: 9, costPerFailure: 0, costPerViolation: 0 },
      })
    );
    expect(byId(result, "dime").netValue).toBeCloseTo(899_999_999.5, 2);
    expect(byId(result, "cheaper").netValue).toBeCloseTo(899_999_999.1, 2);
    expect(result.sweetSpot).toBe("dime");
  });

  it("treats a sub-cent net difference as a tie, then lower total cost, then configId", () => {
    // 1.0700003 and 1.07 are both 107 cents: the round-1 relative epsilon is gone
    // (D3), so the tie-break decides and the lower configId wins.
    const result = computeSweetSpot(
      [
        setup({ configId: "a", correctness: 1.07, violationRate: 0, costPerRun: 0 }),
        setup({ configId: "b", correctness: 1.0700003, violationRate: 0, costPerRun: 0 }),
      ],
      inputs({
        volume: 1,
        money: { valuePerSuccess: 1, costPerFailure: 0, costPerViolation: 0 },
      })
    );
    expect(result.sweetSpot).toBe("a");
  });
});

describe("money missing (D6: no zero substitution)", () => {
  const noMoney = { valuePerSuccess: null, costPerFailure: null, costPerViolation: null };

  it("prices nothing and invents no failure or net number", () => {
    const result = computeSweetSpot(
      [setup({ configId: "a" }), setup({ configId: "b", costPerRun: 0.02 })],
      inputs({ money: noMoney })
    );
    // the JSON export showed failure cost $0.00 and net values
    // of -$100/-$200. No rate, no money number: nothing is priced, so the export
    // has no net or failure figure to carry.
    expect(result.setups).toEqual([]);
    expect(result.notMeasured.map((s) => s.configId)).toEqual(["a", "b"]);
    expect(result.sweetSpot).toBeNull();
    expect(result.top3).toEqual([]);
    expect(result.tiedWithSweetSpot).toEqual([]);
  });

  it("drops every money number when only one rate is missing", () => {
    const result = computeSweetSpot(
      [setup({ configId: "a" })],
      inputs({ money: { ...noMoney, costPerFailure: 10, costPerViolation: 2 } })
    );
    expect(result.setups).toEqual([]);
    expect(result.notMeasured.map((s) => s.configId)).toEqual(["a"]);
  });

  it("leaves every row unpriced with no net, failure, or total value when money is missing (D6)", () => {
    for (const money of [
      noMoney,
      { valuePerSuccess: null, costPerFailure: 10, costPerViolation: 2 },
    ]) {
      const result = computeSweetSpot(
        [setup({ configId: "a" }), setup({ configId: "b", costPerRun: 0.02 })],
        inputs({ money })
      );
      expect(result.setups).toHaveLength(0);
      const allRows = [...result.setups, ...result.notMeasured] as Array<
        Record<string, unknown>
      >;
      expect(allRows).toHaveLength(2);
      for (const row of allRows) {
        expect(row.runningCost).toBeUndefined();
        expect(row.failureCost).toBeUndefined();
        expect(row.violationCost).toBeUndefined();
        expect(row.poorQualityCost).toBeUndefined();
        expect(row.totalCost).toBeUndefined();
        expect(row.netValue).toBeUndefined();
      }
    }
  });

  it("prices normally again as soon as every rate is a number", () => {
    const result = computeSweetSpot(
      [setup({ configId: "a" })],
      inputs({ money: { valuePerSuccess: 0.02, costPerFailure: 0.4, costPerViolation: 2 } })
    );
    expect(result.setups.map((s) => s.configId)).toEqual(["a"]);
    expect(result.notMeasured).toEqual([]);
    // running 100, failure 400, violation 20, net 180 - 520 = -340
    expect(byId(result, "a").failureCost).toBeCloseTo(400, 6);
    expect(byId(result, "a").netValue).toBeCloseTo(-340, 6);
  });
});

// ---------------------------------------------------------------------------
// Ties, frontier, empty states.
// ---------------------------------------------------------------------------

describe("computeSweetSpot ties", () => {
  it("breaks equal net value on lower total cost, then configId", () => {
    // Same net 800: 100 * 10 * 0.9 - 100 = 800 vs 100 * 10 * 0.8 - 0 = 800.
    const result = computeSweetSpot(
      [
        setup({
          configId: "spendy",
          correctness: 0.9,
          costPerRun: 1,
          violationRate: 0,
          latencyP95: 1,
        }),
        setup({
          configId: "lean",
          correctness: 0.8,
          costPerRun: 0,
          violationRate: 0,
          latencyP95: 1,
        }),
      ],
      inputs({
        volume: 100,
        money: { valuePerSuccess: 10, costPerFailure: 0, costPerViolation: 0 },
      })
    );
    expect(byId(result, "spendy").netValue).toBeCloseTo(800, 2);
    expect(byId(result, "lean").netValue).toBeCloseTo(800, 2);
    expect(result.sweetSpot).toBe("lean");
  });

  it("breaks a full tie on configId", () => {
    const result = computeSweetSpot(
      [
        setup({ configId: "zulu", tieGroup: 2 }),
        setup({ configId: "alpha", tieGroup: 2 }),
      ],
      inputs()
    );
    expect(result.sweetSpot).toBe("alpha");
    expect(result.tiedWithSweetSpot).toEqual(["zulu"]);
  });

  it("leaves tiedWithSweetSpot empty when the tie group is unknown", () => {
    const result = computeSweetSpot(
      [setup({ configId: "a", tieGroup: null }), setup({ configId: "b", tieGroup: null })],
      inputs()
    );
    expect(result.sweetSpot).toBe("a");
    expect(result.tiedWithSweetSpot).toEqual([]);
  });

  it("lists the top 3 with a reason that compares to the next one", () => {
    const result = computeSweetSpot(
      [
        setup({ configId: "first", label: "own / m2", correctness: 0.95, costPerRun: 0.05 }),
        setup({ configId: "second", label: "own / m1", correctness: 0.93, costPerRun: 0.02 }),
        setup({ configId: "third", label: "std / m2", correctness: 0.9, costPerRun: 0.01 }),
        setup({ configId: "fourth", label: "std / m1", correctness: 0.8, costPerRun: 0.01 }),
      ],
      inputs()
    );
    expect(result.top3.map((entry) => entry.configId)).toEqual(["first", "second", "third"]);
    expect(result.top3[0]?.reason).toContain("own / m1");
    expect(result.top3[0]?.reason).toContain("more correctness");
    // More correctness for less money: the reason names the cost too.
    expect(result.top3[0]?.reason).toContain("less a month");
    expect(result.top3[1]?.reason).toContain("std / m2");
    expect(result.top3[2]?.reason).toContain("std / m1");
    expect(result.top3[2]?.reason).toContain("more correctness");
  });

  it("explains a lone candidate instead of comparing", () => {
    const result = computeSweetSpot([setup({ configId: "only", label: "own / m2" })], inputs());
    expect(result.top3).toHaveLength(1);
    expect(result.top3[0]?.reason).toContain("only setup");
  });
});

describe("computeSweetSpot empty states", () => {
  it("reports no setups at all as none-measured", () => {
    const result = computeSweetSpot([], inputs());
    expect(result).toMatchObject({
      setups: [],
      notMeasured: [],
      sweetSpot: null,
      top3: [],
      tiedWithSweetSpot: [],
      empty: "none-measured",
    });
  });

  it("reports every setup unmeasured as none-measured", () => {
    const result = computeSweetSpot([setup({ configId: "a", correctness: null })], inputs());
    expect(result.empty).toBe("none-measured");
    expect(result.notMeasured).toHaveLength(1);
  });

  it("reports all excluded when nothing survives the musts and limits", () => {
    const result = computeSweetSpot(
      [
        setup({ configId: "a", correctness: 0.6 }),
        setup({ configId: "b", correctness: 0.7 }),
      ],
      inputs({ limits: { minCorrectness: 0.95 } })
    );
    expect(result.empty).toBe("all-excluded");
    expect(result.sweetSpot).toBeNull();
    expect(result.top3).toEqual([]);
  });

  it("reports one-setup for exactly one measured setup", () => {
    const result = computeSweetSpot([setup({ configId: "a" })], inputs());
    expect(result.empty).toBe("one-setup");
    expect(result.sweetSpot).toBe("a");
  });

  it("reports null when several measured setups survive", () => {
    const result = computeSweetSpot(
      [setup({ configId: "a" }), setup({ configId: "b" })],
      inputs()
    );
    expect(result.empty).toBeNull();
  });
});

describe("frontier", () => {
  it("keeps the points no other point beats on both cost and quality", () => {
    const ids = frontier([
      { id: "a", cost: 1, quality: 0.9 },
      { id: "b", cost: 2, quality: 0.95 },
      { id: "c", cost: 2, quality: 0.8 },
      { id: "d", cost: 0.5, quality: 0.5 },
    ]);
    expect(ids).toEqual(["d", "a", "b"]);
  });

  it("keeps identical points: neither strictly beats the other", () => {
    expect(
      frontier([
        { id: "x", cost: 1, quality: 0.9 },
        { id: "y", cost: 1, quality: 0.9 },
      ])
    ).toEqual(["x", "y"]);
  });

  it("returns an empty list for no points", () => {
    expect(frontier([])).toEqual([]);
  });

  it("marks the frontier on computeSweetSpot's measured setups", () => {
    const result = computeSweetSpot(
      [
        setup({ configId: "efficient", correctness: 0.9, costPerRun: 0.001 }),
        setup({ configId: "pointless", correctness: 0.5, costPerRun: 1 }),
      ],
      inputs()
    );
    expect(byId(result, "efficient").onFrontier).toBe(true);
    expect(byId(result, "pointless").onFrontier).toBe(false);
  });

  it("computes the frontier among eligible setups only", () => {
    // the excluded US point dominates eu-cheap, but must not
    // remove it from the displayed frontier once EU is the eligible set.
    const result = computeSweetSpot(
      [
        setup({
          configId: "us",
          correctness: 0.9,
          costPerRun: 0.001,
          facts: { residency: ["us"] },
        }),
        setup({
          configId: "eu-cheap",
          correctness: 0.8,
          costPerRun: 0.002,
          facts: { residency: ["eu"] },
        }),
        setup({
          configId: "eu-good",
          correctness: 0.95,
          costPerRun: 0.003,
          facts: { residency: ["eu"] },
        }),
      ],
      inputs({
        money: { valuePerSuccess: 0, costPerFailure: 0, costPerViolation: 0 },
        factMusts: [{ fact: "residency", allowed: ["eu"] }],
      })
    );
    expect(byId(result, "us").excluded).toBe(true);
    expect(byId(result, "eu-cheap").onFrontier).toBe(true);
    expect(byId(result, "eu-good").onFrontier).toBe(true);
    expect(byId(result, "us").onFrontier).toBe(false);
  });
});

// ---------------------------------------------------------------------------
// convert() and setupsFromLeaderboard().
// ---------------------------------------------------------------------------

describe("convert", () => {
  it("leaves USD untouched and multiplies INR by the rate", () => {
    expect(convert(10, "USD", 88)).toBe(10);
    expect(convert(10, "INR", 88)).toBe(880);
    expect(convert(1234.56, "INR", 88)).toBeCloseTo(108_641.28, 2);
    expect(convert(0, "INR", 88)).toBe(0);
  });
});

describe("setupsFromLeaderboard", () => {
  // One realistic LeaderboardItem from GET /api/leaderboard.
  const item = {
    all_met: false,
    config_id: "cfg-3f2a",
    distribution: {
      latency_s: { n: 20, min: 0.62, p50: 0.71, p90: 0.8, p95: 0.84, p99: 0.9, max: 0.93 },
      cost_usd: null,
    },
    metrics: {
      correctness: {
        value: 0.873,
        interval: [0.81, 0.92],
        interval_kind: "rate_bound",
        scope: "scenario_set",
        scope_label: "race scenarios",
      },
      violation_rate: {
        value: 0.0417,
        interval: null,
        interval_kind: null,
        scope: null,
        scope_label: null,
      },
      cost_per_run_usd: {
        value: 0.0042,
        interval: [0.004, 0.0044],
        interval_kind: "estimate",
        scope: null,
        scope_label: null,
      },
      latency_p95_s: {
        value: 0.84,
        interval: null,
        interval_kind: null,
        scope: null,
        scope_label: null,
      },
      consistency: {
        value: 0.62,
        interval: null,
        interval_kind: null,
        scope: null,
        scope_label: null,
      },
    },
    musts: [
      {
        must: "correctness",
        status: "met",
        point: 0.873,
        lo: 0.81,
        hi: 0.92,
        bad_limit: null,
        bounds: null,
        note: null,
        runs_needed: null,
        scope: "scenario_set",
        scope_label: "race scenarios",
        warnings: [],
      },
    ],
    options: { harness: "own", model: "m2" },
    rank: 3,
    tie_group: 2,
  };

  it("maps a fully measured leaderboard item", () => {
    const [only] = setupsFromLeaderboard([item]);
    expect(only).toMatchObject({
      configId: "cfg-3f2a",
      options: { harness: "own", model: "m2" },
      facts: {},
      tieGroup: 2,
      correctness: 0.873,
      violationRate: 0.0417,
      costPerRun: 0.0042,
      latencyP95: 0.84,
      consistency: 0.62,
    });
    expect(only?.label).toContain("harness=own");
    expect(only?.label).toContain("model=m2");
    expect(computeSweetSpot(setupsFromLeaderboard([item]), inputs()).sweetSpot).toBe(
      "cfg-3f2a"
    );
  });

  it("carries the optional facts ticket SERVER adds", () => {
    const [only] = setupsFromLeaderboard([
      { ...item, facts: { residency: ["EU"], licence: ["apache"] } },
    ]);
    expect(only?.facts).toEqual({ residency: ["EU"], licence: ["apache"] });
  });

  it("keeps a nested catalogue price map as a fact value", () => {
    const price = { input_per_m: 2.0, output_per_m: 8.0 };
    const [only] = setupsFromLeaderboard([
      { ...item, facts: { price: [price], residency: ["EU"] } },
    ]);
    expect(only?.facts).toEqual({ price: [price], residency: ["EU"] });
    // Labels stringify a map as its JSON shape, never "[object Object]".
    expect(factLabel(price)).toBe('{"input_per_m":2,"output_per_m":8}');
  });

  it("keeps a fact's JSON type: true stays true, 4 stays 4 (D4)", () => {
    const [only] = setupsFromLeaderboard([
      { ...item, facts: { local: [true], gpu: [4], residency: ["EU"] } },
    ]);
    // The one typed fact map: no parallel string copy.
    expect(only?.facts).toEqual({ local: [true], gpu: [4], residency: ["EU"] });
    // A typed 'in' must accepts the typed value: true, never the text "true".
    const passing = computeSweetSpot(
      only ? [only] : [],
      inputs({
        factMusts: [
          { fact: "local", allowed: [true] },
          { fact: "gpu", allowed: [4] },
        ],
      })
    );
    expect(passing.setups[0]?.excludedBy).toEqual([]);
    const failing = computeSweetSpot(
      only ? [only] : [],
      inputs({ factMusts: [{ fact: "gpu", allowed: ["4"] }] })
    );
    expect(failing.setups[0]?.excludedBy).toEqual(["gpu"]);
  });

  it("compares fact values by JSON type: a string is never a boolean or a number", () => {
    const [textTrue] = setupsFromLeaderboard([
      { ...item, config_id: "text-true", facts: { flag: ["true"] } },
    ]);
    const notIn = computeSweetSpot(
      textTrue ? [textTrue] : [],
      inputs({ factMusts: [{ fact: "flag", allowed: [], forbidden: [true] }] })
    );
    // not_in:[true] against the text "true" passes: the server and Python accept it.
    expect(notIn.setups[0]?.excludedBy).toEqual([]);

    const [textFour] = setupsFromLeaderboard([
      { ...item, config_id: "text-4", facts: { gpu: ["4"] } },
    ]);
    const inMust = computeSweetSpot(
      textFour ? [textFour] : [],
      inputs({ factMusts: [{ fact: "gpu", allowed: [4] }] })
    );
    // in:[4] against the text "4" fails: a string never equals a number.
    expect(inMust.setups[0]?.excludedBy).toEqual(["gpu"]);
  });

  it("passes a missing fact under not_in and rejects a forbidden value (D4)", () => {
    const [declared, silent] = setupsFromLeaderboard([
      { ...item, config_id: "declared", facts: { licence: ["proprietary"] } },
      { ...item, config_id: "silent", facts: {} },
    ]);
    const result = computeSweetSpot(declared && silent ? [declared, silent] : [], inputs({
      factMusts: [{ fact: "licence", allowed: [], forbidden: ["proprietary"] }],
    }));
    expect(result.setups.find((s) => s.configId === "declared")?.excludedBy).toEqual(["licence"]);
    expect(result.setups.find((s) => s.configId === "silent")?.excludedBy).toEqual([]);
  });

  it("keeps every declaring factor's value and rejects a must when any breaks", () => {
    const [only] = setupsFromLeaderboard([
      { ...item, facts: { residency: ["us", "onprem"], local: ["yes", "true"] } },
    ]);
    expect(only?.facts).toEqual({ residency: ["us", "onprem"], local: ["yes", "true"] });
    const result = computeSweetSpot(
      only ? [only] : [],
      inputs({ factMusts: [{ fact: "residency", allowed: ["onprem"] }] })
    );
    expect(result.setups[0]?.excludedBy).toEqual(["residency"]);
    expect(result.sweetSpot).toBeNull();
  });

  it("keeps an unmeasured metric null instead of inventing a number", () => {
    const unmeasured = {
      ...item,
      metrics: { ...item.metrics, latency_p95_s: { ...item.metrics.latency_p95_s, value: null } },
    };
    const [only] = setupsFromLeaderboard([unmeasured]);
    expect(only?.latencyP95).toBeNull();
    // The null-metric item itself is the one computed: it is listed, not plotted.
    const result = computeSweetSpot(setupsFromLeaderboard([unmeasured]), inputs());
    expect(result.notMeasured.map((s) => s.configId)).toEqual(["cfg-3f2a"]);
    expect(result.setups).toHaveLength(0);
    expect(result.sweetSpot).toBeNull();
    expect(result.empty).toBe("none-measured");
  });

  it("treats missing metric keys and missing options as null and empty", () => {
    const [only] = setupsFromLeaderboard([
      { config_id: "bare", metrics: {}, options: {}, tie_group: 1 },
    ]);
    expect(only?.correctness).toBeNull();
    expect(only?.violationRate).toBeNull();
    expect(only?.costPerRun).toBeNull();
    expect(only?.latencyP95).toBeNull();
    expect(only?.consistency).toBeNull();
    expect(only?.options).toEqual({});
    expect(computeSweetSpot(setupsFromLeaderboard([{ config_id: "bare", metrics: {} }]), inputs()).empty).toBe(
      "none-measured"
    );
  });

  it("drops entries with no config id instead of throwing", () => {
    const items = setupsFromLeaderboard([null, 7, { metrics: {} }, { config_id: "ok", metrics: {} }]);
    expect(items.map((s) => s.configId)).toEqual(["ok"]);
  });
});

// ---------------------------------------------------------------------------
// The CEO's properties 2-4, as loops over generated inputs.
// ---------------------------------------------------------------------------

describe("CEO properties", () => {
  const volume = 25_000;
  const money = { valuePerSuccess: 3, costPerFailure: 12, costPerViolation: 60 };

  it("raising the failure cost never lowers the winner's correctness, budget or not (D1)", () => {
    // Unconditional: the cap only sees running cost, the failure cost cannot move
    // it, so the eligible set is fixed for every budget in this sweep.
    let changes = 0;
    for (const seed of [7, 99, 1234]) {
      const setups = generatedSetups(12, seed);
      for (const maxMonthlyCost of [undefined, 250, 5_000]) {
        let previous = -1;
        let first: string | null = null;
        for (const costPerFailure of [0, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89]) {
          const result = computeSweetSpot(setups, {
            volume,
            money: { ...money, costPerFailure },
            limits: { maxMonthlyCost },
            factMusts: [],
          });
          const spot = result.setups.find((s) => s.configId === result.sweetSpot);
          expect(spot, `cap ${maxMonthlyCost}, failure cost ${costPerFailure}`).toBeDefined();
          const correctness = spot?.correctness ?? 0;
          expect(correctness).toBeGreaterThanOrEqual(previous);
          if (first === null) first = spot?.configId ?? null;
          else if (spot?.configId !== first) changes += 1;
          previous = correctness;
        }
      }
    }
    // The sweep is load-bearing: a dearer failure really does move the winner.
    expect(changes).toBeGreaterThan(0);
  });

  it("raising the volume never changes which setups break a fact must", () => {
    const setups = generatedSetups(16, 99);
    const factMusts = [{ fact: "residency", allowed: ["EU"] }];
    const expected = computeSweetSpot(setups, {
      volume: 1,
      money,
      limits: {},
      factMusts,
    });
    const broken = (result: typeof expected) =>
      result.setups.filter((s) => s.excludedBy.includes("residency")).map((s) => s.configId);

    expect(broken(expected).slice().sort()).toEqual(
      setups
        .filter((s) => (s.facts["residency"] ?? []).some((value) => value !== "EU"))
        .map((s) => s.configId)
        .sort()
    );
    for (const raised of [1, 100, 10_000, 1_000_000, 1_000_000_000]) {
      const result = computeSweetSpot(setups, {
        volume: raised,
        money,
        limits: {},
        factMusts,
      });
      expect(broken(result)).toEqual(broken(expected));
    }
  });

  it("never makes an excluded setup the sweet spot", () => {
    const rand = lcg(2024);
    for (let round = 0; round < 50; round += 1) {
      const setups = generatedSetups(1 + Math.floor(rand() * 10), 1000 + round);
      const result = computeSweetSpot(setups, {
        volume: Math.floor(rand() * 1_000_000),
        money: {
          valuePerSuccess: rand() * 10,
          costPerFailure: rand() * 50,
          costPerViolation: rand() * 500,
        },
        limits: {
          maxMonthlyCost: rand() < 0.5 ? rand() * 50_000 : undefined,
          maxLatencyP95: rand() < 0.5 ? rand() * 3 : undefined,
          minCorrectness: rand() < 0.5 ? rand() * 0.9 : undefined,
        },
        factMusts: rand() < 0.5 ? [{ fact: "residency", allowed: ["EU"] }] : [],
      });
      if (result.sweetSpot === null) continue;
      const spot = result.setups.find((s) => s.configId === result.sweetSpot);
      expect(spot?.excluded).toBe(false);
      expect(spot?.measured).toBe(true);
    }
  });
});

// ---------------------------------------------------------------------------
// The view redraws in <100 ms: the compute must fit in a slider tick.
// ---------------------------------------------------------------------------

describe("performance", () => {
  it("computes the sweet spot for 200 setups in under 100 ms", () => {
    const setups = generatedSetups(200, 42);
    const demand = inputs({ volume: 250_000 });
    // Warm up so the first JIT pass is not the measurement.
    computeSweetSpot(setups, demand);
    const started = performance.now();
    const result = computeSweetSpot(setups, demand);
    const elapsed = performance.now() - started;
    expect(result.setups).toHaveLength(200);
    expect(elapsed).toBeLessThan(100);
  });
});

// ---------------------------------------------------------------------------
// CEO test 5: the browser equals the Python reference (golden.json) to the cent.
// ---------------------------------------------------------------------------

type FixtureRow = {
  config_id: string;
  options: Record<string, string>;
  tie_group: number | null;
  metrics: Record<string, unknown>;
};

type FixtureDoc = {
  leaderboard: FixtureRow[];
  configurations: {
    config_id: string;
    facts: Record<string, Record<string, unknown>>;
  }[];
};

/**
 * results.json -> GET /api/leaderboard items: one flat `facts` map per item and
 * every metric wrapped as the API's MetricValue. Document shaping only; the
 * mapping under test is the production setupsFromLeaderboard.
 */
function leaderboardItems(doc: FixtureDoc): unknown[] {
  const facts: Record<string, Record<string, unknown[]>> = {};
  for (const entry of doc.configurations) {
    const flat: Record<string, unknown[]> = {};
    for (const perFactor of Object.values(entry.facts)) {
      for (const [key, value] of Object.entries(perFactor)) (flat[key] ??= []).push(value);
    }
    facts[entry.config_id] = flat;
  }
  return doc.leaderboard.map((row) => ({
    config_id: row.config_id,
    options: row.options ?? {},
    tie_group: row.tie_group ?? null,
    facts: facts[row.config_id] ?? {},
    metrics: Object.fromEntries(
      Object.entries(row.metrics).map(([name, value]) => [name, { value }])
    ),
  }));
}

type Golden = {
  inputs: Inputs;
  setups: Record<string, Record<string, number>>;
  sweetSpot: string;
};

function toCents(value: number): number {
  return Math.round(value * 100) / 100;
}

describe("CEO test 5: the UI equals the Python reference to the cent", () => {
  const fixtureDir = join(process.cwd(), "..", "tests", "fixtures", "sweetspot");

  it("matches golden.json for every setup through the production leaderboard mapper", () => {
    const doc = JSON.parse(
      readFileSync(join(fixtureDir, "results.json"), "utf8")
    ) as FixtureDoc;
    const golden = JSON.parse(
      readFileSync(join(fixtureDir, "golden.json"), "utf8")
    ) as Golden;

    const setups = setupsFromLeaderboard(leaderboardItems(doc));
    expect(setups.map((setup) => setup.configId).sort()).toEqual(
      doc.leaderboard.map((row) => row.config_id).sort()
    );
    // Typed facts survive the production mapper (cfg-no-cost declares gpu: 4).
    expect(setups.find((setup) => setup.configId === "cfg-no-cost")?.facts).toEqual({
      gpu: [4],
      local: ["yes"],
      runs_locally: [true],
      licence: ["apache"],
      residency: ["eu"],
    });

    const result = computeSweetSpot(setups, golden.inputs);

    expect(result.sweetSpot).toBe(golden.sweetSpot);
    expect(result.setups.map((setup) => setup.configId).sort()).toEqual(
      Object.keys(golden.setups).sort()
    );
    expect(result.notMeasured.map((setup) => setup.configId)).toEqual(["cfg-no-cost"]);
    for (const [configId, expected] of Object.entries(golden.setups)) {
      const actual = result.setups.find((setup) => setup.configId === configId);
      expect(actual, configId).toBeDefined();
      for (const [key, cents] of Object.entries(expected)) {
        const value = (actual as unknown as Record<string, number>)[key] ?? Number.NaN;
        expect(toCents(value), `${configId}.${key}`).toBe(cents);
      }
    }
  });
});
