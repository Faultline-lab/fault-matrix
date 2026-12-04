import { describe, it, expect } from "vitest";
import {
  intervalBarGeometry,
  intervalDomain,
  padDomain,
  percentileSummary,
} from "./leaderboardCharts";
import { formatSeconds } from "./format";

const cell = (value: number | null, interval: number[] | null) => ({
  value,
  interval,
});

describe("in-table interval bar", () => {
  it("uses the fixed 0..1 domain for a rate column", () => {
    expect(
      intervalDomain([cell(0.95, [0.92, 0.98])], [0, 1])
    ).toEqual([0, 1]);
  });

  it("spans the min lower and max upper bound of the API's rows", () => {
    expect(
      intervalDomain([
        cell(2.5, [2.1, 2.8]),
        cell(3.4, [3.0, 3.9]),
        cell(1.9, [1.8, 2.0]),
      ])
    ).toEqual([1.8, 3.9]);
  });

  it("falls back to the point estimate when a row has no interval", () => {
    expect(intervalDomain([cell(2.5, null), cell(3.5, [3.0, 4.0])])).toEqual([
      2.5, 4.0,
    ]);
  });

  it("returns a usable domain when the rows are empty or unknown", () => {
    expect(intervalDomain([])).toEqual([0, 1]);
    expect(intervalDomain([cell(null, null)])).toEqual([0, 1]);
  });

  it("keeps the bar and the point tick inside the track", () => {
    const bar = intervalBarGeometry(0.083, [0.0, 0.05], [0, 0.1]);
    expect(bar.start).toBe(0);
    expect(bar.width).toBeCloseTo(0.5, 10);
    expect(bar.point).toBeCloseTo(0.83, 10);

    // Clamped: a value outside the domain still draws inside the track.
    const clamped = intervalBarGeometry(0.2, [-0.1, 0.4], [0, 0.1]);
    expect(clamped.start).toBe(0);
    expect(clamped.width).toBe(1);
    expect(clamped.point).toBe(1);
  });

  it("draws only the point tick when the interval is missing", () => {
    const bar = intervalBarGeometry(0.5, null, [0, 1]);
    expect(bar.width).toBe(0);
    expect(bar.point).toBe(0.5);
  });

  it("pads a domain on both sides by a fraction of its span", () => {
    expect(padDomain([1, 3], 0.05)).toEqual([0.9, 3.1]);
  });
});

describe("row percentile summary", () => {
  it("prints p50 · p90 · p95 · p99 with n in the metric's own format", () => {
    expect(
      percentileSummary(
        "latency",
        { n: 56, p50: 0.5125, p90: 0.562, p95: 0.57, p99: 0.59435 },
        formatSeconds
      )
    ).toBe("latency: p50 0.51 s · p90 0.56 s · p95 0.57 s · p99 0.59 s (n=56)");
  });

  it("says unknown when the API has no percentiles", () => {
    expect(percentileSummary("cost", null, formatSeconds)).toBe("cost: unknown");
  });
});
