import { describe, it, expect, vi, beforeEach } from "vitest";
import { render } from "@testing-library/react";
import type { components } from "../../../api/schema";
import { ScenarioBoxPlots, boxPlotOption } from "./ScenarioBoxPlots";

let lastOption: any = null;
vi.mock("../../chart/EChart", () => ({
  EChart: (props: any) => {
    lastOption = props.option;
    return <div data-testid="mock-echart" aria-label={props.ariaLabel} />;
  },
}));

type ScenarioSummary = components["schemas"]["ScenarioSummary"];

const TRUNCATED: ScenarioSummary = {
  scenario: "billing-01",
  runs: 5,
  successes: 5,
  violations: 0,
  errors: 0,
  latency_s: { min: 1, q1: 1.1, median: 1.2, q3: 1.3, max: 1.4 },
  outliers: [2.9],
  outliers_truncated: true,
};

const NO_LATENCY: ScenarioSummary = {
  scenario: "billing-99",
  runs: 1,
  successes: 0,
  violations: 0,
  errors: 1,
  latency_s: null,
  outliers: [],
  outliers_truncated: false,
};

beforeEach(() => {
  lastOption = null;
});

describe("ScenarioBoxPlots", () => {
  it("says how many outliers the API truncates, not a guessed 'more than 20 not shown'", () => {
    render(<ScenarioBoxPlots label="Race scenarios" summaries={[TRUNCATED]} domain={[0, 3]} />);

    const summary = document.querySelector("p.sr-only")!.textContent!;
    expect(summary).toContain("more than 20 outliers; the first 20 shown");
    expect(summary).not.toContain("more than 20 not shown");
  });

  it("draws the API's five numbers as an ECharts boxplot series", () => {
    const option = boxPlotOption([TRUNCATED], [0, 3], "light");
    const box = option.series.find((s: any) => s.type === "boxplot");

    expect(box).toBeDefined();
    expect(box.data).toEqual([[1, 1.1, 1.2, 1.3, 1.4]]);
    expect(option.series.find((s: any) => s.id === "outliers").data).toEqual([[2.9, 0]]);
    expect(option.yAxis.data).toEqual(["billing-01"]);
  });

  it("keeps each Tukey outlier the API returns", () => {
    const second: ScenarioSummary = {
      ...TRUNCATED,
      scenario: "refund-04",
      latency_s: { min: 2, q1: 2.1, median: 2.2, q3: 2.3, max: 2.4 },
      outliers: [9],
    };
    const option = boxPlotOption([TRUNCATED, second], [0, 10], "light");

    // The API's own order, raw five numbers only, and a no-latency row as "-".
    expect(option.yAxis.data).toEqual(["billing-01", "refund-04"]);
    const box = option.series.find((series: any) => series.type === "boxplot");
    expect(box.data).toEqual([
      [1, 1.1, 1.2, 1.3, 1.4],
      [2, 2.1, 2.2, 2.3, 2.4],
    ]);
    expect(box.data[0]).toHaveLength(5);
    expect(option.series.find((series: any) => series.id === "outliers").data).toEqual([
      [2.9, 0],
      [9, 1],
    ]);

    const missing = boxPlotOption([TRUNCATED, NO_LATENCY], [0, 10], "light");
    expect(missing.yAxis.data).toEqual(["billing-01", "billing-99"]);
    expect(
      missing.series.find((series: any) => series.type === "boxplot").data
    ).toEqual([[1, 1.1, 1.2, 1.3, 1.4], "-"]);
  });

  it("renders a scenario with no latency as unknown in the table, in API order", () => {
    const { container } = render(
      <ScenarioBoxPlots
        label="Race scenarios"
        summaries={[TRUNCATED, NO_LATENCY]}
        domain={[0, 3]}
      />
    );

    const rows = Array.from(container.querySelectorAll("tbody tr"));
    expect(rows.map((row) => row.getAttribute("data-scenario"))).toEqual([
      "billing-01",
      "billing-99",
    ]);
    expect(rows[1]!.getAttribute("data-runs")).toBe("1");
    expect(rows[1]!.getAttribute("data-min")).toBe("");
    expect(rows[1]!.textContent).toContain("unknown");
  });

  it("renders the ECharts plot above the table of the same numbers", () => {
    const { container } = render(
      <ScenarioBoxPlots label="Race scenarios" summaries={[TRUNCATED]} domain={[0, 3]} />
    );

    const chart = container.querySelector('[data-chart="box-plots-Race scenarios"]')!;
    const echart = chart.querySelector('[data-testid="mock-echart"]')!;
    const table = chart.querySelector("table")!;
    expect(echart).not.toBeNull();
    expect(table).not.toBeNull();
    expect(
      echart.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(lastOption.series.some((s: any) => s.type === "boxplot")).toBe(true);
    // Every API value stays in the accessible table and the plot's summary.
    expect(chart.textContent).toContain("1.20 s");
  });
});
