import { describe, it, expect } from "vitest";
import {
  dumbbellGroups,
  dumbbellMarks,
  percentDomain,
  percentTicks,
  rateTicks,
  rateTrackMark,
  scaleX,
  type DumbbellMark,
} from "./charts";
import type { CompareDimension } from "./recommendation";
/** The toy results.json confirmation.compare dimensions, in the API's order. */
const TOY: CompareDimension[] = [
  {
    name: "approach",
    baseline: 3.25,
    candidate: 1.472222,
    delta: -0.547009,
    ci: [-0.671875, -0.318681],
    budget: 0.1,
    label: "BETTER",
    unit: "calls",
    scenarios_needed: null,
  },
  {
    name: "consistency",
    baseline: 0.833333,
    candidate: 0.916667,
    delta: 0.083333,
    ci: [-0.166667, 0.333333],
    budget: 0.083333,
    label: "INCONCLUSIVE",
    unit: "rate",
    scenarios_needed: 48,
  },
  {
    name: "correctness",
    baseline: 0.944444,
    candidate: 0.972222,
    delta: 0.027778,
    ci: [-0.083333, 0.166667],
    budget: 0.083333,
    label: "INCONCLUSIVE",
    unit: "rate",
    scenarios_needed: 27,
  },
  {
    name: "cost",
    baseline: 0.001723,
    candidate: 0.001243,
    delta: -0.278867,
    ci: [-0.299272, -0.25725],
    budget: 0.05,
    label: "BETTER",
    unit: "usd",
    scenarios_needed: null,
  },
  {
    name: "speed",
    baseline: 591.694444,
    candidate: 504.472222,
    delta: -0.147411,
    ci: [-0.193793, -0.097451],
    budget: 0.1,
    label: "BETTER",
    unit: "ms",
    scenarios_needed: null,
  },
];

describe("confirmation dumbbell geometry", () => {
  it("builds one domain containing 0 and every delta, interval endpoint and budget", () => {
    const [lo, hi] = percentDomain(TOY);
    // extremes of the toy: approach's lower interval -0.671875 and consistency's upper 0.333333
    expect(lo).toBeCloseTo(-0.722135, 5);
    expect(hi).toBeCloseTo(0.383593, 5);
    expect(lo).toBeLessThanOrEqual(Math.min(0, ...TOY.flatMap((r) => [r.delta ?? 0, ...(r.ci ?? [])])));
    expect(hi).toBeGreaterThanOrEqual(Math.max(0, ...TOY.flatMap((r) => [r.delta ?? 0, ...(r.ci ?? [])])));
  });

  it("maps the domain ends to the track ends and the zero anchor inside it", () => {
    const domain: [number, number] = [-0.5, 0.5];
    expect(scaleX(-0.5, domain, 320)).toBe(0);
    expect(scaleX(0.5, domain, 320)).toBe(320);
    expect(scaleX(0, domain, 320)).toBe(160);
  });

  it("keeps the API's dimension order and draws every mark", () => {
    const { marks, domain } = dumbbellMarks(TOY, 360);
    expect(marks.map((m) => m.name)).toEqual([
      "approach",
      "consistency",
      "correctness",
      "cost",
      "speed",
    ]);
    for (const mark of marks) {
      expect(mark.deltaX).not.toBeNull();
      expect(mark.ciStartX).not.toBeNull();
      expect(mark.ciEndX).not.toBeNull();
      expect(mark.budgetX).not.toBeNull();
      const zeroX = scaleX(0, domain, 360);
      // A positive budget is drawn to the right of the no-change anchor.
      expect(mark.budgetX!).toBeGreaterThan(zeroX);
    }
    // approach's change (-54.7%) lies inside its own interval span.
    const approach = marks[0] as DumbbellMark;
    expect(approach.deltaX!).toBeGreaterThan(approach.ciStartX!);
    expect(approach.deltaX!).toBeLessThan(approach.ciEndX!);
  });

  it("returns null marks (and no drawn value) for missing API numbers", () => {
    const unknown: CompareDimension[] = [
      {
        name: "violation_rate",
        baseline: 0,
        candidate: 0,
        delta: null,
        ci: null,
        budget: null,
        label: null,
        unit: "rate",
        scenarios_needed: null,
      },
    ];
    const { marks } = dumbbellMarks(unknown, 320);
    expect(marks[0]).toEqual({
      name: "violation_rate",
      deltaX: null,
      ciStartX: null,
      ciEndX: null,
      budgetX: null,
    });
  });

  it("places evenly spaced percent ticks across the domain", () => {
    const domain: [number, number] = [-1, 1];
    const ticks = percentTicks(domain, 400);
    const expectedX = [0, 80, 160, 240, 320, 400];
    ticks.forEach((tick, index) => {
      expect(tick.x).toBeCloseTo(expectedX[index] ?? NaN, 8);
    });
    const values = [-1, -0.6, -0.2, 0.2, 0.6, 1];
    ticks.forEach((tick, index) => {
      expect(tick.value).toBeCloseTo(values[index] ?? NaN, 10);
    });
  });
});

describe("confirmation dumbbell groups never share one axis across units", () => {
  it("snaps each group's axis outward to round tick steps", () => {
    const groups = dumbbellGroups(TOY, 320);

    // relative: -75% .. +25% in 25% steps (was -67.2% .. +38.4% raw).
    const relative = groups[0]!;
    expect(relative.domain[0]).toBeCloseTo(-0.75, 10);
    expect(relative.domain[1]).toBeCloseTo(0.25, 10);
    expect(relative.ticks.map((tick) => Math.round(tick.value * 100))).toEqual([
      -75, -50, -25, 0, 25,
    ]);

    // points: -20 pp .. +40 pp in 20 pp steps (was -19.2 .. +35.8 raw).
    const points = groups[1]!;
    expect(points.domain[0]).toBeCloseTo(-0.2, 10);
    expect(points.domain[1]).toBeCloseTo(0.4, 10);
    expect(points.ticks.map((tick) => Math.round(tick.value * 100))).toEqual([
      -20, 0, 20, 40,
    ]);
  });

  it("splits the toy dimensions into a relative and an absolute-rate group", () => {
    const groups = dumbbellGroups(TOY, 320);
    expect(groups.map((g) => g.unit)).toEqual(["relative", "points"]);

    expect(groups[0]!.title).toContain("%");
    expect(groups[0]!.marks.map((m) => m.name)).toEqual([
      "approach",
      "cost",
      "speed",
    ]);
    expect(groups[1]!.title).toContain("pp");
    expect(groups[1]!.marks.map((m) => m.name)).toEqual([
      "consistency",
      "correctness",
    ]);

    // Each group's domain contains its own marks only: the relative axis never
    // spans the absolute-rate deltas and vice versa.
    for (const group of groups) {
      for (const mark of group.marks) {
        for (const x of [mark.deltaX, mark.ciStartX, mark.ciEndX, mark.budgetX]) {
          if (x === null) continue;
          expect(x).toBeGreaterThanOrEqual(0);
          expect(x).toBeLessThanOrEqual(320);
        }
      }
    }
    const relative = groups[0]!.domain;
    const points = groups[1]!.domain;
    expect(relative[0]).toBeLessThanOrEqual(-0.671875);
    expect(points[0]).toBeGreaterThan(-0.3);
    // The axis is snapped outward to the round 20 pp step, so the top tick is 0.4.
    expect(points[1]).toBeLessThanOrEqual(0.4);
    expect(relative[1]).toBeGreaterThanOrEqual(0.1);
  });

  it("groups a relative dimension that fell back to an absolute change with the absolute changes", () => {
    const groups = dumbbellGroups(
      [
        {
          name: "cost",
          baseline: 0,
          candidate: 2,
          delta: 2,
          ci: [1, 3],
          budget: 0.05,
          label: "WORSE",
          unit: "usd",
          scenarios_needed: null,
          note: "absolute change: baseline mean is 0",
        },
      ],
      320
    );

    expect(groups.map((group) => group.unit)).toEqual(["absolute"]);
    expect(groups[0]!.marks.map((mark) => mark.name)).toEqual(["cost"]);
  });

  it("keeps an unknown dimension in its own absolute group", () => {
    const groups = dumbbellGroups(
      [
        {
          name: "violation_rate",
          baseline: 0,
          candidate: 0.25,
          delta: 0.25,
          ci: [0, 0.5],
          budget: 0.1,
          label: null,
          unit: "rate",
          scenarios_needed: null,
        },
      ],
      320
    );
    expect(groups).toHaveLength(1);
    expect(groups[0]!.unit).toBe("absolute");
    expect(groups[0]!.marks[0]!.deltaX).not.toBeNull();
  });
});

describe("dual-scope rate geometry (Chart A2)", () => {
  it("draws the toy correctness bounds and limit on the fixed 0..100% axis", () => {
    const mark = rateTrackMark(0.005197, 0.257846, 0.15, 480);
    expect(mark.lowerX).toBeCloseTo(2.4946, 3);
    expect(mark.upperX).toBeCloseTo(123.7661, 3);
    expect(mark.limitX).toBeCloseTo(72, 6);
  });

  it("omits the limit line when the API gives no limit", () => {
    const mark = rateTrackMark(0, 0.0798, null, 480);
    expect(mark.lowerX).toBe(0);
    expect(mark.upperX).toBeCloseTo(38.304, 3);
    expect(mark.limitX).toBeNull();
  });

  it("uses the 0%, 25%, 50%, 75%, 100% ticks", () => {
    expect(rateTicks(400)).toEqual([
      { value: 0, x: 0 },
      { value: 0.25, x: 100 },
      { value: 0.5, x: 200 },
      { value: 0.75, x: 300 },
      { value: 1, x: 400 },
    ]);
  });
});
