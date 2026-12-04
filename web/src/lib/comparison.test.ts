import { describe, it, expect } from "vitest";
import {
  comparisonUnit,
  formatComparisonBudget,
  formatComparisonChange,
  formatComparisonInterval,
  formatComparisonTick,
  formatComparisonValue,
} from "./comparison";

describe("comparisonUnit mirrors faultgate's RELATIVE set", () => {
  it("relative for approach, cost and speed (compare.py:22)", () => {
    expect(comparisonUnit("approach")).toBe("relative");
    expect(comparisonUnit("cost")).toBe("relative");
    expect(comparisonUnit("speed")).toBe("relative");
  });

  it("relative for speed_p95: its delta is (c95 - b95) / b95 (compare.py:377) and its budget a percent (report.py:134)", () => {
    expect(comparisonUnit("speed_p95")).toBe("relative");
    expect(formatComparisonChange("speed_p95", 0.15)).toBe("+15.0%");
    expect(formatComparisonBudget("speed_p95", 0.2)).toBe("±20%");
    expect(formatComparisonValue("speed_p95", 591.694444, "ms")).toBe("591.7 ms");
  });

  it("falls back to an absolute change when faultgate's note says so (report.py:115)", () => {
    const note = "absolute change: baseline mean is 0";
    expect(comparisonUnit("speed", note)).toBe("absolute");
    expect(formatComparisonChange("speed", 2, note)).toBe("+2");
    expect(formatComparisonInterval("speed", [1, 3], note)).toBe("[+1, +3]");
    // The budget keeps its own rule: report.py:134 reads only ABSOLUTE_DIMS.
    expect(formatComparisonBudget("speed", 0.1)).toBe("±10%");
  });

  it("percentage points for the absolute rate dimensions (report.py:110)", () => {
    expect(comparisonUnit("correctness")).toBe("points");
    expect(comparisonUnit("consistency")).toBe("points");
  });

  it("absolute plain number for anything else", () => {
    expect(comparisonUnit("violation_rate")).toBe("absolute");
    expect(comparisonUnit("custom_metric")).toBe("absolute");
  });
});

describe("comparison formatting uses the dimension's own unit", () => {
  it("prints consistency's 0.08333 as +8.3 pp, not +8.3%", () => {
    expect(formatComparisonChange("consistency", 0.083333)).toBe("+8.3 pp");
    expect(formatComparisonChange("consistency", -0.166667)).toBe("-16.7 pp");
    expect(
      formatComparisonInterval("consistency", [-0.166667, 0.333333])
    ).toBe("[-16.7 pp, +33.3 pp]");
    expect(formatComparisonBudget("consistency", 0.083333)).toBe("8.3 pp");
    expect(formatComparisonValue("consistency", 0.833333, "rate")).toBe("83.3%");
    expect(formatComparisonValue("correctness", 0.916667, "rate")).toBe("91.7%");
  });

  it("keeps a relative dimension in signed percentages", () => {
    expect(formatComparisonChange("approach", -0.547009)).toBe("-54.7%");
    expect(
      formatComparisonInterval("approach", [-0.671875, -0.318681])
    ).toBe("[-67.2%, -31.9%]");
    expect(formatComparisonBudget("approach", 0.1)).toBe("±10%");
  });

  it("never prints a percent for an unknown dimension", () => {
    const change = formatComparisonChange("violation_rate", 0.083333);
    expect(change).not.toContain("%");
    expect(change).toContain("0.08333");
    expect(formatComparisonBudget("violation_rate", 0.5)).not.toContain("%");
    expect(formatComparisonChange("violation_rate", -0.25)).toContain("-0.25");
  });

  it("labels ticks for each unit", () => {
    expect(formatComparisonTick("relative", -0.2)).toBe("-20.0%");
    expect(formatComparisonTick("points", 0.083333)).toBe("+8.3");
    expect(formatComparisonTick("absolute", 0.5)).toBe("+0.5");
  });

  it("prints a baseline/candidate value in its unit (money, ms, calls, rate)", () => {
    expect(formatComparisonValue("cost", 0.001723, "usd")).toBe("$0.00172");
    expect(formatComparisonValue("speed", 591.694444, "ms")).toBe("591.7 ms");
    expect(formatComparisonValue("approach", 3.25, "calls")).toBe("3.25 calls");
    expect(formatComparisonValue("correctness", 0.944444, "rate")).toBe("94.4%");
  });

  it("returns unknown for missing numbers", () => {
    expect(formatComparisonChange("consistency", null)).toBe("unknown");
    expect(formatComparisonInterval("consistency", null)).toBeNull();
    expect(formatComparisonBudget("approach", null)).toBe("unknown");
  });
});
