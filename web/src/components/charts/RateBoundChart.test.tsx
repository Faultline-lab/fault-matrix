import { describe, it, expect, vi } from "vitest";
import { readFileSync } from "node:fs";
import path from "node:path";
import { render, screen } from "@testing-library/react";
import { RateBoundChart, RateBoundEChart } from "./RateBoundChart";
import type { components } from "../../api/schema";

let capturedOption: any = null;
let capturedAriaLabel = "";
vi.mock("../chart/EChart", () => ({
  EChart: (props: any) => {
    capturedOption = props.option;
    capturedAriaLabel = props.ariaLabel;
    return <div role="img" data-testid="mock-rate-echart" aria-label={props.ariaLabel} />;
  },
}));

type ScopeBound = components["schemas"]["ScopeBound"];

const scenarioSetBound: ScopeBound = {
  label: "on your scenario set",
  lower: 0.005197,
  upper: 0.257846,
  n: 36,
  k: 2,
  factor_up: 1.565217,
  factor_low: 1.0,
};

const populationBound: ScopeBound = {
  label: "on tasks like these",
  lower: 0.000123,
  upper: 0.547,
  n: 12,
  k: 0.6666666666666666,
  factor_up: 1.565217,
  factor_low: 1.0,
};

function renderChart() {
  return render(
    <RateBoundChart
      name="correctness"
      label="Correctness"
      boundLabel="failure-rate bound"
      limit={0.15}
      scenarioSet={scenarioSetBound}
      population={populationBound}
      decidingScope="scenario_set"
    />
  );
}

describe("RateBoundChart", () => {
  it("centres the fixed-width track in the section instead of leaving it flush left", () => {
    const { container } = renderChart();

    const grid = container.querySelector("div.grid");
    expect(grid?.className).toContain("sm:justify-center");
  });

  it("prints a weighted k with the count rule, never the raw float", () => {
    renderChart();

    expect(screen.getAllByText(/k≈0\.667/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/k=≈/)).toBeNull();
    expect(screen.queryByText(/0\.666667/)).toBeNull();
  });

  it("states the unequal weights line once when both scopes share the factor", () => {
    renderChart();

    const lines = screen.getAllByText(
      /weights unequal: bound widened by a factor of up to 1\.565/
    );
    expect(lines).toHaveLength(1);
    // The single line belongs to the group, not to one bound.
    expect(lines[0]?.textContent).not.toMatch(/on your scenario set|on tasks like these/);
  });

  it("states one weights line when the factors differ below the printed precision", () => {
    render(
      <RateBoundChart
        name="correctness"
        label="Correctness"
        boundLabel="failure-rate bound"
        limit={0.15}
        scenarioSet={{ ...scenarioSetBound, factor_up: 1.565217 }}
        population={{ ...populationBound, factor_up: 1.565218 }}
        decidingScope="scenario_set"
      />
    );

    expect(
      screen.getAllByText(/weights unequal: bound widened by a factor of up to 1\.565/)
    ).toHaveLength(1);
  });

  it("states the unequal weights line per bound when the factors differ", () => {
    render(
      <RateBoundChart
        name="correctness"
        label="Correctness"
        boundLabel="failure-rate bound"
        limit={0.15}
        scenarioSet={{ ...scenarioSetBound, factor_up: 1.2 }}
        population={{ ...populationBound, factor_up: 1.565217 }}
        decidingScope="scenario_set"
      />
    );

    const lines = screen.getAllByText(/weights unequal: bound widened by a factor of up to/);
    expect(lines).toHaveLength(2);
    expect(lines[0]?.textContent).toContain("1.2");
    expect(lines[1]?.textContent).toContain("1.565");
  });

  it("omits the unequal weights line when factor_up is 1", () => {
    render(
      <RateBoundChart
        name="correctness"
        label="Correctness"
        boundLabel="failure-rate bound"
        limit={0.15}
        scenarioSet={{ ...scenarioSetBound, factor_up: 1.0 }}
        population={{ ...populationBound, factor_up: 1.0 }}
        decidingScope="scenario_set"
      />
    );

    expect(screen.queryByText(/weights unequal/)).toBeNull();
  });

  it("is the table alternative: both scopes with the API's lower/upper in the API's format", () => {
    renderChart();

    expect(screen.getAllByText("[0.5%, 25.8%]").length).toBeGreaterThan(0);
    expect(screen.getAllByText("[0.0123%, 54.7%]").length).toBeGreaterThan(0);
    expect(screen.getAllByText("limit 15.0%").length).toBeGreaterThan(0);
  });
});

describe("RateBoundEChart (ECharts dual-scope bound chart)", () => {
  it("renders EChart directly, with no jsdom detection in production code", () => {
    const source = readFileSync(
      path.resolve("src/components/charts/RateBoundChart.tsx"),
      "utf8"
    );
    expect(source).not.toContain("SafeEChart");
    expect(source).not.toContain("process.versions");
  });

  it("draws both scope names outside the plot area, in a gutter the limit line cannot reach", () => {
    capturedOption = null;
    const { container } = render(
      <RateBoundEChart
        name="violation_rate"
        label="Violation rate"
        boundLabel="bound"
        limit={0.05}
        scenarioSet={{ ...scenarioSetBound, lower: 0, upper: 0.112481, factor_up: 1 }}
        population={{ ...populationBound, lower: 0, upper: 0.219657, factor_up: 1 }}
        decidingScope="scenario_set"
        zoomToBounds
      />
    );

    const labels = Array.from(container.querySelectorAll("[data-rate-row-label]"));
    expect(labels).toHaveLength(2);

    // The ECharts canvas holds the bars and the limit line only; every row name
    // is HTML in the left gutter, so a vertical limit line cannot cut text.
    const chart = screen.getByTestId("mock-rate-echart");
    for (const label of labels) {
      expect(chart.contains(label)).toBe(false);
      expect(label.getAttribute("data-lower")).not.toBeNull();
      expect(label.getAttribute("data-upper")).not.toBeNull();
      expect(label.textContent).toMatch(/on your scenario set|on tasks like these/);
    }
    expect(capturedOption.grid.left).toBe(8);
  });

  it("renders an ECharts plot with both scopes, limit markLine at top, and accessible table", () => {
    capturedOption = null;
    capturedAriaLabel = "";
    const { container } = render(
      <RateBoundEChart
        name="violation_rate"
        label="Violation rate"
        boundLabel="bound"
        limit={0.05}
        scenarioSet={{ ...scenarioSetBound, lower: 0, upper: 0.112481, factor_up: 1 }}
        population={{ ...populationBound, lower: 0, upper: 0.219657, factor_up: 1 }}
        decidingScope="scenario_set"
        zoomToBounds
      />
    );

    expect(container.querySelector('[data-chart="rate-need-violation_rate"]')).not.toBeNull();
    expect(screen.getByTestId("mock-rate-echart")).toBeDefined();
    expect(capturedAriaLabel).toContain("Violation rate bound, limit 5.0%");
    expect(capturedOption.xAxis.min).toBe(0);
    expect(capturedOption.xAxis.max).toBe(25);
    expect(capturedOption.series[0].markLine.data[0].xAxis).toBe(5);
    expect(capturedOption.series[0].markLine.data[0].label.position).toBe("start");
    expect(container.querySelectorAll("svg")).toHaveLength(0);
  });

  it("trades the value gutter for 0/50/100 ticks on a narrow full-scale chart", () => {
    capturedOption = null;
    render(
      <RateBoundEChart
        name="correctness"
        label="Correctness"
        boundLabel="failure-rate bound"
        limit={0.15}
        scenarioSet={scenarioSetBound}
        population={populationBound}
        decidingScope="scenario_set"
      />
    );

    expect(capturedOption.grid.right).toBe(92);
    const [narrow] = capturedOption.media;
    expect(narrow.query).toEqual({ maxWidth: 480 });
    expect(narrow.option.xAxis.interval).toBe(50);
    expect(narrow.option.grid.right).toBe(16);
  });

  it("keeps the value gutter on a narrow chart that has no table", () => {
    capturedOption = null;
    render(
      <RateBoundEChart
        name="violation_rate"
        label="Violation rate"
        boundLabel="bound"
        limit={0.15}
        scenarioSet={scenarioSetBound}
        population={populationBound}
        decidingScope="scenario_set"
        hideTable
      />
    );

    expect(capturedOption.media[0].option.xAxis.interval).toBe(50);
    expect(capturedOption.media[0].option.grid).toBeUndefined();
  });
});
