import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import type { LeaderboardItem } from "../../api/leaderboardQueries";
import type { components } from "../../api/schema";
import { InTableIntervalBar } from "../charts/InTableIntervalBar";
import { LeaderboardForest } from "../charts/LeaderboardForest";
import { niceTicks } from "../../lib/leaderboardCharts";

let lastOption: any = null;
vi.mock("../chart/EChart", () => ({
  EChart: (props: any) => {
    lastOption = props.option;
    return (
      <div data-testid="mock-echart" aria-label={props.ariaLabel} />
    );
  },
}));

type MetricInfo = components["schemas"]["MetricInfo"];

const RATE_INFO: MetricInfo = {
  name: "correctness",
  unit: "fraction",
  kind: "rate",
  direction: "higher",
  default_tie: 0.01,
  default_tie_relative: false,
};

function item(index: number, overrides?: Partial<LeaderboardItem>): LeaderboardItem {
  return {
    rank: index + 1,
    config_id: `cfg-${index}`,
    distribution: { latency_s: null, cost_usd: null },
    tie_group: index + 1,
    all_met: true,
    options: { model: "m1" },
    metrics: {
      correctness: {
        value: 0.9 + index * 0.002,
        interval: [0.85 + index * 0.002, 0.95],
        interval_kind: "estimate",
        scope: "scenario_set",
        scope_label: "scenarios",
      },
      net_value_per_month: { value: 40_000 + index * 100, interval: null, interval_kind: null, scope: null, scope_label: null },
      latency_mean_s: { value: 0.5 + index * 0.01, interval: null, interval_kind: null, scope: null, scope_label: null },
      calls_per_run: { value: 3 + index * 0.1, interval: null, interval_kind: null, scope: null, scope_label: null },
      violation_rate: { value: 0.01 * index, interval: null, interval_kind: null, scope: null, scope_label: null },
    },
    musts: [],
    ...overrides,
  };
}

beforeEach(() => {
  lastOption = null;
});

describe("InTableIntervalBar (CHARTS A5)", () => {
  it("draws the track, the interval span and the point tick inside the track", () => {
    const { container } = render(
      <InTableIntervalBar value={0.5} interval={[0.2, 0.8]} domain={[0, 1]} />
    );
    const bar = container.querySelector("[data-interval-bar]");
    expect(bar?.getAttribute("aria-hidden")).toBe("true");
    expect(container.querySelector("svg")).toBeNull();
    const span = container.querySelector("[data-interval-span]") as HTMLElement;
    expect(parseFloat(span.style.left)).toBeCloseTo(20, 5);
    expect(parseFloat(span.style.width)).toBeCloseTo(60, 5);
    const point = container.querySelector("[data-interval-point]") as HTMLElement;
    expect(parseFloat(point.style.left)).toBeCloseTo(49, 5);
  });

  it("draws only the point tick when the API gives no interval", () => {
    const { container } = render(
      <InTableIntervalBar value={0.5} interval={null} domain={[0, 1]} />
    );
    expect(container.querySelector("[data-interval-span]")).toBeNull();
    expect(container.querySelector("[data-interval-point]")).not.toBeNull();
  });
});

describe("LeaderboardForest (CHARTS A3)", () => {
  it("labels rows by their readable stack, keeps the config id on hover, and marks recommended/incumbent/rank 1", () => {
    const items = Array.from({ length: 25 }, (_, index) => item(index));
    const onSelect = vi.fn();
    const { container } = render(
      <LeaderboardForest
        items={items}
        metric="correctness"
        info={RATE_INFO}
        factors={["model"]}
        recommendedConfigId="cfg-0"
        incumbentConfigId="cfg-3"
        onSelect={onSelect}
      />
    );

    const rows = container.querySelectorAll("button");
    expect(rows).toHaveLength(20);
    expect(rows[0]!.textContent).toContain("model=m1");
    expect(rows[0]!.textContent).not.toContain("cfg-0");
    expect(rows[0]!.getAttribute("title")).toContain("cfg-0");
    expect(rows[0]!.textContent).toContain("recommended");
    expect(rows[0]!.textContent).toContain("rank 1");
    expect(rows[3]!.textContent).toContain("incumbent");
    expect(rows[1]!.textContent).not.toContain("recommended");

    // ECharts option carries scatter series for recommended (triangle) and incumbent (diamond)
    const recSeries = lastOption.series.find((s: any) => s.id === "recommended");
    const incSeries = lastOption.series.find((s: any) => s.id === "incumbent");
    expect(recSeries?.symbol).toBe("triangle");
    expect(incSeries?.symbol).toBe("diamond");
    expect(lastOption.series.find((s: any) => s.id === "leader")).toBeUndefined();

    // Tooltip renders exact interval for the hovered point
    const tipEl = lastOption.tooltip.formatter({ data: recSeries.data[0] });
    expect(tipEl.textContent).toContain("90.0% [85.0%, 95.0%]");

    fireEvent.click(rows[2]!);
    expect(onSelect).toHaveBeenCalledWith("cfg-2");

    const summary = container.querySelector(".sr-only")?.textContent ?? "";
    expect(summary).toContain("Rank 1, cfg-0");
    expect(lastOption.yAxis[1].data[0]).toContain("90.0% [85.0%, 95.0%]");
  });

  it("marks rank 1 by a square and the words 'rank 1' when it is neither recommended nor incumbent", () => {
    const { container } = render(
      <LeaderboardForest
        items={[item(0), item(1)]}
        metric="correctness"
        info={RATE_INFO}
        factors={["model"]}
        recommendedConfigId="cfg-1"
        onSelect={() => {}}
      />
    );
    const rows = container.querySelectorAll("button");
    expect(rows[0]!.textContent).toContain("rank 1");
    expect(lastOption.series.find((s: any) => s.id === "leader")?.symbol).toBe("rect");
    expect(lastOption.series.find((s: any) => s.id === "recommended")?.symbol).toBe("triangle");
  });

  it("draws round axis ticks for money values (no odd cents)", () => {
    const moneyInfo: MetricInfo = {
      ...RATE_INFO,
      name: "net_value_per_month",
      kind: "money",
      unit: "USD/month",
      direction: "higher",
    };
    const items = Array.from({ length: 20 }, (_, index) =>
      item(index, {
        metrics: {
          ...item(index).metrics,
          net_value_per_month: {
            value: 49_937.7 - index * 200,
            interval: [49_800.19 - index * 200, 50_100.42 - index * 200],
            interval_kind: "estimate",
            scope: null,
            scope_label: null,
          },
        },
      })
    );
    render(
      <LeaderboardForest
        items={items}
        metric="net_value_per_month"
        info={moneyInfo}
        factors={["model"]}
        onSelect={() => {}}
      />
    );
    const step = lastOption.xAxis.interval;
    expect(step % 1000).toBe(0);
    const min = lastOption.xAxis.min;
    const max = lastOption.xAxis.max;
    for (let v = min; v <= max; v += step) {
      const label = lastOption.xAxis.axisLabel.formatter(v);
      expect(label).toMatch(/^\$[\d,]+\.00$/);
    }
  });

  it("says so when the chosen metric has no measured values", () => {
    render(
      <LeaderboardForest
        items={[item(1, { metrics: {} })]}
        metric="correctness"
        factors={["model"]}
        onSelect={() => {}}
      />
    );
    expect(
      screen.getByText("No measured values for Correctness in the current page.")
    ).toBeDefined();
  });
});

describe("niceTicks", () => {
  it("uses round steps inside a money domain", () => {
    const ticks = niceTicks([45180.07, 50077.6], 360, 3);
    expect(ticks.length).toBeGreaterThanOrEqual(2);
    for (const tick of ticks) {
      expect(tick.value % 1000).toBe(0);
      expect(tick.value).toBeGreaterThanOrEqual(45180.07);
      expect(tick.value).toBeLessThanOrEqual(50077.6);
      expect(tick.x).toBeGreaterThanOrEqual(0);
      expect(tick.x).toBeLessThanOrEqual(360);
    }
  });

  it("gives 0%..100% in quarters for a rate domain", () => {
    expect(niceTicks([0, 1], 360, 4).map((tick) => tick.value)).toEqual([
      0, 0.25, 0.5, 0.75, 1,
    ]);
  });
});
